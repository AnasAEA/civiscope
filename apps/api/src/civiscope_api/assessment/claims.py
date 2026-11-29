"""Check-worthy claim sentences from the reported page, each anchored to an exact span.

Deterministic and model-free. The headline and the first sentences of the article body are
taken as the claims to check (news is written lead first). A sentence is split further only at
a semicolon, so a claim can still hold more than one assertion: this is sentence-level, not a
true atomic decomposition, and nothing here judges whether a sentence is factual.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from civiscope_api.contracts import ArtifactPassageStructure, ArtifactVersion, EvidenceSpan
from civiscope_api.contracts.common import derive_id
from civiscope_api.contracts.runs import resolve_passage_structure
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

ClaimKind = Literal["headline", "lead_sentence"]

# A sentence ends at . ! ? or an ellipsis, possibly followed by closing quotes or brackets,
# and then whitespace or the end of the passage.
_SENTENCE_END = re.compile(r"[.!?…]+[»”\"')\]]*(?=\s|$)")
# "M. Dupont", "Dr. Smith": a short capitalised token before the dot is not a sentence end.
_ABBREVIATION = re.compile(r"(?:^|\s)(?:[A-Z][a-z]?|Mme|Mgr|St|Dr|Pr|No|art|p)\.$")
_ENDS_LIKE_SENTENCE = re.compile(r"[.!\u2026][\u00bb\u201d\"')\]]*$")
_DATE_LINE = re.compile(r"^(?:publi[ée]|mis[e]? [àa] jour|updated|published|le )\b", re.IGNORECASE)

MIN_HEADLINE_CHARS = 15
MIN_SENTENCE_CHARS = 30
MAX_CLAIM_CHARS = 400
MIN_CLAUSE_CHARS = 30


@dataclass(frozen=True, slots=True)
class Claim:
    claim_id: str
    kind: ClaimKind
    span: EvidenceSpan

    @property
    def text(self) -> str:
        return self.span.quote


def _kept_passages(
    artifact: ArtifactVersion, structure: Sequence[ArtifactPassageStructure] | None
) -> list[tuple[int, str]]:
    """(passage index, block tag) of the passages that are article content, in order."""
    meta = resolve_passage_structure(artifact, structure) if structure else None
    kept = []
    for index, passage in enumerate(artifact.passages):
        text = artifact.passage_text(passage)
        if meta is not None:
            if not keep_passage_conservative_dom(text, meta[index]):
                continue
            kept.append((index, meta[index].block_tag))
        elif text.strip():
            kept.append((index, ""))
    return kept


def _sentences(text: str, base: int) -> list[tuple[int, int]]:
    """Absolute (start, end) of each sentence in one passage, whitespace trimmed."""
    ranges, start = [], 0
    for match in _SENTENCE_END.finditer(text):
        if _ABBREVIATION.search(text[start : match.end()]):
            continue
        ranges.append((start, match.end()))
        start = match.end()
    if start < len(text):
        ranges.append((start, len(text)))
    trimmed = []
    for s, e in ranges:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            trimmed.append((base + s, base + e))
    return trimmed


def _clauses(artifact: ArtifactVersion, start: int, end: int) -> list[tuple[int, int]]:
    """Split at "; " only when both sides are long enough to stand alone."""
    text = artifact.text[start:end]
    cut = text.find("; ")
    if cut < MIN_CLAUSE_CHARS or len(text) - cut - 2 < MIN_CLAUSE_CHARS:
        return [(start, end)]
    return [(start, start + cut), *_clauses(artifact, start + cut + 2, end)]


def _is_claim_sentence(text: str) -> bool:
    stripped = text.strip()
    if not MIN_SENTENCE_CHARS <= len(stripped) <= MAX_CLAIM_CHARS:
        return False
    if len(stripped.split()) < 5 or stripped.endswith((":", "?")):
        return False
    # Tickers, scores and widgets ("ALPES/USD : $0.00014 | Volume 24h") are not claims.
    if "|" in stripped or not _ENDS_LIKE_SENTENCE.search(stripped):
        return False
    letters = sum(ch.isalpha() for ch in stripped)
    if letters < 0.6 * len(stripped):
        return False
    return not _DATE_LINE.match(stripped)


def extract_claims(
    artifact: ArtifactVersion,
    structure: Sequence[ArtifactPassageStructure] | None = None,
    *,
    max_claims: int = 4,
) -> tuple[Claim, ...]:
    """The headline and the first body sentences, at most ``max_claims`` in total.

    Without structural metadata every non-empty passage counts as content, and the headline is
    the passage equal to the page title, or else the first short passage without a final dot.
    """
    if max_claims < 1:
        raise ValueError(f"max_claims must be at least 1, got {max_claims}")
    kept = _kept_passages(artifact, structure)
    claims: list[Claim] = []
    used: set[int] = set()

    def add(kind: ClaimKind, start: int, end: int) -> None:
        span = artifact.span(start, end)
        claim_id = derive_id("clm", artifact.version_id, str(start), str(end))
        claims.append(Claim(claim_id=claim_id, kind=kind, span=span))

    headline = None
    for index, tag in kept:
        text = artifact.passage_text(artifact.passages[index]).strip()
        if tag in ("h1", "h2") and len(text) >= MIN_HEADLINE_CHARS:
            headline = index
            break
    if headline is None and kept:
        title = (artifact.title or "").strip()
        for index, _ in kept:
            text = artifact.passage_text(artifact.passages[index]).strip()
            if text == title or (
                len(text) >= MIN_HEADLINE_CHARS and len(text) <= 160 and not text.endswith(".")
            ):
                headline = index
                break
    if headline is not None:
        passage = artifact.passages[headline]
        start, end = _sentences(artifact.passage_text(passage), passage.start)[0]
        # A headline can be several short sentences; take the whole passage, trimmed.
        end = max(end, _sentences(artifact.passage_text(passage), passage.start)[-1][1])
        add("headline", start, min(end, start + MAX_CLAIM_CHARS))
        used.add(headline)

    for index, tag in kept:
        if len(claims) >= max_claims:
            break
        if index in used or tag in ("h1", "h2", "h3", "h4", "li", "th", "td"):
            continue
        passage = artifact.passages[index]
        for s, e in _sentences(artifact.passage_text(passage), passage.start):
            if len(claims) >= max_claims:
                break
            if not _is_claim_sentence(artifact.text[s:e]):
                continue
            for cs, ce in _clauses(artifact, s, e):
                if len(claims) < max_claims:
                    add("lead_sentence", cs, ce)
    return tuple(claims)
