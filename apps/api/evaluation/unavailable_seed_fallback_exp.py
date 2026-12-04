"""Standalone experiment: bounded, privacy-preserving fallback for unavailable seed URLs.

Motivated by production case 9c11cc48d8554107b0fe5a4118eecee7 (NYT seed could not be collected).
This module is an independent prototype and NOT wired into the production collector.

Design invariants:
- Never bypasses robots.txt, paywalls, or access checks; never queries or fetches paywall-bypass
  proxies or web archives of the blocked original.
- Never sends raw citizen question text; derives queries strictly from the public seed URL slug
  (scrubbed) plus closed-vocabulary QueryFocus codes.
- Fails closed on opaque URLs (< 2 alphabetic slug tokens).
- Excludes the unavailable seed's origin and marks collected pages strictly as independent
  alternative reporting (RunStatus.PARTIAL, never promoted to SEED).

Usage:
    cd apps/api
    uv run --frozen python evaluation/unavailable_seed_fallback_exp.py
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

_URL_DATE_PATH = re.compile(r"/(?P<year>(?:19|20)\d{2})/(?P<month>0[1-9]|1[0-2])(?:/\d{2})?/")
_SLUG_STOP = frozenset(
    {
        "html",
        "htm",
        "amp",
        "article",
        "articles",
        "news",
        "story",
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
    }
)
_BYPASS_ARCHIVE_HOSTS = frozenset(
    {
        "archive.is",
        "archive.ph",
        "archive.today",
        "archive.md",
        "web.archive.org",
        "12ft.io",
        "removepaywall.com",
        "webcache.googleusercontent.com",
    }
)
MIN_SLUG_TOKENS = 2


@dataclass(frozen=True)
class FallbackPlan:
    eligible: bool
    reason: str
    queries: tuple[str, ...]
    excluded_origin: str
    provenance_notice: str


def extract_public_url_slug_tokens(seed_url: str) -> tuple[list[str], str | None, int | None]:
    """Extract scrubbed topic tokens, year, and 0-based month from a public URL path."""
    parts = urlsplit(seed_url)
    path = _SENSITIVE_PATTERN.sub(" ", unquote(parts.path))
    year: str | None = None
    month_idx: int | None = None
    date_match = _URL_DATE_PATH.search(path)
    if date_match:
        year = date_match.group("year")
        month_idx = int(date_match.group("month")) - 1
    else:
        years = YEAR.findall(path)
        if years:
            year = years[0]

    # Use the final meaningful path segment (article slug) to avoid section/category noise.
    segments = [seg for seg in path.split("/") if seg]
    slug = segments[-1] if segments else ""
    slug = re.sub(r"\.[a-z0-9]{1,5}$", "", slug, flags=re.I)
    raw_tokens = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3,24}", slug)
    tokens: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        low = tok.casefold()
        if low in _SLUG_STOP or low in seen:
            continue
        seen.add(low)
        tokens.append(tok)
    return tokens[:5], year, month_idx


def plan_unavailable_seed_fallback(
    seed_url: str,
    seed_failure_reason: str,
    focus: QueryFocus | None = None,
    *,
    max_queries: int = 2,
) -> FallbackPlan:
    """Build a bounded, privacy-preserving fallback query plan when the seed cannot be fetched."""
    excluded = origin_of(seed_url)
    slug_tokens, year, month_idx = extract_public_url_slug_tokens(seed_url)
    if len(slug_tokens) < MIN_SLUG_TOKENS:
        return FallbackPlan(
            eligible=False,
            reason="unavailable seed URL has no informative public slug; failing closed",
            queries=(),
            excluded_origin=excluded,
            provenance_notice=(
                f"Submitted seed ({seed_url}) could not be collected ({seed_failure_reason}). "
                "No fallback search was run because the URL carries no public topic slug."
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
        q = _join_bounded(_dedupe_tokens(regions, slug_tokens, month_word, year_word, cues))
        if q and q not in queries:
            queries.append(q)

    return FallbackPlan(
        eligible=bool(queries),
        reason="alternative reporting search from public URL slug and closed focus codes",
        queries=tuple(queries[:max_queries]),
        excluded_origin=excluded,
        provenance_notice=(
            f"Submitted seed ({seed_url}) could not be collected ({seed_failure_reason}) and was "
            "not bypassed. Collected documents are independent alternative reporting discovered "
            "from the public URL slug and closed focus codes, not the unavailable original."
        ),
    )


def is_permitted_fallback_candidate(url: str, *, excluded_origin: str) -> bool:
    """Reject the blocked seed origin and paywall-bypass/archive mirrors."""
    if origin_of(url) == excluded_origin:
        return False
    host = (urlsplit(url).hostname or "").lower()
    return host not in _BYPASS_ARCHIVE_HOSTS


def main() -> None:
    examples = [
        (
            "NYT readable slug + EN question",
            "https://www.nytimes.com/2025/11/14/world/europe/france-unemployment-rate-rises.html",
            "HTTP 403 / access check",
            QueryFocus.from_question(
                "What was France's unemployment rate in Q3 2025? Private: John Doe"
            ),
        ),
        (
            "NYT readable slug + FR question",
            "https://www.nytimes.com/2025/10/22/arts/design/louvre-reopens-after-crown-jewels-heist.html",
            "blocked by robots.txt",
            QueryFocus.from_question("Quand le musée du Louvre a-t-il rouvert au public ?"),
        ),
        (
            "Opaque URL slug (must fail closed)",
            "https://www.nytimes.com/2025/11/14/99887766.html",
            "HTTP 403 / access check",
            QueryFocus.from_question("What happened in this article?"),
        ),
    ]
    for label, url, reason, focus in examples:
        plan = plan_unavailable_seed_fallback(url, reason, focus)
        print(f"=== {label} ===")
        print(f"  eligible={plan.eligible}  excluded={plan.excluded_origin}")
        print(f"  queries={plan.queries}")
        print(f"  notice={plan.provenance_notice}")
    assert not is_permitted_fallback_candidate(
        "https://archive.is/abcde", excluded_origin="https://www.nytimes.com"
    )
    assert not is_permitted_fallback_candidate(
        "https://www.nytimes.com/other", excluded_origin="https://www.nytimes.com"
    )
    assert is_permitted_fallback_candidate(
        "https://www.insee.fr/fr/statistiques/8670123", excluded_origin="https://www.nytimes.com"
    )
    print("\nAll fallback guardrail checks passed.")


if __name__ == "__main__":
    main()
