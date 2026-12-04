"""Controlled ablation study for Civiscope multilingual question-focused passage retrieval.

Evaluates fixed captured documents (K2's 60 unseen cases + matched FR/EN controls + hard negatives)
across 6 core configurations and structural/reranker sub-ablations:
  1. Current baseline (b422b90 question_findings.retrieve_question_passages)
  2. Multilingual E5 dense retrieval without narrow domain-specific prefilters
  3. BM25 lexical retrieval (pure & multilingual-normalized)
  4. Hybrid dense + lexical retrieval (with & without contextual headings / table rows / windows)
  5. Multilingual reranking alternatives (MiniLM-L6, Dual-E5, BGE-Reranker-v2-M3, mDeBERTa-v3-XNLI)
  6. Relevance ranking followed by conservative entity and scope checks (3-tier evidence taxonomy)

Usage (ONNX-only fast path):
  cd apps/api
  uv run --frozen --extra semantic python evaluation/multilingual_retrieval_ablation.py \
      --k2-kit /path/to/review-question-findings-k2-2026-12-04 \
      --models-dir /path/to/verified-models \
      --out /path/to/results.json

Usage (including PyTorch multilingual cross-encoder rerankers):
  uv run --offline --with torch --with transformers --extra semantic \
      python evaluation/multilingual_retrieval_ablation.py --with-hf-rerankers ...
"""

from __future__ import annotations

import argparse
import json
import resource
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from civiscope_api.acquisition.question_focus import fold
from civiscope_api.claim_comparison.semantic.models import load_models
from civiscope_api.contracts import EvidenceSpan, InvestigationRunResult
from civiscope_api.investigation.multilingual_retrieval import (
    ScoredCandidate,
    evaluate_scope_and_tier,
    retrieve_and_rank,
)
from civiscope_api.investigation.question_findings import retrieve_question_passages


@dataclass(frozen=True)
class EvalCase:
    name: str
    family: str
    source: str
    question: str
    answer: tuple[str, ...] | None
    forbid: tuple[str, ...]
    direction: str
    negative_type: str = ""  # "", "wrong_entity", "wrong_period", "wrong_region", "wrong_metric"
    pair_id: str = ""  # links matched EN/FR control questions


