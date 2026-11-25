"""Pilot benchmark runner on the 9 training event families (#40, #47).

Compares BM25, intfloat/multilingual-e5-small, BM25 + E5 Pair-RRF, and BAAI/bge-reranker-v2-m3
across passage-filtering modes and retrieval scopes (in-family and pooled), and computes
Sakai (2016) topic-set power sizing for the 20-family evaluation set.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from civiscope_api.evaluation.corpus import (
    BENCHMARK_FILTER_MODES,
    TRAIN_FAMILIES,
    load_families,
    zero_embedding_backend,
)
from civiscope_api.evaluation.metrics import (
    MultiAxisBenchmarkReport,
    compute_sakai_power_sizing,
    evaluate_multi_axis_arm,
)
from civiscope_api.evaluation.pooling import build_pools_for_scope
from civiscope_api.evaluation.rerankers import PairReranker, SequenceClassificationReranker
from civiscope_api.retrieval import (
    E5_SMALL_MODEL_ID,
    E5_SMALL_REVISION,
    PassageFilterMode,
    load_sentence_transformer_backend,
)


def run_training_pilot(
    *,
    families: Sequence[str] = TRAIN_FAMILIES,
    modes: Sequence[PassageFilterMode] = BENCHMARK_FILTER_MODES,
    with_neural: bool = False,
    with_bge: bool = False,
    local_files_only: bool = True,
) -> dict[str, Any]:
    """Run the 9-family training pilot and return structured metrics and Sakai power sizing."""
    loaded = load_families(families, allowed_splits=("train",))
    cases = tuple(f.case for f in loaded)
    roles_by_family = {f.family_id: f.roles for f in loaded}
    all_arts_by_id = {art.version_id: art for case in cases for art in case.artifacts}

    e5_backend = (
        load_sentence_transformer_backend(local_files_only=local_files_only)
        if with_neural
        else zero_embedding_backend
    )

    reranker: PairReranker | None = None
    reranker_telemetry: dict[str, Any] | None = None
    if with_bge:
        reranker = SequenceClassificationReranker(local_files_only=local_files_only)
        reranker_telemetry = reranker.telemetry()

    reports_by_key: dict[str, MultiAxisBenchmarkReport] = {}
    pool_summaries: list[dict[str, Any]] = []

    for scope in ("in_family", "pooled"):
        for mode in modes:
            pools = build_pools_for_scope(
                cases,
                roles_by_family,
                scope=scope,
                filter_mode=mode,
                e5_backend=e5_backend,
            )
            pool_summaries.append(
                {
                    "scope": scope,
                    "filter_mode": mode,
                    "mean_seed_passages": round(
                        sum(p.seed_passage_count for p in pools) / len(pools), 2
                    ),
                    "min_seed_passages": min(p.seed_passage_count for p in pools),
                    "max_seed_passages": max(p.seed_passage_count for p in pools),
                    "mean_gold_semantic_survival_at_20": round(
                        sum(p.gold_semantic_survival_at_n[20] for p in pools) / len(pools), 4
                    ),
                    "mean_gold_all_survival_at_20": round(
                        sum(p.gold_all_survival_at_n[20] for p in pools) / len(pools), 4
                    ),
                }
            )

            for agg in ("best_non_identical", "best_any"):
                key = f"bm25:{scope}:{mode}:{agg}"
                reports_by_key[key] = evaluate_multi_axis_arm(
                    key,
                    cases,
                    pools,
                    lambda p: [pair.bm25_score for pair in p.pairs],
                    all_arts_by_id,
                    top_n=20,
                    aggregation=agg,
                )

            if with_neural:
                e5_key = f"e5_small:{scope}:{mode}:best_any"
                reports_by_key[e5_key] = evaluate_multi_axis_arm(
                    e5_key,
                    cases,
                    pools,
                    lambda p: [pair.e5_score for pair in p.pairs],
                    all_arts_by_id,
                    top_n=20,
                    aggregation="best_any",
                )

                rrf_key = f"rrf_bm25_e5:{scope}:{mode}:best_any"
                reports_by_key[rrf_key] = evaluate_multi_axis_arm(
                    rrf_key,
                    cases,
                    pools,
                    lambda p: [pair.rrf_score for pair in p.pairs],
                    all_arts_by_id,
                    top_n=20,
                    aggregation="best_any",
                )

            if reranker is not None:
                bge_key = f"bge_v2_m3:{scope}:{mode}:best_any"
                reports_by_key[bge_key] = evaluate_multi_axis_arm(
                    bge_key,
                    cases,
                    pools,
                    lambda p, r=reranker: r.score_pairs(
                        [(pair.query_text, pair.document_text) for pair in p.pairs]
                    ),
                    all_arts_by_id,
                    top_n=20,
                    aggregation="best_any",
                )

    power_sizing: dict[str, Any] = {}
    if with_neural and reranker is not None:
        for scope in ("in_family", "pooled"):
            bge_rep = reports_by_key[f"bge_v2_m3:{scope}:structure_aware_general:best_any"]
            rrf_rep = reports_by_key[f"rrf_bm25_e5:{scope}:structure_aware_general:best_any"]
            power_sizing[f"{scope}_b1_semantic_ndcg_at_5"] = compute_sakai_power_sizing(
                bge_rep, rrf_rep, metric="b1_semantic_ndcg_at_5"
            )
            power_sizing[f"{scope}_b1_semantic_mrr"] = compute_sakai_power_sizing(
                bge_rep, rrf_rep, metric="b1_semantic_mrr"
            )

    return {
        "protocol": "docs/evaluation/gpu-reranker-protocol.md",
        "corpus_revision": "2026-11-21-pr48-r1",
        "e5_model": {"id": E5_SMALL_MODEL_ID, "revision": E5_SMALL_REVISION},
        "bge_hardware_and_parity": reranker_telemetry,
        "pool_summaries": pool_summaries,
        "sakai_power_sizing": power_sizing,
        "reports": {k: asdict(v) for k, v in reports_by_key.items()},
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the 9-family training pilot benchmark (#40, #47)."
    )
    parser.add_argument("--out", type=Path, required=True, help="Output JSON path")
    parser.add_argument("--with-neural", action="store_true", help="Run E5-small and Pair-RRF")
    parser.add_argument("--with-bge", action="store_true", help="Run BAAI/bge-reranker-v2-m3")
    parser.add_argument(
        "--allow-download",
        action="store_true",
        help="Allow downloading pinned Hugging Face weights if not yet cached",
    )
    args = parser.parse_args(argv)
    res = run_training_pilot(
        with_neural=args.with_neural,
        with_bge=args.with_bge,
        local_files_only=not args.allow_download,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
