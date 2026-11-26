# ruff: noqa: E501
"""Experiment B: production-path retrieval evaluation on train_9 (excluding ville_a).

Evaluates the actual Civiscope retrieval implementations (BM25Baseline, MultilingualEncoderRetriever)
and worker AnalysisProcess IPC path on identical acquired documents across all 9 train families:
  1. Current BM25 (unfiltered)
  2. BM25 + conservative structural cleaning
  3. E5-small (unfiltered, ablation reference)
  4. E5-small + conservative structural cleaning
  (BGE-v2-m3 is audited from Salah's pinned 7877e1b telemetry; not downloaded locally.)
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    AcquisitionRequest,
    AcquisitionResult,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    InferredRelationship,
    InvestigationRunResult,
    MethodRef,
    Passage,
    ProvenanceRef,
    ResponseMetadata,
    RunStatus,
    SourcePolicyRef,
    StopReason,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.investigation.isolation import AnalysisProcess
from civiscope_api.investigation.retrieval import SeedAnchoredBM25
from civiscope_api.retrieval import (
    BM25Baseline,
    CandidateLabel,
    MultilingualEncoderRetriever,
    load_sentence_transformer_backend,
)
from civiscope_api.retrieval.evaluation import POSITIVE_LABELS
from civiscope_api.worker import ANALYSIS_TIMEOUT_SECONDS, PREPARE_TIMEOUT_SECONDS
from evaluation.retrieval_integration_exp_a import (
    PassageProfile,
    classify_conservative,
    trace_dom_blocks,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data/synthetic"

ROLE_TO_LABEL: dict[str, CandidateLabel] = {
    "syndication": CandidateLabel.SYNDICATION,
    "same_language_paraphrase": CandidateLabel.PARAPHRASE,
    "paraphrase": CandidateLabel.PARAPHRASE,
    "multilingual_paraphrase": CandidateLabel.CROSS_LANGUAGE,
    "cross_language": CandidateLabel.CROSS_LANGUAGE,
    "denial": CandidateLabel.DENIAL,
    "quote_only_denial": CandidateLabel.DENIAL,
    "opposing_cause": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "mechanism_or_quantity_dispute": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "temporal_conflict": CandidateLabel.OLD_YEAR_OR_PLACE,
    "multilingual_different_place": CandidateLabel.OLD_YEAR_OR_PLACE,
    "broken_login_wall": CandidateLabel.UNRELATED,
    "unrelated": CandidateLabel.UNRELATED,
}


def assert_not_holdout(value: str | Path) -> None:
    if "ville_a" in str(value).casefold():
        raise RuntimeError(f"Refusing to access reserved holdout: {value}")


@dataclass(frozen=True)
class FamilyDoc:
    family_id: str
    item_id: str
    role: str
    label: CandidateLabel | None
    artifact: ArtifactVersion
    cleaned_artifact: ArtifactVersion
    total_passages: int
    kept_passages: int
    dropped_passages: tuple[tuple[str, str, str], ...]


@dataclass(frozen=True)
class TrainFamily:
    family_id: str
    seed: FamilyDoc
    candidates: tuple[FamilyDoc, ...]

    @property
    def docs(self) -> tuple[FamilyDoc, ...]:
        return (self.seed, *self.candidates)


def _clean_artifact_view(
    raw_html: bytes, url: str, art: ArtifactVersion, doc_id: str
) -> tuple[ArtifactVersion, tuple[tuple[str, str, str], ...]]:
    """Return an ArtifactVersion with identical text/version_id/offsets and conservative passage subset."""
    ex = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
    traced = trace_dom_blocks(raw_html)
    assert len(traced) == len(art.passages)
    kept: list[Passage] = []
    dropped: list[tuple[str, str, str]] = []
    for p, (traced_txt, b_tag, anc_tags, css_toks) in zip(art.passages, traced, strict=True):
        p_txt = art.passage_text(p)
        assert p_txt == traced_txt
        p_len = max(1, p.end - p.start)
        linked_chars = sum(
            max(0, min(p.end, lnk.end) - max(p.start, lnk.start))
            for lnk in ex.links
            if lnk.start is not None and lnk.end is not None
        )
        prof = PassageProfile(
            doc_id=doc_id,
            passage_id=p.passage_id,
            start=p.start,
            end=p.end,
            text=p_txt,
            block_tag=b_tag,
            ancestor_tags=anc_tags,
            css_tokens=css_toks,
            link_density=round(min(1.0, linked_chars / p_len), 4),
            repeated_count=1,
            in_article_or_main_header=(
                "header" in anc_tags and bool(set(anc_tags) & {"article", "main"})
            ),
            role="unknown",
            category="unknown",
        )
        ok, reason = classify_conservative(prof)
        if ok:
            kept.append(p)
        else:
            dropped.append((p.passage_id, reason, p_txt))
    if not kept:
        kept = list(art.passages)
    cleaned = art.model_copy(update={"passages": tuple(kept)})
    assert cleaned.version_id == art.version_id
    assert cleaned.text == art.text
    return cleaned, tuple(dropped)


def load_train_families() -> list[TrainFamily]:
    family_ids = sorted(
        p.stem.removeprefix("dataset_")
        for p in DATA_DIR.glob("dataset_*.json")
        if "ville_a" not in p.name and "demo_dev" not in p.name
    )
    collected_at = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    families: list[TrainFamily] = []
    for fam_id in family_ids:
        assert_not_holdout(fam_id)
        manifest = json.loads((DATA_DIR / f"dataset_{fam_id}.json").read_text(encoding="utf-8"))
        assert manifest.get("split") == "train", f"Refusing non-train split for {fam_id}"
        policy = SourcePolicyRef(policy_id=f"eval-{fam_id}", version="1")
        seed_doc: FamilyDoc | None = None
        cands: list[FamilyDoc] = []
        for entry in manifest["documents"]:
            html_path = REPO_ROOT / entry["fixture_path"]
            assert_not_holdout(html_path)
            raw_html = html_path.read_bytes()
            url = entry["fictional_source_url"]
            role = entry["intended_evidence_role"]
            ex = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
            art_id = artifact_id_for(url)
            t_dig = text_digest(ex.text)
            ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
            art = ArtifactVersion(
                artifact_id=art_id,
                version_id=ver_id,
                source_url=url,
                provenance=ProvenanceRef(
                    run_id=f"run-{fam_id}",
                    requested_url=url,
                    collected_at=collected_at,
                    connector=ConnectorKind.FIXTURE,
                    source_policy=policy,
                    discovery_method=DiscoveryMethod.SEED
                    if role == "seed"
                    else DiscoveryMethod.FEED,
                ),
                title=ex.title,
                language=ex.language,
                text=ex.text,
                passages=tuple(
                    Passage(passage_id=f"p{i:04d}", start=s, end=e)
                    for i, (s, e) in enumerate(ex.passages)
                ),
                extraction=EXTRACTION_METHOD,
                content_digest=sha256_digest(raw_html),
                text_digest=t_dig,
                declared_published_at=ex.declared_published_at,
            )
            cleaned_art, dropped = _clean_artifact_view(
                raw_html, url, art, f"{fam_id}/{entry['item_id']}"
            )
            fdoc = FamilyDoc(
                family_id=fam_id,
                item_id=entry["item_id"],
                role=role,
                label=None if role == "seed" else ROLE_TO_LABEL[role],
                artifact=art,
                cleaned_artifact=cleaned_art,
                total_passages=len(art.passages),
                kept_passages=len(cleaned_art.passages),
                dropped_passages=dropped,
            )
            if role == "seed":
                seed_doc = fdoc
            else:
                cands.append(fdoc)
        assert seed_doc is not None
        families.append(TrainFamily(family_id=fam_id, seed=seed_doc, candidates=tuple(cands)))
    return families


def _ndcg_at_k(rels: Sequence[int], total_pos: int, k: int) -> float:
    if total_pos == 0:
        return 1.0 if not any(rels[:k]) else 0.0
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rels[:k]) if r > 0)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(k, total_pos)))
    return dcg / idcg if idcg > 0 else 0.0


def _mrr(rels: Sequence[int]) -> float:
    for i, r in enumerate(rels):
        if r > 0:
            return 1.0 / (i + 1)
    return 0.0


def score_ranking(
    rels: Sequence[InferredRelationship],
    labels: dict[str, CandidateLabel],
    orig_by_vid: dict[str, ArtifactVersion],
    depths: Sequence[int] = (5,),
) -> dict:
    # Verify exact span-offset preservation against immutable original artifacts
    for rel in rels:
        for sp in rel.supporting_spans:
            orig = orig_by_vid[sp.artifact_version_id]
            assert orig.supports(sp), f"Span mismatch on {sp.artifact_version_id}"

    total_pos = sum(1 for lb in labels.values() if lb in POSITIVE_LABELS)
    total_denials = sum(1 for lb in labels.values() if lb is CandidateLabel.DENIAL)
    total_xlang = sum(1 for lb in labels.values() if lb is CandidateLabel.CROSS_LANGUAGE)

    ranked_labels = [labels.get(r.target_version_id, CandidateLabel.UNRELATED) for r in rels]
    bin_rels = [1 if lb in POSITIVE_LABELS else 0 for lb in ranked_labels]

    out: dict = {
        "ranked_count": len(rels),
        "p_at_5": round(sum(bin_rels[:5]) / 5.0, 4),
        "r_at_5": round(sum(bin_rels[:5]) / total_pos, 4) if total_pos else 0.0,
        "ndcg_at_5": round(_ndcg_at_k(bin_rels, total_pos, 5), 4),
        "mrr": round(_mrr(bin_rels), 4),
        "xlang_at_5": sum(1 for lb in ranked_labels[:5] if lb is CandidateLabel.CROSS_LANGUAGE),
        "xlang_total": total_xlang,
        "denial_at_5": sum(1 for lb in ranked_labels[:5] if lb is CandidateLabel.DENIAL),
        "denial_in_pool": sum(1 for lb in ranked_labels if lb is CandidateLabel.DENIAL),
        "denial_total": total_denials,
        "survival_by_depth": {},
        "denial_survival_by_depth": {},
    }
    for d in depths:
        pos_at_d = sum(bin_rels[:d])
        den_at_d = sum(1 for lb in ranked_labels[:d] if lb is CandidateLabel.DENIAL)
        out["survival_by_depth"][str(d)] = round(pos_at_d / total_pos, 4) if total_pos else 0.0
        out["denial_survival_by_depth"][str(d)] = (
            round(den_at_d / total_denials, 4) if total_denials else 0.0
        )
    return out


def paired_stats(arm_vals: list[float], base_vals: list[float], seed: int = 42) -> dict:
    diffs = [a - b for a, b in zip(arm_vals, base_vals, strict=True)]
    mean_delta = float(np.mean(diffs))
    rng = random.Random(seed)
    n = len(diffs)
    boots = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(10000))
    ci_lo = boots[int(0.025 * len(boots))]
    ci_hi = boots[int(0.975 * len(boots))]
    # Exact two-sided sign-flip permutation p-value (2^9 = 512)
    abs_obs = abs(mean_delta)
    ge = 0
    total = 1 << n
    for mask in range(total):
        s = 0.0
        for i in range(n):
            s += diffs[i] if ((mask >> i) & 1) else -diffs[i]
        if abs(s / n) >= abs_obs - 1e-12:
            ge += 1
    return {
        "mean_delta": round(mean_delta, 4),
        "ci95": [round(ci_lo, 4), round(ci_hi, 4)],
        "exact_signflip_p": round(ge / total, 6),
        "wins_ties_losses": [
            sum(1 for d in diffs if d > 1e-9),
            sum(1 for d in diffs if abs(d) <= 1e-9),
            sum(1 for d in diffs if d < -1e-9),
        ],
    }


def build_run_result(fam_id: str, artifacts: Sequence[ArtifactVersion]) -> InvestigationRunResult:
    now = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    policy = artifacts[0].provenance.source_policy
    req = AcquisitionRequest(
        run_id=f"run-{fam_id}",
        investigation_id=f"inv-{fam_id}",
        seed_url=artifacts[0].source_url,
        source_policy=policy,
    )
    acqs = tuple(
        AcquisitionResult(
            requested_url=a.source_url,
            final_url=a.source_url,
            discovery_method=DiscoveryMethod.SEED if i == 0 else DiscoveryMethod.FEED,
            discovery_parent_url=None if i == 0 else artifacts[0].source_url,
            depth=0 if i == 0 else 1,
            connector=ConnectorKind.FIXTURE,
            source_policy=policy,
            fetch_status=FetchStatus.FETCHED,
            extraction_status=ExtractionStatus.EXTRACTED,
            response=ResponseMetadata(
                http_status=200,
                content_type="text/html; charset=utf-8",
                body_bytes=len(a.text.encode("utf-8")),
            ),
            content_digest=a.content_digest,
            artifact_version_id=a.version_id,
            collected_at=now,
        )
        for i, a in enumerate(artifacts)
    )
    return InvestigationRunResult(
        request=req,
        connector=ConnectorKind.FIXTURE,
        status=RunStatus.COMPLETE,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=now,
        finished_at=now,
        acquisitions=acqs,
        artifacts=tuple(artifacts),
        budget=BudgetConsumption(
            page_fetch_attempts=len(artifacts),
            discovery_requests=0,
            retries=0,
            http_requests=len(artifacts),
            bytes_received=sum(len(a.text.encode("utf-8")) for a in artifacts),
            elapsed_seconds=0.01,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Synthetic train family evaluation run.",
            ),
        ),
    )


# Picklable providers for AnalysisProcess timing
@dataclass(frozen=True)
class PicklableE5Provider:
    anchor_version_id: str | None = None

    @property
    def method(self) -> MethodRef:
        return MultilingualEncoderRetriever(allow_lexical_fallback=False).encoder_method

    @property
    def limitations(self) -> tuple[str, ...]:
        return MultilingualEncoderRetriever(allow_lexical_fallback=False).limitations

    def prepare(self) -> None:
        load_sentence_transformer_backend(local_files_only=True)

    def related(self, artifacts: Sequence[ArtifactVersion]) -> Sequence[InferredRelationship]:
        emb = load_sentence_transformer_backend(local_files_only=True)
        ret = MultilingualEncoderRetriever(backend=emb, allow_lexical_fallback=False)
        anchor = self.anchor_version_id or artifacts[0].version_id
        return ret.related(artifacts, seed_version_id=anchor)


async def benchmark_analysis_process(families: list[TrainFamily]) -> dict:
    """Measure complete AnalysisProcess latency (cold prepare + warm investigate IPC)."""
    results: dict[str, dict] = {}
    for name, provider, use_cleaned in (
        ("bm25_raw", SeedAnchoredBM25(), False),
        ("bm25_cleaned", SeedAnchoredBM25(), True),
        ("e5_raw", PicklableE5Provider(), False),
        ("e5_cleaned", PicklableE5Provider(), True),
    ):
        proc = AnalysisProcess()
        try:
            t_prep = time.perf_counter()
            await proc.prepare(provider, timeout=PREPARE_TIMEOUT_SECONDS)
            prepare_ms = round((time.perf_counter() - t_prep) * 1000.0, 2)

            in_fam_ms: list[float] = []
            for fam in families:
                arts = tuple(d.cleaned_artifact if use_cleaned else d.artifact for d in fam.docs)
                run = build_run_result(fam.family_id, arts)
                t0 = time.perf_counter()
                ver = await proc.investigate(run, provider, timeout=ANALYSIS_TIMEOUT_SECONDS)
                in_fam_ms.append(round((time.perf_counter() - t0) * 1000.0, 2))
                assert ver is not None

            # Also measure 1 all-corpus 72-doc run through AnalysisProcess
            all_docs = [d for fam in families for d in fam.docs]
            all_arts = tuple(d.cleaned_artifact if use_cleaned else d.artifact for d in all_docs)
            run72 = build_run_result("all_72", all_arts)
            t72 = time.perf_counter()
            ver72 = await proc.investigate(run72, provider, timeout=ANALYSIS_TIMEOUT_SECONDS)
            all72_ms = round((time.perf_counter() - t72) * 1000.0, 2)
            assert ver72 is not None

            results[name] = {
                "cold_prepare_ms": prepare_ms,
                "in_family_8doc_p50_ms": round(float(np.percentile(in_fam_ms, 50)), 2),
                "in_family_8doc_p95_ms": round(float(np.percentile(in_fam_ms, 95)), 2),
                "in_family_8doc_max_ms": round(max(in_fam_ms), 2),
                "in_family_8doc_all_ms": in_fam_ms,
                "all_corpus_72doc_ms": all72_ms,
                "fits_10s_worker_timeout": max(in_fam_ms) < ANALYSIS_TIMEOUT_SECONDS * 1000.0
                and all72_ms < ANALYSIS_TIMEOUT_SECONDS * 1000.0,
            }
        finally:
            proc.stop()
    return results


def main() -> None:
    families = load_train_families()
    all_docs = [d for f in families for d in f.docs]
    orig_by_vid = {d.artifact.version_id: d.artifact for d in all_docs}

    total_passages = sum(d.total_passages for d in all_docs)
    kept_passages = sum(d.kept_passages for d in all_docs)
    dropped_total = total_passages - kept_passages

    bm25 = BM25Baseline()
    emb = load_sentence_transformer_backend(local_files_only=True)
    e5 = MultilingualEncoderRetriever(backend=emb, allow_lexical_fallback=False)

    arms = (
        ("bm25_raw", bm25, False),
        ("bm25_cleaned", bm25, True),
        ("e5_raw", e5, False),
        ("e5_cleaned", e5, True),
    )

    in_family_results: dict[str, dict] = {}
    all_corpus_results: dict[str, dict] = {}

    for arm_name, retriever, use_cleaned in arms:
        fam_scores: list[dict] = []
        all_scores: list[dict] = []
        for fam in families:
            # 1. In-family (1 seed + 7 candidates)
            arts = tuple(d.cleaned_artifact if use_cleaned else d.artifact for d in fam.docs)
            labels = {d.artifact.version_id: d.label for d in fam.candidates if d.label is not None}
            rels = retriever.related(arts, seed_version_id=fam.seed.artifact.version_id)
            sc = score_ranking(rels, labels, orig_by_vid, depths=(5, 7))
            sc["family_id"] = fam.family_id
            fam_scores.append(sc)

            # 2. All-corpus (1 seed + 71 non-seed candidates across all 9 train families)
            other_docs = [
                d for d in all_docs if d.artifact.version_id != fam.seed.artifact.version_id
            ]
            all_arts = (
                fam.seed.cleaned_artifact if use_cleaned else fam.seed.artifact,
                *(d.cleaned_artifact if use_cleaned else d.artifact for d in other_docs),
            )
            all_labels = {
                d.artifact.version_id: (
                    d.label
                    if d.family_id == fam.family_id and d.label is not None
                    else CandidateLabel.UNRELATED
                )
                for d in other_docs
            }
            all_rels = retriever.related(all_arts, seed_version_id=fam.seed.artifact.version_id)
            asc = score_ranking(all_rels, all_labels, orig_by_vid, depths=(5, 10, 20, 30))
            asc["family_id"] = fam.family_id
            all_scores.append(asc)

        def _agg(rows: list[dict], depths: tuple[int, ...]) -> dict:
            return {
                "mean_p_at_5": round(float(np.mean([r["p_at_5"] for r in rows])), 4),
                "mean_r_at_5": round(float(np.mean([r["r_at_5"] for r in rows])), 4),
                "mean_ndcg_at_5": round(float(np.mean([r["ndcg_at_5"] for r in rows])), 4),
                "mean_mrr": round(float(np.mean([r["mrr"] for r in rows])), 4),
                "xlang_at_5": f"{sum(r['xlang_at_5'] for r in rows)}/{sum(r['xlang_total'] for r in rows)}",
                "denial_at_5": f"{sum(r['denial_at_5'] for r in rows)}/{sum(r['denial_total'] for r in rows)}",
                "denial_in_pool": f"{sum(r['denial_in_pool'] for r in rows)}/{sum(r['denial_total'] for r in rows)}",
                "mean_survival_by_depth": {
                    str(d): round(float(np.mean([r["survival_by_depth"][str(d)] for r in rows])), 4)
                    for d in depths
                },
                "mean_denial_survival_by_depth": {
                    str(d): round(
                        float(np.mean([r["denial_survival_by_depth"][str(d)] for r in rows])), 4
                    )
                    for d in depths
                },
                "per_family": rows,
            }

        in_family_results[arm_name] = _agg(fam_scores, (5, 7))
        all_corpus_results[arm_name] = _agg(all_scores, (5, 10, 20, 30))

    # Paired comparisons vs Current BM25 (bm25_raw)
    paired_in_family = {}
    paired_all_corpus = {}
    for arm_name in ("bm25_cleaned", "e5_raw", "e5_cleaned"):
        paired_in_family[f"{arm_name}_vs_bm25_raw"] = {
            metric: paired_stats(
                [r[metric] for r in in_family_results[arm_name]["per_family"]],
                [r[metric] for r in in_family_results["bm25_raw"]["per_family"]],
            )
            for metric in ("ndcg_at_5", "r_at_5", "mrr")
        }
        paired_all_corpus[f"{arm_name}_vs_bm25_raw"] = {
            metric: paired_stats(
                [r[metric] for r in all_corpus_results[arm_name]["per_family"]],
                [r[metric] for r in all_corpus_results["bm25_raw"]["per_family"]],
            )
            for metric in ("ndcg_at_5", "r_at_5", "mrr")
        }
    paired_all_corpus["e5_cleaned_vs_e5_raw"] = {
        metric: paired_stats(
            [r[metric] for r in all_corpus_results["e5_cleaned"]["per_family"]],
            [r[metric] for r in all_corpus_results["e5_raw"]["per_family"]],
        )
        for metric in ("ndcg_at_5", "r_at_5", "mrr")
    }

    # Measure full AnalysisProcess latency
    process_timings = asyncio.run(benchmark_analysis_process(families))

    # Check if BGE-v2-m3 is locally cached
    hf_hub = Path.home() / ".cache/huggingface/hub"
    bge_cached = (
        any(p.name.startswith("models--BAAI--bge-reranker") for p in hf_hub.glob("*"))
        if hf_hub.exists()
        else False
    )

    out = {
        "experiment": "B_production_path_retrieval",
        "corpus": "train_9 (ville_a excluded)",
        "families_count": len(families),
        "documents_count": len(all_docs),
        "cleaning_summary": {
            "total_passages": total_passages,
            "kept_passages": kept_passages,
            "dropped_passages": dropped_total,
            "dropped_pct": round(100.0 * dropped_total / total_passages, 2),
        },
        "in_family_7cand": in_family_results,
        "all_corpus_71cand": all_corpus_results,
        "paired_in_family": paired_in_family,
        "paired_all_corpus": paired_all_corpus,
        "analysis_process_latency": process_timings,
        "worker_analysis_timeout_s": ANALYSIS_TIMEOUT_SECONDS,
        "bge_v2_m3_status": {
            "locally_cached": bge_cached,
            "executed_locally": False,
            "reason": "Not cached locally (~2.27 GB download avoided per boundary); audited from Salah 7877e1b CPU/GPU telemetry.",
        },
    }

    out_dir = REPO_ROOT / "docs/evaluation/results/retrieval-integration-2026-11-26"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "exp_b_production_retrieval.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"Cleaning: kept {kept_passages}/{total_passages} ({dropped_total} dropped, {out['cleaning_summary']['dropped_pct']}%)"
    )
    print("\n=== IN-FAMILY (7 candidates) ===")
    print(f"{'Arm':<16} {'P@5':<8} {'R@5':<8} {'nDCG@5':<8} {'MRR':<8} {'XLang@5':<9} {'Denial@5'}")
    for arm_name in ("bm25_raw", "bm25_cleaned", "e5_raw", "e5_cleaned"):
        r = in_family_results[arm_name]
        print(
            f"{arm_name:<16} {r['mean_p_at_5']:<8} {r['mean_r_at_5']:<8} {r['mean_ndcg_at_5']:<8} {r['mean_mrr']:<8} {r['xlang_at_5']:<9} {r['denial_at_5']}"
        )

    print("\n=== ALL-CORPUS (71 candidates) ===")
    print(
        f"{'Arm':<16} {'P@5':<8} {'R@5':<8} {'nDCG@5':<8} {'MRR':<8} {'R@10':<8} {'R@20':<8} {'XLang@5':<9} {'Denial@5'}"
    )
    for arm_name in ("bm25_raw", "bm25_cleaned", "e5_raw", "e5_cleaned"):
        r = all_corpus_results[arm_name]
        s = r["mean_survival_by_depth"]
        print(
            f"{arm_name:<16} {r['mean_p_at_5']:<8} {r['mean_r_at_5']:<8} {r['mean_ndcg_at_5']:<8} {r['mean_mrr']:<8} {s['10']:<8} {s['20']:<8} {r['xlang_at_5']:<9} {r['denial_at_5']}"
        )

    print("\n=== ANALYSIS PROCESS LATENCY (vs 10,000 ms timeout) ===")
    for arm_name, t in process_timings.items():
        print(
            f"{arm_name:<16} prep={t['cold_prepare_ms']}ms  8doc_p50={t['in_family_8doc_p50_ms']}ms  8doc_max={t['in_family_8doc_max_ms']}ms  72doc={t['all_corpus_72doc_ms']}ms  fits_10s={t['fits_10s_worker_timeout']}"
        )


if __name__ == "__main__":
    main()
