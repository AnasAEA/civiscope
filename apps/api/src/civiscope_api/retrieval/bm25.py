"""Pinned BM25 lexical baseline powered by ``bm25s``."""

from collections.abc import Sequence
from dataclasses import dataclass

import bm25s

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.retrieval.chunking import (
    IndexedChunk,
    PassageFilterMode,
    chunk_artifacts,
    resolve_seed_id,
)

BM25_LIMITATION = (
    "Lexical overlap (bm25s Lucene BM25) only; does not distinguish negation, "
    "paraphrase, or date/place changes."
)


def _tokenize(texts: Sequence[str]):
    return bm25s.tokenize(
        list(texts),
        stopwords=None,
        token_pattern=r"(?u)\w+",
        show_progress=False,
    )


def score_passage_queries(
    passages: Sequence[str], queries: Sequence[str], *, k1: float = 1.2, b: float = 0.75
):
    """Return passage indices and BM25 scores for each query, in retrieval order."""
    retriever = bm25s.BM25(method="lucene", k1=k1, b=b)
    retriever.index(_tokenize(passages), show_progress=False)
    return retriever.retrieve(_tokenize(queries), k=len(passages), show_progress=False)


@dataclass(frozen=True, slots=True)
class BM25Baseline:
    """Named Okapi/Lucene BM25 baseline over non-truncating passage chunks."""

    k1: float = 1.2
    b: float = 0.75
    chunk_size: int = 1200
    chunk_overlap: int = 200
    top_k: int | None = None
    passage_filter: PassageFilterMode = "none"
    limitations: tuple[str, ...] = (BM25_LIMITATION,)

    @property
    def method(self) -> MethodRef:
        """Pinned method identifier encoding all active hyperparameters."""
        top_tag = "all" if self.top_k is None else str(self.top_k)
        filter_tag = "" if self.passage_filter == "none" else f"-f{self.passage_filter}"
        version = (
            f"1.0-k{self.k1:g}-b{self.b:g}-c{self.chunk_size}"
            f"-o{self.chunk_overlap}-t{top_tag}{filter_tag}"
        )
        return MethodRef(name="bm25s-lucene", version=version)

    def related(
        self,
        artifacts: Sequence[ArtifactVersion],
        *,
        seed_version_id: str | None = None,
        passage_structure: Sequence[ArtifactPassageStructure] | None = None,
    ) -> tuple[InferredRelationship, ...]:
        """Rank candidate artifacts against the seed by best passage BM25 score."""
        if len(artifacts) < 2:
            return ()

        seed_id = resolve_seed_id(artifacts, seed_version_id)
        chunks = chunk_artifacts(
            artifacts,
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            passage_filter=self.passage_filter,
            passage_structure=passage_structure,
        )
        seed_chunks = [c for c in chunks if c.version_id == seed_id]
        if not seed_chunks or not chunks:
            return ()

        indices, scores = score_passage_queries(
            [c.text for c in chunks], [c.text for c in seed_chunks], k1=self.k1, b=self.b
        )

        best_non_identical: dict[str, tuple[IndexedChunk, IndexedChunk, float]] = {}
        best_any: dict[str, tuple[IndexedChunk, IndexedChunk, float]] = {}
        for s_idx, s_chunk in enumerate(seed_chunks):
            for rank in range(indices.shape[1]):
                t_chunk = chunks[int(indices[s_idx, rank])]
                score = float(scores[s_idx, rank])
                if t_chunk.version_id == seed_id or score <= 0.0:
                    continue
                prev_any = best_any.get(t_chunk.version_id)
                if prev_any is None or score > prev_any[2]:
                    best_any[t_chunk.version_id] = (s_chunk, t_chunk, score)
                if s_chunk.text != t_chunk.text:
                    prev_diff = best_non_identical.get(t_chunk.version_id)
                    if prev_diff is None or score > prev_diff[2]:
                        best_non_identical[t_chunk.version_id] = (s_chunk, t_chunk, score)

        best = {vid: best_non_identical.get(vid, pair) for vid, pair in best_any.items()}
        ranked = sorted(best.values(), key=lambda x: (-x[2], x[1].version_id))[: self.top_k]
        return tuple(
            InferredRelationship(
                source_version_id=seed_id,
                target_version_id=t_chunk.version_id,
                relationship_type=RelationshipType.TOPICAL_SIMILARITY,
                supporting_spans=(s_chunk.span, t_chunk.span),
                method=self.method,
                score=round(score, 6),
                score_semantics=ScoreSemantics.LEXICAL_BM25,
                limitations=self.limitations,
            )
            for s_chunk, t_chunk, score in ranked
        )
