"""Read exact saved passages against a bounded question scope."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.acquisition.question_focus import (
    EVENT,
    MONTHS,
    YEAR,
    QueryFocus,
    facets,
    fold,
    market,
    months,
    navigation,
)
from civiscope_api.acquisition.urls import origin_of
from civiscope_api.claim_comparison.semantic.models import Encoder
from civiscope_api.claim_comparison.semantic.pipeline import seed_artifact
from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import ArtifactVersion, EvidenceSpan, InvestigationRunResult
from civiscope_api.contracts.common import ContractModel, Identifier, MethodRef
from civiscope_api.gaps.contracts import RequestId
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

METHOD = MethodRef(name="civiscope-question-findings", version="1")
MAX_ITEMS = 3
MAX_SPAN = 520
MAX_ARTIFACTS = 12
MAX_BLOCKS = 180
MAX_BLOCK_LENGTH = 4_000
MAX_CANDIDATES = 160

Status = Literal["sufficient", "partial", "conflicting", "insufficient"]
QuestionRef = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Reason = Literal[
    "direct_passages",
    "scope_incomplete",
    "incompatible_passages",
    "no_direct_passage",
    "retrieval_unavailable",
]


class QuestionContext(ContractModel):
    question_ref: QuestionRef
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=280)
    ] = Field(repr=False)


class QuestionPassage(ContractModel):
    role: Literal["answer", "context"]
    span: EvidenceSpan


class QuestionFindings(ContractModel):
    contract: Literal["question-findings-1"] = "question-findings-1"
    method: MethodRef = METHOD
    version_record_id: Identifier
    machine_version_id: Identifier
    question_ref: QuestionRef
    status: Status
    reason: Reason
    passages: tuple[QuestionPassage, ...] = Field(max_length=MAX_ITEMS)
    actionable_request_ids: tuple[RequestId, ...] = ()

    @model_validator(mode="after")
    def evidence_matches_status(self):
        answers = sum(passage.role == "answer" for passage in self.passages)
        status = self.status
        if (
            (status == "sufficient" and not answers)
            or (status == "partial" and (answers or not self.passages))
            or (status == "conflicting" and answers < 2)
            or (status == "insufficient" and self.passages)
        ):
            raise ValueError("passages do not match question findings status")
        if self.reason != _REASON[status] and not (
            status == "insufficient" and self.reason == "retrieval_unavailable"
        ):
            raise ValueError("reason does not match question findings status")
        return self


_METADATA = re.compile(
    r"^(?:©|copyright\b|(?:credits?(?: photo)?|photo|image|illustration)\s*[:–-]|"
    r"(?:publish(?:ed)?|publi(?:e|ee)|mis(?:e)? a jour|updated|redaction)\b|"
    r"(?:by|par)\s+[^.!?]{1,80}$|(?:read more|related (?:articles|stories)|lire aussi|a lire aussi|"
    r"dans la meme rubrique|partager|newsletter|abonnez-vous|subscribe)\b|[—–-]\s*[^\n]*@|"
    r"[^\n]{0,80}(?:lun|mar|mercre|jeu|vendre|same|diman)di\s+\d{1,2}\s+\S+\s+\d{4}\s*[-–]\s*\d{1,2}:\d{2})",
)
_SOCIAL = re.compile(r"(?:pic\.twitter\.com|\bt\.co/|^@\w+|\b(?:posted by|publie par)\s+@)")
_BOUNDARY = re.compile(r"[.!?]+[\"'”’»)]*(?=\s+)")
_ABBREVIATIONS = frozenset(
    [
        "m",
        "mme",
        "mlle",
        "dr",
        "pr",
        "prof",
        "st",
        "ste",
        "no",
        "n",
        "env",
        "ex",
        "cf",
        "etc",
        "mr",
        "mrs",
        "ms",
        "vs",
        "inc",
        "ltd",
        "u.s",
        "u.k",
        "fig",
        "approx",
        "jan",
        "feb",
        "sept",
        "oct",
        "nov",
        "dec",
        "fevr",
        "avr",
        "juil",
        "dec",
        "s.a",
        "p.ex",
    ]
)
_NOMINEE = re.compile(
    r"\b(?:nomine\w*|shortlist\w*|finalists?|finalistes?|nommees?|candidats?|"
    r"nominations?|contenders?|favorites?|favoris?|pretendants?|sera(?:ient)? devoile\w*|"
    r"will be announced)\b"
)
_WIN = re.compile(
    r"\b(?:has been (?:named|crowned)|have been (?:named|crowned)|was named|were named|won|wins|"
    r"a ete (?:designe\w*|couronne\w*|sacre\w*|elu\w*)|a (?:remporte|gagne|decroche)|"
    r"remporte|decroche|is (?:the winner|crowned))\b"
)
_WINNER_ROW = re.compile(r"^(?:le |la |the )?(?:gagnant[e]?|winner|laureat[e]?)\s*[:–-]\s*(.+)$")
_AWARD_LABEL = re.compile(r"\b(?:of the year|de l'annee|meilleur\w*|award|trophee|prix)\b")
_OTHER_AWARD = {"national", "team", "coach", "player", "goalkeeper", "referee"}
_NO_RESULT = re.compile(
    r"\b(?:might|could|would|may|expected to|devrait|pourrait|pressenti|"
    r"ne\b.{0,40}\bpas|n'\w+\b.{0,40}\bpas|did not|didn't|has not|had not|never)\b"
)
_EVENT_NAME = re.compile(
    r"\b(?:[A-ZÀ-Þ][\wÀ-ÿ’-]+\s+){1,3}(?:Awards|Cup|Prize|Championships)\b|\b(?:Prix|Coupe)\s+[A-ZÀ-Þ][\wÀ-ÿ’-]+\b"
)
_FOCUS_ENTITY = re.compile(
    r"\b(?:[A-Z]{2,}(?:\s+[A-Z]{2,})+|[A-ZÀ-Þ][a-zà-ÿ]+(?:[- ][A-ZÀ-Þ][a-zà-ÿ]+)+|"
    r"[A-ZÀ-Þ][a-zà-ÿ]{2,})\b"
)
_QUESTION_WORDS = frozenset(
    [
        "who",
        "what",
        "when",
        "where",
        "how",
        "did",
        "does",
        "was",
        "were",
        "is",
        "l",
        "le",
        "la",
        "les",
        "ou",
        "qui",
        "quand",
        "quel",
        "quelle",
        "combien",
        "en",
        "from",
        "in",
        "of",
        "the",
        "at",
        "aux",
        "au",
        "est",
        "united",
        "states",
        "consumer",
        "price",
        "index",
        "cpi",
        "ipc",
        "u.s",
        "us",
        "caf",
        "awards",
        "cup",
        "prix",
    ]
)
_PROPER_NAME = re.compile(r"^([A-ZÀ-Þ][\w’-]+(?:[ -][A-ZÀ-Þ][\w’-]+){1,3})\b")
_BASELINE_RANGE = re.compile(r"\b(?:18|19|20)\d{2}\s*[–-]\s*(?:18|19|20)\d{2}\b")
_DAY = re.compile(r"\b\d{1,2}(?:er|st|nd|rd|th)?\s+\w+|\b\w+\s+\d{1,2}(?:st|nd|rd|th)?\b")
_METRIC_NUMBER = re.compile(
    r"(?<!\w)([+−-]?(?:\d{1,3}(?:[ \u00a0\u202f,.]\d{3})+(?:[,.]\d+)?|\d+(?:[,.]\d+)?))"
    r"\s*(%|pour cent\b|percent\b|per cent\b|°\s*[cf]\b)",
    re.I,
)
_INDEX_COMPONENT = re.compile(
    r"\b(?:gasoline|grocery|groceries|shelter|energy|food|fuel|essence|carburant\w*|"
    r"logement\w*|aliment\w*|energie)\b"
)
_MEASURE = re.compile(
    r"\b(?:increas\w*|rose|rise|fell|declin\w*|decreas\w*|stood at|was|up|down|"
    r"augment\w*|progress\w*|baisse\w*|recul\w*|diminu\w*|atteint|est etabli\w*|depasse\w*)\b"
)
_EXPECTED = re.compile(
    r"\b(?:forecast\w*|expect\w*|project\w*|prevoy\w*|previs\w*|attendu\w*|devrait)\b"
)
_ACTUAL = re.compile(
    r"\b(?:lifted off|was launched|a decolle|a ete lance|reopened|was reopened|"
    r"a (?:ete )?rouvert\w*)\b"
)
_LOCATION = re.compile(r"\b(?:from|depuis|de la base|de l'aeroport|a partir de)\s+\w+")
_QUALIFIERS = {"core", "headline", "monthly", "annual", "adjusted", "unadjusted"}
_REASON: dict[Status, Reason] = {
    "sufficient": "direct_passages",
    "partial": "scope_incomplete",
    "conflicting": "incompatible_passages",
    "insufficient": "no_direct_passage",
}


def metadata(text: str) -> bool:
    normalized = fold(text.strip())
    return bool(_METADATA.search(normalized) or _SOCIAL.search(normalized))


def sentences(unit: Unit) -> Iterable[Unit]:
    """Split on sentence punctuation while retaining exact Unicode offsets."""
    start = 0
    original = unit.text
    for boundary in [*_BOUNDARY.finditer(original), None]:
        end = boundary.end() if boundary else len(original)
        if boundary:
            before = original[: boundary.start()]
            word = re.search(r"([\w.]+)$", before)
            if word and (fold(word[0]) in _ABBREVIATIONS or len(word[0]) == 1):
                continue
            after = original[end:].lstrip(" \t\n\r«“\"'(")
            if not after or not (after[0].isupper() or after[0].isdigit()):
                continue
        text = original[start:end]
        if text.strip():
            left = len(text) - len(text.lstrip())
            right = len(text.rstrip())
            yield Unit(unit.artifact, unit.start + start + left, unit.start + start + right)
        start = end


def normalize_amount(number: str, language: str) -> Decimal | None:
    raw = re.sub(r"\s", "", number).replace("−", "-")
    french = language.casefold().startswith("fr")
    if french:
        raw = raw.replace(".", "").replace(",", ".") if "," in raw else raw
    elif re.fullmatch(r"[+-]?\d+,\d{1,2}", raw):
        # A missing language declaration does not turn a decimal into a thousands separator.
        raw = raw.replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def _named_topics(question: str, seed: ArtifactVersion) -> tuple[str, ...]:
    names = [fold(m[0]) for m in _FOCUS_ENTITY.finditer(question)]
    possible = tuple(dict.fromkeys(n for n in names if n not in _QUESTION_WORDS and not facets(n)))
    seed_text = fold(f"{seed.title or ''} {seed.text[:2300]}")
    return tuple(name for name in possible if name in seed_text) or possible


def _event(text: str) -> str:
    match = EVENT.search(text) or _EVENT_NAME.search(text)
    return _event_key(match[0]) if match else ""


def _event_key(text: str) -> str:
    return re.sub(r"\bawards\b", "award", fold(text))


@dataclass(frozen=True, slots=True)
class Scope:
    focus: QueryFocus
    kind: str
    years: frozenset[str]
    months: frozenset[int]
    event: str
    names: tuple[str, ...]
    seed: ArtifactVersion
    markets: frozenset[str]

    @classmethod
    def from_question(cls, question: str, seed: ArtifactVersion) -> "Scope":
        focus = QueryFocus.from_question(question).for_seed(seed)
        cues = focus.cues
        title = seed.title or ""
        seed_context = f"{title} {seed.text[:850]}"
        event = _event(question) or _event(seed_context)
        if "winner" in cues and event:
            kind = "award"
        elif cues & {"cpi", "temperature"} and cues & {
            "amount",
            "monthly",
            "annual",
            "headline",
            "core",
        }:
            kind = "measure"
        elif cues & {"launch", "reopen"} and cues & {"place", "time"}:
            kind = "event"
        else:
            kind = "unknown"
        years = set(YEAR.findall(_BASELINE_RANGE.sub("", question)))
        if not years and kind in {"award", "measure"}:
            public_years = YEAR.findall(title) or YEAR.findall(seed_context)
            if public_years:
                years.add(public_years[0])
            elif seed.declared_published_at and seed.declared_published_at.parsed:
                years.add(str(seed.declared_published_at.parsed.year))
        names = _named_topics(question, seed) if kind == "event" else ()
        markets = market(question) if kind == "measure" and "cpi" in cues else frozenset()
        return cls(focus, kind, frozenset(years), months(question), event, names, seed, markets)


@dataclass(frozen=True, slots=True)
class Match:
    unit: Unit
    value: str | None
    direct: bool


def _blocks(run: InvestigationRunResult, art: ArtifactVersion) -> list[Unit]:
    structure = run.passage_structure_for(art)
    units = []
    for i, block in enumerate(art.passages[:MAX_BLOCKS]):
        if block.end - block.start > MAX_BLOCK_LENGTH:
            continue
        unit = Unit(art, block.start, block.end)
        if not unit.text.strip() or metadata(unit.text):
            continue
        if structure is not None and not keep_passage_conservative_dom(unit.text, structure[i]):
            continue
        units.append(unit)
    return units


def _award_axis(text: str, scope: Scope) -> bool:
    requested = scope.focus.cues
    found = facets(text)
    gender = requested & {"men", "women"}
    if ("youth" in requested) != ("youth" in found):
        return False
    if len(gender) != 1 or found & {"men", "women"} != gender:
        return False
    if "club" in requested:
        return "club" in found and not found & {
            "national",
            "coach",
            "player",
            "goalkeeper",
            "referee",
        }
    axes = requested & _OTHER_AWARD
    return (
        bool(axes)
        and axes <= found
        and not ((found & (_OTHER_AWARD - axes)) - ({"team"} if "national" in axes else set()))
    )


def _winner(
    unit: Unit, scope: Scope, next_block: Unit | None, previous_sentence: Unit | None
) -> Match | None:
    normalized = fold(unit.text)
    if not _award_axis(unit.text, scope) or not _AWARD_LABEL.search(normalized):
        return None
    if _NOMINEE.search(normalized) or _NO_RESULT.search(normalized):
        return Match(unit, None, False)
    if (
        next_block
        and next_block.end - unit.start <= MAX_SPAN
        and _WINNER_ROW.match(fold(next_block.text))
    ) and not unit.artifact.text[unit.end : next_block.start].strip():
        value = _WINNER_ROW.match(fold(next_block.text))[1]
        return Match(Unit(unit.artifact, unit.start, next_block.end), _winner_name(value), True)
    label = re.match(r"^(.{12,130}?)\s*[:–-]\s*(.{3,100})$", normalized)
    if label and _award_axis(label[1], scope):
        value = _winner_name(label[2])
        ambiguous = (
            r"\b(?:could|contenders?|pretendants?|poll|will|who|prediction|guide|"
            r"retour|qui|remport\w*)\b"
        )
        if value and not (_NOMINEE.search(value) or re.search(ambiguous, value)):
            return Match(unit, value, True)
    if win := _WIN.search(normalized):
        before = normalized[: win.start()].strip()
        if before.startswith(("le club ", "the club ", "it", "ils", "elle")):
            if previous_sentence and (named := _PROPER_NAME.match(previous_sentence.text)):
                between = unit.artifact.text[previous_sentence.end : unit.start]
                if not between.strip() and unit.end - previous_sentence.start <= MAX_SPAN:
                    return Match(
                        Unit(unit.artifact, previous_sentence.start, unit.end), fold(named[1]), True
                    )
            return Match(unit, None, False)
        if not before:
            return Match(unit, None, False)
        value = _winner_name(before)
        if (
            value
            and len(value.split()) <= 7
            and not re.search(r"\b(?:manager|coach|claimed|said|according|dit|declare)\b", value)
        ):
            return Match(unit, value, True)
    return Match(unit, None, False)


def _winner_name(text: str) -> str:
    return re.sub(r"^(?:the |l'|la |le )", "", text.split("(", 1)[0].strip(" .:'’–-"))


def _temporal(unit: Unit, scope: Scope) -> bool:
    art = unit.artifact
    title = art.title or ""
    local_years = set(YEAR.findall(_BASELINE_RANGE.sub("", unit.text)))
    title_years = set(YEAR.findall(_BASELINE_RANGE.sub("", title)))
    if scope.years and not scope.years <= (local_years or title_years):
        declared = art.declared_published_at
        if (
            local_years
            or title_years
            or not (declared and declared.parsed and scope.years == {str(declared.parsed.year)})
        ):
            return False
    if scope.kind == "measure":
        # The rate reader scopes month mentions to the amount, excluding release dates.
        return True
    local_months = months(unit.text)
    return not scope.months or scope.months <= (local_months or months(title))


_MONTH_NAMES = {word: i for i, group in enumerate(MONTHS) for word in group}
_MONTH_TEXT = "|".join(_MONTH_NAMES)
_MONTH_TOKEN = re.compile(r"\b(" + _MONTH_TEXT + r")\b")
_RATE_MONTH = re.compile(r"\b(?:in|for|en|pour)\s+(" + _MONTH_TEXT + r")\b")


def _rate_month(unit: Unit, before: str, after: str, wanted: frozenset[int]) -> bool:
    if not wanted:
        return True
    if directly_after := _RATE_MONTH.search(after):
        return wanted == {_MONTH_NAMES[directly_after[1]]}
    before = re.sub(
        r"^.{0,80}\b(?:release|report|publication|communique)\s+"
        r"(?:shows?|states?|indique|montre|precise)\b",
        "",
        before,
    )
    nearby = _MONTH_TOKEN.findall(before)
    if nearby:
        return wanted == {_MONTH_NAMES[nearby[-1]]}
    return wanted == months(unit.artifact.title or "")


def _measure(unit: Unit, scoped: Unit, scope: Scope) -> Match | None:
    asked = scope.focus.cues
    found = facets(unit.text)
    if not asked & found & {"cpi", "temperature"} or unit.text.rstrip().endswith("?"):
        return None
    if scope.markets:
        here = market(unit.text)
        source = market(f"{unit.artifact.title or ''} {unit.artifact.text[:600]}")
        host = urlsplit(unit.artifact.source_url).hostname or ""
        if not source and host.endswith((".gc.ca", ".canada.ca")):
            source = {"canada"}
        if not scope.markets <= (here or source):
            return None
    match = _METRIC_NUMBER.search(unit.text)
    if not match:
        return None
    before = fold(unit.text[: match.start()])
    after = fold(unit.text[match.end() :])
    if _EXPECTED.search(before) or _NO_RESULT.search(before) or not _MEASURE.search(before):
        return None
    # Bound scope to this amount, ahead of any comparison, forecast or secondary figure.
    tail = re.split(
        r"[,;]\s*(?:but|however|following|after|when|while|down|up from|"
        r"compared|mais|contre|en baisse)|"
        r"\b(?:and core|et l'indice de base|et l'ipc de base)\b|"
        r"\b(?:forecast|expected|previous|attendu|previs\w*|comparativement)\b",
        after,
    )[0]
    if not _rate_month(unit, before, tail, scope.months):
        return None
    if "cpi" in asked and re.match(r"^\s+(?:above|below|au-dessus|en dessous)", tail):
        return None
    local = facets(f"{before} {tail}")
    if "cpi" in asked and "core" not in asked and _INDEX_COMPONENT.search(before):
        return None
    required = (asked & _QUALIFIERS) - {"headline"}
    if "core" in local and "core" not in asked:
        return None
    if any(
        (opposite & required and (opposite - required) & local)
        for opposite in ({"monthly", "annual"}, {"adjusted", "unadjusted"})
    ):
        return None
    context = scoped.artifact.text[scoped.start : unit.start]
    context_cues = facets(context)
    if not required <= local:
        # The previous sentence can supply the cadence when it discusses the same series.
        if not required <= local | (context_cues & {"monthly", "annual"}):
            return Match(unit, None, False)
        if "core" in context_cues or not context_cues & {"cpi", "headline"}:
            return Match(unit, None, False)
    if "temperature" in asked and not re.search(
        r"(?:1850[–-]1900|pre.?industrial|preindustriel)", fold(unit.text)
    ):
        return Match(unit, None, False)
    value = normalize_amount(match[1], unit.artifact.language or scope.focus.language)
    if value is not None and re.search(
        r"\b(?:fell|down|declined|decreased|baisse\w*|recul\w*|diminu\w*)\b", before
    ):
        value = -abs(value)
    if value is None or "forecast" in asked:
        return Match(unit, None, False)
    unit_key = fold(match[2]).replace(" ", "") if "°" in match[2] else "%"
    return Match(unit if required <= local else scoped, f"{value.normalize()}{unit_key}", True)


def _event_fact(unit: Unit, scope: Scope) -> Match | None:
    normalized = fold(unit.text)
    cues = scope.focus.cues
    if not scope.names or not any(name in normalized for name in scope.names):
        return None
    if (
        _NO_RESULT.search(normalized)
        or not _ACTUAL.search(normalized)
        or not facets(unit.text) & cues & {"launch", "reopen"}
    ):
        return None
    has_date = bool(months(unit.text) and _DAY.search(normalized))
    if ("place" in cues and not _LOCATION.search(normalized)) or ("time" in cues and not has_date):
        return Match(unit, None, False)
    return Match(unit, None, True)


def _matches(
    run: InvestigationRunResult, scope: Scope, artifacts: tuple[ArtifactVersion, ...]
) -> list[Match]:
    selected = []
    seen: set[tuple[str, str]] = set()
    for art in artifacts[:MAX_ARTIFACTS]:
        if navigation(art.source_url):
            continue
        if scope.kind == "award" and scope.event not in _event_key(
            f"{art.title or ''} {art.text[:600]}"
        ):
            continue
        blocks = _blocks(run, art)
        for i, block in enumerate(blocks):
            after = blocks[i + 1] if i + 1 < len(blocks) else None
            before = blocks[i - 1] if i > 0 else None
            previous_sentence = None
            for unit in sentences(block):
                preceding = previous_sentence
                previous_sentence = unit
                if not 19 <= len(unit.text) <= MAX_SPAN or metadata(unit.text):
                    continue
                if not _temporal(unit, scope):
                    continue
                if scope.kind == "award":
                    match = (
                        _winner(unit, scope, after, preceding)
                        if art.version_id != scope.seed.version_id or _event(unit.text)
                        else None
                    )
                elif scope.kind == "measure":
                    match = _measure(unit, unit, scope)
                    before = preceding or before
                    if (
                        (not match or not match.direct)
                        and before
                        and unit.end - before.start <= MAX_SPAN
                    ) and not art.text[before.end : unit.start].strip():
                        match = _measure(unit, Unit(art, before.start, unit.end), scope) or match
                else:
                    match = _event_fact(unit, scope) if scope.kind == "event" else None
                if match is None or not match.unit.text.strip():
                    continue
                key = (art.version_id, fold(match.unit.text))
                if key not in seen:
                    seen.add(key)
                    selected.append(match)
            if len(selected) >= MAX_CANDIDATES:
                return selected[:MAX_CANDIDATES]
    return selected


def _incompatible(first: Match, second: Match) -> bool:
    if not first.value or not second.value or first.value == second.value:
        return False
    if first.unit.artifact.artifact_id == second.unit.artifact.artifact_id:
        return False
    if first.value.endswith(("%", "°c", "°f")):
        return (
            first.value[-2:] == second.value[-2:]
            if "°" in first.value
            else second.value.endswith("%")
        )
    a, b = first.value.split(), second.value.split()
    initials_a = "".join(word[0] for word in a)
    initials_b = "".join(word[0] for word in b)
    return not (set(a) & set(b) or initials_a == "".join(b) or initials_b == "".join(a))


def rank_question(
    run: InvestigationRunResult,
    artifacts: tuple[ArtifactVersion, ...],
    question: str,
    encoder: Encoder | None,
    deadline: float,
) -> tuple[Status, Reason, tuple[QuestionPassage, ...]]:
    if encoder is None or monotonic() >= deadline:
        return "insufficient", "retrieval_unavailable", ()
    seed = seed_artifact(run, artifacts)
    if seed is None:
        return "insufficient", "no_direct_passage", ()
    scope = Scope.from_question(question, seed)
    matches = _matches(run, scope, artifacts)
    if not matches:
        return "insufficient", "no_direct_passage", ()
    if monotonic() >= deadline:
        return "insufficient", "retrieval_unavailable", ()
    query = encoder.embed([f"query: {question} {scope.event}"])[0]
    ranked = []
    for begin in range(0, len(matches), 16):
        if monotonic() >= deadline:
            return "insufficient", "retrieval_unavailable", ()
        batch = matches[begin : begin + 16]
        scores = encoder.embed([f"passage: {item.unit.text}" for item in batch]) @ query
        ranked.extend(zip(scores, batch, strict=True))
    if monotonic() >= deadline:
        return "insufficient", "retrieval_unavailable", ()
    organizer = scope.event.split(" ", 1)[0] if scope.kind == "award" else ""

    def rank(row):
        score, match = row
        host = urlsplit(match.unit.artifact.source_url).hostname or ""
        # Prefer an organizer-shaped domain after checking the passage scope. This is
        # a ranking hint, with no identity or independence claim attached.
        organizer_match = (
            len(organizer) >= 3 and organizer in host.removeprefix("www.").split(".")[0]
        )
        return not organizer_match, -score

    ordered = [match for _, match in sorted(ranked, key=rank)]
    direct = [match for match in ordered if match.direct]
    conflict = next(
        (
            (first, other)
            for i, first in enumerate(direct)
            for other in direct[i + 1 :]
            if _incompatible(first, other)
        ),
        None,
    )
    if conflict:
        status, chosen = "conflicting", list(conflict)
    elif direct:
        status, chosen = "sufficient", direct
    else:
        status, chosen = "partial", ordered
    passages = []
    shown: set[str] = set()
    sources: set[str] = set()
    for match in chosen:
        unit = match.unit
        key = fold(unit.text)
        source = origin_of(unit.artifact.source_url)
        if key in shown or (not conflict and source in sources):
            continue
        span = unit.artifact.span(unit.start, unit.end)
        passages.append(QuestionPassage(role="answer" if match.direct else "context", span=span))
        shown.add(key)
        sources.add(source)
        if len(passages) >= MAX_ITEMS:
            break
    return status, _REASON[status], tuple(passages)
