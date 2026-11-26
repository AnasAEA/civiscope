"""Non-truncating passage chunking and exact shared-text detection with verified spans."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    EvidenceSpan,
    ExtractedPassageMeta,
    MethodRef,
    ObservedRelationship,
    RelationshipType,
    resolve_passage_structure,
)

MAX_SPAN_CHARS = 2000
SHARED_TEXT_METHOD = MethodRef(name="exact-passage-match", version="1.0")
PassageFilterMode = Literal["none", "conservative_dom"]
PASSAGE_FILTER_MODES: tuple[str, ...] = ("none", "conservative_dom")

_SYNTHETIC_BANNERS = frozenset(
    {"contenu synthétique", "contenu synthetique", "synthetic content"}
)
_ARCHIVE_PREFIXES = (
    "mode archive web",
    "⚠️ mode archive web",
    ">>> archive restaurée",
    "archive restaurée",
    "document archivé",
    "archivé le ",
    "cached version:",
)
_GENERAL_PAYWALL_EXACT = frozenset(
    {
        "accès réservé",
        "article réservé",
        "article réservé aux abonnés",
        "abonnement requis",
        "navigation",
        "dans cette édition",
        "à lire aussi",
        "ressources et documents",
        "ressources et réactions",
    }
)
_GENERAL_PAYWALL_PREFIXES = (
    "connectez-vous pour ",
    "abonnez-vous pour ",
    "veuillez insérer votre carte",
    "authentification ",
    "accès défense requis",
    "accès chercheur requis",
)
_MONTHS = (
    "janvier|février|fevrier|mars|avril|mai|juin|juillet|août|aout|septembre|octobre|novembre|"
    "décembre|decembre|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|january|february|march|"
    "april|june|july|august|september|october|november|december"
)
_DATE_LINE_RE = re.compile(
    r"^(?:"
    r"publi[ée]\s+le\b|published(?:\s+on)?\s*:?|"
    r"date\s+(?:du\s+rapport|d['’]édition(?:\s+du\s+rapport)?)?\s*:|"
    r"observation\s+du\b|diffus[ée]\s+le\b|post[ée]\s+(?:le|par)\b|fait\s+le\b|"
    r"article\s+publi[ée]\s+le\b|d[ée]p[êe]che\s+du\b|commit\s+from\s*:|"
    r"article\s+syndiqu[ée]\s*\||flux\s+syndiqu[ée]\s*-|source\s*:\s*|"
    r"[ée]dition\s+du\b|mise\s+[àa]\s+jour\b|alerte\s+publi[ée]e\s+le\b|"
    r"le\s+\d{1,2}\s+(?:" + _MONTHS + r")\b|"
    r"\d{1,2}\s+(?:" + _MONTHS + r")\s+\d{4}\b|"
    r"(?:" + _MONTHS + r")\s+\d{1,2},\s+\d{4}\b|"
    r"[a-z0-9\s\-']+-\s+\d{1,2}\s+(?:" + _MONTHS + r")\s+\d{4}"
    r")",
    re.IGNORECASE,
)


def keep_passage_conservative_dom(text: str, meta: ExtractedPassageMeta) -> bool:
    """Return True when a passage should be indexed under ``conservative_dom`` filtering."""
    stripped = text.strip()
    if not stripped:
        return False
    low = stripped.casefold()
    n = len(stripped)
    is_primary_headline = meta.block_tag in {"h1", "h2"}

    if meta.in_chrome_container:
        return False
    if meta.in_header and not is_primary_headline:
        return False
    if meta.link_density >= 0.85 and not is_primary_headline:
        ends_like_sentence = stripped.endswith((".", "!", "?")) and len(stripped.split()) >= 8
        if meta.block_tag == "li" or meta.css_chrome_match or (n < 120 and not ends_like_sentence):
            return False
    if not is_primary_headline and meta.css_chrome_match:
        return False

    if low in _SYNTHETIC_BANNERS:
        return False
    if low.startswith(_ARCHIVE_PREFIXES):
        return False
    if low in _GENERAL_PAYWALL_EXACT or low.startswith(_GENERAL_PAYWALL_PREFIXES):
        return False
    if n < 120 and _DATE_LINE_RE.match(stripped):
        return False
    return not (n < 90 and stripped.endswith(":") and not is_primary_headline)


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
    passage_structure: Sequence[ArtifactPassageStructure] | None = None,
) -> tuple[IndexedChunk, ...]:
    """Split artifact passages into non-truncating chunks with verified character offsets."""
    if not 64 <= chunk_size <= MAX_SPAN_CHARS:
        raise ValueError(f"chunk_size must lie in [64, {MAX_SPAN_CHARS}]")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap must be non-negative and less than chunk_size")
    if passage_filter not in PASSAGE_FILTER_MODES:
        raise ValueError(
            f"unknown passage_filter {passage_filter!r}; expected one of {PASSAGE_FILTER_MODES}"
        )

    chunks: list[IndexedChunk] = []
    for artifact in artifacts:
        meta_list = (
            resolve_passage_structure(artifact, passage_structure)
            if passage_filter == "conservative_dom"
            else None
        )
        for p_idx, passage in enumerate(artifact.passages):
            raw = artifact.passage_text(passage)
            # Explicit keep-all fallback when structural metadata is missing or inconsistent.
            if (
                passage_filter == "conservative_dom"
                and meta_list is not None
                and not keep_passage_conservative_dom(raw, meta_list[p_idx])
            ):
                continue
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
