"""Scope checks shared by calibration and offline article verification."""

import re
from dataclasses import dataclass
from fractions import Fraction

from civiscope_api.claim_comparison.quantities import _MEASUREMENT, _OPERATORS, unit_key
from civiscope_api.claim_comparison.rules import normalized

# Missing units remain unresolved in an independently extracted assertion.
_DEGREES = re.compile(r"(\d+(?:\.\d+)?)\s+degrees?\b(?!\s+(?:celsius|fahrenheit|kelvin))")
_TITLE_PREFIX = re.compile(r"^(?:the|an?|in|on|at|from|according to) ")
_IDENTIFIER = re.compile(r"\b(?:[A-Z]{2,}[A-Za-z0-9-]*|[A-Z][a-z]+(?:[- ][A-Z][a-z]+)+)\b")
_QUANTIFIER = re.compile(r"\b(?:all|every|each|none|most|only|never)\b", re.I)
_TEMPORAL_ROLE = re.compile(r"\b(?:forecast|projected|predicted|expected|proposed|planned)\b", re.I)
_EVENT_YEARS = re.compile(r"\b(?:18|19|20|21)\d{2}\b")
_NUMERIC_LITERAL = re.compile(r"(?<!\d)\d(?:[\d.,]*\d)?(?!\d)")
_COMPARATIVE_VERB = re.compile(r"\b(past(?: the)?|exceed(?:s|ed|ing)?|approx(?:imately)?|about) $")
Qualifier = tuple[str, Fraction, str, Fraction | None]


@dataclass(frozen=True, slots=True)
class Calibration:
    support: float = 1.0
    contradiction: float = 1.0

    def __post_init__(self) -> None:
        if not (0.5 <= self.support <= 1.0 and 0.5 <= self.contradiction <= 1.0):
            raise ValueError("semantic thresholds must be between 0.5 and 1")


def _parsed_amounts(text: str) -> set[Qualifier]:
    out = set()
    text = normalized(text).replace("º", "°").rstrip(".")
    for match in _MEASUREMENT.finditer(text):
        if match["unit"] and (key := unit_key(match["unit"])):
            text_value = match["value"].replace(",", "").replace("−", "-")
            margin = match["margin"]
            relation = _OPERATORS.get(match["operator"], "=")
            if bound := _COMPARATIVE_VERB.search(text[: match.start()]):
                relation = "approx" if bound[1].startswith(("approx", "about")) else ">"
            out.add(
                (
                    key[0],
                    Fraction(text_value) * key[1],
                    relation,
                    Fraction(margin.replace(",", "").replace("−", "-")) * key[1]
                    if margin
                    else None,
                )
            )
    return out


def scope_gate(claim: str, passage: str) -> str | None:
    target = normalized(passage).replace("º", "°")
    # Scope additions such as first/last and one report of a wider population are
    # left to the verifier, but explicit conflicting qualifiers are hard vetoes.
    names = {_TITLE_PREFIX.sub("", normalized(match[0])) for match in _IDENTIFIER.finditer(claim)}
    if any(not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", target) for name in names):
        return "entity_unaligned"
    if set(_EVENT_YEARS.findall(claim)) - set(_EVENT_YEARS.findall(passage)):
        return "time_unaligned"
    if set(_QUANTIFIER.findall(claim.casefold())) - set(_QUANTIFIER.findall(target)):
        return "population_unaligned"
    if bool(_TEMPORAL_ROLE.search(claim)) != bool(_TEMPORAL_ROLE.search(passage)):
        return "modality_unaligned"

    claim_numbers = set(_NUMERIC_LITERAL.findall(claim))
    source_numbers = set(_NUMERIC_LITERAL.findall(passage))
    if not claim_numbers:
        return None
    if _DEGREES.search(claim):
        return "quantity_unit_unbound"
    claim_amounts = _parsed_amounts(claim)
    source_amounts = _parsed_amounts(passage)
    if claim_amounts - source_amounts:
        return "quantity_unaligned"
    if not claim_numbers <= source_numbers:
        # A conversion may change the digits. Only accept that when every changed
        # literal was read as an explicit unit-bearing amount and was converted.
        unbound = claim_numbers - {
            match["value"] for match in _MEASUREMENT.finditer(normalized(claim)) if match["unit"]
        }
        if not claim_amounts or not unbound <= source_numbers:
            return "quantity_unaligned"
    return None
