"""Compare simple assertions whose subject, predicate and qualifiers can be bound."""

import re
from calendar import month_abbr, month_name
from dataclasses import dataclass, replace
from datetime import date
from itertools import combinations
from typing import Literal

from civiscope_api.claim_comparison.quantities import (
    Interval,
    Quantity,
    possible_values,
    read_quantity,
    unit_key,
)
from civiscope_api.claim_comparison.rules import Difference, normalized

_MONTHS = {name.casefold(): i for i, name in enumerate(month_name) if name}
_MONTHS.update({name.casefold(): i for i, name in enumerate(month_abbr) if name})
_MONTHS["sept"] = 9
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_YEAR = r"(?:1[5-9]\d{2}|20\d{2}|21\d{2})"
_DATE = (
    rf"(?:{_YEAR}-\d{{2}}-\d{{2}}|(?:{_MONTH}) {_DAY}(?:,? {_YEAR})?"
    rf"|{_DAY} (?:{_MONTH})(?:,? {_YEAR})?|(?:{_MONTH})(?: {_YEAR})?|{_YEAR})"
)
_LEADING_PERIOD = re.compile(
    rf"^(?P<prep>in|during|on|as of|for|before|after|by) (?P<day>{_DATE}), "
)
_TRAILING_PERIOD = re.compile(
    rf" (?P<prep>in|during|on|as of|for|before|after|by) (?P<day>{_DATE})$"
)
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"])", re.ASCII)
_ABBREVIATED_MONTH = re.compile(rf"\b({_MONTH})\.(?= \d)", re.IGNORECASE)

