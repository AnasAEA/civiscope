"""Opt-in, claim-driven general public-web discovery with pluggable search providers.

Extends PublicLinkSource with targeted queries derived from extracted claims in the acquired
seed artifact, primary-source prioritization without a fixed publisher allowlist, and strict
search-query provenance. Search snippets are used only to rank candidate URLs; evidence spans
still come exclusively from full fetched publisher originals.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Protocol
from urllib.parse import quote, urlencode, urlsplit

from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH
from pydantic import SecretStr

from civiscope_api.acquisition.external import (
    external_url_policy,
    is_public_external_url,
)
from civiscope_api.acquisition.fetch import JSON_TYPES
from civiscope_api.acquisition.public_links import MAX_DOCUMENTS, MAX_ORIGINS, PublicLinkSource
from civiscope_api.acquisition.question_focus import (
    EVENT,
    MONTHS,
    YEAR,
    QueryFocus,
    facets,
    market,
    months,
    navigation,
)
from civiscope_api.acquisition.rank import MIN_DISCOVERY_RELEVANCE, relevance, terms, url_words
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.urls import normalize_url, origin_of
from civiscope_api.contracts import (
    ArtifactPassageStructure,
    ArtifactVersion,
    DiscoveryMethod,
    OriginRule,
    SourcePolicy,
)
from civiscope_api.gaps.claims import extract_claims

SEARCH_POLICY_VERSION = "2-search"
MAX_CLAIM_QUERIES = 2
MAX_QUERY_CHARS = 100
MAX_QUERY_TOKENS = 8
MAX_PROVIDER_RESULTS = 8
DEFAULT_RESERVED_SEARCH_PAGES = 2
DEFAULT_GLOBAL_DAILY_QUOTA = 50
DEFAULT_GLOBAL_TOTAL_QUOTA = 200

_SENSITIVE_PATTERN = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|\b(?:tvly|BSA|sk|pk|ghp|AIza)[A-Za-z0-9_-]{8,}\b"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|\b(?:token|api[_-]?key|secret|password)=\S+",
    re.I,
)

_STOPWORDS = (
    frozenset(STOPWORDS_EN)
    | frozenset(STOPWORDS_FRENCH)
    | {
        "about",
        "above",
        "after",
        "also",
        "according",
        "article",
        "between",
        "could",
        "first",
        "from",
        "have",
        "into",
        "more",
        "most",
        "news",
        "other",
        "over",
        "page",
        "report",
        "reported",
        "said",
        "says",
        "show",
        "shows",
        "some",
        "than",
        "that",
        "their",
        "there",
        "these",
        "this",
        "through",
        "under",
        "were",
        "when",
        "which",
        "while",
        "with",
        "would",
    }
)

_TOKEN = re.compile(
    r"\b(?:19|20)\d{2}/[A-Z]+/\d+\b"
    r"|\d+(?:[.,]\d+)?(?:\s*(?:%|[°º]\s*[CFK]\b))?"
    r"|[^\W\d_][\w-]{1,24}"
)

_TIMESTAMP_PATTERN = re.compile(r"\b\d{1,2}:\d{2}\b")
_CASE_REF_PATTERN = re.compile(r"\b(?:19|20)\d{2}/[A-Z]+/\d+\b")
_RECORD_CUES = frozenset(
    {
        "article",
        "articles",
        "règlement",
        "règlements",
        "reglement",
        "reglements",
        "regulation",
        "regulations",
        "décision",
        "decision",
        "sentence",
        "award",
        "appel",
        "appeal",
        "tribunal",
        "arbitral",
        "cour",
        "court",
        "commission",
        "statut",
        "statuts",
        "loi",
        "décret",
        "arrêt",
        "order",
        "ruling",
        "judgment",
        "statute",
    }
)

# Domain suffixes and host patterns that commonly host primary documents, official statistics,
# standards, or peer-reviewed research. Used only as a ranking boost, never as an allowlist.
_PRIMARY_SUFFIXES = (
    ".gov",
    ".gov.uk",
    ".gov.au",
    ".gov.ca",
    ".gouv.fr",
    ".europa.eu",
    ".int",
    ".edu",
    ".ac.uk",
)
_PRIMARY_HOSTS = frozenset(
    {
        "climate.copernicus.eu",
        "atmosphere.copernicus.eu",
        "www.metoffice.gov.uk",
        "public.wmo.int",
        "www.ipcc.ch",
        "www.oecd.org",
        "www.worldbank.org",
        "www.un.org",
        "www.who.int",
        "www.esa.int",
        "cnes.fr",
        "arxiv.org",
        "www.nature.com",
        "www.science.org",
        "pmc.ncbi.nlm.nih.gov",
        "pubmed.ncbi.nlm.nih.gov",
        "www.rfc-editor.org",
        "www.w3.org",
        "datatracker.ietf.org",
        "www.chromium.org",
    }
)
_PRIMARY_PATH_MARKERS = (
    "/report",
    "/reports/",
    "/dataset",
    "/datasets/",
    "/statistics",
    "/publications/",
    "/documents/",
    "/official-documents/",
    "/decisions/",
    "/jurisprudence/",
    "/regulations/",
    "/reglements/",
    "/sentences/",
    "/awards/",
    "/news-release/",
    "/press-release",
    "/science/",
    "/research/",
    "/articles/",
    "/docs/",
)
_DEPRIORITIZED_HOSTS = frozenset(
    {
        "www.facebook.com",
        "facebook.com",
        "x.com",
        "twitter.com",
        "www.instagram.com",
        "www.tiktok.com",
        "www.youtube.com",
        "youtu.be",
        "www.reddit.com",
        "reddit.com",
        "www.pinterest.com",
        "www.linkedin.com",
    }
)


def _clean_tokens(text: str) -> list[str]:
    sanitized = _SENSITIVE_PATTERN.sub(" ", text)
    found: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN.finditer(sanitized):
        raw = match.group(0).strip()
        if not raw:
            continue
        compact = re.sub(r"\s+", "", raw.replace("º", "°"))
        key = compact.casefold()
        if key in seen or (key in _STOPWORDS and not any(ch.isdigit() for ch in key)):
            continue
        seen.add(key)
        found.append(compact)
    return found


def _seed_year(seed: ArtifactVersion) -> str | None:
    if seed.declared_published_at is not None:
        if seed.declared_published_at.parsed is not None:
            return str(seed.declared_published_at.parsed.year)
        match = re.search(r"\b(?:19|20)\d{2}\b", seed.declared_published_at.raw)
        if match:
            return match.group(0)
    match = re.search(r"\b(?:19|20)\d{2}\b", seed.title or "")
    return match.group(0) if match else None


def _join_bounded(tokens: list[str], *, max_tokens: int = MAX_QUERY_TOKENS) -> str:
    chosen: list[str] = []
    total = 0
    for token in tokens:
        if len(chosen) >= max_tokens:
            break
        extra = len(token) + (1 if chosen else 0)
        if total + extra > MAX_QUERY_CHARS:
            break
        chosen.append(token)
        total += extra
    return " ".join(chosen)


def _dedupe_tokens(*groups: list[str]) -> list[str]:
    combined: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for token in group:
            low = token.casefold()
            if low not in seen:
                seen.add(low)
                combined.append(token)
    return combined


def _is_byline_noise(quote: str, tokens: list[str]) -> bool:
    if _TIMESTAMP_PATTERN.search(quote) and not any(t.casefold() in _RECORD_CUES for t in tokens):
        non_numeric = [t for t in tokens if not any(ch.isdigit() for ch in t)]
        if len(non_numeric) <= 4:
            return True
    return False


def _acronyms(text: str, tokens: list[str]) -> list[str]:
    parenthesized = re.findall(r"\(([A-Z]{2,6})\)", text)
    short_upper = [t for t in tokens if 2 <= len(t) <= 4 and t.isupper() and t.isalpha()]
    return _dedupe_tokens(parenthesized, short_upper)


def generate_claim_queries(
    seed: ArtifactVersion,
    structure: tuple[ArtifactPassageStructure, ...] = (),
    *,
    max_queries: int = MAX_CLAIM_QUERIES,
) -> tuple[str, ...]:
    """Build bounded public search queries strictly from the acquired seed's claims and title."""
    if max_queries <= 0:
        return ()
    title_text = seed.title or ""
    full_title_tokens = _clean_tokens(title_text)
    title_tokens = full_title_tokens[:4]
    title_acronyms = _acronyms(title_text, full_title_tokens)
    title_record_cues = [t for t in full_title_tokens if t.casefold() in _RECORD_CUES]
    seed_case_refs = _CASE_REF_PATTERN.findall(seed.text[:2500])
    seed_acronyms = _acronyms(seed.text[:1500], _clean_tokens(seed.text[:1500]))
    year = _seed_year(seed)
    claims = extract_claims(seed, structure)
    queries: list[str] = []
    seen_sets: list[set[str]] = []

    def add_query(tokens: list[str]) -> None:
        query = _join_bounded(tokens)
        key_terms = set(terms(query))
        if len(query) < 4 or not key_terms:
            return
        if any(key_terms == prev or key_terms <= prev for prev in seen_sets):
            return
        seen_sets.append(key_terms)
        queries.append(query)

    # Sort claims so regulatory/institutional claims with record cues run ahead of generic ones.
    scored_claims: list[tuple[int, int, str, list[str]]] = []
    for idx, claim in enumerate(claims):
        quote = claim.span.quote
        tokens = _clean_tokens(quote)
        if not tokens or _is_byline_noise(quote, tokens):
            continue
        has_record_cue = any(t.casefold() in _RECORD_CUES for t in tokens)
        scored_claims.append((0 if has_record_cue else 1, idx, quote, tokens))

    for _, _, quote, claim_tokens in sorted(scored_claims):
        if len(queries) >= max_queries:
            break
        record_tokens = [t for t in claim_tokens if t.casefold() in _RECORD_CUES]
        claim_acronyms = _acronyms(quote, claim_tokens)
        numeric = [t for t in claim_tokens if any(ch.isdigit() for ch in t)]
        named = [
            t
            for t in claim_tokens
            if t not in numeric and t not in record_tokens and t not in claim_acronyms
        ]
        if record_tokens:
            # Keep attested issuer/body, record kind, and provision/case identifiers together.
            issuers = _dedupe_tokens(claim_acronyms[:3], title_acronyms[:3], seed_acronyms[:2])[:3]
            provisions = [t for t in numeric if len(t) >= 2 or "/" in t][:3]
            year_anchor = (
                [year] if year and not any(year in t for t in (*provisions, *issuers)) else []
            )
            combined = _dedupe_tokens(
                issuers,
                record_tokens[:3],
                provisions,
                seed_case_refs[:1],
                year_anchor,
                named[:2],
            )
        elif title_record_cues:
            # Institutional decision headline + non-regulatory claim: query the decision record.
            issuers = _dedupe_tokens(title_acronyms[:3], claim_acronyms[:2], seed_acronyms[:2])[:3]
            year_anchor = [year] if year else []
            combined = _dedupe_tokens(
                issuers,
                title_record_cues[:3],
                seed_case_refs[:1],
                year_anchor,
                [t for t in named if len(t) >= 4][:3],
            )
        else:
            # Standard scientific/statistical claim: keep title anchor, quantities/units, and year.
            year_anchor = (
                [year] if year and not any(year in t for t in (*title_tokens, *numeric)) else []
            )
            combined = _dedupe_tokens(title_tokens[:3], numeric[:3], year_anchor, named[:5])
        add_query(combined)

    if len(queries) < max_queries:
        lead_tokens = _clean_tokens(seed.text[:400])
        year_anchor = (
            [year] if year and not any(year in t for t in (*title_tokens, *lead_tokens[:5])) else []
        )
        combined = _dedupe_tokens(title_tokens, year_anchor, lead_tokens)
        add_query(combined)

    return tuple(queries[:max_queries])


