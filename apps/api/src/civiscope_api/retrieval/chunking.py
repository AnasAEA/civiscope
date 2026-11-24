"""Non-truncating passage chunking and exact shared-text detection with verified spans."""

from collections.abc import Sequence
from dataclasses import dataclass

from civiscope_api.contracts import (
    ArtifactVersion,
    EvidenceSpan,
    MethodRef,
    ObservedRelationship,
    RelationshipType,
)
from civiscope_api.retrieval.filtering import PassageFilterMode, filter_passages

MAX_SPAN_CHARS = 2000
SHARED_TEXT_METHOD = MethodRef(name="exact-passage-match", version="1.0")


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


def resolve_seed_id(
    artifacts: Sequence[ArtifactVersion],
    seed_version_id: str | None = None,
) -> str:
    """Return and validate the seed ``version_id`` inside ``artifacts``."""
    if not artifacts:
        raise ValueError("artifacts must not be empty")
    known = {art.version_id for art in artifacts}
    chosen = artifacts[0].version_id if seed_version_id is None else seed_version_id
    if chosen not in known:
        raise ValueError(f"seed_version_id {chosen!r} is not present in artifacts")
    return chosen


def _split_passage_ranges(
    raw: str,
    chunk_size: int,
    chunk_overlap: int,
) -> list[tuple[int, int]]:
    """Compute non-truncating ``(rel_start, rel_end)`` windows over ``raw``."""
    n = len(raw)
    first = 0
    while first < n and raw[first].isspace():
        first += 1
    last = n
    while last > first and raw[last - 1].isspace():
        last -= 1
    if first >= last:
        return []
    if last - first <= chunk_size:
        return [(first, last)]

    ranges: list[tuple[int, int]] = []
    start = first
    step = chunk_size - chunk_overlap
    while start < last:
        target_end = min(last, start + chunk_size)
        if target_end < last:
            min_break = start + max(1, chunk_size // 2)
            ws_pos = raw.rfind(" ", min_break, target_end + 1)
            end = ws_pos if ws_pos > start else target_end
        else:
            end = last

        s_trim, e_trim = start, end
        while s_trim < e_trim and raw[s_trim].isspace():
            s_trim += 1
        while e_trim > s_trim and raw[e_trim - 1].isspace():
            e_trim -= 1
        if s_trim < e_trim:
            ranges.append((s_trim, e_trim))

        if end >= last:
            break
        next_start = max(start + 1, end - chunk_overlap)
        if next_start > start + step and end == target_end:
            next_start = start + step
        while next_start < end and not raw[next_start - 1].isspace() and next_start > start + 1:
            next_start -= 1
        while next_start < last and raw[next_start].isspace():
            next_start += 1
        start = next_start
    return ranges


def chunk_artifacts(
    artifacts: Sequence[ArtifactVersion],
    *,
    chunk_size: int = 1200,
    chunk_overlap: int = 200,
    passage_filter: PassageFilterMode = "none",
) -> tuple[IndexedChunk, ...]:
    """Split artifact passages into non-truncating chunks with verified character offsets."""
    if not 64 <= chunk_size <= MAX_SPAN_CHARS:
        raise ValueError(f"chunk_size must lie in [64, {MAX_SPAN_CHARS}]")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap must be non-negative and less than chunk_size")

    kept_by_version = filter_passages(artifacts, mode=passage_filter)
    chunks: list[IndexedChunk] = []
    for artifact in artifacts:
        kept_ids = kept_by_version.get(artifact.version_id, frozenset())
        for passage in artifact.passages:
            if passage.passage_id not in kept_ids:
                continue
            raw = artifact.passage_text(passage)
            ranges = _split_passage_ranges(raw, chunk_size, chunk_overlap)
            if not ranges:
                continue
            covered = [False] * len(raw)
            for idx, (rel_start, rel_end) in enumerate(ranges):
                abs_start = passage.start + rel_start
                abs_end = passage.start + rel_end
                span = artifact.span(abs_start, abs_end)
                if not artifact.supports(span) or span.quote != raw[rel_start:rel_end]:
                    raise ValueError(
                        f"Chunk span mismatch in {artifact.version_id}:{passage.passage_id}"
                    )
                for pos in range(rel_start, rel_end):
                    covered[pos] = True
                chunks.append(
                    IndexedChunk(
                        version_id=artifact.version_id,
                        passage_id=passage.passage_id,
                        chunk_index=idx,
                        span=span,
                    )
                )
            if any(not ch.isspace() and not cov for ch, cov in zip(raw, covered, strict=True)):
                raise ValueError(
                    f"Silent truncation detected in {artifact.version_id}:{passage.passage_id}"
                )
    return tuple(chunks)


def shared_text_relationships(
    artifacts: Sequence[ArtifactVersion],
    *,
    seed_version_id: str | None = None,
    chunk_size: int = 1200,
    chunk_overlap: int = 200,
) -> tuple[ObservedRelationship, ...]:
    """Detect identical chunks across versions as ``ObservedRelationship(SHARED_TEXT)``."""
    if len(artifacts) < 2:
        return ()
    seed_id = resolve_seed_id(artifacts, seed_version_id)
    chunks = chunk_artifacts(artifacts, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    seed_by_text: dict[str, IndexedChunk] = {}
    for ch in chunks:
        if ch.version_id == seed_id:
            seed_by_text.setdefault(ch.text, ch)

    observed: list[ObservedRelationship] = []
    seen_targets: set[tuple[str, str]] = set()
    for ch in chunks:
        if ch.version_id == seed_id:
            continue
        seed_match = seed_by_text.get(ch.text)
        if seed_match is not None and (ch.version_id, ch.text) not in seen_targets:
            seen_targets.add((ch.version_id, ch.text))
            observed.append(
                ObservedRelationship(
                    source_version_id=seed_id,
                    target_version_id=ch.version_id,
                    relationship_type=RelationshipType.SHARED_TEXT,
                    supporting_spans=(seed_match.span, ch.span),
                    method=SHARED_TEXT_METHOD,
                )
            )
    return tuple(observed)
