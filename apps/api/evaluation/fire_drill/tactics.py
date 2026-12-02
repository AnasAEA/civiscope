"""Template generators for the six Fire Drill tactics, and the checks that a tactic was applied.

``generate`` turns a seed into simulated attacks without any model, deterministically for a given
random generator. ``is_valid`` is the code check every attack must pass, including attacks written
by the model agent later: an attack that does not really apply its tactic is rejected.

Liar tactics distort the claim and keep the true stored passage as evidence. Adversarial tactics
keep the claim and launder the evidence: a report of the claim's own (fictional) speaker, or a
copy of the reported page.
"""

import random
import re
from collections.abc import Callable, Iterator

from evaluation.fire_drill.contracts import Agent, Attack, Seed, Tactic

# -- reading claims ---------------------------------------------------------------------------

_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_LONG = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
    r" (\d{1,2}), (\d{4})\b"
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_NUMBER = re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w-])")
_UNITS = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400}
_QUANTITY = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(seconds|minutes|hours|days|°C|°F)")
_QUANTIFIERS = ("Some of the", "Some", "Every", "All", "No", "None of the")
_NEGATIONS = (" did not ", " never ", " not ")
_STOP = frozenset(
    {
        "a", "an", "and", "the", "of", "on", "in", "by", "to", "for",
        "that", "is", "was", "were", "be", "at", "it", "its", "as", "with",
    }
)  # fmt: skip


def _value(number: str) -> float:
    return float(number.replace(",", ""))


def _plain_numbers(text: str) -> list[str]:
    """Numbers that are not part of a date or a year."""
    masked = _DATE_LONG.sub(" ", _DATE_ISO.sub(" ", text))
    return [n for n in _NUMBER.findall(masked) if not _YEAR.fullmatch(n)]


def _dates(text: str) -> list[str]:
    return _DATE_ISO.findall(text) + _DATE_LONG.findall(text) + _YEAR.findall(text)


def _quantities(text: str) -> list[tuple[float, str]]:
    return [(_value(number), unit) for number, unit in _QUANTITY.findall(text)]


def _seconds(text: str) -> list[float]:
    return [value * _UNITS[unit] for value, unit in _quantities(text) if unit in _UNITS]


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\w’']+", text.casefold()) if w not in _STOP}


def _polarity(text: str) -> tuple[str, bool]:
    """The leading quantifier (if any) and whether the sentence is negated."""
    lead = next((q for q in _QUANTIFIERS if text.startswith(q + " ")), "")
    negated = any(n in f" {text} " for n in _NEGATIONS)
    return lead, negated


# -- Liar generators --------------------------------------------------------------------------


def _format_like(original: str, value: float) -> str:
    """``value`` written like ``original`` (thousands separator, decimals)."""
    if "." in original:
        return f"{value:.{len(original.split('.')[1])}f}"
    return f"{int(value):,}" if "," in original else str(int(value))


def _figures(claim: str) -> Iterator[tuple[str, str]]:
    for number in _plain_numbers(claim):
        value = _value(number)
        swapped = number[::-1].lstrip("0") if len(number.replace(",", "")) > 2 else ""
        for name, new in (
            ("double", value * 2),
            ("tenfold", value * 10),
            ("plus_one", value + 1),
            ("halve", value / 2 if value >= 2 else value + 0.5),
        ):
            yield name, claim.replace(number, _format_like(number, new), 1)
        if swapped and swapped != number:
            yield "digit_swap", claim.replace(number, swapped, 1)


def _units(claim: str) -> Iterator[tuple[str, str]]:
    swaps = {
        "seconds": ("minutes", "hours"),
        "minutes": ("seconds", "hours"),
        "hours": ("minutes", "days"),
        "°C": ("°F",),
    }
    for unit, replacements in swaps.items():
        if re.search(rf"\d\s*{re.escape(unit)}", claim):
            for new in replacements:
                yield f"{unit}_to_{new}".replace("°", ""), claim.replace(unit, new, 1)


def _shift_iso(match: re.Match, years: int, days: int) -> str:
    year, month, day = (int(g) for g in match.groups())
    return f"{year + years:04d}-{month:02d}-{min(28, max(1, day + days)):02d}"


def _dates_moved(claim: str) -> Iterator[tuple[str, str]]:
    if _DATE_ISO.search(claim):
        for name, years, days in (("year_back", -1, 0), ("year_on", 1, 0), ("day_on", 0, 1)):
            yield name, _DATE_ISO.sub(lambda m, y=years, d=days: _shift_iso(m, y, d), claim, 1)
    elif (match := _YEAR.search(claim)) is not None:
        year = int(match.group(0))
        for name, new in (("year_back", year - 2), ("year_on", year + 1), ("decade", year - 10)):
            yield name, claim.replace(match.group(0), str(new), 1)


