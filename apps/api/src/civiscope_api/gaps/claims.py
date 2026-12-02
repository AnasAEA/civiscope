"""Extract claim candidates from the report and find related stored passages."""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from typing import Literal
from unicodedata import normalize

from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH

from civiscope_api.acquisition.declarations import calendar_day
from civiscope_api.contracts import ArtifactPassageStructure, ArtifactVersion, EvidenceSpan
from civiscope_api.contracts.common import DeclaredDate
from civiscope_api.contracts.runs import resolve_passage_structure
from civiscope_api.retrieval.bm25 import score_passage_queries
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

MAX_CLAIMS = 3
MAX_PAGES = 20
MAX_PASSAGES = 16
MAX_RETRIEVAL_PASSAGES = 64
MAX_PASSAGE_CHARS = 1000
MAX_RELATED_PAGES = 3

# The sentence boundaries come from the claim-ranker experiment. Keep the lead bias and spans.
_SENTENCE_END = re.compile(r"[.!?…]+[»”\"')\]]*(?=\s|$)")
_ABBREVIATION = re.compile(r"(?:^|\s)(?:[A-Z]|Mme|Mgr|St|Dr|Pr|No|art|p)\.$")
_MONTH_ABBREVIATION = r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
_MONTH_ABBREVIATION_END = re.compile(rf"\b(?:{_MONTH_ABBREVIATION})\.$", re.I)
_DATE_LINE = re.compile(
    r"^(?:publi[ée]|mis[e]? [àa] jour|updated|published|last (?:modified|updated)|"
    r"(?:this (?:article|page) was )last (?:modified|updated))\b",
    re.I,
)
_MONTH = (
    rf"January|February|March|April|May|June|July|August|September|October|November|December|"
    rf"(?:{_MONTH_ABBREVIATION})\.?|janvier|février|mars|avril|mai|juin|juillet|août|"
    r"septembre|octobre|novembre|décembre"
)
_DATE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|"
    rf"\d{{1,2}}\s+(?:{_MONTH})\s+\d{{4}}|"
    rf"(?:{_MONTH})\s+(?:\d{{1,2}},?\s+)?\d{{4}}|"
    r"(?:in|on|since|by|en|depuis|avant)\s+(?:19|20)\d{2})\b",
    re.I,
)
_MONTH_DAY = re.compile(rf"\b(?:(?:{_MONTH})\s+\d{{1,2}}|\d{{1,2}}\s+(?:{_MONTH}))\b", re.I)
_VISIBLE_MODIFIED = re.compile(
    rf"^(?:this (?:article|page) was )?last (?:modified|updated) on\s+"
    rf"({_MONTH})\s+(\d{{1,2}}),\s+(\d{{4}})\b",
    re.I,
)
_QUANTITY = re.compile(r"\b\d+(?:[.,]\d+)?(?:\s*(?:%|[°º]\s*[CFK]\b)|[-\s]+[^\W\d_]{2,}\b)", re.I)
_BARE_YEAR = re.compile(r"\b(?:18|19|20)\d{2}\b")
_DIRECTIVE = re.compile(r"\b([a-z]+(?:-[a-z]+)+)(?=\s*(?:=|\s+directive\b))", re.I)
_DIRECTIVE_CONTEXT = re.compile(r"^(?:when using|to) ([a-z0-9-]+)\b", re.I)
_SCOPE_EXCEPTION = re.compile(r"^(?:but\s+)?not (?:all|every)\b", re.I)
_NEEDS_PREVIOUS = re.compile(
    r"^(?:this (?:means|measurement|estimate|result)|it[’']s been)\b", re.I
)
_WORD = re.compile(r"[^\W\d_]{4,}(?:-[^\W\d_]+)*|[^\W\d_]{2,}(?:-[^\W\d_]{2,})+")
_NUMBER = re.compile(r"\b\d+\b")
_UNIT = re.compile(
    r"(?<=\d)\s*(?:%|[°º]\s*[cfk]\b)|\b(?:seconds?|minutes?|hours?|days?|years?)\b", re.I
)
_STOPWORDS = frozenset(STOPWORDS_EN) | frozenset(STOPWORDS_FRENCH)


