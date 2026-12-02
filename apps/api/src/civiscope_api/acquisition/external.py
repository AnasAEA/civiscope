"""Bounded acquisition policies for general external public URLs.

Separates acquisition eligibility from publication eligibility: any normalized public ``https://``
URL (no IP literals, no private/reserved hosts, no embedded credentials, no query or fragment)
can be collected under a narrow single-origin policy with strict ``robots.txt`` compliance,
polite per-host pacing, bounded fetches/bytes and ``public_boundary()`` SSRF isolation.

Collecting a page under this module does NOT authorize redistributing its text or publishing it
in a public catalog; publication eligibility and redistribution rights are enforced separately in
``publication_export``.
"""

from urllib.parse import parse_qsl, urlsplit

from civiscope_api.acquisition.network import (
    NetworkBoundary,
    parse_ip_literal,
    public_boundary,
)
from civiscope_api.acquisition.sources import FeedSource
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    DiscoveryEndpoint,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
)

EXTERNAL_WEB_POLICY_VERSION = "2026-11-29"
EXTERNAL_WEB_MAX_DEPTH = 1
EXTERNAL_WEB_BUDGET = AcquisitionBudget(
    max_page_fetches=6,
    max_discovery_requests=2,
    max_elapsed_seconds=30,
    max_response_bytes=1_000_000,
    max_concurrency=1,
    max_retries_per_url=2,
)
EXTERNAL_WEB_CONTRIBUTION_BUDGET = EXTERNAL_WEB_BUDGET.model_copy(
    update={"max_page_fetches": 1, "max_discovery_requests": 0}
)

_RESERVED_DOMAINS = (
    "localhost",
    "local",
    "internal",
    "invalid",
    "example",
    "test",
    "home.arpa",
    "example.com",
    "example.net",
    "example.org",
)


def _is_reserved_host(host: str) -> bool:
    """True for loopback, local, internal, or RFC 2606/6761 reserved domains and subdomains."""
    clean = host.rstrip(".")
    return any(clean == domain or clean.endswith(f".{domain}") for domain in _RESERVED_DOMAINS)


SAFE_QUERY_PARAMS = frozenset(
    {
        "id",
        "article",
        "article_id",
        "doc",
        "doc_id",
        "p",
        "page",
        "lang",
        "hl",
        "v",
        "title",
        "oldid",
        "curid",
        "year",
        "slug",
        "node",
        "nid",
        "item",
        "story",
    }
)
MAX_SAFE_QUERY_VALUE_LENGTH = 160
EXTENDED_EXTERNAL_URL_LENGTH = 1024


def _has_only_safe_query(query: str) -> bool:
    pairs = parse_qsl(query, keep_blank_values=False)
    if not pairs or len(pairs) > 6:
        return False
    return all(
        name.lower() in SAFE_QUERY_PARAMS
        and len(value) <= MAX_SAFE_QUERY_VALUE_LENGTH
        and value.isascii()
        for name, value in pairs
    )


def is_public_external_url(
    url: str | None,
    *,
    allow_safe_query: bool = False,
    max_length: int = 300,
) -> bool:
    """True only for a normalized public ``https://`` URL safe for bounded external acquisition."""
    if not url or len(url) > max_length or normalize_url(url) != url:
        return False
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "https"
        or not host
        or host.endswith(".")
        or ".." in host
        or "." not in host
        or parts.username is not None
        or parts.password is not None
        or parts.port not in (None, 443)
        or parts.fragment
    ):
        return False
    if parts.query and not (allow_safe_query and _has_only_safe_query(parts.query)):
        return False
    labels = host.split(".")
    if any(not label or label.startswith("-") or label.endswith("-") for label in labels):
        return False
    if parse_ip_literal(host) is not None:
        return False
    if _is_reserved_host(host):
        return False
    return any(ch.isalpha() for ch in labels[-1])


