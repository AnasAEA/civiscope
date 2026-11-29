"""What a page declares about itself: canonical URL, languages, translations and dates.

Everything is a declaration by the source, kept with the field it came from. Nothing here
changes the extracted text, the artifact identity or the date the collector has always chosen
(``declared_published_at``): it is recorded beside them, in the run's document metadata.
"""

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from itertools import islice

from lxml import html

from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    DateCandidate,
    DateConfidence,
    DateKind,
    DeclaredDate,
)
from civiscope_api.contracts.common import check_http_url

MAX_DATE_CANDIDATES = 20
MAX_ALTERNATES = 50
MAX_LANGUAGE_EVIDENCE = 10
TEXT_DATE_WINDOW = 2_500
"""Visible dates are read only near the top of the text, before related-content lists."""
AGREEMENT_DAYS = 1
MAX_TIME_ELEMENTS = 3
"""Later <time> elements are mostly change histories and related items."""

_LANGUAGE_TAG = re.compile(r"^(?:[a-z]{2,3}(?:-[a-z0-9]{1,8})*|x-default)$")
_ISO_DAY = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})")
PUBLISHED_META = (
    ("property", "article:published_time"),
    ("property", "og:article:published_time"),
    ("itemprop", "datePublished"),
    ("name", "dcterms.created"),
    ("name", "dcterms.date"),
    ("name", "dc.date"),
    ("name", "publication_date"),
    ("name", "date"),
    ("name", "pubdate"),
)
"""Meta fields read as a publication date, in the order the collector picks from them."""
_PDF_DATE = re.compile(r"^D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(Z|[+-]\d{2}'?\d{2}'?)?")
_JSON_LD_DATES = (("datePublished", DateKind.PUBLISHED), ("dateModified", DateKind.MODIFIED))
_MODIFIED_META = (
    ("property", "article:modified_time"),
    ("property", "og:updated_time"),
    ("itemprop", "dateModified"),
    ("name", "dcterms.modified"),
    ("name", "last-modified"),
    ("name", "modificationdate"),
)
_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("january", "janvier"),
            ("february", "février", "fevrier"),
            ("march", "mars"),
            ("april", "avril"),
            ("may", "mai"),
            ("june", "juin"),
            ("july", "juillet"),
            ("august", "août", "aout"),
            ("september", "septembre"),
            ("october", "octobre"),
            ("november", "novembre"),
            ("december", "décembre", "decembre"),
        ),
        start=1,
    )
    for name in names
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DAY_MONTH_YEAR = rf"(\d{{1,2}})(?:er)?\s+({_MONTH})\s+(\d{{4}})"
_PUBLISHED_LABEL = r"publié\s+le|publiée\s+le|published(?:\s+on)?|date\s+de\s+publication"
_MODIFIED_LABEL = r"mis\s+à\s+jour\s+le|modifié\s+le|last\s+updated|updated(?:\s+on)?"
_LABELLED = re.compile(
    rf"(?P<label>{_PUBLISHED_LABEL}|{_MODIFIED_LABEL})\s*:?\s*{_DAY_MONTH_YEAR}", re.IGNORECASE
)
_LABEL_ONLY = re.compile(rf"^\s*(?P<label>{_PUBLISHED_LABEL}|{_MODIFIED_LABEL})\s*:?\s*$", re.I)
_DATE_ONLY = re.compile(rf"^\s*{_DAY_MONTH_YEAR}\s*$", re.IGNORECASE)
_MODIFIED_WORDS = re.compile(_MODIFIED_LABEL, re.IGNORECASE)


@dataclass(frozen=True)
class PageDeclarations:
    canonical_url: str | None = None
    language_evidence: tuple[tuple[str, str], ...] = ()
    """(normalised tag, source field), in order of precedence."""
    alternates: tuple[tuple[str, str], ...] = ()
    """(normalised tag, URL) from hreflang links."""
    date_candidates: tuple[DateCandidate, ...] = ()
    notes: tuple[str, ...] = field(default=())