def reference_publication_date(artifact: ArtifactVersion) -> DeclaredDate | None:
    """Omit malformed publication metadata and legacy HTML times matching a modified label."""
    declared = artifact.declared_published_at
    if declared is None:
        return None
    day = calendar_day(declared.raw)
    if declared.parsed is None and day is None:
        return None
    if declared.source_field != "html:time[datetime]" or day is None:
        return declared
    for passage in artifact.passages:
        if match := _VISIBLE_MODIFIED.match(artifact.passage_text(passage).lstrip()):
            month, number, year = match.groups()
            if calendar_day(f"{number} {month[:3]} {year} 00:00 GMT") == day:
                return None
    return declared


def _units(text: str) -> set[str]:
    return {
        match[0].replace("º", "°").replace(" ", "").casefold().rstrip("s")
        for match in _UNIT.finditer(text)
    }


def claim_key(text: str) -> str:
    """Ignore whitespace and case changes without collapsing numbers or different wording."""
    return " ".join(normalize("NFC", text).casefold().split())


def _terms(text: str) -> set[str]:
    key = claim_key(text)
    return (set(_WORD.findall(key)) | set(_DIRECTIVE.findall(key))) - _STOPWORDS


def _passages(
    artifact: ArtifactVersion,
    structure: Sequence[ArtifactPassageStructure],
    *,
    retrieval: bool = False,
) -> Iterator[EvidenceSpan]:
    metadata = resolve_passage_structure(artifact, structure)
    if metadata is None:
        eligible = artifact.passages
    elif retrieval:
        ordered, css_only = [], []
        has_body = False
        for passage, meta in zip(artifact.passages, metadata, strict=True):
            text = artifact.passage_text(passage)
            if keep_passage_conservative_dom(text, meta):
                if meta.block_tag == "p":
                    has_body = True
                if len(ordered) < MAX_RETRIEVAL_PASSAGES:
                    ordered.append(passage)
            elif (
                len(css_only) < MAX_RETRIEVAL_PASSAGES
                and meta.block_tag == "p"
                and meta.css_chrome_match
                and meta.link_density <= 0.2
                and len(text) >= 80
                and keep_passage_conservative_dom(
                    text, meta.model_copy(update={"css_chrome_match": False})
                )
            ):
                css_only.append(passage)
        # Keep document order when ordinary body paragraphs exist so <p> comments do not push
        # <div>/<li> article prose out of the window. Recover CSS-only prose when no ordinary <p>
        # survived (same fallback as before).
        eligible = ordered if has_body else (*css_only, *ordered)
    else:
        body, other = [], []
        for passage, meta in zip(artifact.passages, metadata, strict=True):
            text = artifact.passage_text(passage)
            if keep_passage_conservative_dom(text, meta):
                kept = body if meta.block_tag == "p" else other
                if len(kept) < MAX_PASSAGES:
                    kept.append(passage)
                if len(body) == MAX_PASSAGES:
                    break
        eligible = (*body, *other)
    for passage in eligible:
        yield artifact.span(passage.start, min(passage.end, passage.start + MAX_PASSAGE_CHARS))


def _sentence_ranges(text: str) -> Iterator[tuple[int, int]]:
    start = 0
    for end in _SENTENCE_END.finditer(text):
        before = text[start : end.end()]
        after = text[end.end() :].lstrip()
        if _ABBREVIATION.search(before) or (
            _MONTH_ABBREVIATION_END.search(before) and after[:1].isdigit()
        ):
            continue
        yield start, end.end()
        start = end.end()
    if start < len(text):
        yield start, len(text)


@dataclass(frozen=True, slots=True)
class Claim:
    span: EvidenceSpan
    kind: Literal["date", "quantity", "scope"]