_QUERY_CUES = {
    "fr": {
        "winner": "lauréats",
        "men": "masculin",
        "women": "féminin",
        "club": "club",
        "team": "équipe",
        "national": "nationale",
        "player": "joueur",
        "coach": "entraîneur",
        "referee": "arbitre",
        "goalkeeper": "gardien",
        "monthly": "mensuel",
        "annual": "annuel",
        "headline": "global",
        "core": "sous-jacent",
        "adjusted": "désaisonnalisé",
        "launch": "décollage",
        "reopen": "réouverture",
    },
    "en": {
        "winner": "winners",
        "men": "men",
        "women": "women",
        "club": "club",
        "team": "team",
        "national": "national",
        "player": "player",
        "coach": "coach",
        "referee": "referee",
        "goalkeeper": "goalkeeper",
        "monthly": "monthly",
        "annual": "annual",
        "headline": "headline",
        "core": "core",
        "adjusted": "seasonally adjusted",
        "launch": "launch",
        "reopen": "reopening",
    },
}
_QUERY_ORDER = (
    "winner",
    "national",
    "team",
    "club",
    "player",
    "coach",
    "referee",
    "goalkeeper",
    "men",
    "women",
    "monthly",
    "annual",
    "headline",
    "core",
    "adjusted",
    "launch",
    "reopen",
)


