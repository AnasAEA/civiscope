"""Configuration and acquisition profile for one reviewed live source: GOV.UK news and speeches.

Disabled by default. When explicitly enabled in development or test mode
(``LIVE_PILOT_ENABLED=true``), only ``GOVUK_PILOT_COLLECTION_ID`` and the single server-approved
seed ``GOVUK_PILOT_SEED`` are accepted. Clients, fetched pages and the discovery planner cannot
select another origin, seed, source policy or budget.

Checked on 2026-11-13 and re-verified on 2026-11-21: robots.txt allows these paths for generic
agents; Crown copyright material on GOV.UK is published under the Open Government Licence v3.0
unless otherwise stated; the Atom feed and the search API answer without authentication.
"""

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.network import NetworkBoundary, public_boundary
from civiscope_api.acquisition.planner import (
    GapQueryPlanner,
    JsonSearchIndex,
    PlannedSource,
    Planner,
)
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    ConnectorKind,
    DiscoveryEndpoint,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
)

GOVUK_PILOT_COLLECTION_ID = "govuk-live-pilot"
GOVUK_PILOT_SEED = (
    "https://www.gov.uk/government/speeches/"
    "russia-prioritises-disinformation-over-energy-ceasefire-uk-statement-to-the-osce"
)
GOVUK_FEED = "https://www.gov.uk/search/news-and-communications.atom"
GOVUK_PILOT_MAX_DEPTH = 2
GOVUK_PILOT_BUDGET = AcquisitionBudget(
    max_page_fetches=8,
    max_discovery_requests=3,
    max_elapsed_seconds=18,
    max_response_bytes=1_000_000,
    max_concurrency=2,
    max_retries_per_url=1,
)

GOVUK_POLICY = SourcePolicy(
    policy_id="govuk-news",
    version="2026-11-13",
    description="GOV.UK news stories and speeches, with the news Atom feed and search API.",
    reuse_purpose=(
        "Open Government Licence v3.0 with attribution. Controlled live pilot: isolated storage "
        "with finite retention; no page text is committed to the repository."
    ),
    allowed_origins=(
        OriginRule(
            scheme="https",
            host="www.gov.uk",
            path_prefixes=(
                "/government/news",
                "/government/speeches",
                "/search/news-and-communications.atom",
                "/api/search.json",
            ),
        ),
    ),
    discovery_endpoints=(DiscoveryEndpoint(url=GOVUK_FEED),),
    max_requests_per_host=40,
    min_request_interval_seconds=1.0,
)

GOVUK_INDEX = JsonSearchIndex(
    endpoint="https://www.gov.uk/api/search.json",
    fixed_params=(
        ("count", "10"),
        ("fields", "title,link,public_timestamp,description"),
        ("filter_content_purpose_supergroup", "news_and_communications"),
    ),
)


def is_govuk_pilot_seed(url: str | None) -> bool:
    """True only for the single server-approved GOV.UK pilot seed."""
    return url == GOVUK_PILOT_SEED


def govuk_pilot_request(job_id: str, report_id: str, seed_url: str) -> AcquisitionRequest:
    """Build the fixed server-bound acquisition request for the GOV.UK live pilot."""
    if not is_govuk_pilot_seed(seed_url):
        raise ValueError("the seed URL is not the approved GOV.UK pilot seed")
    return AcquisitionRequest(
        run_id=job_id,
        investigation_id=report_id,
        seed_url=GOVUK_PILOT_SEED,
        source_policy=GOVUK_POLICY.ref,
        max_depth=GOVUK_PILOT_MAX_DEPTH,
        budget=GOVUK_PILOT_BUDGET,
    )


def is_trusted_govuk_pilot_request(request: AcquisitionRequest) -> bool:
    """Verify a persisted job request matches the exact server-approved GOV.UK pilot profile."""
    if not is_govuk_pilot_seed(request.seed_url):
        return False
    expected = govuk_pilot_request(request.run_id, request.investigation_id, request.seed_url)
    return request == expected


def govuk_pilot_source(planner: Planner | None = None) -> PlannedSource:
    """Approved Atom feed discovery followed by bounded search-index queries."""
    return PlannedSource(GOVUK_POLICY, GOVUK_INDEX, planner or GapQueryPlanner())


async def collect_govuk_pilot(
    request: AcquisitionRequest,
    environment: str,
    *,
    live_pilot_enabled: bool = False,
    boundary: NetworkBoundary | None = None,
    planner: Planner | None = None,
) -> InvestigationRunResult:
    """Execute one bounded GOV.UK pilot collection over the public network boundary."""
    if environment not in ("development", "test") or not live_pilot_enabled:
        raise ValueError("the GOV.UK live pilot requires explicit development/test opt-in")
    if not is_trusted_govuk_pilot_request(request):
        raise ValueError("live pilot request differs from trusted GOV.UK pilot configuration")
    active_boundary = boundary or public_boundary()
    if active_boundary.kind is not ConnectorKind.PUBLIC:
        raise ValueError("the GOV.UK live pilot requires the public network boundary")
    return await collect(
        request,
        sources={GOVUK_POLICY.policy_id: govuk_pilot_source(planner)},
        boundary=active_boundary,
    )
