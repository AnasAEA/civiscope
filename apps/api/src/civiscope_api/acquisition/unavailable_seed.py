"""Bounded, privacy-preserving fallback discovery when a seed article cannot be collected.

Opt-in only (disabled by default). Designed for cases where a public seed URL fails collection
due to publisher access checks (e.g. HTTP 403 bot challenge), robots.txt disallow, paywalls, or
oversized responses (> 1 MB), without bypassing publisher restrictions or pretending the original
article was collected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from civiscope_api.acquisition.question_focus import MONTHS, YEAR, QueryFocus
from civiscope_api.acquisition.urls import origin_of
from civiscope_api.acquisition.web_search import (
    _QUERY_CUES,
    _QUERY_ORDER,
    _REGION_QUERY_TERMS,
    _SENSITIVE_PATTERN,
    _dedupe_tokens,
    _join_bounded,
)
from civiscope_api.contracts import FetchStatus

_URL_DATE_PATH = re.compile(r"/(?P<year>(?:19|20)\d{2})/(?P<month>0[1-9]|1[0-2])(?:/\d{2})?/")
_PRIVATE_PATH_SEGMENTS = frozenset(
    {
        "account",
        "accounts",
        "auth",
        "callback",
        "invite",
        "invitations",
        "login",
        "member",
        "members",
        "oauth",
        "private",
        "reset",
        "reset-password",
        "secret",
        "session",
        "sessions",
        "signin",
        "sso",
        "token",
        "tokens",
        "unsubscribe",
        "user",
        "users",
        "verify",
    }
)
_SLUG_STOP = frozenset(
    {
        "html",
        "htm",
        "php",
        "aspx",
        "amp",
        "article",
        "articles",
        "news",
        "story",
        "stories",
        "world",
        "business",
        "economy",
        "europe",
        "politics",
        "science",
        "sports",
        "opinion",
        "live",
        "index",
        "the",
        "and",
        "for",
        "with",
        "from",
        "after",
        "over",
        "into",
        "les",
        "des",
        "une",
        "dans",
        "pour",
        "sur",
        "avec",
        "par",
    }
)
_BYPASS_ARCHIVE_HOSTS = frozenset(
    {
        "archive.is",
        "archive.ph",
        "archive.today",
        "archive.md",
        "archive.org",
        "web.archive.org",
        "12ft.io",
        "removepaywall.com",
        "webcache.googleusercontent.com",
        "translate.google.com",
        "ampproject.org",
        "cdn.ampproject.org",
        "smry.ai",
        "freedium.cfd",
    }
)
_HEX_OR_RANDOM_TOKEN = re.compile(r"^(?:[0-9a-f]{8,}|[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*)$", re.I)
_PUBLIC_EDITORIAL_SEGMENTS = frozenset(
    {
        "actualites",
        "article",
        "articles",
        "bulletins",
        "business",
        "communiques",
        "culture",
        "economie",
        "economy",
        "europe",
        "monde",
        "news",
        "news-release",
        "politics",
        "press-release",
        "press-releases",
        "science",
        "sport",
        "sports",
        "statistiques",
        "stories",
        "story",
        "world",
    }
)
MIN_SLUG_TOKENS = 3

ELIGIBLE_SEED_FAILURE_STATUSES = frozenset(
    {
        FetchStatus.ACCESS_CHECK,
        FetchStatus.HTTP_ERROR,
        FetchStatus.RESPONSE_TOO_LARGE,
        FetchStatus.BLOCKED_BY_ROBOTS,
        FetchStatus.LOGIN_REQUIRED,
        FetchStatus.TIMEOUT,
        FetchStatus.NETWORK_ERROR,
    }
)


@dataclass(frozen=True)
class UnavailableSeedPlan:
    eligible: bool
    reason: str
    queries: tuple[str, ...]
    slug_tokens: tuple[str, ...]
    target_year: str | None
    excluded_origin: str
    provenance_notice: str


def _registrable_suffix(host: str) -> str:
    parts = [p for p in host.lower().strip(".").split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if parts[-1] in {"uk", "au", "nz", "jp", "br"} and parts[-2] in {"co", "gov", "org", "ac"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def extract_public_url_slug(
    seed_url: str,
) -> tuple[tuple[str, ...], str | None, int | None, str | None]:
    """Return (slug_tokens, year, month_idx, rejection_reason) from a public URL path."""
    parts = urlsplit(seed_url)
    raw_path = unquote(parts.path)
    segments = [seg for seg in raw_path.split("/") if seg]
    if not segments:
        return (), None, None, "URL has no article path"

    # Reject private/capability-style paths before extracting any tokens.
    for seg in segments:
        low = seg.lower()
        if low in _PRIVATE_PATH_SEGMENTS or _SENSITIVE_PATTERN.search(seg):
            return (), None, None, "URL path contains a private or sensitive token"

    year: str | None = None
    month_idx: int | None = None
    date_match = _URL_DATE_PATH.search(raw_path)
    if date_match:
        year = date_match.group("year")
        month_idx = int(date_match.group("month")) - 1
    else:
        years = YEAR.findall(raw_path)
        if years:
            year = years[0]

    slug_index = len(segments) - 1
    if (
        segments[slug_index].lower() in {"index.html", "index.htm", "index.php", "amp"}
        and len(segments) >= 2
    ):
        slug_index -= 1
    prefix_segments = {seg.lower() for seg in segments[:slug_index]}
    has_editorial_structure = bool(date_match) or bool(prefix_segments & _PUBLIC_EDITORIAL_SEGMENTS)
    if not has_editorial_structure:
        return (
            (),
            year,
            month_idx,
            "URL path does not positively establish public editorial structure",
        )

    slug_segment = segments[slug_index]
    slug = re.sub(r"\.[a-z0-9]{1,5}$", "", slug_segment, flags=re.I)
    if "-" not in slug or "_" in slug or any(ch.isupper() for ch in slug):
        return (), year, month_idx, "URL slug is not a lowercase hyphenated editorial slug"

    pieces = [piece for piece in slug.split("-") if piece]
    tokens: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        if _HEX_OR_RANDOM_TOKEN.match(piece):
            continue
        if not re.fullmatch(r"[a-zà-öø-ÿ]{3,24}", piece):
            continue
        low = piece.casefold()
        if low in _SLUG_STOP or low in seen:
            continue
        seen.add(low)
        tokens.append(piece)

    if len(tokens) < MIN_SLUG_TOKENS:
        return (), year, month_idx, "URL slug has fewer than 3 public topic tokens"
    return tuple(tokens[:5]), year, month_idx, None


def plan_unavailable_seed_fallback(
    seed_url: str,
    seed_failure_reason: str,
    focus: QueryFocus | None = None,
    *,
    max_queries: int = 2,
) -> UnavailableSeedPlan:
    """Build bounded alternative-reporting queries from a public URL slug + closed focus codes."""
    excluded = origin_of(seed_url)
    slug_tokens, year, month_idx, rejection = extract_public_url_slug(seed_url)
    if rejection is not None:
        return UnavailableSeedPlan(
            eligible=False,
            reason=rejection,
            queries=(),
            slug_tokens=(),
            target_year=year,
            excluded_origin=excluded,
            provenance_notice=(
                f"Submitted seed ({seed_url}) could not be collected ({seed_failure_reason}). "
                f"Fallback search skipped: {rejection}."
            ),
        )

    queries: list[str] = []
    languages = (focus.language, "en" if focus.language == "fr" else "fr") if focus else ("en",)
    for variant in languages:
        if len(queries) >= max_queries:
            break
        aliases = _QUERY_CUES[variant]
        cues = (
            [
                word
                for cue in _QUERY_ORDER
                if cue in focus.cues and cue in aliases
                for word in aliases[cue].split()
            ]
            if focus
            else []
        )
        regions = (
            [
                word
                for r in sorted(focus.regions())[:1]
                if r in _REGION_QUERY_TERMS
                for word in _REGION_QUERY_TERMS[r][variant == "en"].split()
            ]
            if focus
            else []
        )
        month_word = [MONTHS[month_idx][variant == "fr"]] if month_idx is not None else []
        year_word = [year] if year else []
        query = _join_bounded(
            _dedupe_tokens(regions, list(slug_tokens), month_word, year_word, cues)
        )
        if query and query not in queries:
            queries.append(query)

    return UnavailableSeedPlan(
        eligible=bool(queries),
        reason="alternative reporting search from public URL slug and closed focus codes",
        queries=tuple(queries[:max_queries]),
        slug_tokens=slug_tokens,
        target_year=year,
        excluded_origin=excluded,
        provenance_notice=(
            f"Submitted seed ({seed_url}) could not be collected ({seed_failure_reason}) and was "
            "not bypassed. Collected documents are independent alternative reporting discovered "
            "from the public URL slug and closed focus codes, not the unavailable original; "
            "no claim comparisons were generated against the unavailable article."
        ),
    )


def is_permitted_fallback_url(url: str, *, seed_url: str) -> bool:
    """Reject the blocked seed's publisher family and paywall-bypass or archive mirrors."""
    seed_host = (urlsplit(seed_url).hostname or "").lower()
    cand_host = (urlsplit(url).hostname or "").lower()
    if not cand_host:
        return False
    if origin_of(url) == origin_of(seed_url):
        return False
    if seed_host and _registrable_suffix(cand_host) == _registrable_suffix(seed_host):
        return False
    return not any(
        cand_host == blocked or cand_host.endswith(f".{blocked}")
        for blocked in _BYPASS_ARCHIVE_HOSTS
    )