def normalise_language(value: str | None) -> str | None:
    """``fr_FR`` and ``FR-fr`` become ``fr-fr``; anything that is not a tag becomes None."""
    tag = (value or "").strip().lower().replace("_", "-")
    return tag if tag and len(tag) <= 35 and _LANGUAGE_TAG.match(tag) else None


def page_declarations(
    document: html.HtmlElement,
    root: html.HtmlElement,
    *,
    base: str,
    text: str,
    passages: Sequence[tuple[int, int]],
    content_language: str | None = None,
) -> PageDeclarations:
    evidence, notes = _language_evidence(document, content_language)
    return PageDeclarations(
        canonical_url=_canonical(document, base),
        language_evidence=evidence,
        alternates=_alternates(document, base),
        date_candidates=tuple(
            islice(_date_candidates(document, root, text, passages), MAX_DATE_CANDIDATES)
        ),
        notes=notes,
    )


def _url(href: str, base: str) -> str | None:
    """A normalised URL that also passes the contract's URL check, or None."""
    url = normalize_url(href, base=base)
    if url is None:
        return None
    try:
        check_http_url(url)
    except ValueError:
        return None
    return url


def _canonical(document: html.HtmlElement, base: str) -> str | None:
    for element in document.iter("link"):
        if "canonical" in (element.get("rel") or "").lower().split():
            return _url(element.get("href", ""), base)
    return None


def _alternates(document: html.HtmlElement, base: str) -> tuple[tuple[str, str], ...]:
    found: dict[tuple[str, str], None] = {}
    for element in document.iter("link"):
        if "alternate" not in (element.get("rel") or "").lower().split():
            continue
        language = normalise_language(element.get("hreflang"))
        url = _url(element.get("href", ""), base)
        if language and url:
            found.setdefault((language, url))
            if len(found) >= MAX_ALTERNATES:
                break
    return tuple(found)


def _language_evidence(
    document: html.HtmlElement, content_language: str | None
) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...]]:
    declared: list[tuple[str | None, str, str]] = [
        (document.get("lang"), "html:lang", document.get("lang") or ""),
        (
            document.get("{http://www.w3.org/XML/1998/namespace}lang") or document.get("xml:lang"),
            "html:xml:lang",
            "",
        ),
    ]
    # A header may list several languages: the first one is the document's main language.
    header = (content_language or "").split(",")[0]
    declared.append((header, "http:content-language", header))
    for element in document.iter("meta"):
        equiv = (element.get("http-equiv") or "").strip().lower()
        name = (element.get("name") or "").strip().lower()
        prop = (element.get("property") or "").strip().lower()
        content = element.get("content")
        if equiv == "content-language" or name == "language":
            declared.append((content, "meta:content-language", content or ""))
        elif prop == "og:locale":
            declared.append((content, "meta:og:locale", content or ""))
    evidence: dict[tuple[str, str], None] = {}
    notes: list[str] = []
    for raw, source, shown in declared:
        if raw is None or not raw.strip():
            continue
        tag = normalise_language(raw)
        if tag is None:
            notes.append(f"{source} is not a language tag: {shown.strip()[:40]!r}")
            continue
        evidence.setdefault((tag, source))
        if len(evidence) >= MAX_LANGUAGE_EVIDENCE:
            break
    primaries = {tag.split("-")[0] for tag, _ in evidence}
    if len(primaries) > 1:
        listed = ", ".join(f"{source} {tag}" for tag, source in evidence)
        notes.append(f"the page declares more than one language: {listed}"[:300])
    return tuple(evidence), tuple(notes)


# --- dates -------------------------------------------------------------------------------------


def calendar_day(raw: str) -> date | None:
    """The day a date string names in its own time zone, without converting it."""
    match = _ISO_DAY.match(raw)
    if match:
        try:
            return date(int(match[1]), int(match[2]), int(match[3]))
        except ValueError:
            return None
    try:
        return parsedate_to_datetime(raw).date()
    except (TypeError, ValueError, IndexError):
        return None


