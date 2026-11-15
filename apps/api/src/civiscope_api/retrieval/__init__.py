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

__all__ = [
    "BM25Baseline",
    "BenchmarkReport",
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
    "POSITIVE_LABELS",
    "chunk_artifacts",
    "evaluate_benchmark",
    "evaluate_family",
    "l2_normalize",
    "load_sentence_transformer_backend",
]
