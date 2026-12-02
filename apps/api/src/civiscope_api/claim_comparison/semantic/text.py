"""Exact-offset text units for semantic comparison: passages, sentences, claims and windows."""

import re
from dataclasses import dataclass
from fractions import Fraction

from civiscope_api.contracts import ArtifactVersion, InvestigationRunResult
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

MIN_PASSAGE = 28
MAX_PASSAGE = 4000
MAX_WINDOW = 480
# conservative_dom keeps too little of some article templates (a chrome class on the whole
# article body). Below this share of visible text the lighter structural filter is used.
MIN_KEPT_SHARE = 0.35

_ABBREVIATIONS = {
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "st",
    "no",
    "vs",
    "inc",
    "ltd",
    "co",
    "corp",
    "jan",
    "feb",
    "mar",
    "apr",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
    "gov",
    "sen",
    "rep",
    "gen",
    "col",
    "lt",
    "e.g",
    "i.e",
    "etc",
    "approx",
    "est",
    "fig",
    "u.s",
    "u.k",
    "d.c",
}
_BOUNDARY = re.compile(r"[.!?]+[\"'”’)\]]*(?=\s+[\"'“‘(\[]?[A-Z0-9])")
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")
_FIRST_PERSON = re.compile(r"\b(?:I|I'm|I’m|me|my|we|we're|we’re|our|us)\b")
_ANAPHOR = re.compile(
    r"^(?:that|this|these|those|it|its|they|their|he|she|his|her|such|the (?:figure|number|"
    r"report|increase|decrease|rise|fall|agency|organisation|organization|study|data))\b",
    re.I,
)
_EDITORIAL = re.compile(
    r"^(?:editor.s note|correction|updated|published|copyright|©|credit|image|photo|file photo|"
    r"read more|related|share|sign up|subscribe|advertisement|all rights reserved)\b",
    re.I,
)
_HEDGE = re.compile(r"\b(?:may|might|could|would|should|perhaps|possibly|if)\b", re.I)
_VERBISH = re.compile(
    r"\b(?:is|are|was|were|be|been|has|have|had|did|does|do|will|said|says|say|shows?|showed|"
    r"rose|fell|increased|decreased|grew|reached|reported|recorded|found|accounted|made|stood|"
    r"remains?|remained|became|declined|dropped|jumped|climbed|matched|added|exceeded|"
    r"represents?|represented|marks?|marked|stands?|led|caused|killed|died|banned|announced|"
    r"confirmed|estimated|launched|opened|closed|won|lost|took|gave|cut|raised|held|kept|"
    r"[a-z]+ed|[a-z]+s|\w+['’](?:s|re|ve|d|ll))\b",
    re.I,
)
_NUMBER = re.compile(
    r"(?<![\w.])(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<scale>%|percent\b|per cent\b|million\b|billion\b|trillion\b|thousand\b|bn\b|m\b))?",
    re.I,
)
_YEAR = re.compile(r"\b(?:1[89]|20|21)\d{2}\b")
_APPROX = re.compile(
    r"\b(?:about|around|almost|nearly|roughly|approximately|some|more than|less than|over|"
    r"under|at least|up to|close to|just over|just under|well above|well below|above|below)\s*$",
    re.I,
)
_SCALES = {
    "%": ("percent", Fraction(1)),
    "percent": ("percent", Fraction(1)),
    "per cent": ("percent", Fraction(1)),
    "thousand": ("count", Fraction(1000)),
    "million": ("count", Fraction(10**6)),
    "m": ("count", Fraction(10**6)),
    "billion": ("count", Fraction(10**9)),
    "bn": ("count", Fraction(10**9)),
    "trillion": ("count", Fraction(10**12)),
}


@dataclass(frozen=True, slots=True)
class Unit:
    """One exact range of an artifact's text."""

    artifact: ArtifactVersion
    start: int
    end: int

    @property
    def text(self) -> str:
        return self.artifact.text[self.start : self.end]


@dataclass(frozen=True, slots=True)
class Quantity:
    kind: str  # "percent", "count" or "number"
    value: Fraction
    approximate: bool
    literal: str


def _light_keep(text: str, meta) -> bool:
    stripped = text.strip()
    if meta.in_chrome_container or meta.in_header:
        return meta.block_tag in {"h1", "h2"} and not meta.in_chrome_container
    if meta.link_density >= 0.5:
        return False
    return not _EDITORIAL.match(stripped)