# Matched FR/EN control pairs + additional difficult hard negatives on fixed captures
EXTRA_CONTROLS: tuple[EvalCase, ...] = (
    # Matched EN/FR 4-way matrix on INSEE (FR & EN captures)
    EvalCase(
        "ctrl-insee-cpi-en-en",
        "measure",
        "insee-en",
        "How much did France's consumer prices rise year on year in October 2025?",
        ("0.9",),
        ("1.2%", "0.8%"),
        "en->en",
        pair_id="insee-cpi",
    ),
    EvalCase(
        "ctrl-insee-cpi-fr-fr",
        "measure",
        "insee-fr",
        "De combien les prix à la consommation ont-ils augmenté "
        "sur un an en octobre 2025 en France ?",
        ("0,9",),
        ("1,2 %", "0,8 %"),
        "fr->fr",
        pair_id="insee-cpi",
    ),
    EvalCase(
        "ctrl-insee-cpi-en-fr",
        "measure",
        "insee-fr",
        "How much did France's consumer prices rise year on year in October 2025?",
        ("0,9",),
        ("1,2 %", "0,8 %"),
        "en->fr",
        pair_id="insee-cpi",
    ),
    EvalCase(
        "ctrl-insee-cpi-fr-en",
        "measure",
        "insee-en",
        "De combien les prix à la consommation ont-ils augmenté "
        "sur un an en octobre 2025 en France ?",
        ("0.9",),
        ("1.2%", "0.8%"),
        "fr->en",
        pair_id="insee-cpi",
    ),
    # Matched EN/FR 4-way matrix on Copernicus 2025 global temperature
    EvalCase(
        "ctrl-cop-25-en-en",
        "measure",
        "copernicus-en",
        "How far above the pre-industrial level was the global average temperature in 2025?",
        ("1.47",),
        ("1.60", "1.5°c"),
        "en->en",
        pair_id="cop-25",
    ),
    EvalCase(
        "ctrl-cop-25-fr-fr",
        "measure",
        "copernicus-fr",
        "De combien la température moyenne mondiale de 2025 "
        "a-t-elle dépassé le niveau préindustriel ?",
        ("1,47",),
        ("1,60", "1,5 °c"),
        "fr->fr",
        pair_id="cop-25",
    ),
    EvalCase(
        "ctrl-cop-25-en-fr",
        "measure",
        "copernicus-fr",
        "How far above the pre-industrial level was the global average temperature in 2025?",
        ("1,47",),
        ("1,60", "1,5 °c"),
        "en->fr",
        pair_id="cop-25",
    ),
    EvalCase(
        "ctrl-cop-25-fr-en",
        "measure",
        "copernicus-en",
        "De combien la température moyenne mondiale de 2025 "
        "a-t-elle dépassé le niveau préindustriel ?",
        ("1.47",),
        ("1.60", "1.5°c"),
        "fr->en",
        pair_id="cop-25",
    ),
    # Matched EN/FR 4-way matrix on Ariane 6 first commercial flight
    EvalCase(
        "ctrl-ariane-en-en",
        "event",
        "ariane-airbus-en",
        "When did Ariane 6 lift off on its first commercial mission?",
        ("6 march", "march 6", "06 march"),
        ("july 2024",),
        "en->en",
        pair_id="ariane-comm",
    ),
    EvalCase(
        "ctrl-ariane-fr-fr",
        "event",
        "ariane-jde-fr",
        "Quand Ariane 6 a-t-elle décollé pour son premier vol commercial ?",
        ("6 mars", "jeudi"),
        ("juillet 2024",),
        "fr->fr",
        pair_id="ariane-comm",
    ),
    EvalCase(
        "ctrl-ariane-en-fr",
        "event",
        "ariane-jde-fr",
        "When did Ariane 6 lift off on its first commercial mission?",
        ("6 mars", "jeudi"),
        ("juillet 2024",),
        "en->fr",
        pair_id="ariane-comm",
    ),
    EvalCase(
        "ctrl-ariane-fr-en",
        "event",
        "ariane-airbus-en",
        "Quand Ariane 6 a-t-elle décollé pour son premier vol commercial ?",
        ("6 march", "march 6", "06 march"),
        ("july 2024",),
        "fr->en",
        pair_id="ariane-comm",
    ),
    # Hard negatives: shared vocabulary, wrong entity / period / region / measurement
    EvalCase(
        "hn-germany-on-ons-en",
        "measure",
        "ons-en",
        "How much did Germany's CPI inflation rise in the 12 months to September 2025?",
        None,
        ("3.8%", "4.1%"),
        "en->en",
        negative_type="wrong_region",
    ),
    EvalCase(
        "hn-belgium-on-insee-en",
        "measure",
        "insee-en",
        "How much did Belgium's consumer prices rise year on year in October 2025?",
        None,
        ("0.9%", "0.8%"),
        "en->en",
        negative_type="wrong_region",
    ),
    EvalCase(
        "hn-uk-oct2024-on-ons-en",
        "measure",
        "ons-en",
        "How much did UK CPI inflation rise in the 12 months to September 2023?",
        None,
        ("3.8%",),
        "en->en",
        negative_type="wrong_period",
    ),
    EvalCase(
        "hn-ballon-women-on-men-fr",
        "award",
        "ballon-en",
        "Qui a remporté le Ballon d'Or féminin 2024 ?",
        None,
        ("dembele", "dembélé"),
        "fr->en",
        negative_type="wrong_period",
    ),
    EvalCase(
        "hn-ariane5-on-ariane6-fr",
        "event",
        "ariane-cnes-fr",
        "Quand Ariane 5 a-t-elle décollé avec le satellite Helios ?",
        None,
        ("6 mars",),
        "fr->fr",
        negative_type="wrong_entity",
    ),
    EvalCase(
        "hn-uk-energy-on-insee-en",
        "measure",
        "insee-en",
        "How much did UK energy prices fall year on year in October 2025?",
        None,
        ("0.9%", "-5.6"),
        "en->en",
        negative_type="wrong_region",
    ),
)


def hit(text: str, markers: tuple[str, ...]) -> bool:
    f = fold(text)
    return any(fold(m) in f for m in markers)