def _instant(raw: str) -> datetime | None:
    try:
        try:
            parsed = datetime.fromisoformat(raw.strip())
        except ValueError:
            parsed = parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError, IndexError):
        return None
    if parsed.tzinfo is None or ("T" not in raw and ":" not in raw):
        return None
    try:
        return parsed.astimezone(UTC)
    except (OverflowError, ValueError):
        return None


def _candidate(
    raw: str, kind: DateKind, source_field: str, written: date | None = None
) -> DateCandidate | None:
    raw = " ".join(raw.split())[:200]
    if not raw:
        return None
    day = written or calendar_day(raw)
    instant = None if written else _instant(raw)
    if day is None and instant is None:
        return None
    return DateCandidate(
        raw=raw, kind=kind, source_field=source_field[:80], calendar_date=day, parsed=instant
    )


def _meta_values(document: html.HtmlElement) -> Iterable[tuple[str, str, str]]:
    for element in document.iter("meta"):
        content = (element.get("content") or "").strip()
        if not content:
            continue
        for attribute in ("property", "name", "itemprop"):
            name = (element.get(attribute) or "").strip()
            if name:
                yield attribute, name, content


def _date_candidates(
    document: html.HtmlElement,
    root: html.HtmlElement,
    text: str,
    passages: Sequence[tuple[int, int]],
) -> Iterable[DateCandidate]:
    published = {(a, n.lower()) for a, n in PUBLISHED_META}
    modified = {(a, n.lower()) for a, n in _MODIFIED_META}
    seen: set[tuple[str, str]] = set()

    def emit(
        raw: str, kind: DateKind, source_field: str, written: date | None = None
    ) -> Iterable[DateCandidate]:
        # Only the first visible date under each label is the page's own: later ones are
        # usually listings of other pages ("Publié le ..." under each related item).
        key = (source_field, "" if written else raw.strip())
        if key in seen:
            return
        seen.add(key)
        if candidate := _candidate(raw, kind, source_field, written):
            yield candidate

    for attribute, name, content in _meta_values(document):
        key = (attribute, name.lower())
        if key in published:
            yield from emit(content, DateKind.PUBLISHED, f"meta:{name}")
        elif key in modified:
            # Some sites prefix the value ("modified 2026-11-26"): keep the date part only.
            value = content.split()[-1] if content.split() else content
            yield from emit(value, DateKind.MODIFIED, f"meta:{name}")
    for script in document.iter("script"):
        if (script.get("type") or "").strip().lower() != "application/ld+json":
            continue
        try:
            data = json.loads(script.text or "")
        except (ValueError, RecursionError):
            continue
        for key, kind in (
            ("datePublished", DateKind.PUBLISHED),
            ("dateModified", DateKind.MODIFIED),
        ):
            for value in _find_all(data, key):
                yield from emit(value, kind, f"json-ld:{key}")
    times = (element.get("datetime") for element in root.iter("time"))
    for value in [value for value in times if value][:MAX_TIME_ELEMENTS]:
        yield from emit(value, DateKind.PUBLISHED, "html:time[datetime]")
    yield from _text_dates(text, passages, emit)


def _text_dates(text: str, passages: Sequence[tuple[int, int]], emit) -> Iterable[DateCandidate]:
    pending_label: str | None = None
    for start, end in passages:
        if start >= TEXT_DATE_WINDOW:
            break
        passage = text[start:end]
        if pending_label is not None and (match := _DATE_ONLY.match(passage)):
            yield from _text_candidate(match, pending_label, emit)
            pending_label = None
            continue
        pending_label = None
        if label := _LABEL_ONLY.match(passage):
            pending_label = label["label"]
            continue
        for match in _LABELLED.finditer(passage):
            yield from _text_candidate(match, match["label"], emit, offset=1)
        if match := _DATE_ONLY.match(passage):
            yield from _text_candidate(match, None, emit)


