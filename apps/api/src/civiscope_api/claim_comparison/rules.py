"""Read explicit, bounded assertions from the two demo evidence families."""

import re
from calendar import month_abbr, month_name
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from unicodedata import normalize


@dataclass(frozen=True, slots=True)
class Reading:
    metric: Literal["orbit_change", "impact_date", "dataset_threshold"]
    subject: str
    value: Decimal | tuple[int, int, int | None] | None
    year: int | None = None
    dataset_count: int | None = None
    quantifier: str | None = None
    negated: bool = False
    margin: Decimal | None = None
    direction: str | None = None
    exact: bool = False


@dataclass(frozen=True, slots=True)
class Difference:
    relationship: Literal["supports", "contradicts", "insufficient"]
    reason: str
    detail: str
    uncertainty: str | None = None


def normalized(text: str) -> str:
    return " ".join(normalize("NFC", text).casefold().replace("’", "'").split())


_NUMBER = r"\d{1,5}(?:\.\d{1,4})?"
_DURATION_AMOUNT = rf"(?:\d{{1,2}},\d{{3}}(?:\.\d{{1,4}})?|{_NUMBER})"
_DURATION = (
    rf"(?P<amount>{_DURATION_AMOUNT})[ -]?"
    r"(?P<unit>seconds?|minutes?|hours?|secs?|mins?|s|h|min|hr|hrs)\b"
)
_TIME_SCALE = {"s": 1, "m": 60, "h": 3600}
_ENTITY = r"(?P<entity>dimorphos|didymos)"
_BODY = r"dimorphos|didymos"
_ORBIT = rf"(?:orbital period|orbit(?:al period)? around (?P<claim_parent>{_BODY}))"
_DART_CHANGE = re.compile(
    r"(?:nasa(?:'s)? )?dart(?:'s (?:impact|collision))? (?P<no>did not |never )?"
    r"(?P<verb>changed?|alter(?:ed)?|shorten(?:ed)?|lengthen(?:ed)?) "
    rf"(?:(?:the )?{_ENTITY}'s? {_ORBIT}|(?:the )?orbital period of (?P<object>{_BODY}))"
    rf"(?: by (?P<exact>exactly )?{_DURATION})?"
)
_DART_MEASURED = re.compile(
    rf"since dart's intentional collision with {_ENTITY} on [^.]+\.?[^.]*\. "
    rf"now, the investigation team has confirmed the spacecraft's impact altered "
    rf"(?P<target>dimorphos|didymos)' orbit around (?P<parent>didymos|dimorphos) by {_DURATION}"
    r"(?P<shortening>, shortening\b|[,.])"
)
_DART_MARGIN = re.compile(
    rf"this measurement has a margin of uncertainty of (?:approximately )?(?:plus or minus|±) "
    rf"{_DURATION}"
)
_MONTHS = {name.casefold(): i for i, name in enumerate(month_name) if name}
_MONTHS.update({name.casefold(): i for i, name in enumerate(month_abbr) if name})
_MONTHS["sept"] = 9
_DATE = (
    r"(?:(?P<iso_year>\d{4})-(?P<iso_month>\d{2})-(?P<iso_day>\d{2})|"
    rf"(?P<month>{'|'.join(_MONTHS)})\.? (?P<day>\d{{1,2}})(?:,? (?P<year>\d{{4}}))?)"
)
_IMPACT_CLAIM = re.compile(
    rf"(?:nasa(?:'s)? )?dart (?P<no>did not )?(?:hit|impact(?:ed)?|collid(?:ed|e) with) "
    rf"{_ENTITY} on {_DATE}"
)
_IMPACT_EVIDENCE = re.compile(
    rf"(?:^|\. )since dart's intentional collision with {_ENTITY} on {_DATE}, astronomers\b"
)
_QUANTIFIER = r"(?P<quantifier>not (?:all|every)|all|every|some|at least one|none of(?: the)?|no)"
_DATASETS = r"(?:(?P<count>six|[1-9]\d?) )?(?:wmo )?(?:temperature )?datasets?"
_THRESHOLD = rf"(?P<threshold>{_NUMBER})\s*°\s*c\b"
_WMO_CLAIM = re.compile(
    rf"(?:in (?P<leading_year>20\d{{2}}), )?{_QUANTIFIER} (?:of the )?(?:wmo's )?"
    rf"{_DATASETS} (?:(?P<no>did not) )?"
    rf"(?:exceed(?:ed)?|show(?:ed)? (?:the |a )?temperature anomaly above|"
    rf"(?:put|placed) (?:the )?temperature anomaly above) {_THRESHOLD}"
    rf"(?: above (?:the )?pre-industrial levels?)?(?: (?:in|for) (?P<trailing_year>20\d{{2}}))?"
)
_WMO_SCOPED_EVIDENCE = re.compile(
    rf"(?:^|\. )all (?P<count>six|[1-9]\d?) datasets place (?P<year>20\d{{2}}) as the warmest year "
    rf"on record[^.]*\. but {_QUANTIFIER} show the temperature anomaly above {_THRESHOLD}"
    r"(?= due to|[.]|$)"
)
_QUANTIFIERS = {
    "all": frozenset({"all"}),
    "every": frozenset({"all"}),
    "some": frozenset({"some", "all"}),
    "at least one": frozenset({"some", "all"}),
    "not all": frozenset({"none", "some"}),
    "not every": frozenset({"none", "some"}),
    "none of": frozenset({"none"}),
    "none of the": frozenset({"none"}),
    "no": frozenset({"none"}),
}
_NEGATED_QUANTIFIERS = {
    "all": "none of",
    "every": "none of",
    "some": "not all",
    "at least one": "not all",
    "not all": "some",
    "not every": "some",
    "none of": "all",
    "none of the": "all",
    "no": "all",
}