def question_queries(
    seed: ArtifactVersion,
    focus: QueryFocus,
    structure: tuple[ArtifactPassageStructure, ...] = (),
    *,
    max_queries: int = MAX_CLAIM_QUERIES,
) -> tuple[str, ...]:
    focus = focus.for_seed(seed)
    title = seed.title or ""
    # The title and lead are public. Only closed-vocabulary codes come from the question.
    lead = _SENSITIVE_PATTERN.sub(" ", f"{title} {seed.text[:850]}")
    event = EVENT.search(lead)
    years = YEAR.findall(title) or YEAR.findall(lead)
    year = years[0] if years else _seed_year(seed)
    title_months = months(title)
    language = "fr" if (seed.language or "").lower().startswith("fr") else focus.language
    languages = (language, "en" if language == "fr" else "fr")
    planned = []
    for variant in languages:
        aliases = _QUERY_CUES[variant]
        if event and "winner" in focus.cues:
            anchors = event[0].split()
        elif "cpi" in focus.cues and "cpi" in facets(lead):
            anchors = ["IPC" if variant == "fr" else "CPI"]
            if "united_states" in market(lead):
                anchors.insert(0, "US")
            if len(title_months) == 1:
                anchors.insert(0, MONTHS[next(iter(title_months))][variant == "fr"])
        else:
            # Keep the named topic from the title while replacing category wording with focus.
            anchors = [word for word in _clean_tokens(title) if not facets(word)][:4]
        query_cues = [
            word
            for cue in _QUERY_ORDER
            if cue in focus.cues and cue in aliases
            for word in aliases[cue].split()
        ]
        if not anchors or not query_cues:
            break
        if variant == "en" and "club" in focus.cues:
            for gender in ("men", "women"):
                if gender in focus.cues:
                    query_cues.remove(aliases[gender])
                    query_cues.insert(query_cues.index(aliases["club"]), aliases[gender])
        if "club" in focus.cues and "team" in focus.cues:
            query_cues = [word for word in query_cues if word != aliases["team"]]
        query = _join_bounded(_dedupe_tokens(anchors, [year] if year else [], query_cues))
        if query and query not in planned:
            planned.append(query)
        # For a same-language statistical release, keep a broad public-article query
        # as the second attempt in case the publisher cannot be fetched.
        if "cpi" in focus.cues and (seed.language or "").lower().startswith(focus.language):
            break
    fallback = generate_claim_queries(seed, structure, max_queries=max_queries - len(planned))
    return tuple(dict.fromkeys([*planned, *fallback]))[:max_queries]


