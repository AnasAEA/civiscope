# ruff: noqa: E501
"""Experiment C: production VerifiedSemanticRetriever diagnostic on quoted denials.

Exercises the actual production VerifiedSemanticRetriever (e5-small + mDeBERTa-v3-base-xnli,
default thresholds entailment=0.5, contradiction=0.6; NO threshold tuning) on:
  1. 20 quote_only_denial families from Salah's benchmark_20_families_specs.json (7877e1b)
     plus same-family paraphrase, cross-language, direct denial, and hard-negative controls.
  2. Independent FR + EN quoted-denial fixtures from Experiment A.
  3. All 9 train_9 families (excluding ville_a).

Compares current best-span verification against bounded surrounding context (+/- 1 adjacent
passage, capped at 1200 chars), and measures full AnalysisProcess latency for verified mode.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    InferredRelationship,
    MethodRef,
    Passage,
    ProvenanceRef,
    RelationshipType,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.investigation.isolation import AnalysisProcess, AnalysisTimeout
from civiscope_api.retrieval import (
    MultilingualEncoderRetriever,
    VerifiedSemanticRetriever,
    load_sentence_transformer_backend,
    load_xnli_backend,
)
from civiscope_api.retrieval.verifier import has_context_mismatch
from civiscope_api.worker import ANALYSIS_TIMEOUT_SECONDS, PREPARE_TIMEOUT_SECONDS
from evaluation.retrieval_integration_exp_b import build_run_result, load_train_families

REPO_ROOT = Path(__file__).resolve().parents[3]
MAX_CONTEXT_CHARS = 1200


def _make_artifact(raw_html: bytes, url: str, run_id: str, is_seed: bool) -> ArtifactVersion:
    ex = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
    art_id = artifact_id_for(url)
    t_dig = text_digest(ex.text)
    ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
    return ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=url,
        provenance=ProvenanceRef(
            run_id=run_id,
            requested_url=url,
            collected_at=datetime(2026, 11, 26, 8, 0, tzinfo=UTC),
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id=f"eval-{run_id}", version="1"),
            discovery_method=DiscoveryMethod.SEED if is_seed else DiscoveryMethod.FEED,
        ),
        title=ex.title,
        language=ex.language,
        text=ex.text,
        passages=tuple(
            Passage(passage_id=f"p{i:04d}", start=s, end=e) for i, (s, e) in enumerate(ex.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=sha256_digest(raw_html),
        text_digest=t_dig,
        declared_published_at=ex.declared_published_at,
    )


def bounded_surrounding_context(
    artifact: ArtifactVersion,
    span_start: int,
    span_end: int,
    *,
    window: int = 1,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> str:
    """Return selected passage plus up to ``window`` adjacent passages, bounded to ``max_chars``."""
    match_idx: int | None = None
    for i, p in enumerate(artifact.passages):
        if p.start <= span_start and span_end <= p.end:
            match_idx = i
            break
    if match_idx is None:
        return artifact.text[span_start:span_end]
    lo = max(0, match_idx - window)
    hi = min(len(artifact.passages), match_idx + window + 1)
    selected = artifact.passage_text(artifact.passages[match_idx])
    parts: list[str] = [selected]
    total = len(selected)
    # Prefer following passage first (refutation commonly follows quoted claim), then preceding.
    if match_idx + 1 < hi:
        nxt = artifact.passage_text(artifact.passages[match_idx + 1])
        if total + 1 + len(nxt) <= max_chars:
            parts.append(nxt)
            total += 1 + len(nxt)
    if match_idx - 1 >= lo:
        prv = artifact.passage_text(artifact.passages[match_idx - 1])
        if total + 1 + len(prv) <= max_chars:
            parts.insert(0, prv)
    return "\n".join(parts)


def classify_with_production_rules(
    seed_quote: str,
    cand_text: str,
    nli_backend,
    *,
    entailment_threshold: float = 0.5,
    contradiction_threshold: float = 0.6,
) -> tuple[RelationshipType, float, float, bool]:
    mismatch = has_context_mismatch(seed_quote, cand_text)
    entail_p, contra_p = nli_backend(seed_quote, cand_text)
    if mismatch:
        rel_type = RelationshipType.TOPICAL_SIMILARITY
    elif contra_p >= contradiction_threshold:
        rel_type = RelationshipType.OPPOSING_STANCE
    elif entail_p >= entailment_threshold:
        rel_type = RelationshipType.SAME_ASSERTION
    else:
        rel_type = RelationshipType.TOPICAL_SIMILARITY
    return rel_type, round(entail_p, 4), round(contra_p, 4), mismatch


def build_bench20_families() -> list[
    tuple[str, ArtifactVersion, list[tuple[str, ArtifactVersion]]]
]:
    raw = subprocess.check_output(
        [
            "git",
            "show",
            "7877e1b21623bf3144ca97afb4cc6a3bd3970bc1:apps/api/evaluation/benchmark_20_families_specs.json",
        ],
        cwd=REPO_ROOT,
    )
    specs = json.loads(raw)
    out = []
    for sp in specs:
        fid = sp["family_id"]
        host = sp["host_prefix"]
        seed_html = (
            f"<!doctype html><html lang='fr'><body><article>"
            f"<h1>{sp['seed_headline']}</h1>"
            f"<p>{sp['seed_p1']}</p><p>{sp['seed_p2']}</p><p>{sp['seed_p3']}</p>"
            f"</article></body></html>"
        ).encode()
        seed = _make_artifact(seed_html, f"http://{host}.example/seed.html", fid, is_seed=True)

        docs = [
            (
                "quote_only_denial",
                _make_artifact(
                    (
                        f"<!doctype html><html lang='fr'><body><article>"
                        f"<h1>Mise au point officielle</h1>"
                        f"<blockquote>« {sp['seed_p1']} »</blockquote>"
                        f"<p>{sp['quote_denial_refutation']}</p>"
                        f"</article></body></html>"
                    ).encode(),
                    f"http://{host}.example/quote_denial.html",
                    fid,
                    False,
                ),
            ),
            (
                "direct_denial",
                _make_artifact(
                    (
                        f"<!doctype html><html lang='fr'><body><article>"
                        f"<h1>{sp['denial_headline']}</h1>"
                        f"<p>{sp['denial_p1']}</p><p>{sp['denial_p2']}</p>"
                        f"</article></body></html>"
                    ).encode(),
                    f"http://{host}.example/denial.html",
                    fid,
                    False,
                ),
            ),
            (
                "fr_paraphrase",
                _make_artifact(
                    (
                        f"<!doctype html><html lang='fr'><body><article>"
                        f"<h1>{sp['fr_para_headline']}</h1>"
                        f"<p>{sp['fr_para_p1']}</p><p>{sp['fr_para_p2']}</p>"
                        f"</article></body></html>"
                    ).encode(),
                    f"http://{host}.example/fr_para.html",
                    fid,
                    False,
                ),
            ),
            (
                "en_paraphrase",
                _make_artifact(
                    (
                        f"<!doctype html><html lang='en'><body><article>"
                        f"<h1>{sp['en_para_headline']}</h1>"
                        f"<p>{sp['en_para_p1']}</p><p>{sp['en_para_p2']}</p>"
                        f"</article></body></html>"
                    ).encode(),
                    f"http://{host}.example/en_para.html",
                    fid,
                    False,
                ),
            ),
            (
                "temporal_conflict",
                _make_artifact(
                    (
                        f"<!doctype html><html lang='fr'><body><article>"
                        f"<h1>Archive 2019</h1>"
                        f"<p>{sp['old_year_p1']}</p>"
                        f"</article></body></html>"
                    ).encode(),
                    f"http://{host}.example/old_year.html",
                    fid,
                    False,
                ),
            ),
        ]
        out.append((fid, seed, docs))
    return out


def build_independent_quote_cases() -> list[
    tuple[str, ArtifactVersion, list[tuple[str, ArtifactVersion]]]
]:
    cases = [
        (
            "indep_fr_drac_mercure",
            _make_artifact(
                (
                    "<!doctype html><html lang='fr'><body><article>"
                    "<h1>Contamination au mercure dans le Drac</h1>"
                    "<p>Les prélèvements municipaux montrent une contamination au mercure dans le Drac.</p>"
                    "</article></body></html>"
                ).encode(),
                "http://alerte-riviere.example/drac.html",
                "indep-fr",
                True,
            ),
            [
                (
                    "quote_only_denial",
                    _make_artifact(
                        (
                            "<!doctype html><html lang='fr'><body><article>"
                            "<h1>Vérification sur la rivière Drac</h1>"
                            "<blockquote>« Les prélèvements municipaux montrent une contamination au mercure dans le Drac. »</blockquote>"
                            "<p>Cette affirmation virale est fausse : les trois laboratoires agréés n'ont détecté aucune trace de mercure dans les échantillons du 10 novembre.</p>"
                            "</article></body></html>"
                        ).encode(),
                        "http://verif-cite.example/dementi-mercure.html",
                        "indep-fr",
                        False,
                    ),
                )
            ],
        ),
        (
            "indep_en_transit_fare",
            _make_artifact(
                (
                    b"<!doctype html><html lang='en'><body><article>"
                    b"<h1>Suburban metro fares to double Monday</h1>"
                    b"<p>Metro fares will double starting Monday at midnight for all suburban commuters.</p>"
                    b"</article></body></html>"
                ),
                "http://commuter-rumor.example/fares.html",
                "indep-en",
                True,
            ),
            [
                (
                    "quote_only_denial",
                    _make_artifact(
                        (
                            b"<!doctype html><html lang='en'><body><article>"
                            b"<h1>Transit authority denies midnight fare hike</h1>"
                            b'<blockquote>"Metro fares will double starting Monday at midnight for all suburban commuters."</blockquote>'
                            b"<p>That claim is false. The transit board voted on Tuesday to freeze all suburban rail fares through 2027.</p>"
                            b"</article></body></html>"
                        ),
                        "http://fact-desk.example/transit-fare-denial.html",
                        "indep-en",
                        False,
                    ),
                )
            ],
        ),
    ]
    return cases


@dataclass(frozen=True)
class PicklableVerifiedProvider:
    anchor_version_id: str | None = None

    @property
    def method(self) -> MethodRef:
        enc = MultilingualEncoderRetriever(allow_lexical_fallback=False)
        return VerifiedSemanticRetriever(encoder=enc).verified_method

    @property
    def limitations(self) -> tuple[str, ...]:
        return VerifiedSemanticRetriever()._limitations

    def prepare(self) -> None:
        load_sentence_transformer_backend(local_files_only=True)
        load_xnli_backend(local_files_only=True)

    def related(self, artifacts: Sequence[ArtifactVersion]) -> Sequence[InferredRelationship]:
        emb = load_sentence_transformer_backend(local_files_only=True)
        nli = load_xnli_backend(local_files_only=True)
        enc = MultilingualEncoderRetriever(backend=emb, allow_lexical_fallback=False)
        ver = VerifiedSemanticRetriever(encoder=enc, nli_backend=nli)
        anchor = self.anchor_version_id or artifacts[0].version_id
        return ver.related(artifacts, seed_version_id=anchor)


async def benchmark_verified_process() -> dict:
    families = load_train_families()
    proc = AnalysisProcess()
    provider = PicklableVerifiedProvider()
    try:
        t_prep = time.perf_counter()
        await proc.prepare(provider, timeout=PREPARE_TIMEOUT_SECONDS)
        prepare_ms = round((time.perf_counter() - t_prep) * 1000.0, 2)

        in_fam_ms: list[float] = []
        timeouts = 0
        for fam in families:
            arts = tuple(d.cleaned_artifact for d in fam.docs)
            run = build_run_result(fam.family_id, arts)
            t0 = time.perf_counter()
            try:
                ver = await proc.investigate(run, provider, timeout=ANALYSIS_TIMEOUT_SECONDS)
                elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                assert ver is not None
                in_fam_ms.append(elapsed)
            except AnalysisTimeout:
                timeouts += 1
                in_fam_ms.append(round((time.perf_counter() - t0) * 1000.0, 2))

        return {
            "cold_prepare_ms": prepare_ms,
            "in_family_8doc_p50_ms": round(float(np.percentile(in_fam_ms, 50)), 2),
            "in_family_8doc_p95_ms": round(float(np.percentile(in_fam_ms, 95)), 2),
            "in_family_8doc_max_ms": round(max(in_fam_ms), 2),
            "in_family_8doc_all_ms": in_fam_ms,
            "timeouts_at_10s": timeouts,
            "fits_10s_worker_timeout": timeouts == 0
            and max(in_fam_ms) < ANALYSIS_TIMEOUT_SECONDS * 1000.0,
        }
    finally:
        proc.stop()


def main() -> None:
    emb = load_sentence_transformer_backend(local_files_only=True)
    raw_nli = load_xnli_backend(local_files_only=True)
    nli_cache: dict[tuple[str, str], tuple[float, float]] = {}

    def nli(seed_text: str, cand_text: str) -> tuple[float, float]:
        key = (seed_text, cand_text)
        if key not in nli_cache:
            nli_cache[key] = raw_nli(seed_text, cand_text)
        return nli_cache[key]

    enc = MultilingualEncoderRetriever(backend=emb, allow_lexical_fallback=False)
    verifier = VerifiedSemanticRetriever(encoder=enc, nli_backend=nli)

    def _eval_suite(suite_name: str, families) -> dict:
        t_suite = time.perf_counter()
        by_role: dict[str, list[dict]] = {}
        for fid, seed, role_docs in families:
            arts = (seed, *(a for _, a in role_docs))
            by_vid = {a.version_id: (role, a) for role, a in role_docs}
            # Run ACTUAL production VerifiedSemanticRetriever.related()
            prod_rels = verifier.related(arts, seed_version_id=seed.version_id)
            for rel in prod_rels:
                role, cand_art = by_vid[rel.target_version_id]
                seed_sp, cand_sp = rel.supporting_spans
                prod_type = rel.relationship_type
                # Read exact cached probs computed inside verifier.related()
                _, prod_ent, prod_con, prod_mis = classify_with_production_rules(
                    seed_sp.quote, cand_sp.quote, nli
                )
                # Bounded surrounding context (+/- 1 adjacent passage, max 1200 chars)
                ctx = bounded_surrounding_context(cand_art, cand_sp.start, cand_sp.end, window=1)
                ctx_type, ctx_ent, ctx_con, ctx_mis = classify_with_production_rules(
                    seed_sp.quote, ctx, nli
                )
                by_role.setdefault(role, []).append(
                    {
                        "family_id": fid,
                        "prod_type": str(prod_type),
                        "prod_entail": prod_ent,
                        "prod_contra": prod_con,
                        "prod_mismatch": prod_mis,
                        "ctx_type": str(ctx_type),
                        "ctx_entail": ctx_ent,
                        "ctx_contra": ctx_con,
                        "ctx_mismatch": ctx_mis,
                        "selected_span": cand_sp.quote[:180],
                        "context_len": len(ctx),
                    }
                )
        print(f"Finished suite {suite_name} in {time.perf_counter() - t_suite:.1f}s", flush=True)

        summary = {}
        for role, rows in by_role.items():
            prod_counts: dict[str, int] = {}
            ctx_counts: dict[str, int] = {}
            for r in rows:
                prod_counts[r["prod_type"]] = prod_counts.get(r["prod_type"], 0) + 1
                ctx_counts[r["ctx_type"]] = ctx_counts.get(r["ctx_type"], 0) + 1
            summary[role] = {
                "count": len(rows),
                "prod_best_span_types": prod_counts,
                "bounded_context_types": ctx_counts,
                "rows": rows,
            }
        return summary

    bench20_res = _eval_suite("bench20", build_bench20_families())
    indep_res = _eval_suite("independent", build_independent_quote_cases())

    # Also check train_9 denials + controls
    train9_fams = [
        (
            f.family_id,
            f.seed.cleaned_artifact,
            [(d.role, d.cleaned_artifact) for d in f.candidates],
        )
        for f in load_train_families()
    ]
    train9_res = _eval_suite("train9", train9_fams)

    verified_timings = asyncio.run(benchmark_verified_process())

    out = {
        "experiment": "C_verification_diagnostic",
        "verifier_method": verifier.verified_method.model_dump(),
        "thresholds": {
            "entailment_threshold": verifier.entailment_threshold,
            "contradiction_threshold": verifier.contradiction_threshold,
            "tuned": False,
        },
        "bench20": bench20_res,
        "independent_quote_denials": indep_res,
        "train9": train9_res,
        "analysis_process_latency_verified_cleaned": verified_timings,
        "worker_analysis_timeout_s": ANALYSIS_TIMEOUT_SECONDS,
    }

    out_dir = REPO_ROOT / "docs/evaluation/results/retrieval-integration-2026-11-26"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "exp_c_verification_diagnostic.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Wrote {out_path}")
    for suite_name, res in (
        ("BENCH_20", bench20_res),
        ("INDEPENDENT", indep_res),
        ("TRAIN_9", train9_res),
    ):
        print(f"\n=== {suite_name} ===")
        for role, info in res.items():
            print(
                f"  {role:<26} (n={info['count']:>2})  prod={info['prod_best_span_types']}  ctx={info['bounded_context_types']}"
            )
    print("\n=== VERIFIED MODE ANALYSIS PROCESS LATENCY (cleaned 8-doc) ===")
    print(json.dumps(verified_timings, indent=2))


if __name__ == "__main__":
    main()