def _seconds(match: re.Match[str]) -> Decimal:
    return Decimal(match["amount"].replace(",", "")) * _TIME_SCALE[match["unit"][0]]


def _impact_date(match: re.Match[str]) -> tuple[int, int, int | None] | None:
    year = match["year"] or match["iso_year"]
    month = _MONTHS[match["month"]] if match["month"] else int(match["iso_month"])
    day = int(match["day"] or match["iso_day"])
    try:
        date(int(year) if year else 2000, month, day)
    except ValueError:
        return None
    return month, day, int(year) if year else None


def _dataset_reading(match: re.Match[str], year: str) -> Reading:
    count = match["count"]
    quantifier = match["quantifier"]
    if match.groupdict().get("no"):
        quantifier = _NEGATED_QUANTIFIERS[quantifier]
    return Reading(
        "dataset_threshold",
        "wmo_datasets",
        Decimal(match["threshold"]),
        year=int(year),
        dataset_count=6 if count == "six" else int(count) if count else None,
        quantifier=quantifier,
    )


def read_claim(text: str) -> Reading | None:
    text = normalized(text).removesuffix(".")
    if match := _DART_CHANGE.fullmatch(text):
        entity = match["entity"] or match["object"]
        if entity != match["claim_parent"] and (match["amount"] or match["no"]):
            value = _seconds(match) if match["amount"] else None
            verb = match["verb"].removesuffix("ed")
            direction = verb if verb in ("shorten", "lengthen") else None
            return Reading(
                "orbit_change",
                entity,
                value,
                negated=bool(match["no"]),
                direction=direction,
                exact=bool(match["exact"]),
            )
    if (match := _IMPACT_CLAIM.fullmatch(text)) and (day := _impact_date(match)):
        return Reading("impact_date", match["entity"], day, negated=bool(match["no"]))
    if (match := _WMO_CLAIM.fullmatch(text)) and re.search(r"\bwmo\b", text):
        leading, trailing = match["leading_year"], match["trailing_year"]
        if leading and trailing:
            return None
        if year := leading or trailing:
            return _dataset_reading(match, year)
    return None


def read_evidence(text: str, metric: str) -> Reading | None:
    source = normalized(text)
    if metric == "orbit_change":
        if match := _DART_MEASURED.search(source):
            target = match["target"]
            if target == match["entity"] and target != match["parent"]:
                margin = _DART_MARGIN.search(source, match.end())
                return Reading(
                    "orbit_change",
                    target,
                    _seconds(match),
                    margin=_seconds(margin) if margin else None,
                    direction="shorten" if match["shortening"].endswith("shortening") else None,
                )
        direct = read_claim(source)
        if direct and direct.metric == metric:
            return direct
    if metric == "impact_date":
        if (match := _IMPACT_EVIDENCE.search(source)) and (day := _impact_date(match)):
            return Reading("impact_date", match["entity"], day)
        direct = read_claim(source)
        if direct and direct.metric == metric:
            return direct
    if metric == "dataset_threshold":
        if match := _WMO_SCOPED_EVIDENCE.search(source):
            return _dataset_reading(match, match["year"])
        direct = read_claim(source)
        if direct and direct.metric == metric:
            return direct
    return None