def source_priority_tier(url: str, *, seed_origin: str) -> int:
    """Lower tier number means higher priority. Never excludes a valid public URL."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()
    origin = origin_of(url)

    if host in _DEPRIORITIZED_HOSTS:
        return 4
    if origin == seed_origin:
        return 3
    if host in _PRIMARY_HOSTS or any(host.endswith(suffix) for suffix in _PRIMARY_SUFFIXES):
        return 0
    if any(marker in path for marker in _PRIMARY_PATH_MARKERS):
        return 1
    return 2


class SearchProvider(Protocol):
    name: str
    endpoint: str

    def origin_rule(self) -> OriginRule: ...

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]: ...


def _endpoint_rule(endpoint: str) -> OriginRule:
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.netloc:
        raise ValueError(f"search provider endpoint must be HTTPS: {endpoint}")
    return OriginRule(scheme="https", host=parts.netloc, path_prefixes=(parts.path or "/",))


class SearchQuota(Protocol):
    """Async quota interface for debiting search provider requests before dispatch."""

    async def try_consume(self, investigation_used: int) -> str | None: ...


@dataclass
class LocalProviderQuota:
    """Process-local / file-backed quota for local benchmarks and tests only.

    Not safe for global enforcement across independent Cloud Run job executions; hosted
    deployments must use HostedSearchQuota backed by Firestore preconditions.
    """

    max_per_investigation: int = MAX_CLAIM_QUERIES
    max_global_daily: int = DEFAULT_GLOBAL_DAILY_QUOTA
    max_global_total: int = DEFAULT_GLOBAL_TOTAL_QUOTA
    ledger_path: Path | None = None
    _lock: Lock = field(default_factory=Lock, repr=False)
    _total_used: int = 0
    _daily_used: dict[str, int] = field(default_factory=dict)

    def _load_ledger(self) -> tuple[int, dict[str, int]]:
        if self.ledger_path is None or not self.ledger_path.is_file():
            return self._total_used, dict(self._daily_used)
        try:
            data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            return int(data.get("total", 0)), {
                str(k): int(v) for k, v in (data.get("daily") or {}).items()
            }
        except (OSError, ValueError, TypeError):
            return self._total_used, dict(self._daily_used)

    def _save_ledger(self, total: int, daily: dict[str, int]) -> None:
        self._total_used = total
        self._daily_used = daily
        if self.ledger_path is None:
            return
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ledger_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"total": total, "daily": daily}), encoding="utf-8")
        tmp.replace(self.ledger_path)

    async def try_consume(self, investigation_used: int) -> str | None:
        """Debit one provider request before sending. Returns a reason string if denied."""
        if investigation_used >= self.max_per_investigation:
            return "per-investigation search quota reached"
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        with self._lock:
            total, daily = self._load_ledger()
            if total >= self.max_global_total:
                return "global lifetime search quota exhausted"
            if daily.get(today, 0) >= self.max_global_daily:
                return "global daily search quota exhausted"
            daily[today] = daily.get(today, 0) + 1
            self._save_ledger(total + 1, daily)
            return None


# Backward-compatible local alias.
ProviderQuota = LocalProviderQuota


def _read_secret(env_vars: tuple[str, ...], file_env_var: str) -> SecretStr | None:
    for name in env_vars:
        raw = os.environ.get(name, "").strip()
        if raw:
            return SecretStr(raw)
    file_path = os.environ.get(file_env_var, "").strip()
    if file_path:
        try:
            path = Path(file_path)
            raw = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
        except (OSError, ValueError):
            return None
        if raw:
            return SecretStr(raw)
    return None


@dataclass(frozen=True)
class BraveSearchProvider:
    """Brave Search API (independent index; X-Subscription-Token pinned to api.search.brave.com).

    Note: Brave's standard Search API plans restrict long-term retention/storage of search
    responses; Civiscope stores only fetched publisher originals and endpoint provenance.
    """

    api_key: SecretStr
    endpoint: str = "https://api.search.brave.com/res/v1/web/search"
    max_results: int = MAX_PROVIDER_RESULTS
    name: str = "brave"

    def origin_rule(self) -> OriginRule:
        return _endpoint_rule(self.endpoint)

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        url = f"{self.endpoint}?{urlencode([('q', query), ('count', str(self.max_results))])}"
        body = await context.search_fetch(
            url,
            accept=JSON_TYPES,
            headers={"X-Subscription-Token": self.api_key.get_secret_value()},
        )
        if body is None:
            return []
        try:
            items = json.loads(body).get("web", {}).get("results", [])
        except (ValueError, AttributeError, RecursionError):
            context.note_unavailable(self.endpoint, "brave returned unexpected JSON")
            return []
        return _candidates_from_items(
            items[: self.max_results],
            parent_url=self.endpoint,
            url_key="url",
            title_key="title",
            snippet_key="description",
        )


@dataclass(frozen=True)
class TavilySearchProvider:
    """Tavily Basic Search API (1,000 free credits/mo, no card; raw content and answers off)."""

    api_key: SecretStr
    endpoint: str = "https://api.tavily.com/search"
    max_results: int = MAX_PROVIDER_RESULTS
    name: str = "tavily"

    def origin_rule(self) -> OriginRule:
        return _endpoint_rule(self.endpoint)

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        body = await context.search_fetch(
            self.endpoint,
            method="POST",
            accept=JSON_TYPES,
            headers={"Authorization": f"Bearer {self.api_key.get_secret_value()}"},
            json_body={
                "query": query,
                "search_depth": "basic",
                "max_results": self.max_results,
                "include_raw_content": False,
                "include_answer": False,
            },
        )
        if body is None:
            return []
        try:
            items = json.loads(body).get("results", [])
        except (ValueError, AttributeError, RecursionError):
            context.note_unavailable(self.endpoint, "tavily returned unexpected JSON")
            return []
        return _candidates_from_items(
            items[: self.max_results],
            parent_url=self.endpoint,
            url_key="url",
            title_key="title",
            snippet_key="content",
        )


@dataclass(frozen=True)
class OpenAlexSearchProvider:
    """Keyless OpenAlex API (CC0 metadata) surfacing peer-reviewed primary literature URLs."""

    endpoint: str = "https://api.openalex.org/works"
    max_results: int = 6
    name: str = "openalex"

    def origin_rule(self) -> OriginRule:
        return _endpoint_rule(self.endpoint)

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        params = [
            ("search", query),
            ("per-page", str(self.max_results)),
            ("select", "id,title,doi,open_access,primary_location,publication_date"),
        ]
        url = f"{self.endpoint}?{urlencode(params)}"
        body = await context.search_fetch(url, accept=JSON_TYPES)
        if body is None:
            return []
        try:
            results = json.loads(body).get("results", [])
        except (ValueError, AttributeError, RecursionError):
            context.note_unavailable(self.endpoint, "openalex returned unexpected JSON")
            return []
        found: list[Candidate] = []
        for item in results[: self.max_results]:
            if not isinstance(item, dict):
                continue
            oa_url = (item.get("open_access") or {}).get("oa_url")
            landing = (item.get("primary_location") or {}).get("landing_page_url")
            # Prefer a direct publisher or open-access HTML landing page over a doi.org redirect.
            chosen = next(
                (
                    u
                    for u in (oa_url, landing)
                    if isinstance(u, str)
                    and is_public_external_url(u)
                    and not u.lower().endswith(".pdf")
                    and urlsplit(u).hostname != "doi.org"
                ),
                None,
            )
            if chosen is None:
                continue
            title = item.get("title") if isinstance(item.get("title"), str) else ""
            hint = title[:300]
            found.append(
                Candidate(
                    url=chosen,
                    method=DiscoveryMethod.SEARCH_INDEX,
                    parent_url=self.endpoint,
                    hint=hint,
                )
            )
        return found


@dataclass(frozen=True)
class WikipediaSearchProvider:
    """Keyless English Wikipedia Action API (CC BY-SA) for background and primary references."""

    endpoint: str = "https://en.wikipedia.org/w/api.php"
    max_results: int = 4
    name: str = "wikipedia"

    def origin_rule(self) -> OriginRule:
        return _endpoint_rule(self.endpoint)

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        params = [
            ("action", "query"),
            ("list", "search"),
            ("srsearch", query),
            ("srlimit", str(self.max_results)),
            ("format", "json"),
        ]
        url = f"{self.endpoint}?{urlencode(params)}"
        body = await context.search_fetch(url, accept=JSON_TYPES)
        if body is None:
            return []
        try:
            items = json.loads(body).get("query", {}).get("search", [])
        except (ValueError, AttributeError, RecursionError):
            context.note_unavailable(self.endpoint, "wikipedia returned unexpected JSON")
            return []
        found: list[Candidate] = []
        for item in items[: self.max_results]:
            if not isinstance(item, dict):
                continue
            title = item.get("title")
            if not isinstance(title, str) or not title.strip():
                continue
            slug = quote(title.strip().replace(" ", "_"), safe="()_-.,:")
            page_url = normalize_url(f"https://en.wikipedia.org/wiki/{slug}")
            if page_url is None:
                continue
            snippet = re.sub(r"<[^>]+>", " ", str(item.get("snippet") or ""))
            hint = f"{title} {snippet}"[:300]
            found.append(
                Candidate(
                    url=page_url,
                    method=DiscoveryMethod.SEARCH_INDEX,
                    parent_url=self.endpoint,
                    hint=hint,
                )
            )
        return found


def _candidates_from_items(
    items: list,
    *,
    parent_url: str,
    url_key: str,
    title_key: str,
    snippet_key: str,
) -> list[Candidate]:
    found: list[Candidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_url = item.get(url_key)
        url = normalize_url(raw_url) if isinstance(raw_url, str) else None
        if url is None:
            continue
        title = item.get(title_key) if isinstance(item.get(title_key), str) else ""
        snippet = item.get(snippet_key) if isinstance(item.get(snippet_key), str) else ""
        hint = f"{title} {snippet}".strip()[:300]
        found.append(
            Candidate(
                url=url,
                method=DiscoveryMethod.SEARCH_INDEX,
                parent_url=parent_url,
                hint=hint,
            )
        )
    return found


class SearchCredentialsUnavailable(ValueError):
    pass


def build_search_providers(provider_name: str) -> tuple[SearchProvider, ...]:
    """Instantiate an opt-in search provider profile from env vars or mounted secret files."""
    name = provider_name.strip().lower()
    if name == "keyless-open":
        return (OpenAlexSearchProvider(), WikipediaSearchProvider())
    if name == "openalex":
        return (OpenAlexSearchProvider(),)
    if name == "wikipedia":
        return (WikipediaSearchProvider(),)
    if name == "brave":
        key = _read_secret(("BRAVE_SEARCH_API_KEY", "BRAVE_API_KEY"), "BRAVE_SEARCH_API_KEY_FILE")
        if key is None:
            raise ValueError(
                "BRAVE_SEARCH_API_KEY, BRAVE_API_KEY, or BRAVE_SEARCH_API_KEY_FILE is required"
            )
        return (BraveSearchProvider(api_key=key),)
    if name == "tavily":
        key = _read_secret(("TAVILY_API_KEY",), "TAVILY_API_KEY_FILE")
        if key is None:
            raise SearchCredentialsUnavailable(
                "TAVILY_API_KEY or TAVILY_API_KEY_FILE is required for tavily search"
            )
        return (TavilySearchProvider(api_key=key),)
    raise ValueError(f"unsupported search provider profile: {provider_name}")


@dataclass(frozen=True)
class PublicSearchSource(PublicLinkSource):
    """Opt-in PublicLinkSource extended with claim-driven search across pluggable providers."""

    providers: tuple[SearchProvider, ...] = ()
    max_queries: int = MAX_CLAIM_QUERIES
    reserved_search_pages: int = DEFAULT_RESERVED_SEARCH_PAGES
    quota: SearchQuota | None = None
    queries_executed: list[str] = field(default_factory=list)
    fallback_reasons: list[str] = field(default_factory=list)

    @classmethod
    def for_seed_with_search(
        cls,
        seed_url: str,
        providers: tuple[SearchProvider, ...],
        *,
        max_queries: int = MAX_CLAIM_QUERIES,
        reserved_search_pages: int = DEFAULT_RESERVED_SEARCH_PAGES,
        quota: SearchQuota | None = None,
        question_focus: QueryFocus | None = None,
    ) -> PublicSearchSource:
        if not is_public_external_url(seed_url):
            raise ValueError("the demo needs a canonical public HTTPS article URL")
        if not providers:
            raise ValueError("PublicSearchSource requires at least one search provider")
        base_policy = external_url_policy(
            seed_url,
            policy_id="public-link-demo",
            version=SEARCH_POLICY_VERSION,
            max_requests_per_host=6,
        )
        provider_rules = tuple(provider.origin_rule() for provider in providers)
        policy: SourcePolicy = base_policy.model_copy(
            update={"allowed_origins": (*base_policy.allowed_origins, *provider_rules)}
        )
        ledger = os.environ.get("CIVISCOPE_SEARCH_QUOTA_FILE", "").strip()
        active_quota = quota or LocalProviderQuota(
            max_per_investigation=max_queries * len(providers),
            ledger_path=Path(ledger) if ledger else None,
        )
        return cls(
            seed_url=seed_url,
            policy=policy,
            providers=providers,
            max_queries=max_queries,
            reserved_search_pages=max(0, reserved_search_pages),
            quota=active_quota,
            question_focus=question_focus,
            queries_executed=[],
            fallback_reasons=[],
        )

    def permits_search_endpoint(self, url: str) -> bool:
        return any(provider.origin_rule().permits(url) for provider in self.providers)

    def candidate_priority(self, url: str) -> int:
        return source_priority_tier(url, seed_origin=origin_of(self.seed_url))

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        structure = tuple(getattr(context, "passage_structure", {}).values())
        if self.question_focus is not None:
            queries = question_queries(
                context.seed, self.question_focus, structure, max_queries=self.max_queries
            )
        else:
            queries = generate_claim_queries(context.seed, structure, max_queries=self.max_queries)
        discovered: dict[str, Candidate] = {}
        investigation_calls = 0
        for query in queries:
            if context.discovery_requests_left <= 0:
                break
            self.queries_executed.append(query)
            for provider in self.providers:
                if context.discovery_requests_left <= 0:
                    break
                if self.quota is not None:
                    try:
                        denied = await self.quota.try_consume(investigation_calls)
                    except Exception as error:  # fail closed if quota accounting is unavailable
                        denied = f"search quota unavailable ({type(error).__name__})"
                    if denied is not None:
                        self.fallback_reasons.append(denied)
                        context.note_unavailable(provider.endpoint, denied)
                        return list(discovered.values())
                investigation_calls += 1
                try:
                    found = await provider.search(context, query)
                except Exception as error:  # provider failures degrade gracefully to hyperlinks
                    reason = f"{provider.name} failed ({type(error).__name__})"
                    self.fallback_reasons.append(reason)
                    context.note_unavailable(provider.endpoint, reason)
                    continue
                for candidate in found:
                    discovered.setdefault(candidate.url, candidate)
        return list(discovered.values())

    def admit_search_candidates(
        self,
        candidates: list[Candidate],
        vocabulary: frozenset[str],
        admitted: set[str],
        seed: ArtifactVersion | None = None,
    ) -> list[tuple[str, OriginRule]]:
        seed_origin = origin_of(self.seed_url)
        ranked = []
        focus = self.question_focus.for_seed(seed) if self.question_focus and seed else None
        for candidate in candidates:
            url = normalize_url(candidate.url)
            if (
                url is None
                or url in admitted
                or not is_public_external_url(url)
                or urlsplit(url).path in ("", "/")
            ):
                continue
            score = relevance(vocabulary, f"{candidate.hint} {url_words(url)}")
            scope = focus.search_score(f"{candidate.hint} {url_words(url)}") if focus else 0
            if focus and (navigation(url) or scope < 0):
                continue
            if score < MIN_DISCOVERY_RELEVANCE and not (scope >= 2 and score >= 0.08):
                continue
            tier = source_priority_tier(url, seed_origin=seed_origin)
            same_pub = origin_of(url) == seed_origin
            if focus:
                ranked.append((-scope, -score, tier, same_pub, url))
            else:
                ranked.append((-scope, tier, same_pub, -score, url))

        origins = {origin_of(url) for url in admitted}
        selected: set[str] = set()
        additions: list[tuple[str, OriginRule]] = []
        ordered = sorted(ranked)
        if focus:
            # Try a second relevant publisher before taking more URLs from the first.
            counts: dict[str, int] = {}
            spread = []
            for item in ordered:
                origin = origin_of(item[-1])
                slot = counts.get(origin, 0)
                spread.append((item[0], slot, *item[1:]))
                counts[origin] = slot + 1
            ordered = [item[:1] + item[2:] for item in sorted(spread)]
        for _, _, _, _, url in ordered:
            if len(admitted) + len(additions) >= MAX_DOCUMENTS:
                break
            if url in selected:
                continue
            origin = origin_of(url)
            if origin not in origins and len(origins) >= MAX_ORIGINS:
                continue
            parts = urlsplit(url)
            rule = OriginRule(scheme="https", host=parts.netloc, path_prefixes=(parts.path or "/",))
            if rule.permits(url):
                origins.add(origin)
                selected.add(url)
                additions.append((url, rule))
        return additions
