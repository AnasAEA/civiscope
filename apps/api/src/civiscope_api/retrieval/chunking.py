"""Passage chunking adapter preserving exact EvidenceSpan character offsets."""

from collections.abc import Sequence
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from civiscope_api.contracts import ArtifactVersion, EvidenceSpan

MAX_SPAN_CHARS = 2000


@dataclass(frozen=True, slots=True)
class IndexedChunk:
    """One indexed text slice tied back to ``(version_id, passage_id, chunk_index)``."""

    version_id: str
    passage_id: str
    chunk_index: int
    span: EvidenceSpan

    @property
    def text(self) -> str:
        """Exact quoted text inside the source artifact."""
        return self.span.quote


def chunk_artifacts(
    artifacts: Sequence[ArtifactVersion],
    *,
    chunk_size: int = 1200,
    chunk_overlap: int = 200,
) -> tuple[IndexedChunk, ...]:
    """Split artifact passages into non-truncating chunks with exact character offsets."""
    if not 64 <= chunk_size <= MAX_SPAN_CHARS:
        raise ValueError(f"chunk_size must lie in [64, {MAX_SPAN_CHARS}]")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap must be non-negative and less than chunk_size")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        add_start_index=True,
    )
    chunks: list[IndexedChunk] = []
    for artifact in artifacts:
        for passage in artifact.passages:
            raw = artifact.passage_text(passage)
            if not raw.strip():
                continue
            for idx, doc in enumerate(splitter.create_documents([raw])):
                rel_start = doc.metadata.get("start_index")
                if rel_start is None or rel_start < 0:
                    raise ValueError(f"Missing start_index for passage {passage.passage_id!r}")
                abs_start = passage.start + rel_start
                abs_end = abs_start + len(doc.page_content)
                chunks.append(
                    IndexedChunk(
                        version_id=artifact.version_id,
                        passage_id=passage.passage_id,
                        chunk_index=idx,
                        span=artifact.span(abs_start, abs_end),
                    )
                )
    return tuple(chunks)
