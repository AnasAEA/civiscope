"""Pinned multilingual dense encoder retriever with disclosed lexical offline fallback."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.retrieval.bm25 import BM25Baseline
from civiscope_api.retrieval.chunking import IndexedChunk, chunk_artifacts

E5_SMALL_MODEL_ID = "intfloat/multilingual-e5-small"
E5_SMALL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
E5_SMALL_LICENSE = "MIT"

ENCODER_LIMITATION = (
    "Multilingual bi-encoder cosine similarity (intfloat/multilingual-e5-small, MIT); "
    "captures cross-language and paraphrase similarity but does not prove agreement, "
    "factual accuracy, or shared event date/location."
)

FALLBACK_DISCLOSURE = (
    "DISCLOSED_LEXICAL_FALLBACK: Multilingual encoder unavailable or disabled offline; "
    "degraded to bm25s-lucene lexical baseline. Does not count as semantic encoder success."
)


class EmbeddingBackend(Protocol):
    """Callable backend mapping pre-prefixed text strings to a 2D float array."""

    def __call__(self, texts: Sequence[str]) -> np.ndarray: ...


@dataclass(frozen=True, slots=True)
class EncoderSpec:
    """Pinned model metadata recorded in run manifests."""

    model_id: str = E5_SMALL_MODEL_ID
    revision: str = E5_SMALL_REVISION
    license: str = E5_SMALL_LICENSE
    dimensions: int = 384
    max_seq_tokens: int = 512
    query_prefix: str = "query: "
    passage_prefix: str = "passage: "

    @property
    def version_tag(self) -> str:
        """Short pinned revision tag suitable for ``MethodRef.version``."""
        return f"rev-{self.revision[:12]}"


def l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """Row-wise L2 normalization so dot products equal cosine similarity in [-1, 1]."""
    arr = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe_norms = np.where(norms > 1e-12, norms, 1.0)
    return arr / safe_norms


def load_sentence_transformer_backend(
    spec: EncoderSpec | None = None,
    *,
    local_files_only: bool = False,
) -> Callable[[Sequence[str]], np.ndarray]:
    """Build a ``sentence-transformers`` backend pinned to ``spec.model_id`` and ``revision``."""
    from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

    active = spec or EncoderSpec()
    model = SentenceTransformer(
        active.model_id,
        revision=active.revision,
        local_files_only=local_files_only,
    )

    def _encode(texts: Sequence[str]) -> np.ndarray:
        embeddings = model.encode(
            list(texts),
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(embeddings, dtype=np.float32)

    return _encode


@dataclass(frozen=True, slots=True)
class MultilingualEncoderRetriever:
    """Multilingual bi-encoder retriever with pinned prefixes, L2 norm and lexical fallback."""

    backend: EmbeddingBackend | None = None
    spec: EncoderSpec = field(default_factory=EncoderSpec)
    chunk_size: int = 1000
    chunk_overlap: int = 150
    min_score: float = 0.0
    top_k: int | None = None
    allow_lexical_fallback: bool = True
    limitations: tuple[str, ...] = (ENCODER_LIMITATION,)

    @property
    def method(self) -> MethodRef:
        """Pinned MethodRef naming the multilingual encoder and commit revision."""
        return MethodRef(name="multilingual-e5-small", version=self.spec.version_tag)

    def _fallback_related(
        self,
        artifacts: Sequence[ArtifactVersion],
    ) -> tuple[InferredRelationship, ...]:
        lexical = BM25Baseline(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            top_k=self.top_k,
            limitations=(FALLBACK_DISCLOSURE, *BM25Baseline().limitations),
        )
        return lexical.related(artifacts)

    def related(self, artifacts: Sequence[ArtifactVersion]) -> tuple[InferredRelationship, ...]:
        """Rank candidate artifacts by passage cosine similarity or disclosed lexical fallback."""
        if len(artifacts) < 2:
            return ()

        chunks = chunk_artifacts(
            artifacts,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )
        seed_id = artifacts[0].version_id
        seed_chunks = [c for c in chunks if c.version_id == seed_id]
        cand_chunks = [c for c in chunks if c.version_id != seed_id]
        if not seed_chunks or not cand_chunks:
            return ()

        if self.backend is None:
            if self.allow_lexical_fallback:
                return self._fallback_related(artifacts)
            raise RuntimeError("Multilingual encoder backend is not configured")

        try:
            q_texts = [f"{self.spec.query_prefix}{c.text}" for c in seed_chunks]
            p_texts = [f"{self.spec.passage_prefix}{c.text}" for c in cand_chunks]
            q_vecs = l2_normalize(self.backend(q_texts))
            p_vecs = l2_normalize(self.backend(p_texts))
        except Exception:
            if self.allow_lexical_fallback:
                return self._fallback_related(artifacts)
            raise

        sim_matrix = q_vecs @ p_vecs.T

        best: dict[str, tuple[IndexedChunk, IndexedChunk, float]] = {}
        for s_idx, s_chunk in enumerate(seed_chunks):
            for c_idx, c_chunk in enumerate(cand_chunks):
                score = float(np.clip(sim_matrix[s_idx, c_idx], -1.0, 1.0))
                if score <= self.min_score:
                    continue
                prev = best.get(c_chunk.version_id)
                if prev is None or score > prev[2]:
                    best[c_chunk.version_id] = (s_chunk, c_chunk, score)

        ranked = sorted(best.values(), key=lambda x: (-x[2], x[1].version_id))[: self.top_k]
        return tuple(
            InferredRelationship(
                source_version_id=seed_id,
                target_version_id=c_chunk.version_id,
                relationship_type=RelationshipType.TOPICAL_SIMILARITY,
                supporting_spans=(s_chunk.span, c_chunk.span),
                method=self.method,
                score=round(score, 6),
                score_semantics=ScoreSemantics.COSINE_SIMILARITY,
                limitations=self.limitations,
            )
            for s_chunk, c_chunk, score in ranked
        )