def external_url_policy(
    seed_url: str,
    *,
    policy_id: str = "external-public-web",
    version: str = EXTERNAL_WEB_POLICY_VERSION,
    allowed_paths: tuple[str, ...] | None = None,
    discovery_feeds: tuple[str, ...] = (),
    min_request_interval_seconds: float = 2.5,
    max_requests_per_host: int = 12,
    allow_safe_query: bool = False,
    max_url_length: int = 300,
) -> SourcePolicy:
    """Build a bounded, single-origin ``SourcePolicy`` for one user-submitted external URL."""
    if not is_public_external_url(
        seed_url, allow_safe_query=allow_safe_query, max_length=max_url_length
    ):
        raise ValueError(
            "external URL must be a normalized public https URL without query, "
            "fragment or credentials"
        )
    parts = urlsplit(seed_url)
    host = (parts.hostname or "").lower()
    seed_path = parts.path or "/"
    prefixes = allowed_paths or (seed_path,)
    for feed in discovery_feeds:
        if not is_public_external_url(feed) or (urlsplit(feed).hostname or "").lower() != host:
            raise ValueError(
                "discovery feed must be a normalized public https URL on the same host"
            )
        feed_path = urlsplit(feed).path or "/"
        if feed_path not in prefixes:
            prefixes = (*prefixes, feed_path)
    return SourcePolicy(
        policy_id=policy_id,
        version=version,
        description=f"Bounded single-origin external acquisition for {host}.",
        reuse_purpose=(
            "Acquisition-only bounded fetch for private investigation analysis; public "
            "redistribution requires explicit editorial and licensing approval at export."
        ),
        allowed_origins=(OriginRule(scheme="https", host=host, path_prefixes=prefixes),),
        discovery_endpoints=tuple(DiscoveryEndpoint(url=feed) for feed in discovery_feeds),
        max_requests_per_host=max_requests_per_host,
        min_request_interval_seconds=min_request_interval_seconds,
        respect_robots_txt=True,
    )


def external_seed_request(
    job_id: str,
    investigation_id: str,
    seed_url: str,
    *,
    policy: SourcePolicy | None = None,
    max_depth: int = EXTERNAL_WEB_MAX_DEPTH,
    budget: AcquisitionBudget = EXTERNAL_WEB_BUDGET,
) -> tuple[AcquisitionRequest, SourcePolicy]:
    resolved = policy or external_url_policy(seed_url)
    if not resolved.permits(seed_url):
        raise ValueError("seed_url is not permitted by the external source policy")
    request = AcquisitionRequest(
        run_id=job_id,
        investigation_id=investigation_id,
        seed_url=seed_url,
        source_policy=resolved.ref,
        max_depth=max_depth,
        budget=budget,
    )
    return request, resolved


def external_contribution_request(
    job_id: str,
    investigation_id: str,
    url: str,
    *,
    policy: SourcePolicy | None = None,
) -> tuple[AcquisitionRequest, SourcePolicy]:
    resolved = policy or external_url_policy(url)
    if not resolved.permits(url):
        raise ValueError("contributed URL is not permitted by the external source policy")
    request = AcquisitionRequest(
        run_id=job_id,
        investigation_id=investigation_id,
        seed_url=url,
        source_policy=resolved.ref,
        max_depth=0,
        budget=EXTERNAL_WEB_CONTRIBUTION_BUDGET,
    )
    return request, resolved


async def collect_external_url(
    request: AcquisitionRequest,
    policy: SourcePolicy,
    *,
    boundary: NetworkBoundary | None = None,
) -> InvestigationRunResult:
    """Collect a bounded external public URL through ``public_boundary()``."""
    from civiscope_api.acquisition.collector import collect

    if request.source_policy != policy.ref:
        raise ValueError("acquisition request does not match the external source policy")
    return await collect(
        request,
        sources={policy.policy_id: FeedSource(policy)},
        boundary=boundary or public_boundary(),
    )