def _text_candidate(match: re.Match, label: str | None, emit, offset: int = 0):
    day, month, year = match.group(1 + offset), match.group(2 + offset), match.group(3 + offset)
    try:
        written = date(int(year), _MONTHS[month.lower()], int(day))
    except (KeyError, ValueError):
        return
    if label is None:
        source, kind = "text:date", DateKind.PUBLISHED
    else:
        label = " ".join(label.lower().split())
        kind = DateKind.MODIFIED if _MODIFIED_WORDS.fullmatch(label) else DateKind.PUBLISHED
        source = f"text:{label}"
    yield from emit(match.group(0), kind, source, written)


def _find_all(data: object, key: str, depth: int = 0) -> Iterable[str]:
    if depth > 6:
        return
    if isinstance(data, dict):
        value = data.get(key)
        if isinstance(value, str):
            yield value
        children: list[object] = [v for k, v in data.items() if k != key]
    elif isinstance(data, list):
        children = data[:50]
    else:
        return
    for child in children:
        yield from _find_all(child, key, depth + 1)


def pdf_date_candidate(raw: str, key: str) -> DateCandidate | None:
    """A PDF info date (``D:20261110161943+01'00'``). It says when the file was made, which is
    not always when it was published, so it never sets declared_published_at."""
    match = _PDF_DATE.match(raw.strip())
    if not match:
        return None
    year, month, day, hour, minute, second, zone = match.groups()
    try:
        written = date(int(year), int(month or 1), int(day or 1))
    except ValueError:
        return None
    parsed = None
    if day and hour and zone:
        offset = "+00:00" if zone == "Z" else f"{zone[:3]}:{zone.replace("'", '')[3:5]}"
        parsed = _instant(f"{written.isoformat()}T{hour}:{minute or '00'}:{second or '00'}{offset}")
    kind = DateKind.PUBLISHED if key == "CreationDate" else DateKind.MODIFIED
    return DateCandidate(
        raw=raw.strip()[:200],
        kind=kind,
        source_field=f"pdf:{key}",
        calendar_date=written if day else None,
        parsed=parsed,
    )


def _family(source_field: str) -> str:
    return source_field.split(":", 1)[0]


def date_confidence(
    declared: DeclaredDate | None, candidates: Sequence[DateCandidate]
) -> tuple[DateConfidence | None, tuple[str, ...]]:
    """Confidence in the date the collector chose, and the disagreements behind it."""
    notes: list[str] = []
    if declared is None:
        return None, ()
    day = calendar_day(declared.raw)
    family = _family(declared.source_field)
    if declared.parsed is not None and day is not None and declared.parsed.date() != day:
        notes.append(
            f"{declared.source_field} {declared.raw} is {day.isoformat()} where it was written "
            f"and {declared.parsed.date().isoformat()} in UTC"
        )
    others = [
        c
        for c in candidates
        if c.kind is DateKind.PUBLISHED
        and c.calendar_date is not None
        and not (c.source_field == declared.source_field and c.raw == declared.raw)
    ]
    agree = day is not None and any(
        abs((c.calendar_date - day).days) <= AGREEMENT_DAYS and _family(c.source_field) != family
        for c in others
    )
    disagree = [
        c
        for c in others
        if day is not None
        and c.source_field != "text:date"  # a bare date may be an event date, not a byline
        and abs((c.calendar_date - day).days) > AGREEMENT_DAYS
    ]
    for c in disagree[:3]:
        notes.append(
            f"{declared.source_field} says {day} but {c.source_field} says {c.calendar_date}"
        )
    for c in candidates:
        if c.kind is DateKind.MODIFIED and day and c.calendar_date and c.calendar_date < day:
            notes.append(f"{c.source_field} {c.calendar_date} precedes the publication date")
            break
    if day is None or declared.parsed is None and not agree or disagree or family == "text":
        confidence = DateConfidence.LOW
    elif agree:
        confidence = DateConfidence.HIGH
    else:
        confidence = DateConfidence.MEDIUM
    return confidence, tuple(note[:300] for note in notes)
