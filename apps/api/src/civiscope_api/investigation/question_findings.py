"""Retrieve exact saved passages for a citizen question."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import Annotated, Literal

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
    question_terms,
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
    r"\b(?:[A-Z]{2,}(?:\s+[A-Z]{2,})+|[A-ZÀ-Þ][a-zà-ÿ]*[ -]\d+|"
    r"[A-ZÀ-Þ][a-zà-ÿ]+(?:[- ][A-ZÀ-Þ][a-zà-ÿ]+)+|"
    r"[A-ZÀ-Þ][a-zà-ÿ]{2,})\b"
)
_QUESTION_WORDS = frozenset(
    [
        "who",
        "what",
        "when",
        "where",
        "how",
        "de",
        "en",
        "quel",
        "quelle",
        "did",
        "does",
        "was",
        "were",
        "which",
        "can",
        "est-ce",
        "dans",
        "is",
        "l",
        "le",
        "la",
        "les",
        "ou",
        "qui",
        "quand",
        "combien",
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
_PREINDUSTRIAL = re.compile(r"\b(?:pre[- ]?industri\w*|1850\s*[-–—]\s*1900)\b")
_YEAR_RANGE = re.compile(
    r"\b(?:18|19|20)\d{2}\s*(?:[-–—/]\s*|(?:to|a|et|and)\s+)"
    r"(?:\d{2}|(?:18|19|20)\d{2})\b"
)
_GLOBAL = re.compile(r"\b(?:global\w*|worldwide|mondial\w*|(?:du|the) globe|earth.s surface)\b")
_MULTIYEAR = re.compile(
    r"\b(?:long[- ]term|multi[- ]?year|rolling average|a long terme|pluriannuel\w*|"
    r"moyenne glissante|(?:as )?assessed in|evalu\w* en)\b"
)
_TEMPERATURE_QUESTION_WORDS = re.compile(
    r"\b(?:a|above|an|average|by|combien|d|de|did|du|earth|en|est|exceed(?:ed)?|far|from|"
    r"global\w*|globe|how|in|la|le|les|level|moyenn?e?|mondial\w*|of|point|preindustrial|s|"
    r"surface|t|temperatur\w*|the|to|values|valeurs|warmer|was|were|ecart|niveau|"
    r"elle|depasse\w*|par|rapport|sur)\b"
)
_AWARD_REFERENCE = re.compile(
    r"(?:\b(?:whether|wether|did|does|est-ce que|l'equipe|the team)\b)"
    r"(?:[ '–-]*(?:whether|wether|did|does|the|le|la|l'equipe|equipe|team|men|women|"
    r"masculin\w*|feminin\w*|male|female|a|t|elle|il|win|won|gagn\w*|remport\w*))*[ ?.!]*"
)
_QUESTION_ALIASES = {
    word: group[0]
    for group in (
        ("approve", "approved", "approval", "approuve", "approuvee", "approbation"),
        ("build", "built", "construction", "construit", "construite"),
        ("close", "closed", "closure", "ferme", "fermee", "fermeture"),
        ("publish", "published", "publiant", "publie", "publiee", "publication"),
        ("cost", "cout", "coute", "coutait"),
        ("price", "prices", "prix"),
        ("company", "compagnie", "entreprise", "societe"),
        ("council", "conseil"),
        ("school", "ecole"),
        ("bridge", "pont"),
        ("engineer", "ingenieur"),
        ("open", "opened", "opening", "ouvre", "ouvert", "ouverte", "ouverture"),
    )
    for word in group
}
_EVENT_QUALIFIERS = tuple(
    re.compile(r"\b(?:" + group + r")\b")
    for group in (
        r"first|premier\w*|1st|1er",
        r"second|deuxieme|2nd|2e",
        r"inaugural\w*|maiden",
        r"commercial\w*",
        r"gallery|galerie",
        r"museum|musee",
        r"to the public|to visitors|au public|aux visiteurs",
    )
)
_DAY = re.compile(r"\b\d{1,2}(?:er|st|nd|rd|th)?\s+\w+|\b\w+\s+\d{1,2}(?:st|nd|rd|th)?\b")
_METRIC_NUMBER = re.compile(
    r"(?<!\w)([+−-]?(?:\d{1,3}(?:[ \u00a0\u202f,.]\d{3})+(?:[,.]\d+)?|\d+(?:[,.]\d+)?))"
    r"\s*(%|pour cent\b|percent\b|per cent\b|°\s*[cf]\b)",
    re.I,
)
_INDEX_COMPONENT = re.compile(
    r"\b(?:gasoline|grocery|groceries|shelter|energ\w*|food|fuel|essence|carburant\w*|"
    r"logement\w*|aliment\w*|hicp|ipch|cpih|harmoni[sz]\w*|housing|services|transport)\b"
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


def award_nomination(text: str) -> bool:
    return bool(_NOMINEE.search(fold(text)))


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


def _named_topics(question: str) -> tuple[str, ...]:
    names = (fold(match[0]) for match in _FOCUS_ENTITY.finditer(question))
    return tuple(
        dict.fromkeys(name for name in names if name not in _QUESTION_WORDS and not facets(name))
    )


def _contains(text: str, name: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text))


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
    markets: frozenset[str]
    qualifiers: tuple[re.Pattern, ...]

    @classmethod
    def from_question(cls, question: str, seed: ArtifactVersion) -> "Scope":
        focus = QueryFocus.from_question(question)
        cues = focus.cues
        normalized = fold(question)
        event = _event(question)
        years = set(YEAR.findall(_PREINDUSTRIAL.sub("", normalized)))
        if not event and _AWARD_REFERENCE.fullmatch(normalized):
            # A reference such as "the men's team" can point to the seed's award.
            # An explicit question about a different subject cannot.
            title = seed.title or ""
            event = _event(f"{title} {seed.text[:850]}")
            if event:
                focus = focus.for_seed(seed)
                years.update(YEAR.findall(title))
        kind = "unknown"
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
        names = _named_topics(question) if kind == "event" else ()
        markets = market(question) if kind == "measure" and "cpi" in cues else frozenset()
        qualifiers = tuple(pattern for pattern in _EVENT_QUALIFIERS if pattern.search(normalized))
        return cls(
            focus, kind, frozenset(years), months(question), event, names, markets, qualifiers
        )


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


def _award_passage(
    unit: Unit, scope: Scope, next_block: Unit | None, previous_sentence: Unit | None
) -> Unit | None:
    normalized = fold(unit.text)
    if not _award_axis(unit.text, scope) or not _AWARD_LABEL.search(normalized):
        return None
    local_event = _event(unit.text)
    if local_event and local_event != scope.event:
        return None
    if _NOMINEE.search(normalized) or _NO_RESULT.search(normalized):
        return unit
    if (
        next_block
        and not metadata(next_block.text)
        and next_block.end - unit.start <= MAX_SPAN
        and _WINNER_ROW.match(fold(next_block.text))
        and not unit.artifact.text[unit.end : next_block.start].strip()
    ):
        return Unit(unit.artifact, unit.start, next_block.end)
    if win := _WIN.search(normalized):
        before = normalized[: win.start()].strip()
        if (
            before.startswith(("le club ", "the club ", "it ", "ils ", "elle "))
            and previous_sentence
            and _PROPER_NAME.match(previous_sentence.text)
            and not unit.artifact.text[previous_sentence.end : unit.start].strip()
            and unit.end - previous_sentence.start <= MAX_SPAN
        ):
            return Unit(unit.artifact, previous_sentence.start, unit.end)
        return unit
    if re.match(r"^.{12,130}?\s*[:–-]\s*[^?]{3,100}$", normalized):
        return unit
    return None


def _temporal(unit: Unit, scope: Scope) -> bool:
    title = unit.artifact.title or ""
    local_years = set(YEAR.findall(_PREINDUSTRIAL.sub("", fold(unit.text))))
    title_years = set(YEAR.findall(_PREINDUSTRIAL.sub("", fold(title))))
    if scope.kind == "measure":
        return "temperature" in scope.focus.cues or (local_years or title_years) == scope.years
    if scope.years and not scope.years <= (local_years or title_years):
        return False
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


def _measure_passage(unit: Unit, scope: Scope) -> bool:
    asked = scope.focus.cues
    found = facets(unit.text)
    normalized = fold(unit.text)
    if not asked & found & {"cpi", "temperature"} or unit.text.rstrip().endswith("?"):
        return False
    if len(scope.years) != 1 or _YEAR_RANGE.search(_PREINDUSTRIAL.sub("", normalized)):
        return False
    match = _METRIC_NUMBER.search(unit.text)
    if not match:
        return False
    before = fold(unit.text[: match.start()])
    after = fold(unit.text[match.end() :])
    if _EXPECTED.search(before) or _NO_RESULT.search(before) or not _MEASURE.search(before):
        return False
    if normalize_amount(match[1], unit.artifact.language or scope.focus.language) is None:
        return False
    # Inspect the clause around this amount, ahead of any secondary figure.
    tail = re.split(
        r"[,;]\s*(?:but|however|following|after|when|while|down|up from|"
        r"compared|mais|contre|en baisse)|"
        r"\b(?:and core|et l'indice de base|et l'ipc de base)\b|"
        r"\b(?:forecast|expected|previous|attendu|previs\w*|comparativement)\b",
        after,
    )[0]
    local = f"{before} {tail}"
    if (
        not scope.months
        or not _rate_month(unit, before, tail, scope.months)
        or _INDEX_COMPONENT.search(before)
        or re.match(r"^\s+(?:above|below|au-dessus|en dessous)", tail)
    ):
        return False
    here = market(unit.text[: match.start()])
    if here != scope.markets:
        return False
    local_cues = facets(local)
    if (asked & _QUALIFIERS) - {"headline"} - local_cues:
        return False
    if local_cues & ({"adjusted", "unadjusted"} - asked) and asked & {"adjusted", "unadjusted"}:
        return False
    return ("core" in local_cues) == ("core" in asked)


def _temperature_passage(unit: Unit, scope: Scope) -> Unit | None:
    match = _METRIC_NUMBER.search(unit.text)
    if not match or not match[2].startswith("°") or len(scope.years) != 1:
        return None
    comparison = re.search(
        r"[,;]\s*(?:after|following|compared|après|contre|comparativement)\b",
        unit.text[match.end() :],
        flags=re.I,
    )
    end = match.end() + comparison.start() if comparison else len(unit.text)
    normalized = fold(unit.text[:end])
    scope_text = _PREINDUSTRIAL.sub("", normalized)
    if (
        not _GLOBAL.search(normalized)
        or not _PREINDUSTRIAL.search(normalized)
        or _EXPECTED.search(normalized)
        or _NO_RESULT.search(normalized)
        or _YEAR_RANGE.search(scope_text)
        or _MULTIYEAR.search(scope_text)
    ):
        return None
    years = set(YEAR.findall(scope_text))
    if not years:
        # Some reports give the year in the headline and repeat the same estimate
        # in the body. Require the number as well as the reference period there.
        title = unit.artifact.title or ""
        title_measure = _METRIC_NUMBER.search(title)
        language = unit.artifact.language or scope.focus.language
        if (
            not title_measure
            or fold(title_measure[2]) != fold(match[2])
            or normalize_amount(title_measure[1], language) != normalize_amount(match[1], language)
            or not _PREINDUSTRIAL.search(fold(title))
            or _YEAR_RANGE.search(_PREINDUSTRIAL.sub("", fold(title)))
            or _MULTIYEAR.search(fold(title))
        ):
            return None
        years = set(YEAR.findall(_PREINDUSTRIAL.sub("", fold(title))))
    if years != scope.years:
        return None
    return Unit(unit.artifact, unit.start, unit.start + end)


def _literal_terms(text: str) -> frozenset[str]:
    terms = question_terms(text)
    components = {
        piece for term in terms for piece in term.split("-") if piece in _QUESTION_ALIASES
    }
    return frozenset(_QUESTION_ALIASES.get(term, term) for term in terms | components)


def _event_passage(unit: Unit, scope: Scope) -> bool:
    normalized = fold(unit.text)
    cues = scope.focus.cues
    if not scope.names or not all(_contains(normalized, name) for name in scope.names):
        return False
    if (
        _NO_RESULT.search(normalized)
        or not _ACTUAL.search(normalized)
        or not facets(unit.text) & cues & {"launch", "reopen"}
        or not all(pattern.search(normalized) for pattern in scope.qualifiers)
    ):
        return False
    if "place" in cues and not _LOCATION.search(normalized):
        return False
    return "time" not in cues or bool(months(unit.text) and _DAY.search(normalized))


def _candidates(
    run: InvestigationRunResult,
    scope: Scope,
    artifacts: tuple[ArtifactVersion, ...],
    literal_terms: frozenset[str],
) -> list[Unit]:
    selected = []
    seen: set[tuple[str, str]] = set()
    for art in artifacts[:MAX_ARTIFACTS]:
        if navigation(art.source_url):
            continue
        if scope.kind == "award" and not _contains(
            _event_key(f"{art.title or ''} {art.text[:600]}"), scope.event
        ):
            continue
        blocks = _blocks(run, art)
        for i, block in enumerate(blocks):
            after = blocks[i + 1] if i + 1 < len(blocks) else None
            previous_sentence = None
            for unit in sentences(block):
                preceding = previous_sentence
                previous_sentence = unit
                if not 19 <= len(unit.text) <= MAX_SPAN or metadata(unit.text):
                    continue
                if not _temporal(unit, scope):
                    continue
                if scope.kind == "award":
                    lead = _award_passage(unit, scope, after, preceding)
                elif scope.kind == "measure":
                    if "temperature" in scope.focus.cues:
                        lead = _temperature_passage(unit, scope)
                    else:
                        lead = unit if _measure_passage(unit, scope) else None
                elif scope.kind == "event":
                    lead = unit if _event_passage(unit, scope) else None
                else:
                    # For other topics every explicit term must occur in the same quote.
                    lead = (
                        unit
                        if not unit.text.endswith("?")
                        and literal_terms <= _literal_terms(unit.text)
                        else None
                    )
                if lead is None:
                    continue
                key = (art.version_id, fold(lead.text))
                if key not in seen:
                    seen.add(key)
                    selected.append(lead)
                    if len(selected) == MAX_CANDIDATES:
                        return selected
    return selected


def retrieve_question_passages(
    run: InvestigationRunResult,
    artifacts: tuple[ArtifactVersion, ...],
    question: str,
    encoder: Encoder | None,
    deadline: float,
) -> tuple[EvidenceSpan, ...] | None:
    """Rank saved passages for reading. None means retrieval was unavailable."""
    if encoder is None or monotonic() >= deadline:
        return None
    seed = seed_artifact(run, artifacts)
    if seed is None:
        return ()
    scope = Scope.from_question(question, seed)
    literal_terms = frozenset()
    if scope.kind == "unknown":
        literal_terms = _literal_terms(question)
        if sum(any(char.isalpha() for char in term) for term in literal_terms) < 2:
            return ()
    if scope.kind == "measure":
        asked = scope.focus.cues
        if "forecast" in asked or _INDEX_COMPONENT.search(fold(question)):
            return ()
        if "cpi" in asked and len(scope.markets) != 1:
            return ()
        if "temperature" in asked:
            normalized = fold(question)
            if not _PREINDUSTRIAL.search(normalized):
                return ()
            scope_words = _TEMPERATURE_QUESTION_WORDS.sub("", _PREINDUSTRIAL.sub("", normalized))
            if re.search(r"[^\W\d_]", scope_words):
                return ()
    candidates = _candidates(run, scope, artifacts, literal_terms)
    if monotonic() >= deadline:
        return None
    if not candidates:
        return ()
    query = encoder.embed([f"query: {question} {scope.event}"])[0]
    ranked = []
    for begin in range(0, len(candidates), 16):
        if monotonic() >= deadline:
            return None
        batch = candidates[begin : begin + 16]
        scores = encoder.embed([f"passage: {unit.text}" for unit in batch]) @ query
        ranked.extend(zip(scores, batch, strict=True))
    if monotonic() >= deadline:
        return None

    passages = []
    shown: set[str] = set()
    sources: set[str] = set()
    for _, unit in sorted(ranked, key=lambda row: -row[0]):
        key = fold(unit.text)
        source = origin_of(unit.artifact.source_url)
        if key in shown or source in sources:
            continue
        passages.append(unit.artifact.span(unit.start, unit.end))
        shown.add(key)
        sources.add(source)
        if len(passages) >= MAX_ITEMS:
            break
    return tuple(passages)
