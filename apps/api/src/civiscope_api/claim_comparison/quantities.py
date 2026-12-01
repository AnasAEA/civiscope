"""Read explicit measurements and compare the values their wording permits."""

import re
from dataclasses import dataclass
from fractions import Fraction

_NUMBER = r"[+\-−]?(?:\d{1,3}(?:,\d{3}){1,4}|\d{1,15})(?:\.\d{1,8})?"
_UNITS: dict[str, tuple[str, Fraction]] = {}


def _units(dimension: str, forms: str, scale: int | Fraction = 1) -> None:
    for form in forms.split("|"):
        _UNITS[form] = (dimension, Fraction(scale))


_units("seconds", "s|sec|secs|second|seconds")
_units("seconds", "ms|millisecond|milliseconds", Fraction(1, 1000))
_units("seconds", "min|mins|minute|minutes", 60)
_units("seconds", "h|hr|hrs|hour|hours", 3600)
_units("seconds", "day|days", 86400)
_units("seconds", "week|weeks", 604800)
_units("metres", "m|meter|meters|metre|metres")
_units("metres", "mm|millimeter|millimeters|millimetre|millimetres", Fraction(1, 1000))
_units("metres", "cm|centimeter|centimeters|centimetre|centimetres", Fraction(1, 100))
_units("metres", "km|kilometer|kilometers|kilometre|kilometres", 1000)
_units("metres", "mi|mile|miles", Fraction("1609.344"))
_units("metres", "ft|foot|feet", Fraction("0.3048"))
_units("metres", "inches|inch", Fraction("0.0254"))
_units("grams", "g|gram|grams")
_units("grams", "kg|kilogram|kilograms", 1000)
_units("grams", "mg|milligram|milligrams", Fraction(1, 1000))
_units("grams", "µg|μg|mcg|microgram|micrograms", Fraction(1, 1000000))
_units("grams", "tonne|tonnes|metric ton|metric tons", 1000000)
_units("grams", "lb|lbs|pound|pounds", Fraction("453.59237"))
_units("litres", "l|liter|liters|litre|litres")
_units("litres", "ml|milliliter|milliliters|millilitre|millilitres", Fraction(1, 1000))
_units("metres per second", "m/s")
_units("metres per second", "km/h|kph", Fraction(5, 18))
_units("metres per second", "mph", Fraction("0.44704"))
_units("grams per litre", "g/l")
_units("grams per litre", "mg/l", Fraction(1, 1000))
_units("grams per litre", "µg/l|μg/l|mcg/l", Fraction(1, 1000000))
_units("percent", "%|percent|per cent")
_units("percentage points", "percentage point|percentage points")
_units("degrees Celsius", "°c|degrees celsius|degree celsius")
_units("degrees Fahrenheit", "°f|degrees fahrenheit|degree fahrenheit")
_units("count", "thousand", 1000)
_units("count", "million", 1000000)
_units("count", "billion", 1000000000)

_UNIT = "|".join(re.escape(word) for word in sorted(_UNITS, key=len, reverse=True))
_VALUES = (
    rf"(?P<value>{_NUMBER})(?:\s*±\s*(?P<margin>{_NUMBER}))?"
    rf"(?:\s*-?\s*(?P<unit>{_UNIT})(?![\w/]))?"
)
_OPERATORS = {
    "at least": ">=",
    "no less than": ">=",
    "not less than": ">=",
    "at most": "<=",
    "no more than": "<=",
    "not more than": "<=",
    "up to": "<=",
    "at or above": ">=",
    "at or below": "<=",
    "more than": ">",
    "greater than": ">",
    "over": ">",
    "above": ">",
    "less than": "<",
    "fewer than": "<",
    "under": "<",
    "below": "<",
    "=": "=",
    ">": ">",
    "≥": ">=",
    ">=": ">=",
    "<": "<",
    "≤": "<=",
    "<=": "<=",
    "exactly": "=",
}
_OPERATOR = "|".join(map(re.escape, _OPERATORS))
_PREFIX = rf"(?:(?P<operator>{_OPERATOR})(?:\s+|(?<=[=<>≤≥])))?"
_MEASUREMENT = re.compile(rf"(?<![\w.,:/+−-]){_PREFIX}{_VALUES}(?![\d.,:/]|[\w%])")
_RANGE = re.compile(
    rf"(?<!\w)(?:between (?P<start>{_NUMBER}) and |"
    rf"(?:from )?(?P<lower>{_NUMBER})(?: to |\s*[–−-]\s*))"
    rf"{_VALUES}(?![\d.,:/]|[\w%])"
)
_CURRENCY = re.compile(
    rf"(?<!\w){_PREFIX}(?P<currency>(?:us|ca|au|nz)\$|[€£$])\s*{_VALUES}"
    r"(?![\d.,:/]|[\w%])"
)


