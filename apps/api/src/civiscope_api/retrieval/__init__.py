"""Lexical and multilingual retrieval over immutable ArtifactVersion contracts."""

from civiscope_api.retrieval.bm25 import BM25Baseline
from civiscope_api.retrieval.chunking import IndexedChunk, chunk_artifacts
from civiscope_api.retrieval.encoder import (
    E5_SMALL_LICENSE,
    E5_SMALL_MODEL_ID,
    E5_SMALL_REVISION,
    FALLBACK_DISCLOSURE,
    EmbeddingBackend,
    EncoderSpec,
    MultilingualEncoderRetriever,
    l2_normalize,
    load_sentence_transformer_backend,
)
from civiscope_api.retrieval.evaluation import (
    POSITIVE_LABELS,
    BenchmarkReport,
    CandidateLabel,
    EventFamilyCase,
    FamilyEvaluation,
    evaluate_benchmark,
    evaluate_family,
)
from civiscope_api.retrieval.fixtures import build_held_out_event_families
from civiscope_api.retrieval.verifier import (
    CONTEXT_MISMATCH_LIMITATION,
    XNLI_LICENSE,
    XNLI_MODEL_ID,
    NLIBackend,
    VerifiedSemanticRetriever,
    extract_locations,
    extract_years,
    has_context_mismatch,
    load_xnli_backend,
)

__all__ = [
    "BM25Baseline",
    "BenchmarkReport",
    "CONTEXT_MISMATCH_LIMITATION",
    "CandidateLabel",
    "E5_SMALL_LICENSE",
    "E5_SMALL_MODEL_ID",
    "E5_SMALL_REVISION",
    "EmbeddingBackend",
    "EncoderSpec",
    "EventFamilyCase",
    "FALLBACK_DISCLOSURE",
    "FamilyEvaluation",
    "IndexedChunk",
    "MultilingualEncoderRetriever",
    "NLIBackend",
    "POSITIVE_LABELS",
    "VerifiedSemanticRetriever",
    "XNLI_LICENSE",
    "XNLI_MODEL_ID",
    "build_held_out_event_families",
    "chunk_artifacts",
    "evaluate_benchmark",
    "evaluate_family",
    "extract_locations",
    "extract_years",
    "has_context_mismatch",
    "l2_normalize",
    "load_sentence_transformer_backend",
    "load_xnli_backend",
]