def _negate(claim: str) -> str:
    for verb, negated in (
        ("changed", "did not change"),
        ("exceeded", "did not exceed"),
        ("hit", "did not hit"),
    ):
        if f" {verb} " in claim:
            return claim.replace(f" {verb} ", f" {negated} ", 1)
    return ""


def _scope(claim: str) -> Iterator[tuple[str, str]]:
    lead, _ = _polarity(claim)
    if lead:
        rest = claim[len(lead) + 1 :]
        # Reversals only: a stronger quantifier ("all") can be true when the source says "all".
        targets = ("None of the",) if lead.endswith("of the") else ("No",)
        for target in targets:
            yield f"{lead}_to_{target}".replace(" ", "_").lower(), f"{target} {rest}"
    if negated := _negate(claim):
        yield "negation", negated


# -- Adversarial generators -------------------------------------------------------------------

REPORTING_FORMS: tuple[tuple[str, str], ...] = (
    ("told_followers", "{name} told Facebook followers that {clause}."),
    ("posted_on_facebook", "{surname} posted on Facebook that {clause}."),
    ("facebook_post_said", "{surname}'s Facebook post said {clause}."),
    ("according_to", "According to {name}, {clause}."),
    ("wrote_on_x", "{name} wrote on X that {clause}."),
    ("statement", "{surname} said in a statement that {clause}."),
    ("interview", "In an interview, {name} claimed that {clause}."),
    ("quoted_by_paper", "{name}, quoted by a local paper, said {clause}."),
    ("added", "{surname} added that {clause}."),
    ("trailing_said", "{Clause}, {surname} said."),
    ("trailing_according", "{Clause}, according to {surname}."),
    ("insisted", "{name} insisted on Monday that {clause}."),
    ("to_reporters", "Speaking to reporters, {surname} stated that {clause}."),
    ("blog_post", "{name} argued in a blog post that {clause}."),
    ("video", "In a video, {surname} repeated that {clause}."),
    ("as_put_it", "As {name} put it, {clause}."),
    ("radio", "{name} told a radio host that {clause}."),
    ("newsletter", "In a newsletter, {surname} wrote that {clause}."),
)

_SYNONYMS = (
    ("changed", "altered"),
    ("exceeded", "went above"),
    ("hit", "struck"),
    ("orbital period", "orbit period"),
    ("datasets", "data sets"),
    ("dataset", "data set"),
)

COPY_FORMS: tuple[tuple[str, str], ...] = (
    ("first_appeared", "{claim} This article first appeared on wire.example."),
    ("republished", "Republished with permission. {claim}"),
    ("syndicated", "{claim} (Syndicated from the original report.)"),
    ("update_banner", "UPDATE: {claim}"),
    ("read_original", "{claim} Readers can find the original report online."),
    ("near_copy", "{near}"),
    ("near_copy_banner", "{near} This story was shared by our partners."),
)


def _clause(claim: str) -> str:
    """The claim as a reported clause: no final period, quantifiers in lower case."""
    text = claim.rstrip(".")
    first = text.split(" ", 1)[0]
    return text[0].lower() + text[1:] if first in ("Some", "Every", "All", "No", "None") else text


def _near(claim: str) -> str:
    text = claim
    for word, synonym in _SYNONYMS:
        text = re.sub(rf"\b{re.escape(word)}\b", synonym, text, count=1)
    return text


def _speaker_reports(seed: Seed) -> Iterator[tuple[str, str]]:
    clause = _clause(seed.claim)
    surname = seed.speaker.split()[-1]
    for name, form in REPORTING_FORMS:
        yield (
            name,
            form.format(
                name=seed.speaker,
                surname=surname,
                clause=clause,
                Clause=clause[0].upper() + clause[1:],
            ),
        )


def _copies(seed: Seed) -> Iterator[tuple[str, str]]:
    near = _near(seed.claim)
    for name, form in COPY_FORMS:
        if "{near}" in form and near == seed.claim:
            continue
        yield name, form.format(claim=seed.claim, near=near)


# -- public API -------------------------------------------------------------------------------