# Keep the rest of the predicate verbatim. Similar words can describe different metrics.
_VERB_FORMS = (
    "have has had",
    "contains contain contained",
    "require requires required",
    "include includes included",
    "exclude excludes excluded",
    "record records recorded",
    "report reports reported",
    "measure measures measured",
    "total totals totaled totalled",
    "reach reaches reached",
    "exceed exceeds exceeded",
    "remain remains remained",
    "stand stands stood",
    "cost costs",
    "last lasts lasted",
    "produce produces produced",
    "generate generates generated",
    "deliver delivers delivered",
    "sell sells sold",
    "issue issues issued",
    "export exports exported",
    "import imports imported",
    "release releases released",
    "pay pays paid",
    "hire hires hired",
    "own owns owned",
    "install installs installed",
    "connect connects connected",
    "extend extends extended",
    "grow grows grew",
    "cut cuts",
    "expand expands expanded",
    "carry carries carried",
    "serve serves served",
    "collect collects collected",
    "count counts counted",
    "receive receives received",
    "employ employs employed",
    "run runs ran",
    "hold holds held",
    "cover covers covered",
    "weigh weighs weighed",
    "span spans spanned",
    "open opens opened",
    "close closes closed",
    "start starts started",
    "begin begins began",
    "end ends ended",
    "complete completes completed",
    "pass passes passed",
    "fail fails failed",
    "meet meets met",
    "miss misses missed",
    "rise rises rose",
    "fall falls fell",
    "increase increases increased",
    "decrease decreases decreased",
    "drop drops dropped",
    "change changes changed",
    "allow allows allowed",
    "ban bans banned",
    "support supports supported",
    "publish publishes published",
    "approve approves approved",
    "launch launches launched",
    "take takes took",
    "use uses used",
    "visit visits visited",
    "found founds founded",
    "establish establishes established",
    "die dies died",
)
_VERBS = {form: group.split()[0] for group in _VERB_FORMS for form in group.split()}
_PAST = {form for group in _VERB_FORMS for form in group.split()[2:]}
_VERBS.update(dict.fromkeys(("is", "am", "are", "was", "were"), "is"))
_PAST.update(("was", "were"))
_VERB = "|".join(sorted(_VERBS, key=lambda form: (-len(form), form)))
_STATEMENT = re.compile(
    r"(?P<subject>[\w][\w '\-–.&/]*?) "
    r"(?:(?P<aux>do|does|did) (?P<denial>not) )?"
    rf"(?:(?P<first>first) )?(?P<verb>{_VERB}|may|must|cannot|can)"
    r"(?: (?P<no>not))?(?: (?P<body>.+))?"
)
_QUANTIFIER = re.compile(
    r"(?P<quantifier>not all|not every|at least one|none of|all|every|each|some|no) "
    r"(?:(?:of )?the )?(?:(?P<count>[1-9]\d{0,5}) )?(?P<group>.+)"
)
# These forms can introduce an unbound condition, exception, alternative or attribution.
_UNBOUND = re.compile(
    r"\b(?:if|unless|except|assuming|although|whether|either|or|but|however|instead|"
    r"according to|expected|projected|forecast|estimated|approximately|roughly|about|"
    r"probably|likely|possibly|potentially|could|would|should|allegedly)\b"
)
_UNBOUND_SUBJECT = re.compile(
    r"^(?:a|an|another|it|they|he|she|we|you|i|this|these|those|there|that)\b|"
    r"^(?:the )?(?:country|city|government|agency|department|company|study|report|project|"
    r"researchers|officials|residents)$"
)
_CONTRACTIONS = {
    "doesn't": "does not",
    "don't": "do not",
    "didn't": "did not",
    "isn't": "is not",
    "aren't": "are not",
    "wasn't": "was not",
    "weren't": "were not",
    "can't": "cannot",
    "mustn't": "must not",
}
_CONTRACTION = re.compile(rf"\b(?:{'|'.join(_CONTRACTIONS)})\b")
_PERMISSION = re.compile(r"^(?:board|enter|park|apply|register|vote|attend|leave|bring|use)\b")
_ONE_TIME_STATES = {"founded", "incorporated", "born", "established"}
_MEASUREMENT_SUFFIXES = {
    "long": "length",
    "in length": "length",
    "wide": "width",
    "in width": "width",
    "tall": "height",
    "in height": "height",
    "deep": "depth",
    "in depth": "depth",
    "in diameter": "diameter",
    "thick": "thickness",
}
_PROPERTY = (
    r"(?:(?:annual |monthly |daily |average |total |maximum |minimum )?"
    r"(?:length|width|height|depth|diameter|thickness|area|mass|weight|speed|temperature|"
    r"capacity|population|enrolment|enrollment|output|revenue|income|cost|budget|"
    r"distance|duration|age|price|attendance|turnout|volume|emissions))"
)
_MEASURED_PROPERTY = re.compile(
    rf"(?:(?P<metric>{_PROPERTY}) of (?:the )?(?P<object>.+)|"
    rf"(?P<owner>.+)'s (?P<possessed>{_PROPERTY}))"
)
_CONDITION_LEADING = re.compile(r"^(?P<condition>(?:if|when) [^,]+), (?P<body>.+)$")
_CONDITION_TRAILING = re.compile(r"^(?P<body>.+?) (?P<condition>(?:if|when) [^,]+)$")
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")
_STABLE_MEASURE = re.compile(
    r"\b(?:length|width|height|diameter|span|capacity|opening date|closing date|"
    r"configured limit|maximum speed|maximum load|minimum age|speed limit)\b"
)
_UNIT_EXPRESSION = re.compile(r"(?:measured|expressed|given) in (?P<unit>[a-z ]+)")
_CAPACITY_FRACTION = re.compile(r"(?:capacity|of (?:its|their) (?:total )?capacity)$")
_CAPACITY_PREFIX = re.compile(r"(?:at |a (?:storage|fill) level (?:of |equal to ))$")
_ALLOWED_QUANTIFIED = {
    "all": "all",
    "every": "all",
    "each": "all",
    "not all": "not_all",
    "not every": "not_all",
    "none of": "none",
    "no": "none",
    "some": "some",
    "at least one": "some",
}
Quantifier = Literal["one", "all", "some", "none", "not_all"]


@dataclass(frozen=True, slots=True)
class Period:
    relation: str
    year: int | None
    month: int | None
    day: int | None


@dataclass(frozen=True, slots=True)
class Statement:
    subject: str
    predicate: str
    body: str
    period: Period | None
    negated: bool = False
    quantifier: Quantifier = "one"
    group_size: int | None = None
    quantity: Quantity | None = None
    condition: str | None = None


