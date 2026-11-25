"""Evaluation harnesses for retrieval, passage filtering, and cross-encoder reranking (#40, #47)."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

from civiscope_api.evaluation.corpus import (
    BENCHMARK_FILTER_MODES,
    MAX_PASSAGE_CHARS_INVARIANT,
    ROLE_TO_CANDIDATE_LABEL,
    TRAIN_FAMILIES,
    LoadedFamily,
    assert_chunk_length_invariant,
    assert_not_holdout,
    load_families,
    load_family_case,
    zero_embedding_backend,
)
from civiscope_api.evaluation.metrics import (
    AggregationMode,
    FamilyMultiAxisMetrics,
    MultiAxisBenchmarkReport,
    RankedDocument,
    ShortPassageAudit,
    aggregate_document_ranking,
    audit_short_passages,
    binary_ndcg_at_k,
    compute_sakai_power_sizing,
    evaluate_family_pool,
    evaluate_multi_axis_arm,
    graded_ndcg_at_k,
    reciprocal_rank,
)
from civiscope_api.evaluation.pooling import (
    ALL_CORROBORATIVE_POSITIVES,
    CLOUD_MAX_CALLS_CAP,
    CLOUD_MAX_EST_COST_USD,
    NON_VERBATIM_SEMANTIC_POSITIVES,
    PER_DOC_PAIR_CAP_DEFAULT,
    RRF_K_DEFAULT,
    TOP_N_MAX_DEFAULT,
    CandidatePair,
    FamilyPairPool,
    PooledStage1Index,
    PoolScope,
    build_pools_for_scope,
    build_stage1_pair_pool,
    deserialize_pool_record,
    load_frozen_pools,
    save_frozen_pools,
    score_bm25_pair_matrix,
    score_e5_pair_matrix,
    serialize_pool_record,
    verify_cloud_api_preflight_budget,
)
from civiscope_api.evaluation.rerankers import (
    BGE_RERANKER_LICENSE,
    BGE_RERANKER_MODEL_ID,
    BGE_RERANKER_REVISION,
    HardwareProfile,
    PairReranker,
    SequenceClassificationReranker,
    detect_hardware_profile,
)

if TYPE_CHECKING:
    from civiscope_api.evaluation.benchmark_corpus import (
        BENCHMARK_CORPUS_REVISION,
        BENCHMARK_DATA_DIR,
        BENCHMARK_FAMILY_SPECS,
        FamilySpec,
        freeze_benchmark_pools,
        materialize_and_check_benchmark_corpus,
        materialize_benchmark_family,
    )
    from civiscope_api.evaluation.pilot import run_training_pilot

# Lazy exports for CLI-runnable submodules so `python -m civiscope_api.evaluation.<mod>`
# does not trigger a runpy sys.modules RuntimeWarning.
_LAZY_EXPORTS: dict[str, str] = {
    "BENCHMARK_CORPUS_REVISION": "civiscope_api.evaluation.benchmark_corpus",
    "BENCHMARK_DATA_DIR": "civiscope_api.evaluation.benchmark_corpus",
    "BENCHMARK_FAMILY_SPECS": "civiscope_api.evaluation.benchmark_corpus",
    "FamilySpec": "civiscope_api.evaluation.benchmark_corpus",
    "freeze_benchmark_pools": "civiscope_api.evaluation.benchmark_corpus",
    "materialize_and_check_benchmark_corpus": "civiscope_api.evaluation.benchmark_corpus",
    "materialize_benchmark_family": "civiscope_api.evaluation.benchmark_corpus",
    "run_training_pilot": "civiscope_api.evaluation.pilot",
}


def __getattr__(name: str) -> Any:
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = import_module(module_name)
    return getattr(module, name)


__all__ = [
    "ALL_CORROBORATIVE_POSITIVES",
    "BENCHMARK_CORPUS_REVISION",
    "BENCHMARK_DATA_DIR",
    "BENCHMARK_FAMILY_SPECS",
    "BENCHMARK_FILTER_MODES",
    "BGE_RERANKER_LICENSE",
    "BGE_RERANKER_MODEL_ID",
    "BGE_RERANKER_REVISION",
    "CLOUD_MAX_CALLS_CAP",
    "CLOUD_MAX_EST_COST_USD",
    "MAX_PASSAGE_CHARS_INVARIANT",
    "NON_VERBATIM_SEMANTIC_POSITIVES",
    "PER_DOC_PAIR_CAP_DEFAULT",
    "ROLE_TO_CANDIDATE_LABEL",
    "RRF_K_DEFAULT",
    "TOP_N_MAX_DEFAULT",
    "TRAIN_FAMILIES",
    "AggregationMode",
    "CandidatePair",
    "FamilyMultiAxisMetrics",
    "FamilyPairPool",
    "FamilySpec",
    "HardwareProfile",
    "LoadedFamily",
    "MultiAxisBenchmarkReport",
    "PairReranker",
    "PoolScope",
    "PooledStage1Index",
    "RankedDocument",
    "SequenceClassificationReranker",
    "ShortPassageAudit",
    "aggregate_document_ranking",
    "assert_chunk_length_invariant",
    "assert_not_holdout",
    "audit_short_passages",
    "binary_ndcg_at_k",
    "build_pools_for_scope",
    "build_stage1_pair_pool",
    "compute_sakai_power_sizing",
    "deserialize_pool_record",
    "detect_hardware_profile",
    "evaluate_family_pool",
    "evaluate_multi_axis_arm",
    "freeze_benchmark_pools",
    "graded_ndcg_at_k",
    "load_families",
    "load_family_case",
    "load_frozen_pools",
    "materialize_and_check_benchmark_corpus",
    "materialize_benchmark_family",
    "reciprocal_rank",
    "run_training_pilot",
    "save_frozen_pools",
    "score_bm25_pair_matrix",
    "score_e5_pair_matrix",
    "serialize_pool_record",
    "verify_cloud_api_preflight_budget",
    "zero_embedding_backend",
]
