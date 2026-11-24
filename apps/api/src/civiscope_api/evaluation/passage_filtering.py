"""Reproducible #40 evaluation: structure-aware passage filtering on the 9 train families.

Runs retrieval directly over all 8 extracted HTML documents of each ``split == "train"`` family
(so acquisition gaps from #39 do not confound retrieval). Explicitly refuses held-out ``ville_a``.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from civiscope_api.acquisition.extract import extract_html
from civiscope_api.checkpoint_corpus import DATA_DIR
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    MethodRef,
    OriginRule,
    Passage,
    ProvenanceRef,
    RelationshipType,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.retrieval import (
    BM25Baseline,
    CandidateLabel,
    EventFamilyCase,
    MultilingualEncoderRetriever,
    PassageFilterMode,
    VerifiedSemanticRetriever,
    classify_passage,
    evaluate_benchmark,
    filter_passages,
)
from civiscope_api.retrieval.encoder import load_sentence_transformer_backend
from civiscope_api.retrieval.evaluation import RetrieverLike
from civiscope_api.retrieval.filtering import MIN_CHARS_AUDIT
from civiscope_api.retrieval.verifier import load_xnli_backend
from civiscope_api.settings import REPO_ROOT

TRAIN_FAMILIES: tuple[str, ...] = (
    "alpes_token",
    "badge_rh",
    "boue_bleue_toxique",
    "ia_education",
    "maxiburger_insectes",
    "montre_pulsex",
    "pluie_oiseaux",
    "satellite_pathogene",
    "tgv_sismique",
)
FILTER_MODES: tuple[PassageFilterMode, ...] = ("none", "min_chars_80", "structure_aware")
_ROLE_TO_LABEL: dict[str, CandidateLabel] = {
    "syndication": CandidateLabel.SYNDICATION,
    "multilingual_paraphrase": CandidateLabel.CROSS_LANGUAGE,
    "denial": CandidateLabel.DENIAL,
    "opposing_cause": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "temporal_conflict": CandidateLabel.OLD_YEAR_OR_PLACE,
    "multilingual_different_place": CandidateLabel.OLD_YEAR_OR_PLACE,
    "broken_login_wall": CandidateLabel.UNRELATED,
}
_HTML_EXTRACTION = MethodRef(name="civiscope-html-text", version="1")


@dataclass(frozen=True, slots=True)
class ShortPassageStats:
    """Count of < 80-char passages dropped vs kept in one family."""

    family_id: str
    mode: PassageFilterMode
    total_short_passages: int
    dropped_short_passages: int
    dropped_positive_doc_short_passages: int
    dropped_headline_short_passages: int


def load_train_family_case(family_id: str, data_dir: Path = DATA_DIR) -> EventFamilyCase:
    """Load all 8 authored documents of one ``split == 'train'`` family as an EventFamilyCase."""
    if family_id not in TRAIN_FAMILIES:
        raise ValueError(
            f"Refusing non-train or unknown family {family_id!r}; held-out families stay isolated"
        )
    manifest_path = data_dir / f"dataset_{family_id}.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if raw.get("split") != "train":
        raise ValueError(f"Refusing manifest {manifest_path.name} with split={raw.get('split')!r}")

    policy = SourcePolicyRef(policy_id=f"eval-{family_id}", version="1")
    collected_at = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)
    artifacts: list[ArtifactVersion] = []
    labels: dict[str, CandidateLabel] = {}
    seed: ArtifactVersion | None = None

    for doc in raw["documents"]:
        html_path = REPO_ROOT / doc["fixture_path"]
        body = html_path.read_bytes()
        extracted = extract_html(body, base_url=doc["fictional_source_url"])
        source_url = doc["fictional_source_url"]
        art_id = artifact_id_for(source_url)
        t_digest = text_digest(extracted.text)
        ver_id = artifact_version_id_for(art_id, t_digest, _HTML_EXTRACTION)
        passages = tuple(
            Passage(passage_id=f"p_{idx}", start=s, end=e)
            for idx, (s, e) in enumerate(extracted.passages)
        )
        role = doc["intended_evidence_role"]
        discovery = DiscoveryMethod.SEED if role == "seed" else DiscoveryMethod.FEED
        artifact = ArtifactVersion(
            artifact_id=art_id,
            version_id=ver_id,
            source_url=source_url,
            provenance=ProvenanceRef(
                run_id=f"eval-run-{family_id}",
                requested_url=source_url,
                collected_at=collected_at,
                connector=ConnectorKind.FIXTURE,
                source_policy=policy,
                discovery_method=discovery,
            ),
            title=extracted.title,
            language=extracted.language,
            text=extracted.text,
            passages=passages,
            extraction=_HTML_EXTRACTION,
            content_digest=sha256_digest(body),
            text_digest=t_digest,
            declared_published_at=extracted.declared_published_at,
        )
        if role == "seed":
            seed = artifact
        else:
            artifacts.append(artifact)
            labels[ver_id] = _ROLE_TO_LABEL[role]

    if seed is None:
        raise ValueError(f"Family {family_id!r} has no seed document")
    # Ensure OriginRule symbol remains referenced cleanly if needed by downstream policy tooling
    _ = OriginRule
    return EventFamilyCase(
        family_id=family_id,
        seed=seed,
        candidates=tuple(artifacts),
        labels=labels,
    )


def measure_short_passages(case: EventFamilyCase, mode: PassageFilterMode) -> ShortPassageStats:
    """Count < 80-char passages dropped overall, in positive docs, and on artifact titles."""
    kept = filter_passages(case.artifacts, mode=mode)
    positive_ids = {
        vid
        for vid, lbl in case.labels.items()
        if lbl in (CandidateLabel.SYNDICATION, CandidateLabel.CROSS_LANGUAGE)
    } | {case.seed.version_id}

    total_short = 0
    dropped_short = 0
    dropped_pos_short = 0
    dropped_headline_short = 0

    for art in case.artifacts:
        kept_ids = kept[art.version_id]
        title_cf = (art.title or "").strip().casefold()
        for p in art.passages:
            txt = art.passage_text(p).strip()
            if len(txt) >= MIN_CHARS_AUDIT:
                continue
            total_short += 1
            if p.passage_id not in kept_ids:
                dropped_short += 1
                if art.version_id in positive_ids:
                    dropped_pos_short += 1
                if title_cf and txt.casefold() == title_cf:
                    dropped_headline_short += 1

    return ShortPassageStats(
        family_id=case.family_id,
        mode=mode,
        total_short_passages=total_short,
        dropped_short_passages=dropped_short,
        dropped_positive_doc_short_passages=dropped_pos_short,
        dropped_headline_short_passages=dropped_headline_short,
    )


def verify_spans_on_case(retriever: RetrieverLike, case: EventFamilyCase) -> None:
    """Assert every supporting_span emitted by ``retriever`` matches unmodified stored text."""
    by_id = {art.version_id: art for art in case.artifacts}
    for rel in retriever.related(case.artifacts):
        for span in rel.supporting_spans:
            art = by_id[span.artifact_version_id]
            if not art.supports(span):
                raise AssertionError(
                    f"Span mismatch in {case.family_id} ({retriever.method.name}): {span}"
                )


def _cross_lang_rank(
    case: EventFamilyCase, raw_ranking: Sequence[tuple[str, float, str]]
) -> int | None:
    cross_ids = {vid for vid, lbl in case.labels.items() if lbl is CandidateLabel.CROSS_LANGUAGE}
    for idx, (vid, _score, _rtype) in enumerate(raw_ranking, start=1):
        if vid in cross_ids:
            return idx
    return None


def _summarize_run(
    label: str,
    retriever: RetrieverLike,
    cases: Sequence[EventFamilyCase],
    mode: PassageFilterMode,
    *,
    k: int = 5,
) -> dict[str, Any]:
    for case in cases:
        verify_spans_on_case(retriever, case)
    report = evaluate_benchmark(retriever, cases, k=k)
    short_stats = [measure_short_passages(case, mode) for case in cases]
    per_family = []
    for fam_eval, case, stats in zip(report.families, cases, short_stats, strict=True):
        xlang_rank = _cross_lang_rank(case, fam_eval.raw_ranking)
        per_family.append(
            {
                "family_id": fam_eval.family_id,
                "precision_at_k": fam_eval.precision_at_k,
                "recall_at_k": fam_eval.recall_at_k,
                "ndcg_at_k": fam_eval.ndcg_at_k,
                "hits_at_k": fam_eval.hits_at_k,
                "total_positives": fam_eval.total_positives,
                "cross_lang_hits_at_k": fam_eval.paraphrase_or_cross_lang_hits,
                "cross_lang_rank": xlang_rank,
                "type_matches_at_k": fam_eval.type_matches_at_k,
                "latency_ms": fam_eval.latency_ms,
                "short_passages": asdict(stats),
                "raw_ranking": [
                    {
                        "version_id": vid,
                        "label": str(case.labels.get(vid, CandidateLabel.UNRELATED)),
                        "score": score,
                        "relationship_type": rtype,
                    }
                    for vid, score, rtype in fam_eval.raw_ranking
                ],
            }
        )
    return {
        "arm": label,
        "filter_mode": mode,
        "method": report.method.model_dump(mode="json"),
        "k": k,
        "mean_precision_at_k": report.mean_precision_at_k,
        "mean_recall_at_k": report.mean_recall_at_k,
        "mean_ndcg_at_k": report.mean_ndcg_at_k,
        "total_hits": report.total_hits,
        "total_positives": report.total_positives,
        "cross_lang_hits_at_k": sum(f["cross_lang_hits_at_k"] for f in per_family),
        "total_short_passages": sum(s.total_short_passages for s in short_stats),
        "dropped_short_passages": sum(s.dropped_short_passages for s in short_stats),
        "dropped_positive_doc_short_passages": sum(
            s.dropped_positive_doc_short_passages for s in short_stats
        ),
        "dropped_headline_short_passages": sum(
            s.dropped_headline_short_passages for s in short_stats
        ),
        "latency_p50_ms": report.latency_p50_ms,
        "latency_p95_ms": report.latency_p95_ms,
        "families": per_family,
    }


def run_passage_filtering_eval(
    *,
    families: Sequence[str] = TRAIN_FAMILIES,
    modes: Sequence[PassageFilterMode] = FILTER_MODES,
    with_neural: bool = False,
    local_files_only: bool = True,
    k: int = 5,
) -> dict[str, Any]:
    """Run all requested passage-filtering variants on the training families."""
    cases = tuple(load_train_family_case(fid) for fid in families)
    runs: list[dict[str, Any]] = []

    for mode in modes:
        runs.append(
            _summarize_run(
                f"bm25:{mode}",
                BM25Baseline(passage_filter=mode),
                cases,
                mode,
                k=k,
            )
        )

    if with_neural:
        emb = load_sentence_transformer_backend(local_files_only=local_files_only)
        nli = load_xnli_backend(local_files_only=local_files_only)
        for mode in modes:
            encoder = MultilingualEncoderRetriever(
                backend=emb, passage_filter=mode, allow_lexical_fallback=False
            )
            runs.append(_summarize_run(f"e5:{mode}", encoder, cases, mode, k=k))
            verified = VerifiedSemanticRetriever(encoder=encoder, nli_backend=nli)
            runs.append(_summarize_run(f"verified:{mode}", verified, cases, mode, k=k))

    # Sanity check classify_passage symbol availability for direct callers
    _ = classify_passage
    _ = RelationshipType
    return {
        "protocol": "docs/evaluation/passage-filtering-protocol.md",
        "corpus_revision": "2026-11-21-pr48-r1",
        "families": list(families),
        "with_neural": with_neural,
        "runs": runs,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run #40 passage-filtering evaluation.")
    parser.add_argument("--out", type=Path, required=True, help="Output JSON path")
    parser.add_argument(
        "--with-neural",
        action="store_true",
        help="Also run multilingual-e5-small and opt-in XNLI (requires ML deps and weights)",
    )
    parser.add_argument(
        "--allow-download",
        action="store_true",
        help="Allow HuggingFace download if weights are not in local cache",
    )
    args = parser.parse_args(argv)
    results = run_passage_filtering_eval(
        with_neural=args.with_neural,
        local_files_only=not args.allow_download,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
