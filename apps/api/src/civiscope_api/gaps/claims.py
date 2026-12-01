"""Extract claim candidates from the report and find related stored passages."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from typing import Literal
from unicodedata import normalize

from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH

from civiscope_api.contracts import ArtifactPassageStructure, ArtifactVersion, EvidenceSpan
from civiscope_api.contracts.runs import resolve_passage_structure
from civiscope_api.retrieval.bm25 import score_passage_queries
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

MAX_CLAIMS = 3
MAX_PAGES = 20
MAX_PASSAGES = 16
MAX_PASSAGE_CHARS = 1000
MAX_RELATED_PAGES = 3

# The sentence boundaries come from the claim-ranker experiment. Keep the lead bias and spans.
_SENTENCE_END = re.compile(r"[.!?…]+[»”\"')\]]*(?=\s|$)")
_ABBREVIATION = re.compile(r"(?:^|\s)(?:[A-Z]|Mme|Mgr|St|Dr|Pr|No|art|p)\.$")
_DATE_LINE = re.compile(r"^(?:publi[ée]|mis[e]? [àa] jour|updated|published)\b", re.I)
_ENGLISH_MONTH = (
    r"January|February|March|April|May|June|July|August|September|October|November|December"
)
_DATE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|"
    rf"\d{{1,2}}\s+(?:{_ENGLISH_MONTH}|janvier|février|mars|avril|mai|juin|juillet|août|"
    r"septembre|octobre|novembre|décembre)\s+\d{4}|"
    rf"(?:{_ENGLISH_MONTH})\s+\d{{1,2}},?\s+\d{{4}}|"
    r"(?:19|20)\d{2}(?=\s+(?:was|is|will|a été|était)\b)|"
    r"(?:in|on|since|by|en|depuis|avant)\s+(?:19|20)\d{2})\b",
    re.I,
)
_QUANTITY = re.compile(r"\b\d+(?:[.,]\d+)?(?:\s*(?:%|°\s*[CFK]\b)|\s+[^\W\d_]{2,}\b)")
_WORD = re.compile(r"[^\W\d_]{4,}")
_NUMBER = re.compile(r"\b\d+\b")
_STOPWORDS = frozenset(STOPWORDS_EN) | frozenset(STOPWORDS_FRENCH)


def claim_key(text: str) -> str:
    """Ignore whitespace and case changes without collapsing numbers or different wording."""
    return " ".join(normalize("NFC", text).casefold().split())


def _terms(text: str) -> set[str]:
    return set(_WORD.findall(claim_key(text))) - _STOPWORDS


def _passages(
    artifact: ArtifactVersion, structure: Sequence[ArtifactPassageStructure]
) -> Iterator[EvidenceSpan]:
    metadata = resolve_passage_structure(artifact, structure)
    for index, passage in enumerate(artifact.passages):
        text = artifact.passage_text(passage)
        if metadata is not None and not keep_passage_conservative_dom(text, metadata[index]):
            continue
        yield artifact.span(passage.start, min(passage.end, passage.start + MAX_PASSAGE_CHARS))


def _sentence_ranges(text: str) -> Iterator[tuple[int, int]]:
    start = 0
    for end in _SENTENCE_END.finditer(text):
        if _ABBREVIATION.search(text[start : end.end()]):
            continue
        yield start, end.end()
        start = end.end()
    if start < len(text):
        yield start, len(text)


@dataclass(frozen=True, slots=True)
class Claim:
    span: EvidenceSpan
    kind: Literal["date", "quantity"]


def extract_claims(
    seed: ArtifactVersion, structure: Sequence[ArtifactPassageStructure]
) -> tuple[Claim, ...]:
    claims = []
    seen = set()
    for passage in islice(_passages(seed, structure), MAX_PASSAGES):
        for start, end in _sentence_ranges(passage.quote):
            raw = passage.quote[start:end]
            text = raw.strip()
            if not 22 <= len(text) <= 320 or len(text.split()) < 5 or _DATE_LINE.match(text):
                continue
            if len(_terms(text)) < 2 or "|" in text or text.rstrip("»”\"')]").endswith(("?", ":")):
                continue
            key = claim_key(text)
            if key in seen:
                continue
            if _QUANTITY.search(_DATE.sub("", text)):
                kind = "quantity"
            elif _DATE.search(text):
                kind = "date"
            else:
                continue
            first = passage.start + start + len(raw) - len(raw.lstrip())
            claims.append(Claim(seed.span(first, first + len(text)), kind))
            seen.add(key)
            if len(claims) == MAX_CLAIMS:
                return tuple(claims)
    return tuple(claims)


@dataclass(frozen=True, slots=True)
class ClaimMatches:
    related: tuple[EvidenceSpan, ...] = ()
    repeated: EvidenceSpan | None = None


def match_claims(
    claims: Sequence[Claim],
    artifacts: Sequence[ArtifactVersion],
    structure: Sequence[ArtifactPassageStructure],
) -> tuple[ClaimMatches, ...]:
    passages = [
        span
        for artifact in sorted(artifacts, key=lambda a: a.version_id)[:MAX_PAGES]
        for span in islice(_passages(artifact, structure), MAX_PASSAGES)
    ]
    if not passages or not claims:
        return tuple(ClaimMatches() for _ in claims)
    claim_terms = [_terms(claim.span.quote) for claim in claims]
    queries = [
        " ".join(sorted(terms | set(_NUMBER.findall(claim.span.quote))))
        for claim, terms in zip(claims, claim_terms, strict=True)
    ]
    indices, scores = score_passage_queries([span.quote for span in passages], queries)
    passage_terms = [_terms(span.quote) for span in passages]
    passage_keys = [claim_key(span.quote) for span in passages]
    matches = []
    for claim, terms, row_indices, row_scores in zip(
        claims, claim_terms, indices, scores, strict=True
    ):
        key = claim_key(claim.span.quote)
        repeats = {i for i, passage in enumerate(passage_keys) if key in passage}
        selected: dict[str, EvidenceSpan] = {}
        for score, index in sorted(
            zip(row_scores, row_indices, strict=True), key=lambda x: (-x[0], x[1])
        ):
            span = passages[index]
            if index in repeats or score <= 0 or len(terms & passage_terms[index]) < 2:
                continue
            selected.setdefault(span.artifact_version_id, span)
            if len(selected) == MAX_RELATED_PAGES:
                break
        repeated = passages[min(repeats)] if repeats else None
        matches.append(ClaimMatches(tuple(selected.values()), repeated))
    return tuple(matches)
