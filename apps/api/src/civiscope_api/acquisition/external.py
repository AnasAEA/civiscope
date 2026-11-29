"""Bounded acquisition policies for general external public URLs.

Separates acquisition eligibility from publication eligibility: any normalized public ``https://``
URL (no IP literals, no private/reserved hosts, no embedded credentials, no query or fragment)
can be collected under a narrow single-origin policy with strict ``robots.txt`` compliance,
polite per-host pacing, bounded fetches/bytes and ``public_boundary()`` SSRF isolation.

Collecting a page under this module does NOT authorize redistributing its text or publishing it
in a public catalog; publication eligibility and redistribution rights are enforced separately in
``publication_export``.
"""

from ipaddress import ip_address
from urllib.parse import urlsplit

from civiscope_api.acquisition.network import NetworkBoundary, public_boundary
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

_RESERVED_SUFFIXES = (
    ".example",
    ".invalid",
    ".internal",
    ".local",
    ".localhost",
    ".home.arpa",
)
_RESERVED_HOSTS = frozenset({"localhost", "example.com", "example.net", "example.org"})

_CHALLENGE_MAX_TEXT_CHARS = 1500
_CHALLENGE_TITLES = frozenset(
    {
        "gcore",
        "crowdsec challenge",
        "just a moment...",
        "attention required! | cloudflare",
        "vérification de sécurité",
        "verification de securite",
        "un instant, s'il vous plaît",
        "accès",
    }
)
_CHALLENGE_PHRASES = (
    (
        "gcore_js_cookie",
        "this website uses a security service to protect itself from online attacks",
    ),
    ("crowdsec_challenge", "this page runs a brief security check to confirm you are not a bot"),
    ("cloudflare_challenge", "checking if the site connection is secure"),
    ("cloudflare_challenge", "enable javascript and cookies to continue"),
    ("human_verification", "veuillez confirmer que vous êtes un utilisateur humain"),
    ("human_verification", "please verify you are a human"),
    ("js_browser_check", "nous vérifions que votre navigateur"),
    ("js_browser_check", "un instant, s'il vous plaît"),
)


def detect_access_challenge(raw_html: bytes, title: str | None, text: str) -> str | None:
    """Detect HTTP 200 anti-bot or human-verification interstitial pages.

    Kept in ``external.py`` to stay cleanly decoupled from ``extract.py`` and easy to unify with
    C's ``acquisition/interstitial.py``. Only inspects short pages (< 1500 extracted chars) so full
    articles discussing anti-bot systems are not misclassified.
    """
    if len(text) > _CHALLENGE_MAX_TEXT_CHARS:
        return None
    norm_title = " ".join((title or "").split()).lower()
    if norm_title in _CHALLENGE_TITLES:
        return f"interstitial title '{norm_title}'"
    lower_text = " ".join(text.split()).lower()
    for label, phrase in _CHALLENGE_PHRASES:
        if phrase in lower_text:
            return label
    head_bytes = raw_html[:8192].lower()
    if (
        b"cf-browser-verification" in head_bytes
        or b"challenges.cloudflare.com/turnstile" in head_bytes
    ):
        return "cloudflare_turnstile"
    return None


def is_public_external_url(url: str | None) -> bool:
    """True only for a normalized public ``https://`` URL safe for bounded external acquisition."""
    if not url or len(url) > 300 or normalize_url(url) != url:
        return False
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "https"
        or not host
        or "." not in host
        or parts.username is not None
        or parts.password is not None
        or parts.port not in (None, 443)
        or parts.query
        or parts.fragment
    ):
        return False
    try:
        ip_address(host)
        return False
    except ValueError:
        pass
    if host in _RESERVED_HOSTS or any(host.endswith(suffix) for suffix in _RESERVED_SUFFIXES):
        return False
    return any(ch.isalpha() for ch in host.rsplit(".", 1)[-1])


def external_url_policy(
    seed_url: str,
    *,
    policy_id: str = "external-public-web",
    version: str = EXTERNAL_WEB_POLICY_VERSION,
    allowed_paths: tuple[str, ...] | None = None,
    discovery_feeds: tuple[str, ...] = (),
    min_request_interval_seconds: float = 2.5,
    max_requests_per_host: int = 12,
) -> SourcePolicy:
    """Build a bounded, single-origin ``SourcePolicy`` for one user-submitted external URL."""
    if not is_public_external_url(seed_url):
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