def _period(match: re.Match[str]) -> Period | None:
    text = match["day"]
    relation = {"during": "in"}.get(match["prep"], match["prep"])
    year = month = day = None
    if "-" in text:
        year, month, day = map(int, text.split("-"))
    else:
        for token in text.replace(",", "").split():
            if token in _MONTHS:
                month = _MONTHS[token]
            elif len(token) == 4 and token.isdecimal():
                year = int(token)
            else:
                day = int(re.match(r"\d+", token)[0])
    try:
        date(year or 2000, month if month is not None else 1, day if day is not None else 1)
    except ValueError:
        return None
    return Period(relation, year, month, day)


def read_statement(text: str) -> Statement | None:
    if re.search(r"(?<=\d)\s*(?:ML|Ml|Mm|Mg|M|G|Mt)\b", text):
        return None
    text = normalized(_ABBREVIATED_MONTH.sub(r"\1", text)).removesuffix(".")
    condition = None
    if conditional := _CONDITION_LEADING.fullmatch(text) or _CONDITION_TRAILING.fullmatch(text):
        condition = conditional["condition"]
        text = conditional["body"]
        condition_body = condition.split(" ", 1)[1]
        if _UNBOUND.search(condition_body) or ". " in condition_body:
            return None
    # A clock time is allowed as a literal qualifier. Other colons may introduce reported speech.
    text = _CONTRACTION.sub(lambda match: _CONTRACTIONS[match[0]], text)
    clockless = _CLOCK.sub("", text)
    if (
        any(punctuation in clockless for punctuation in ':;?!“”"()[]')
        or (condition and any(punctuation in condition for punctuation in ';?!“”"()[]'))
        or _UNBOUND.search(text)
        or re.search(r"\bwhen\b", text)
        or ". " in text
    ):
        return None
    leading = _LEADING_PERIOD.search(text)
    trailing = _TRAILING_PERIOD.search(text)
    if leading and trailing:
        return None
    period = None
    if period_match := leading or trailing:
        period = _period(period_match)
        if period is None:
            return None
        text = text[leading.end() :] if leading else text[: trailing.start()]

    text = _THOUSANDS.sub(lambda value: value[0].replace(",", ""), text)
    match = _STATEMENT.fullmatch(text)
    if not match:
        return None
    subject = match["subject"]
    quantifier: Quantifier = "one"
    group_size = None
    if group := _QUANTIFIER.fullmatch(subject):
        subject = group["group"]
        quantifier = _ALLOWED_QUANTIFIED[group["quantifier"]]
        group_size = int(group["count"]) if group["count"] else None
    subject = subject.removeprefix("the ")
    if (
        not subject
        or _UNBOUND_SUBJECT.search(subject)
        or "," in text
        or re.search(r"\band\b", subject)
    ):
        return None

    verb = match["verb"]
    predicate = _VERBS.get(verb, verb)
    body = match["body"] or ""
    negated = bool(match["no"] or match["denial"] or verb == "cannot")
    if negated and quantifier in ("all", "none", "not_all"):
        return None
    if predicate == "may" and not _PERMISSION.match(body):
        return None
    if predicate == "cannot":
        predicate = "can"
    if match["aux"] and (predicate == "is" or predicate in {"may", "must", "can"}):
        return None

    quantity = None
    if reading := read_quantity(body):
        before, quantity, after = reading
        if re.search(r"\band\b|\bnot\b", f"{before} {after}"):
            return None
        if (
            quantity.dimension == "percent"
            and _CAPACITY_FRACTION.fullmatch(after)
            and _CAPACITY_PREFIX.fullmatch(f"{before} ")
            and predicate in {"is", "report", "record", "stand"}
        ):
            predicate, before, after = "capacity_fraction", "", ""
        if predicate in {"is", "measure"} and before in ("", "measured at"):
            if quantity.dimension == "metres" and after in _MEASUREMENT_SUFFIXES:
                predicate, before, after = _MEASUREMENT_SUFFIXES[after], "", ""
            elif not after and (metric := _MEASURED_PROPERTY.fullmatch(subject)):
                subject = metric["object"] or metric["owner"]
                predicate = (metric["metric"] or metric["possessed"]).replace(
                    "enrolment", "enrollment"
                )
                before = ""
        if predicate in {"exceed", "reach"}:
            values = quantity.values
            if values.lower != values.upper or values.lower is None or before:
                return None
            quantity = replace(
                quantity,
                values=Interval(lower=values.lower, lower_closed=predicate == "reach"),
                label=f"{'at least' if predicate == 'reach' else 'above'} {quantity.label}",
            )
        elif predicate in {"meet", "pass", "fail", "miss", "may", "must", "can"}:
            return None
        if _UNBOUND_SUBJECT.search(subject):
            return None
        body = f"{before} # {after}".strip()
    elif " and " in body or re.search(r"\bnot\b", body) or re.search(r"\d", _CLOCK.sub("", body)):
        return None
    elif predicate == "is":
        definition = _UNIT_EXPRESSION.fullmatch(body)
        if (definition or subject.startswith("unit of ")) and (
            key := unit_key(definition["unit"] if definition else body)
        ):
            body, predicate = f"{key[0]} at scale {key[1]}", "unit_definition"
            subject = subject.removeprefix("unit of ").removeprefix("the ")
    if match["first"]:
        predicate = f"first {predicate}"
    if period is None and (match["aux"] == "did" or verb in _PAST):
        predicate += ":past"
    return Statement(
        subject, predicate, body, period, negated, quantifier, group_size, quantity, condition
    )