def _compare_duration(claim: Reading, evidence: Reading) -> Difference:
    assert claim.value is None or isinstance(claim.value, Decimal)
    if evidence.negated:
        same_amount = evidence.value is None or evidence.value == claim.value
        same_direction = evidence.direction is None or evidence.direction == claim.direction
        if same_amount and same_direction:
            return Difference(
                "supports" if claim.negated else "contradicts",
                "negation",
                "The source explicitly denies this change.",
            )
        return Difference("insufficient", "scope_mismatch", "The source denies a different change.")
    assert isinstance(evidence.value, Decimal)
    margin = evidence.margin or Decimal(0)
    uncertainty = (
        f"The source reports a margin of ±{(margin / 60).normalize():f} minutes."
        if margin
        else None
    )
    if claim.direction is not None and claim.direction != evidence.direction:
        if evidence.direction is None or margin >= evidence.value:
            return Difference(
                "insufficient",
                "scope_mismatch",
                "The direction of the change is unresolved.",
                uncertainty,
            )
        return Difference(
            "supports" if claim.negated else "contradicts",
            "direction_mismatch",
            f"The source reports a {evidence.direction}ing of the orbital period.",
            uncertainty,
        )
    if claim.value is None:
        if evidence.value > margin:
            return Difference(
                "contradicts", "negation", "The source reports a nonzero change.", uncertainty
            )
        return Difference(
            "insufficient",
            "measurement_uncertainty",
            "The measurement does not rule out zero change.",
            uncertainty,
        )
    if claim.exact and margin and abs(claim.value - evidence.value) <= margin:
        return Difference(
            "insufficient",
            "measurement_uncertainty",
            "The source gives an estimate with a margin of uncertainty.",
            uncertainty,
        )
    if claim.value == evidence.value:
        if claim.negated and margin:
            return Difference(
                "insufficient",
                "measurement_uncertainty",
                "The claim denies the central estimate within the reported margin.",
                uncertainty,
            )
        return Difference(
            "contradicts" if claim.negated else "supports",
            "negation" if claim.negated else "reported_value_matches",
            f"The reported change is {evidence.value.normalize():f} seconds after unit conversion.",
            uncertainty,
        )
    if abs(claim.value - evidence.value) <= margin:
        return Difference(
            "insufficient",
            "measurement_uncertainty",
            "The claim differs from the central estimate but is within its margin.",
            uncertainty,
        )
    return Difference(
        "supports" if claim.negated else "contradicts",
        "value_or_unit_mismatch",
        f"The claim gives {claim.value.normalize():f} seconds and the source reports "
        f"{evidence.value.normalize():f} seconds after unit conversion.",
        uncertainty,
    )


def compare_readings(claim: Reading, evidence: Reading) -> Difference:
    if claim.subject != evidence.subject:
        return Difference("insufficient", "entity_mismatch", "The passage names a different body.")
    if claim.metric == "orbit_change":
        return _compare_duration(claim, evidence)
    if claim.metric == "impact_date":
        assert isinstance(claim.value, tuple) and isinstance(evidence.value, tuple)
        if evidence.negated:
            if claim.value == evidence.value:
                return Difference(
                    "supports" if claim.negated else "contradicts",
                    "negation",
                    "The source explicitly denies this event date.",
                )
            return Difference(
                "insufficient", "date_incomplete", "The source denies a different date."
            )
        if claim.value[2] and not evidence.value[2] and claim.value[:2] == evidence.value[:2]:
            return Difference("insufficient", "date_incomplete", "The passage omits the year.")
        matches = claim.value[:2] == evidence.value[:2] and (
            claim.value[2] is None or claim.value[2] == evidence.value[2]
        )
        return Difference(
            "supports" if matches != claim.negated else "contradicts",
            "date_matches" if matches else "date_mismatch",
            "The event date matches." if matches else "The source gives a different date.",
        )
    if claim.year != evidence.year:
        return Difference(
            "insufficient", "period_mismatch", "The datasets refer to a different year."
        )
    if claim.value != evidence.value or (
        claim.dataset_count is not None and claim.dataset_count != evidence.dataset_count
    ):
        return Difference(
            "insufficient",
            "scope_mismatch",
            "The threshold or dataset group differs from the claim.",
        )
    reported = _QUANTIFIERS[evidence.quantifier or ""]
    expected = _QUANTIFIERS[claim.quantifier or ""]
    if reported <= expected:
        return Difference("supports", "quantifier_agrees", "The source gives the claimed coverage.")
    if reported.isdisjoint(expected):
        return Difference(
            "contradicts",
            "quantifier_conflict",
            f"The claim says '{claim.quantifier}' and the source says '{evidence.quantifier}'.",
        )
    return Difference(
        "insufficient",
        "quantifier_unresolved",
        "The source leaves the claimed coverage unresolved.",
    )