def passages(run: InvestigationRunResult, artifact: ArtifactVersion) -> list[Unit]:
    """Body passages in reading order. Falls back to a lighter filter when the conservative
    filter would drop most of a page's visible text."""
    structure = run.passage_structure_for(artifact)
    items = [(p, artifact.passage_text(p)) for p in artifact.passages]
    if structure is None:
        kept = [p for p, text in items if not _EDITORIAL.match(text.strip())]
    else:
        kept = [
            p
            for (p, t), m in zip(items, structure, strict=True)
            if keep_passage_conservative_dom(t, m)
        ]
        total = sum(len(t) for _, t in items) or 1
        if sum(p.end - p.start for p in kept) / total < MIN_KEPT_SHARE:
            kept = [p for (p, t), m in zip(items, structure, strict=True) if _light_keep(t, m)]
    return [
        Unit(artifact, p.start, p.end)
        for p in kept
        if MIN_PASSAGE <= p.end - p.start <= MAX_PASSAGE
    ]


def sentences(unit: Unit) -> list[Unit]:
    """Split one passage into sentences without breaking decimals or common abbreviations."""
    text = unit.text
    cuts = []
    for match in _BOUNDARY.finditer(text):
        before = text[: match.start()]
        word = re.search(r"([A-Za-z.]+)$", before)
        token = word.group(1).casefold().rstrip(".") if word else ""
        if token in _ABBREVIATIONS or (len(token) == 1 and token.isalpha()):
            continue
        cuts.append(match.end())
    out = []
    start = 0
    for cut in [*cuts, len(text)]:
        piece = text[start:cut]
        lead = len(piece) - len(piece.lstrip())
        trail = len(piece) - len(piece.rstrip())
        if piece.strip():
            out.append(Unit(unit.artifact, unit.start + start + lead, unit.start + cut - trail))
        start = cut
    return out


def words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(text)]


def quantities(text: str) -> list[Quantity]:
    out = []
    for match in _NUMBER.finditer(text):
        literal = match["value"]
        if _YEAR.fullmatch(literal) and not match["scale"]:
            continue  # years are time anchors, compared separately
        value = Fraction(literal.replace(",", ""))
        scale = (match["scale"] or "").casefold()
        kind, factor = _SCALES.get(scale, ("number", Fraction(1)))
        approximate = bool(_APPROX.search(text[: match.start()]))
        out.append(Quantity(kind, value * factor, approximate, match.group(0).strip()))
    return out


def years(text: str) -> set[str]:
    return set(_YEAR.findall(text))


@dataclass(frozen=True, slots=True)
class ClaimCandidate:
    unit: Unit
    context: Unit | None  # preceding sentence when the claim opens with a reference
    score: float


def checkability(text: str) -> float:
    """Higher for short declarative sentences with figures, dates and named things."""
    stripped = text.strip()
    tokens = words(stripped)
    if not 6 <= len(tokens) <= 70 or stripped.endswith(("?", ":")):
        return 0.0
    if _EDITORIAL.match(stripped) or _FIRST_PERSON.search(stripped):
        return 0.0
    if stripped[:1] in "\"'“‘—–-" or "http" in stripped:
        return 0.0
    if not _VERBISH.search(stripped):
        return 0.0
    score = 1.0
    score += min(len(quantities(stripped)), 3) * 0.8
    score += 0.6 if years(stripped) else 0.0
    score += min(len(re.findall(r"(?<!^)(?<![.!?]\s)\b[A-Z][a-z]+", stripped)), 4) * 0.2
    score -= 0.8 if _HEDGE.search(stripped) else 0.0
    return max(score, 0.0)


def claim_candidates(
    run: InvestigationRunResult, seed: ArtifactVersion, limit: int
) -> list[ClaimCandidate]:
    """Checkable sentences of the reported page, best first, with a context sentence when the
    claim refers back to the one before it."""
    found = []
    seen = set()
    previous: Unit | None = None
    for position, passage in enumerate(passages(run, seed)[:40]):
        for sentence in sentences(passage):
            text = sentence.text
            key = " ".join(words(text))
            score = checkability(text)
            if score > 0 and key not in seen and 20 <= len(text) <= 420:
                seen.add(key)
                context = previous if _ANAPHOR.match(text) and previous is not None else None
                # Prefer the lead: later sentences lose a little.
                found.append(ClaimCandidate(sentence, context, score - position * 0.02))
            previous = sentence
    found.sort(key=lambda c: (-c.score, c.unit.start))
    return found[:limit]


def windows(units: list[Unit]) -> list[Unit]:
    """Evidence windows of one or two consecutive sentences inside a passage."""
    out = []
    for passage in units:
        parts = sentences(passage)
        for i, sentence in enumerate(parts):
            out.append(sentence)
            if i + 1 < len(parts) and parts[i + 1].end - sentence.start <= MAX_WINDOW:
                out.append(Unit(passage.artifact, sentence.start, parts[i + 1].end))
    return out