def _same_group(first: str, second: str) -> bool:
    if first == second:
        return True
    singular, plural = sorted((first, second), key=len)
    if singular.endswith(("ch", "sh", "ss", "x", "z")):
        return plural == f"{singular}es"
    if len(singular) > 1 and singular.endswith("y") and singular[-2] not in "aeiou":
        return plural == f"{singular[:-1]}ies"
    return plural == f"{singular}s"


def _holds(quantifier: Quantifier, readings: tuple[bool, ...]) -> bool:
    if quantifier in ("one", "all"):
        return all(readings)
    if quantifier == "not_all":
        return not all(readings)
    if quantifier == "none":
        return not any(readings)
    return any(readings)


def _compare_dates(claim: Statement, source: Statement) -> Difference | None:
    expected, reported = claim.period, source.period
    if not expected or not reported or reported.relation != "on":
        return None
    if not expected.day or not reported.day:
        return None
    one_time = (
        claim.predicate.startswith("first ")
        or claim.predicate == "die"
        or (claim.predicate == "is" and claim.body in _ONE_TIME_STATES)
    )
    if expected.relation in ("before", "after", "by"):
        if source.negated or not (
            expected.year and expected.month and reported.year and reported.month
        ):
            return None
        stated = date(expected.year, expected.month, expected.day)
        observed = date(reported.year, reported.month, reported.day)
        satisfies = {
            "before": observed < stated,
            "after": observed > stated,
            "by": observed <= stated,
        }[expected.relation]
        if not one_time and (claim.negated or not satisfies):
            return None
        return Difference(
            "supports" if satisfies != claim.negated else "contradicts",
            "date_matches" if satisfies else "date_mismatch",
            "The passage dates the event relative to the claim's cutoff.",
        )
    if expected.relation != "on":
        return None
    fields = (
        (expected.year, reported.year),
        (expected.month, reported.month),
        (expected.day, reported.day),
    )
    mismatch = any(left and right and left != right for left, right in fields)
    if mismatch:
        # A dated occurrence can recur. A different date only excludes a stated first
        # occurrence or another explicitly one-time event in the same scope.
        if source.negated or not one_time:
            return None
        return Difference(
            "supports" if claim.negated else "contradicts",
            "date_mismatch",
            "The passage dates the same one-time event to a different day.",
        )
    if any(left and not right for left, right in fields):
        return Difference("insufficient", "date_incomplete", "The passage omits part of the date.")
    if source.negated and expected != reported:
        return None
    return Difference(
        "supports" if source.negated == claim.negated else "contradicts",
        "negation" if claim.negated or source.negated else "date_matches",
        "The passage addresses the same event on the stated date.",
    )