def extract_claims(
    seed: ArtifactVersion, structure: Sequence[ArtifactPassageStructure]
) -> tuple[Claim, ...]:
    claims: dict[int, Claim] = {}
    seen = set()
    for passage in islice(_passages(seed, structure), MAX_PASSAGES):
        previous_start = None
        for start, end in _sentence_ranges(passage.quote):
            raw = passage.quote[start:end]
            text = raw.strip()
            first = start + len(raw) - len(raw.lstrip())
            context_start, previous_start = previous_start, first
            if not 22 <= len(text) <= 320 or len(text.split()) < 5 or _DATE_LINE.match(text):
                continue
            if len(_terms(text)) < 2 or "|" in text or text.rstrip("»”\"')]").endswith(("?", ":")):
                continue
            without_dates = _BARE_YEAR.sub("", _DATE.sub("", text))
            if _QUANTITY.search(without_dates) or (
                _DIRECTIVE.search(text) and _NUMBER.search(without_dates)
            ):
                kind = "quantity"
            elif _DATE.search(text):
                kind = "date"
            else:
                continue
            scoped = _SCOPE_EXCEPTION.match(text) is not None
            if scoped or _NEEDS_PREVIOUS.match(text):
                if context_start is None or end - context_start > 320:
                    continue
                text = passage.quote[context_start:end].rstrip()
                first = context_start
            key = claim_key(text)
            if key in seen:
                continue
            offset = passage.start + first
            claims[offset] = Claim(
                seed.span(offset, offset + len(text)), "scope" if scoped else kind
            )
            seen.add(key)
    # Keep body-first extraction order for all ordinary claims, including when a caption has
    # an earlier document offset than the reported measurement.
    ranked = sorted(claims.values(), key=lambda claim: claim.kind != "scope")
    return tuple(ranked[:MAX_CLAIMS])


@dataclass(frozen=True, slots=True)
class ClaimMatches:
    related: tuple[EvidenceSpan, ...] = ()
    repeated: EvidenceSpan | None = None


def match_claims(
    claims: Sequence[Claim],
    artifacts: Sequence[ArtifactVersion],
    structure: Sequence[ArtifactPassageStructure],
    *,
    seed_text: str = "",
) -> tuple[ClaimMatches, ...]:
    if not claims:
        return ()
    passages = [
        span
        for artifact in sorted(artifacts, key=lambda a: a.version_id)[:MAX_PAGES]
        for span in islice(_passages(artifact, structure, retrieval=True), MAX_RETRIEVAL_PASSAGES)
    ]
    if not passages:
        return tuple(ClaimMatches() for _ in claims)
    claim_terms = [_terms(claim.span.quote) for claim in claims]
    queries = [
        " ".join(sorted(terms | set(_NUMBER.findall(claim.span.quote))))
        for claim, terms in zip(claims, claim_terms, strict=True)
    ]
    indices, scores = score_passage_queries([span.quote for span in passages], queries)
    passage_terms = [_terms(span.quote) for span in passages]
    passage_keys = [claim_key(span.quote) for span in passages]
    passage_units = [_units(span.quote) for span in passages]
    seed_key = claim_key(seed_text)
    artifact_by_id = {artifact.version_id: artifact for artifact in artifacts}
    matches = []
    for claim, terms, row_indices, row_scores in zip(
        claims, claim_terms, indices, scores, strict=True
    ):
        key = claim_key(claim.span.quote)
        units = _units(claim.span.quote)
        directive = _DIRECTIVE.search(key)
        context = _DIRECTIVE_CONTEXT.match(key) if directive else None
        action = context[1].removesuffix("e") if context else None
        minimum_overlap = max(2, len(terms) // 5)
        repeats = {i for i, passage in enumerate(passage_keys) if key in passage}
        selected: dict[str, EvidenceSpan] = {}
        ranked = sorted(
            zip(row_scores, row_indices, strict=True),
            key=lambda item: (-len(units & passage_units[item[1]]), -item[0], item[1]),
        )
        for score, index in ranked:
            span = passages[index]
            candidate_key = passage_keys[index]
            if (
                index in repeats
                or candidate_key in seed_key
                or score <= 0
                or len(terms & passage_terms[index]) < minimum_overlap
            ):
                continue
            if directive and directive[1] not in passage_terms[index]:
                continue
            if action and not any(term.startswith(action) for term in passage_terms[index]):
                continue
            if claim.kind == "date" and not (
                _DATE.search(span.quote) or _MONTH_DAY.search(span.quote)
            ):
                continue
            selected.setdefault(span.artifact_version_id, span)
            if len(selected) == MAX_RELATED_PAGES:
                break
        repeated = passages[min(repeats)] if repeats else None
        if repeated and (offset := repeated.quote.find(claim.span.quote)) != -1:
            start = repeated.start + offset
            repeated = artifact_by_id[repeated.artifact_version_id].span(
                start, start + len(claim.span.quote)
            )
        matches.append(ClaimMatches(tuple(selected.values()), repeated))
    return tuple(matches)