@dataclass(frozen=True, slots=True)
class Interval:
    lower: Fraction | None = None
    upper: Fraction | None = None
    lower_closed: bool = True
    upper_closed: bool = True

    def includes(self, value: Fraction) -> bool:
        lower_ok = (
            self.lower is None or value > self.lower or (value == self.lower and self.lower_closed)
        )
        upper_ok = (
            self.upper is None or value < self.upper or (value == self.upper and self.upper_closed)
        )
        return lower_ok and upper_ok


@dataclass(frozen=True, slots=True)
class Quantity:
    dimension: str
    values: Interval
    label: str
    uncertainty: str | None = None


def unit_key(text: str) -> tuple[str, Fraction] | None:
    return _UNITS.get(text)


def _number(text: str) -> Fraction:
    return Fraction(text.replace(",", "").replace("−", "-"))


def read_quantity(text: str) -> tuple[str, Quantity, str] | None:
    """Return one value expression and the words on either side of it."""
    intervals = list(_RANGE.finditer(text))
    currencies = list(_CURRENCY.finditer(text))
    if len(intervals) + len(currencies) > 1:
        return None
    match = next(iter(intervals or currencies), None)
    if match:
        before, after = text[: match.start()].strip(), text[match.end() :].strip()
        if _MEASUREMENT.search(before) or _MEASUREMENT.search(after):
            return None
    else:
        matches = list(_MEASUREMENT.finditer(text))
        if len(matches) != 1:
            return None
        match = matches[0]
        before, after = text[: match.start()].strip(), text[match.end() :].strip()

    label = match[0]
    dimension, scale = _UNITS.get(match["unit"] or "", ("count", Fraction(1)))
    if currencies:
        if dimension != "count":
            return None
        dimension = match["currency"]
    value = _number(match["value"]) * scale
    if intervals:
        low = _number(match["start"] or match["lower"]) * scale
        if low > value or match["margin"]:
            return None
        return before, Quantity(dimension, Interval(low, value), label), after

    operator = _OPERATORS.get(match["operator"], "=")
    if match["margin"]:
        margin = _number(match["margin"]) * scale
        if operator != "=" or margin < 0:
            return None
        uncertainty = f"The source reports ±{match['margin']} {match['unit'] or dimension}."
        return (
            before,
            Quantity(dimension, Interval(value - margin, value + margin), label, uncertainty),
            after,
        )

    values = {
        "=": Interval(value, value),
        ">": Interval(lower=value, lower_closed=False),
        ">=": Interval(lower=value),
        "<": Interval(upper=value, upper_closed=False),
        "<=": Interval(upper=value),
    }
    return before, Quantity(dimension, values[operator], label), after


def possible_values(first: Interval, second: Interval) -> set[tuple[bool, bool]]:
    # Membership only changes at interval endpoints, including strict boundaries.
    ends = sorted(
        {end for end in (first.lower, first.upper, second.lower, second.upper) if end is not None}
    )
    samples = [*ends, *((left + right) / 2 for left, right in zip(ends, ends[1:], strict=False))]
    if ends:
        samples.extend((ends[0] - 1, ends[-1] + 1))
    else:
        samples.append(Fraction(0))
    return {(first.includes(value), second.includes(value)) for value in samples}
