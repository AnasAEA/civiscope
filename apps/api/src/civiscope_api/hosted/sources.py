"""Reviewed source profiles for hosted collection.

A profile is code, not configuration: the reviewed source policy, which pages may start or join
an investigation, and the budget of one run. The operator only chooses which profiles are on
(``HOSTED_SOURCE_PROFILES``). Every hosted fetch goes through ``public_boundary``, and a job is
only run if its stored request is exactly what the profile builds.
"""

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.govuk import GOVUK_FEED, GOVUK_INDEX, GOVUK_POLICY
from civiscope_api.acquisition.network import NetworkBoundary, public_boundary
from civiscope_api.acquisition.planner import GapQueryPlanner, PlannedSource, Planner
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    ConnectorKind,
    DiscoveryEndpoint,
    InvestigationRunResult,
    SourcePolicy,
    SourcePolicyRef,
)


@dataclass(frozen=True)
class HostedProfile:
    # Also the collection_id of every investigation it starts.
    name: str
    policy: SourcePolicy
    # Pages that may start an investigation or be contributed to one. Feeds and search results
    # stay discovery only.
    page_prefixes: tuple[str, ...]
    max_depth: int
    budget: AcquisitionBudget
    source: Callable[[Planner | None], object]
    # The review that approved this profile for real work (licence, retention, origins). None:
    # rehearsals only, and the release stage refuses to start with it (hosted/config.py).
    approval: str | None = None

    @property
    def contribution_budget(self) -> AcquisitionBudget:
        # A contribution adds exactly the page it names, like in the local demo.
        return self.budget.model_copy(update={"max_page_fetches": 1, "max_discovery_requests": 0})

    def accepts_page(self, url: str | None) -> bool:
        """An exact, already normalized https page under one of the page prefixes."""
        if not url or normalize_url(url) != url:
            return False
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and not parts.query
            and not parts.fragment
            and any(
                parts.path.startswith(prefix) and len(parts.path) > len(prefix)
                for prefix in self.page_prefixes
            )
            and self.policy.permits(url)
        )

    def seed_request(self, job_id: str, investigation_id: str, url: str) -> AcquisitionRequest:
        if not self.accepts_page(url):
            raise ValueError("not a page this source profile accepts")
        return AcquisitionRequest(
            run_id=job_id,
            investigation_id=investigation_id,
            seed_url=url,
            source_policy=self.policy.ref,
            max_depth=self.max_depth,
            budget=self.budget,
        )

    def contribution_request(
        self, job_id: str, investigation_id: str, url: str
    ) -> AcquisitionRequest:
        if not self.accepts_page(url):
            raise ValueError("not a page this source profile accepts")
        return AcquisitionRequest(
            run_id=job_id,
            investigation_id=investigation_id,
            seed_url=url,
            source_policy=self.policy.ref,
            max_depth=0,
            budget=self.contribution_budget,
        )

    def trusted(self, request: AcquisitionRequest) -> bool:
        """The stored request is exactly a seed run or a contribution this profile builds."""
        if not self.accepts_page(request.seed_url):
            return False
        build = self.contribution_request if request.max_depth == 0 else self.seed_request
        return request == build(request.run_id, request.investigation_id, request.seed_url)


GOVUK_NEWS_POLICY = SourcePolicy(
    policy_id="govuk-news-hosted",
    version="2026-11-24",
    description=GOVUK_POLICY.description,
    reuse_purpose=(
        "Open Government Licence v3.0 with attribution. Hosted participation: page text is kept "
        "in the private hosted database and is released only through the reviewed reader "
        "export. Needs a licence and retention review before it is enabled outside a rehearsal."
    ),
    allowed_origins=GOVUK_POLICY.allowed_origins,
    discovery_endpoints=(DiscoveryEndpoint(url=GOVUK_FEED),),
    max_requests_per_host=GOVUK_POLICY.max_requests_per_host,
    min_request_interval_seconds=GOVUK_POLICY.min_request_interval_seconds,
)

GOVUK_NEWS = HostedProfile(
    name="govuk-news",
    policy=GOVUK_NEWS_POLICY,
    page_prefixes=("/government/news/", "/government/speeches/"),
    max_depth=2,
    # Same limits as the reviewed live pilot: 8 pages, 3 discovery requests, 18 s, 1 MB a page.
    budget=AcquisitionBudget(
        max_page_fetches=8,
        max_discovery_requests=3,
        max_elapsed_seconds=18,
        max_response_bytes=1_000_000,
        max_concurrency=2,
        max_retries_per_url=1,
    ),
    source=lambda planner: PlannedSource(
        GOVUK_NEWS_POLICY, GOVUK_INDEX, planner or GapQueryPlanner()
    ),
    # Not reviewed yet: the #68 approval covered the drought rehearsal, not this profile.
    approval=None,
)

PROFILES: dict[str, HostedProfile] = {profile.name: profile for profile in (GOVUK_NEWS,)}


def enabled_profiles(settings) -> dict[str, HostedProfile]:
    return {name: PROFILES[name] for name in settings.hosted_source_profiles if name in PROFILES}


def profile_for_collection(settings, collection_id: str) -> HostedProfile | None:
    return enabled_profiles(settings).get(collection_id)


def profile_for_policy(ref: SourcePolicyRef | dict | None) -> HostedProfile | None:
    """The profile a stored request or investigation belongs to, enabled or not."""
    if isinstance(ref, dict):
        ref = SourcePolicyRef(policy_id=ref.get("policy_id", ""), version=ref.get("version", ""))
    if ref is None:
        return None
    return next((p for p in PROFILES.values() if p.policy.ref == ref), None)


async def collect_hosted(
    request: AcquisitionRequest,
    settings,
    *,
    boundary: NetworkBoundary | None = None,
    planner: Planner | None = None,
) -> InvestigationRunResult:
    """One bounded hosted collection over the public network boundary."""
    if not settings.hosted_api_enabled or settings.checkpoint_environment != "hosted":
        raise ValueError("hosted collection requires hosted mode")
    if settings.hosted_access_mode != "read_write":
        raise ValueError("hosted collection only runs in read_write mode")
    profile = profile_for_policy(request.source_policy)
    if profile is None or profile.name not in enabled_profiles(settings):
        raise ValueError("the request's source profile is not enabled")
    if not profile.trusted(request):
        raise ValueError("hosted request differs from its source profile")
    active = boundary or public_boundary()
    if active.kind is not ConnectorKind.PUBLIC:
        raise ValueError("hosted collection requires the public network boundary")
    return await collect(
        request, sources={profile.policy.policy_id: profile.source(planner)}, boundary=active
    )