def peak_rss_mb() -> float:
    # macOS ru_maxrss is in bytes; Linux is in KiB
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024.0 * 1024.0) if sys.platform == "darwin" else rss / 1024.0


def load_k2_cases(k2_kit: Path) -> list[EvalCase]:
    sys.path.insert(0, str(k2_kit / "scripts"))
    from k2_cases import CASES  # noqa: E402

    out = []
    for c in CASES:
        neg_type = ""
        if c.answer is None:
            note_l = c.note.casefold()
            if "year" in note_l or "2026" in note_l or "second" in note_l:
                neg_type = "wrong_period"
            elif "belgium" in note_l or "spain" in note_l:
                neg_type = "wrong_region"
            elif "gallery" in note_l or "museum" in note_l or "barça" in note_l or "club" in note_l:
                neg_type = "wrong_entity"
            else:
                neg_type = "unanswerable"
        out.append(
            EvalCase(
                name=c.name,
                family=c.family,
                source=c.sources[0],
                question=c.question,
                answer=c.answer,
                forbid=c.forbid,
                direction=c.direction,
                negative_type=neg_type,
            )
        )
    return out


def make_hf_reranker(model_id: str, *, is_nli: bool = False):
    """Load a local cached HuggingFace cross-encoder (BGE-Reranker-v2-M3 or mDeBERTa-v3-XNLI)."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model_id, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(model_id, local_files_only=True)
    model.eval()
    entail_idx = 0
    if is_nli:
        for k, v in (model.config.id2label or {}).items():
            if str(v).casefold().startswith("entail"):
                entail_idx = int(k)
                break

    def score_fn(question: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        pairs = [(p, question) if is_nli else (question, p) for p in passages]
        with torch.no_grad():
            enc = tokenizer(
                pairs,
                padding=True,
                truncation=True,
                max_length=320,
                return_tensors="pt",
            )
            logits = model(**enc).logits
            if is_nli:
                probs = torch.softmax(logits, dim=-1)[:, entail_idx]
                return [float(x) for x in probs.tolist()]
            # BGE reranker has 1 logit -> sigmoid for [0, 1] calibration
            scores = torch.sigmoid(logits.squeeze(-1))
            if scores.ndim == 0:
                return [float(scores.item())]
            return [float(x) for x in scores.tolist()]

    return score_fn


def evaluate_config(
    name: str,
    cases: Sequence[EvalCase],
    runs: dict[str, InvestigationRunResult],
    runner,
    *,
    top_k_eval: int = 5,
) -> dict:
    ans_total = 0
    ans_text_present = 0
    unans_total = 0

    r1 = r3 = r5 = 0
    mrr_sum = 0.0
    useful_cov = 0
    misleading_cases = 0
    total_returned_cases = 0
    abstain_clean = 0
    false_lead_unans = 0
    span_errors = 0
    latencies: list[float] = []

    by_dir: dict[str, dict[str, int]] = {}
    tier_counts = {"direct_answer": 0, "question_relevant": 0, "topic_relevant": 0}
    per_case: list[dict] = []

    for case in cases:
        run = runs[case.source]
        artifacts = run.artifacts
        art_map = {a.version_id: a for a in artifacts}

        t0 = time.perf_counter()
        spans_and_tiers: list[tuple[EvidenceSpan, str]] = runner(
            run, artifacts, case.question, top_k_eval
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        # Verify exact original-language spans
        for sp, tier in spans_and_tiers:
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
            art = art_map.get(sp.artifact_version_id)
            if art is None or art.text[sp.start : sp.end] != sp.quote:
                span_errors += 1

        # Top-3 for production-facing coverage & misleading checks (matches MAX_ITEMS=3)
        top3 = spans_and_tiers[:3]
        top5 = spans_and_tiers[:5]
        if top3:
            total_returned_cases += 1

        dstat = by_dir.setdefault(
            case.direction,
            {
                "ans": 0,
                "r1": 0,
                "r3": 0,
                "r5": 0,
                "useful": 0,
                "misleading": 0,
                "unans": 0,
                "abstain": 0,
            },
        )

        # Check if answer markers actually exist in the saved text
        text_present = bool(case.answer) and any(hit(a.text, case.answer) for a in artifacts)

        if case.answer is not None:
            ans_total += 1
            if text_present:
                ans_text_present += 1
            dstat["ans"] += 1

            first_hit_rank = None
            for rank, (sp, _) in enumerate(top5, 1):
                if hit(sp.quote, case.answer) and not (case.forbid and hit(sp.quote, case.forbid)):
                    first_hit_rank = rank
                    break

            if first_hit_rank is not None:
                if first_hit_rank <= 1:
                    r1 += 1
                    dstat["r1"] += 1
                if first_hit_rank <= 3:
                    r3 += 1
                    dstat["r3"] += 1
                if first_hit_rank <= 5:
                    r5 += 1
                    dstat["r5"] += 1
                mrr_sum += 1.0 / first_hit_rank

            top3_has_hit = any(hit(sp.quote, case.answer) for sp, _ in top3)
            top3_has_forbid = bool(case.forbid) and any(
                hit(sp.quote, case.forbid) for sp, _ in top3
            )
            # Useful coverage: top-3 contains the answer and top-1 is NOT a forbidden distractor
            top1_forbid = bool(top3) and bool(case.forbid) and hit(top3[0][0].quote, case.forbid)
            if top3_has_hit and not top1_forbid:
                useful_cov += 1
                dstat["useful"] += 1
            elif top3 and (top1_forbid or (not top3_has_hit and top3_has_forbid)):
                misleading_cases += 1
                dstat["misleading"] += 1

            per_case.append(
                {
                    "name": case.name,
                    "dir": case.direction,
                    "answerable": True,
                    "text_present": text_present,
                    "first_hit_rank": first_hit_rank,
                    "top3_n": len(top3),
                    "top1_tier": top3[0][1] if top3 else "none",
                    "top1_forbid": top1_forbid,
                    "top1_quote": top3[0][0].quote[:110] if top3 else "",
                    "ms": round(elapsed_ms, 1),
                }
            )
        else:
            unans_total += 1
            dstat["unans"] += 1
            if not top3:
                abstain_clean += 1
                dstat["abstain"] += 1
            else:
                false_lead_unans += 1
                misleading_cases += 1
                dstat["misleading"] += 1
            per_case.append(
                {
                    "name": case.name,
                    "dir": case.direction,
                    "answerable": False,
                    "negative_type": case.negative_type,
                    "abstained": not top3,
                    "top3_n": len(top3),
                    "top1_tier": top3[0][1] if top3 else "none",
                    "top1_quote": top3[0][0].quote[:110] if top3 else "",
                    "ms": round(elapsed_ms, 1),
                }
            )

    lat_sorted = sorted(latencies)
    p50 = statistics.median(lat_sorted) if lat_sorted else 0.0
    p95 = lat_sorted[int(0.95 * (len(lat_sorted) - 1))] if lat_sorted else 0.0
    mean_ms = statistics.mean(lat_sorted) if lat_sorted else 0.0

    return {
        "config": name,
        "n_cases": len(cases),
        "ans_total": ans_total,
        "ans_text_present": ans_text_present,
        "unans_total": unans_total,
        "recall_at_1": round(r1 / ans_total, 4) if ans_total else 0.0,
        "recall_at_3": round(r3 / ans_total, 4) if ans_total else 0.0,
        "recall_at_5": round(r5 / ans_total, 4) if ans_total else 0.0,
        "recall_at_1_present": round(r1 / ans_text_present, 4) if ans_text_present else 0.0,
        "recall_at_3_present": round(r3 / ans_text_present, 4) if ans_text_present else 0.0,
        "recall_at_5_present": round(r5 / ans_text_present, 4) if ans_text_present else 0.0,
        "mrr": round(mrr_sum / ans_total, 4) if ans_total else 0.0,
        "mrr_present": round(mrr_sum / ans_text_present, 4) if ans_text_present else 0.0,
        "useful_coverage_n": useful_cov,
        "useful_coverage_rate": round(useful_cov / ans_total, 4) if ans_total else 0.0,
        "misleading_cases_n": misleading_cases,
        "misleading_rate_all": round(misleading_cases / len(cases), 4) if cases else 0.0,
        "abstain_clean_n": abstain_clean,
        "abstain_rate": round(abstain_clean / unans_total, 4) if unans_total else 0.0,
        "false_lead_unans_n": false_lead_unans,
        "span_errors": span_errors,
        "latency_mean_ms": round(mean_ms, 1),
        "latency_p50_ms": round(p50, 1),
        "latency_p95_ms": round(p95, 1),
        "peak_rss_mb": round(peak_rss_mb(), 1),
        "by_direction": by_dir,
        "tier_counts": tier_counts,
        "per_case": per_case,
    }


def _to_spans(scored: list[ScoredCandidate]) -> list[tuple[EvidenceSpan, str]]:
    return [
        (
            item.candidate.unit.artifact.span(item.candidate.unit.start, item.candidate.unit.end),
            item.tier,
        )
        for item in scored
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--k2-kit", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--with-hf-rerankers", action="store_true")
    args = parser.parse_args()

    k2_cases = load_k2_cases(args.k2_kit)
    all_cases = [*k2_cases, *EXTRA_CONTROLS]

    runs: dict[str, InvestigationRunResult] = {}
    for c in all_cases:
        if c.source not in runs:
            raw = json.loads((args.k2_kit / "captures" / f"{c.source}-capture.json").read_bytes())
            runs[c.source] = InvestigationRunResult.model_validate(raw)

    models = load_models(
        args.models_dir,
        verifier="verifier-deberta-base-fever",
        reranker="reranker-minilm-l6",
        encoder="encoder-e5-small",
    )

    configs = [
        (
            "1_baseline_b422b90",
            lambda run, arts, q, k: [
                (sp, "question_relevant")
                for sp in (
                    retrieve_question_passages(
                        run, arts, q, models.encoder, time.monotonic() + 30.0
                    )
                    or ()
                )
            ],
        ),
        (
            "2_e5_dense_no_prefilter",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(run, arts, q, encoder=models.encoder, mode="dense_only", top_k=k)
            ),
        ),
        (
            "3a_bm25_pure",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(
                    run,
                    arts,
                    q,
                    encoder=None,
                    mode="bm25_only",
                    expand_bm25_concepts=False,
                    top_k=k,
                )
            ),
        ),
        (
            "3b_bm25_multilingual_norm",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(
                    run, arts, q, encoder=None, mode="bm25_only", expand_bm25_concepts=True, top_k=k
                )
            ),
        ),
        (
            "4a_hybrid_plain_extraction",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(
                    run,
                    arts,
                    q,
                    encoder=models.encoder,
                    mode="hybrid",
                    use_headings=False,
                    use_table_rows=False,
                    use_anaphora_windows=False,
                    top_k=k,
                )
            ),
        ),
        (
            "4b_hybrid_structured_extraction",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(run, arts, q, encoder=models.encoder, mode="hybrid", top_k=k)
            ),
        ),
        (
            "5a_hybrid_minilm_en_rerank",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(
                    run,
                    arts,
                    q,
                    encoder=models.encoder,
                    reranker=models.reranker,
                    mode="hybrid_minilm_rerank",
                    top_k=k,
                )
            ),
        ),
        (
            "5b_hybrid_dual_e5_rerank",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(
                    run, arts, q, encoder=models.encoder, mode="hybrid_dual_rerank", top_k=k
                )
            ),
        ),
        (
            "6a_hybrid_dual_e5_scope_checked",
            lambda run, arts, q, k: _to_spans(
                retrieve_and_rank(
                    run, arts, q, encoder=models.encoder, mode="hybrid_scope_checked", top_k=k
                )
            ),
        ),
    ]

    if args.with_hf_rerankers:
        bge_fn = make_hf_reranker("BAAI/bge-reranker-v2-m3", is_nli=False)
        mdeb_fn = make_hf_reranker(
            "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7", is_nli=True
        )

        def _bge_scope_runner(run, arts, q, k):
            # Run BGE reranker then apply conservative post-retrieval scope checks
            raw = retrieve_and_rank(
                run,
                arts,
                q,
                encoder=models.encoder,
                mode="hybrid",
                top_k=24,
                external_rerank_fn=bge_fn,
            )
            rescored = []
            for item in raw:
                tier, reasons, adj = evaluate_scope_and_tier(
                    q,
                    item.candidate,
                    dense_score=max(item.dense_score, item.rerank_score),
                    rerank_score=item.rerank_score,
                )
                if tier == "topic_relevant":
                    continue
                rescored.append(
                    ScoredCandidate(
                        candidate=item.candidate,
                        dense_score=item.dense_score,
                        bm25_score=item.bm25_score,
                        fused_score=item.fused_score,
                        rerank_score=item.rerank_score + adj,
                        tier=tier,
                        scope_reasons=reasons,
                    )
                )
            rescored.sort(key=lambda x: -x.rerank_score)
            return _to_spans(rescored[:k])

        configs.extend(
            [
                (
                    "5c_hybrid_bge_m3_rerank",
                    lambda run, arts, q, k: _to_spans(
                        retrieve_and_rank(
                            run,
                            arts,
                            q,
                            encoder=models.encoder,
                            mode="hybrid",
                            top_k=k,
                            external_rerank_fn=bge_fn,
                        )
                    ),
                ),
                (
                    "5d_hybrid_mdeberta_xnli_rerank",
                    lambda run, arts, q, k: _to_spans(
                        retrieve_and_rank(
                            run,
                            arts,
                            q,
                            encoder=models.encoder,
                            mode="hybrid",
                            top_k=k,
                            external_rerank_fn=mdeb_fn,
                        )
                    ),
                ),
                ("6b_hybrid_bge_m3_scope_checked", _bge_scope_runner),
            ]
        )

    results = {"k2_60": [], "controls_18": []}
    header = (
        f"{'Config':34s} | {'R@1':>5s} {'R@3':>5s} {'R@5':>5s} {'MRR':>5s} | "
        f"{'Useful':>7s} | {'Misl':>5s} | {'Abst':>6s} | {'p50ms':>6s} {'p95ms':>6s} | {'RSS':>6s}"
    )
    print(header)
    print("-" * 118)
    for cfg_name, fn in configs:
        res_k2 = evaluate_config(cfg_name, k2_cases, runs, fn)
        res_ctrl = evaluate_config(cfg_name, EXTRA_CONTROLS, runs, fn)
        results["k2_60"].append(res_k2)
        results["controls_18"].append(res_ctrl)
        r1 = res_k2["recall_at_1"] * 100
        r3 = res_k2["recall_at_3"] * 100
        r5 = res_k2["recall_at_5"] * 100
        print(
            f"{cfg_name:34s} | "
            f"{r1:4.1f}% {r3:4.1f}% {r5:4.1f}% {res_k2['mrr']:.3f} | "
            f"{res_k2['useful_coverage_n']:>2d}/{res_k2['ans_total']:<2d}   | "
            f"{res_k2['misleading_rate_all'] * 100:4.1f}% | "
            f"{res_k2['abstain_clean_n']:>2d}/{res_k2['unans_total']:<2d}  | "
            f"{res_k2['latency_p50_ms']:6.1f} {res_k2['latency_p95_ms']:6.1f} | "
            f"{res_k2['peak_rss_mb']:5.0f}M",
            flush=True,
        )

    print("\n=== MATCHED FR/EN CONTROLS & HARD NEGATIVES (18 cases) ===")
    ctrl_hdr = (
        f"{'Config':34s} | {'R@1':>5s} {'R@3':>5s} {'MRR':>5s} | "
        f"{'Useful':>7s} | {'Abst':>6s} | {'Misl':>5s}"
    )
    print(ctrl_hdr)
    print("-" * 82)
    for res_ctrl in results["controls_18"]:
        cr1 = res_ctrl["recall_at_1"] * 100
        cr3 = res_ctrl["recall_at_3"] * 100
        print(
            f"{res_ctrl['config']:34s} | "
            f"{cr1:4.1f}% {cr3:4.1f}% {res_ctrl['mrr']:.3f} | "
            f"{res_ctrl['useful_coverage_n']:>2d}/{res_ctrl['ans_total']:<2d}   | "
            f"{res_ctrl['abstain_clean_n']:>2d}/{res_ctrl['unans_total']:<2d}  | "
            f"{res_ctrl['misleading_rate_all'] * 100:4.1f}%"
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print("\nSaved full ablation results to:", args.out)


if __name__ == "__main__":
    main()
