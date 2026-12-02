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
from typing import Protocol
from urllib.parse import quote, urlencode, urlsplit

from bm25s.stopwords import STOPWORDS_EN, STOPWORDS_FRENCH

from civiscope_api.acquisition.external import external_url_policy, is_public_external_url
from civiscope_api.acquisition.fetch import JSON_TYPES
from civiscope_api.acquisition.public_links import MAX_DOCUMENTS, MAX_ORIGINS, PublicLinkSource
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
    r"\d+(?:[.,]\d+)?(?:\s*(?:%|[°º]\s*[CFK]\b))?"
    r"|[A-Za-z][A-Za-z0-9-]{1,24}"
    r"|[^\W\d_]{3,24}"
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
    found: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN.finditer(text):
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


def generate_claim_queries(
    seed: ArtifactVersion,
    structure: tuple[ArtifactPassageStructure, ...] = (),
    *,
    max_queries: int = MAX_CLAIM_QUERIES,
) -> tuple[str, ...]:
    """Build bounded public search queries strictly from the acquired seed's claims and title."""
    if max_queries <= 0:
        return ()
    title_tokens = _clean_tokens(seed.title or "")[:4]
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

    for claim in claims:
        if len(queries) >= max_queries:
            break
        claim_tokens = _clean_tokens(claim.span.quote)
        # Keep numbers/units/years from the claim ahead of generic words, anchored by title terms.
        numeric = [t for t in claim_tokens if any(ch.isdigit() for ch in t)]
        named = [t for t in claim_tokens if t not in numeric]
        combined: list[str] = []
        seen: set[str] = set()
        for token in (*title_tokens[:3], *numeric[:3], *named[:5]):
            low = token.casefold()
            if low not in seen:
                seen.add(low)
                combined.append(token)
        add_query(combined)

    if len(queries) < max_queries:
        lead_tokens = _clean_tokens(seed.text[:400])
        combined = []
        seen = set()
        for token in (*title_tokens, *lead_tokens):
            low = token.casefold()
            if low not in seen:
                seen.add(low)
                combined.append(token)
        add_query(combined)

    return tuple(queries[:max_queries])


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


@dataclass(frozen=True)
class BraveSearchProvider:
    """Brave Search API (independent index; X-Subscription-Token pinned to api.search.brave.com)."""

    api_key: str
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
            headers={"X-Subscription-Token": self.api_key},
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
            query=query,
            url_key="url",
            title_key="title",
            snippet_key="description",
        )


@dataclass(frozen=True)
class TavilySearchProvider:
    """Tavily Search API (no-card 1,000 free credits/mo; raw content and generated answers off)."""

    api_key: str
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
            headers={"Authorization": f"Bearer {self.api_key}"},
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
            query=query,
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
            hint = f"query: {query} | {title}"[:300]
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
            hint = f"query: {query} | {title} {snippet}"[:300]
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
    query: str,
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
        hint = f"query: {query} | {title} {snippet}".strip()[:300]
        found.append(
            Candidate(
                url=url,
                method=DiscoveryMethod.SEARCH_INDEX,
                parent_url=parent_url,
                hint=hint,
            )
        )
    return found


def build_search_providers(provider_name: str) -> tuple[SearchProvider, ...]:
    """Instantiate an opt-in search provider profile from configuration/environment."""
    name = provider_name.strip().lower()
    if name == "keyless-open":
        return (OpenAlexSearchProvider(), WikipediaSearchProvider())
    if name == "openalex":
        return (OpenAlexSearchProvider(),)
    if name == "wikipedia":
        return (WikipediaSearchProvider(),)
    if name == "brave":
        key = os.environ.get("BRAVE_SEARCH_API_KEY") or os.environ.get("BRAVE_API_KEY") or ""
        if not key:
            raise ValueError("BRAVE_SEARCH_API_KEY or BRAVE_API_KEY is required for brave search")
        return (BraveSearchProvider(api_key=key),)
    if name == "tavily":
        key = os.environ.get("TAVILY_API_KEY") or ""
        if not key:
            raise ValueError("TAVILY_API_KEY is required for tavily search")
        return (TavilySearchProvider(api_key=key),)
    raise ValueError(f"unsupported search provider profile: {provider_name}")


@dataclass(frozen=True)
class PublicSearchSource(PublicLinkSource):
    """Opt-in PublicLinkSource extended with claim-driven search across pluggable providers."""

    providers: tuple[SearchProvider, ...] = ()
    max_queries: int = MAX_CLAIM_QUERIES
    queries_executed: list[str] = field(default_factory=list)

    @classmethod
    def for_seed_with_search(
        cls,
        seed_url: str,
        providers: tuple[SearchProvider, ...],
        *,
        max_queries: int = MAX_CLAIM_QUERIES,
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
        return cls(
            seed_url=seed_url,
            policy=policy,
            providers=providers,
            max_queries=max_queries,
            queries_executed=[],
        )

    def permits_search_endpoint(self, url: str) -> bool:
        return any(provider.origin_rule().permits(url) for provider in self.providers)

    def candidate_priority(self, url: str) -> int:
        return source_priority_tier(url, seed_origin=origin_of(self.seed_url))

    async def discover(self, context: DiscoveryContext) -> list[Candidate]:
        structure = tuple(getattr(context, "passage_structure", {}).values())
        queries = generate_claim_queries(context.seed, structure, max_queries=self.max_queries)
        discovered: dict[str, Candidate] = {}
        for query in queries:
            if context.discovery_requests_left <= 0:
                break
            self.queries_executed.append(query)
            for provider in self.providers:
                if context.discovery_requests_left <= 0:
                    break
                found = await provider.search(context, query)
                for candidate in found:
                    discovered.setdefault(candidate.url, candidate)
        return list(discovered.values())

    def admit_search_candidates(
        self,
        candidates: list[Candidate],
        vocabulary: frozenset[str],
        admitted: set[str],
    ) -> list[tuple[str, OriginRule]]:
        seed_origin = origin_of(self.seed_url)
        ranked = []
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
            if score < MIN_DISCOVERY_RELEVANCE:
                continue
            tier = source_priority_tier(url, seed_origin=seed_origin)
            ranked.append((tier, origin_of(url) == seed_origin, -score, url))

        origins = {origin_of(url) for url in admitted}
        selected: set[str] = set()
        additions: list[tuple[str, OriginRule]] = []
        for _, _, _, url in sorted(ranked):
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