def compare_statements(claim: Statement, source: Statement) -> Difference | None:
    quantified = claim.quantifier != "one"
    if quantified != (source.quantifier != "one") or not (
        _same_group(claim.subject, source.subject)
        if quantified
        else claim.subject == source.subject
    ):
        return None
    if claim.condition != source.condition:
        return None
    if (claim.predicate, claim.body, claim.group_size) != (
        source.predicate,
        source.body,
        source.group_size,
    ):
        return None
    if claim.quantity is None and source.quantity is None:
        if not quantified and (dated := _compare_dates(claim, source)):
            return dated
        if claim.period != source.period:
            return None
        cells = {(True, True), (False, False)}
        uncertainty = None
    elif claim.quantity and source.quantity:
        if claim.period != source.period or claim.quantity.dimension != source.quantity.dimension:
            return None
        cells = possible_values(claim.quantity.values, source.quantity.values)
        uncertainty = source.quantity.uncertainty
    else:
        return None

    # Each cell records whether one member meets each statement's condition.
    # A group can occupy any nonempty combination of those cells.
    max_populated = min(claim.group_size or len(cells), len(cells))
    populations = (
        (sample for size in range(1, max_populated + 1) for sample in combinations(cells, size))
        if quantified
        else ((cell,) for cell in cells)
    )
    possible = set()
    for population in populations:
        expected, observed = zip(*population, strict=True)
        if _holds(source.quantifier, tuple(value != source.negated for value in observed)):
            possible.add(
                _holds(claim.quantifier, tuple(value != claim.negated for value in expected))
            )

    if len(possible) != 1:
        return Difference(
            "insufficient",
            "measurement_uncertainty" if uncertainty else "bounds_unresolved",
            "The passage leaves more than one reading of the claim possible.",
            uncertainty,
        )
    if (
        claim.quantity
        and (possible == {False} or (True, True) not in cells)
        and not claim.period
        and not _STABLE_MEASURE.search(f"{claim.subject} {claim.predicate} {claim.body}")
    ):
        return Difference(
            "insufficient", "period_mismatch", "The measurement period is unstated.", uncertainty
        )
    if quantified:
        reason = "quantifier_agrees" if possible == {True} else "quantifier_conflict"
        detail = "The passage constrains how many members of the same group meet the condition."
    elif claim.negated or source.negated:
        reason, detail = "negation", "The passage addresses the same assertion and its negation."
    elif claim.quantity and source.quantity:
        reason = "quantity_entails" if possible == {True} else "quantity_conflict"
        detail = (
            f"The claim gives '{claim.quantity.label}' and the passage gives "
            f"'{source.quantity.label}' for the same measurement."
        )
    else:
        reason, detail = "assertion_matches", "The passage states the same scoped assertion."
    return Difference(
        "supports" if possible == {True} else "contradicts", reason, detail, uncertainty
    )


# Also read by the semantic profile: this outcome means the passage was not addressed at all.
NO_BINDING_STATEMENT = "No explicit statement binds the same subject, predicate and qualifiers."


def compare_passage(claim: Statement, quote: str) -> Difference:
    if re.search(r"\b(?:false|misleading|unverified) (?:claims?|rumou?rs?)\b", normalized(quote)):
        return Difference(
            "insufficient", "scope_mismatch", "The passage frames the statement as disputed."
        )
    results = []
    for sentence in _SENTENCES.split(_ABBREVIATED_MONTH.sub(r"\1", quote)):
        if (source := read_statement(sentence)) and (result := compare_statements(claim, source)):
            results.append(result)
    decisive = {
        result.relationship: result for result in results if result.relationship != "insufficient"
    }
    if len(decisive) > 1:
        return Difference(
            "insufficient", "conflicting_evidence", "Statements within this passage disagree."
        )
    if decisive:
        return next(iter(decisive.values()))
    if results:
        return results[0]
    return Difference("insufficient", "scope_mismatch", NO_BINDING_STATEMENT)