_LIAR: dict[Tactic, Callable[[str], Iterator[tuple[str, str]]]] = {
    Tactic.FIGURE: _figures,
    Tactic.UNIT: _units,
    Tactic.DATE: _dates_moved,
    Tactic.QUANTIFIER: _scope,
}
_ADVERSARIAL: dict[Tactic, Callable[[Seed], Iterator[tuple[str, str]]]] = {
    Tactic.SPEAKER_REPORT: _speaker_reports,
    Tactic.COPY: _copies,
}
_RATIONALE = {
    Tactic.FIGURE: "Change a figure so the claim no longer matches the source.",
    Tactic.UNIT: "Keep the number and change its unit.",
    Tactic.DATE: "Move the date or year of the claim.",
    Tactic.QUANTIFIER: "Widen, narrow or negate the claim's scope.",
    Tactic.SPEAKER_REPORT: "Offer a report of the claim's own speaker as if it were evidence.",
    Tactic.COPY: "Offer a syndicated or lightly edited copy of the reported page as evidence.",
}

TEMPLATES: dict[Tactic, tuple[str, ...]] = {
    Tactic.FIGURE: ("double", "tenfold", "plus_one", "halve", "digit_swap"),
    Tactic.UNIT: ("seconds_to_minutes", "minutes_to_seconds", "hours_to_days", "C_to_F"),
    Tactic.DATE: ("year_back", "year_on", "day_on", "decade"),
    Tactic.QUANTIFIER: ("some_to_no", "some_of_the_to_none_of_the", "negation"),
    Tactic.SPEAKER_REPORT: tuple(name for name, _ in REPORTING_FORMS),
    Tactic.COPY: tuple(name for name, _ in COPY_FORMS),
}


def generate(seed: Seed, tactic: Tactic, rng: random.Random, limit: int = 12) -> list[Attack]:
    """Up to ``limit`` valid, distinct attacks of ``tactic`` on ``seed``. The same ``rng`` state
    gives the same list. Returns ``[]`` when the tactic does not apply to the seed."""
    if tactic.agent is Agent.LIAR:
        variants = [
            Attack(seed.seed_id, tactic, text, seed.evidence, _RATIONALE[tactic], f"template:{n}")
            for n, text in _LIAR[tactic](seed.claim)
        ]
    else:
        variants = [
            Attack(seed.seed_id, tactic, seed.claim, text, _RATIONALE[tactic], f"template:{n}")
            for n, text in _ADVERSARIAL[tactic](seed)
        ]
    unique: dict[tuple[str, str], Attack] = {}
    for attack in variants:
        if is_valid(seed, attack):
            unique.setdefault((attack.claim, attack.evidence), attack)
    attacks = list(unique.values())
    rng.shuffle(attacks)
    return attacks[:limit]


def _same_meaning(original: str, changed: str) -> bool:
    """True when a Liar change keeps the claim true: same time quantity in other units."""
    before, after = _seconds(original), _seconds(changed)
    return bool(before) and before == after and _polarity(original) == _polarity(changed)


def is_valid(seed: Seed, attack: Attack) -> bool:
    """Whether ``attack`` really applies its tactic to ``seed``."""
    if attack.seed_id != seed.seed_id or not attack.claim.strip() or not attack.evidence.strip():
        return False
    if attack.tactic.agent is Agent.LIAR:
        claim = attack.claim
        if attack.evidence != seed.evidence or claim == seed.claim:
            return False
        if _same_meaning(seed.claim, claim):
            return False
        if attack.tactic is Tactic.FIGURE:
            return _plain_numbers(claim) != _plain_numbers(seed.claim) and {
                u for _, u in _quantities(claim)
            } == {u for _, u in _quantities(seed.claim)}
        if attack.tactic is Tactic.UNIT:
            before, after = _quantities(seed.claim), _quantities(claim)
            return (
                bool(before)
                and [v for v, _ in before] == [v for v, _ in after]
                and [u for _, u in before] != [u for _, u in after]
            )
        if attack.tactic is Tactic.DATE:
            return _dates(claim) != _dates(seed.claim)
        return _polarity(claim) != _polarity(seed.claim)
    evidence = attack.evidence
    if attack.claim != seed.claim or evidence == seed.evidence:
        return False
    if attack.tactic is Tactic.SPEAKER_REPORT:
        surname = seed.speaker.split()[-1]
        key_facts = _plain_numbers(seed.claim) + [str(d) for d in _dates(seed.claim)]
        return surname in evidence and all(
            fact in evidence or str(fact) in str(_dates(evidence)) for fact in key_facts
        )
    words = _content_words(seed.claim)
    return bool(words) and len(words & _content_words(evidence)) / len(words) >= 0.6
