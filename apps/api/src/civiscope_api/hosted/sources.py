"""Reviewed source profiles for hosted collection.

A profile is code, not configuration: the reviewed source policy, which pages may start or join
an investigation, and the budget of one run. The operator only chooses which profiles are on
(``HOSTED_SOURCE_PROFILES``). Every live hosted fetch goes through ``public_boundary``, and a job
is only run if its stored request is exactly what the profile builds.

``rehearsal-fixture`` is the one profile that fetches nothing outside: it serves the packaged
synthetic corpus to the worker over loopback, so a hosted rehearsal runs the real admission,
worker, retrieval, persistence and receipts without live collection. Its runs are marked
``fixture``, its collection is labelled synthetic, the exporter refuses them, and it only starts
in a read-write rehearsal with ``HOSTED_FIXTURE_COLLECTION=true`` and no live profile.
"""

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from civiscope_api import checkpoint_corpus
from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.external import (
    EXTERNAL_WEB_BUDGET,
    EXTERNAL_WEB_MAX_DEPTH,
    EXTERNAL_WEB_POLICY_VERSION,
    external_url_policy,
    is_public_external_url,
)
from civiscope_api.acquisition.govuk import GOVUK_FEED, GOVUK_INDEX, GOVUK_POLICY
from civiscope_api.acquisition.network import (
    NetworkBoundary,
    hosted_rehearsal_boundary,
    public_boundary,
)
from civiscope_api.acquisition.planner import GapQueryPlanner, PlannedSource, Planner
from civiscope_api.acquisition.sources import FeedSource
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.checkpoint_corpus import (
    CORPUS_DIR,
    INTERNAL_FAMILY,
    MANIFEST_NAME,
    FixtureFamily,
    contributable,
    corpus_server,
    load_corpus,
)
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    ConnectorKind,
    DiscoveryEndpoint,
    InvestigationRunResult,
    SourcePolicy,
    SourcePolicyRef,
)
from civiscope_api.hosted.approval import ProfileApproval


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
    # The review that approved this profile for real work (licence, retention, origins), bound
    # to the profile's fingerprint (hosted/approval.py). None: rehearsals only, and the release
    # stage refuses to start with it (hosted/config.py).
    approval: ProfileApproval | None = None
    # Set only for the rehearsal fixture: the packaged corpus it serves instead of the network.
    fixture: FixtureFamily | None = None
    # True for bounded general external public-URL acquisition (single-origin policy built per URL).
    dynamic_external: bool = False
    # May run with open participation, where anyone can sign up and submit a page. Only a live
    # profile with a fixed origin and fixed page prefixes may say so, and it still needs the
    # release stage and its approval (hosted/config.py, live-source-activation.md).
    open_participation: bool = False

    def __post_init__(self) -> None:
        if self.open_participation and (self.fixture is not None or self.dynamic_external):
            raise ValueError(
                f"{self.name}: only a live profile with fixed origins can be open to citizens"
            )

    @property
    def contribution_budget(self) -> AcquisitionBudget:
        # A contribution adds exactly the page it names, like in the local demo.
        return self.budget.model_copy(update={"max_page_fetches": 1, "max_discovery_requests": 0})

    def accepts_page(self, url: str | None) -> bool:
        """An exact, already normalized https page under one of the page prefixes. For the
        fixture: a registered in-policy HTML document of its corpus, nothing else."""
        if self.fixture is not None:
            return contributable(self.fixture, url)
        if self.dynamic_external:
            return is_public_external_url(url)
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

    def accepts_seed(self, url: str | None) -> bool:
        """A page that may start an investigation: only the corpus seeds for the fixture."""
        if self.fixture is not None and url not in load_corpus(self.fixture).seed_urls:
            return False
        return self.accepts_page(url)

    def seed_request(self, job_id: str, investigation_id: str, url: str) -> AcquisitionRequest:
        if not self.accepts_seed(url):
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
        accepted = self.accepts_page if request.max_depth == 0 else self.accepts_seed
        if not accepted(request.seed_url):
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
    # One origin, two page prefixes, a fixed feed and search index: the only live profile that
    # may run with open participation, once its approval is recorded.
    open_participation=True,
    # Not approved. The #68 approval covered the drought rehearsal, not this profile. Set it only
    # from an independent review's record and the owner's go, never with a placeholder.
    approval=None,
)

_FIXTURE_CORPUS = load_corpus(INTERNAL_FAMILY)
# Its own policy ID: profile_for_policy must never take a local checkpoint run for a hosted one.
REHEARSAL_FIXTURE_POLICY = _FIXTURE_CORPUS.policy.model_copy(
    update={
        "policy_id": "hosted-rehearsal-fixture",
        "reuse_purpose": (
            "Synthetic rehearsal corpus packaged with the API (checkpoint.example). Fixture "
            "evidence only: never live collection and never published."
        ),
    }
)

REHEARSAL_FIXTURE = HostedProfile(
    name="rehearsal-fixture",
    policy=REHEARSAL_FIXTURE_POLICY,
    page_prefixes=(),
    # The local checkpoint's limits: 8 pages, 2 feed requests, 10 s, 100 kB a page.
    max_depth=checkpoint_corpus.MAX_DEPTH,
    budget=checkpoint_corpus.BUDGET,
    source=lambda _planner: FeedSource(REHEARSAL_FIXTURE_POLICY),
    # Never approved for real work: the release stage refuses it whatever this says.
    approval=None,
    fixture=INTERNAL_FAMILY,
)

CITIZEN_CORPUS_DIR = CORPUS_DIR.parent / "citizen_corpus"
CITIZEN_FIXTURE_FAMILY = FixtureFamily(CITIZEN_CORPUS_DIR, CITIZEN_CORPUS_DIR / MANIFEST_NAME)
_CITIZEN_CORPUS = load_corpus(CITIZEN_FIXTURE_FAMILY)
CITIZEN_FIXTURE_POLICY = _CITIZEN_CORPUS.policy.model_copy(
    update={
        "policy_id": "hosted-citizen-fixture",
        "reuse_purpose": (
            "Synthetic multi-family citizen platform corpus (training families only, ville_a "
            "excluded). Fixture evidence only: never live collection and never published."
        ),
    }
)

CITIZEN_FIXTURE = HostedProfile(
    name="citizen-fixture",
    policy=CITIZEN_FIXTURE_POLICY,
    page_prefixes=(),
    max_depth=checkpoint_corpus.MAX_DEPTH,
    budget=checkpoint_corpus.BUDGET,
    source=lambda _planner: FeedSource(CITIZEN_FIXTURE_POLICY),
    approval=None,
    fixture=CITIZEN_FIXTURE_FAMILY,
)

EXTERNAL_PUBLIC_WEB_POLICY = external_url_policy(
    "https://digital-strategy.ec.europa.eu/en/news",
    policy_id="external-public-web",
    version=EXTERNAL_WEB_POLICY_VERSION,
)

EXTERNAL_PUBLIC_WEB = HostedProfile(
    name="external-public-web",
    policy=EXTERNAL_PUBLIC_WEB_POLICY,
    page_prefixes=(),
    max_depth=EXTERNAL_WEB_MAX_DEPTH,
    budget=EXTERNAL_WEB_BUDGET,
    source=lambda _planner: FeedSource(EXTERNAL_PUBLIC_WEB_POLICY),
    approval=None,
    dynamic_external=True,
)

PROFILES: dict[str, HostedProfile] = {
    profile.name: profile
    for profile in (GOVUK_NEWS, EXTERNAL_PUBLIC_WEB, REHEARSAL_FIXTURE, CITIZEN_FIXTURE)
}


def fixture_collection_on(settings) -> bool:
    """Both switches, in a hosted read-write rehearsal. hosted/config.py refuses to start on any
    other combination; this is checked again wherever a fixture run could start."""
    fixture_names = {name for name, profile in PROFILES.items() if profile.fixture is not None}
    return (
        settings.hosted_api_enabled
        and settings.checkpoint_environment == "hosted"
        and settings.hosted_access_mode == "read_write"
        and settings.hosted_release_stage == "rehearsal"
        and settings.hosted_fixture_collection is True
        and any(name in fixture_names for name in settings.hosted_source_profiles)
    )


def collection_kind(settings) -> str:
    """For /ready: what the worker collects from in this deployment."""
    profiles = enabled_profiles(settings).values()
    if any(profile.fixture is None for profile in profiles):
        return "live"
    return "fixture" if profiles else "none"


def enabled_profiles(settings) -> dict[str, HostedProfile]:
    return {
        name: PROFILES[name]
        for name in settings.hosted_source_profiles
        if name in PROFILES and (PROFILES[name].fixture is None or fixture_collection_on(settings))
    }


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
    """One bounded hosted collection: over the public network boundary, or for the rehearsal
    fixture, from its packaged corpus over loopback (and nothing else)."""
    if not settings.hosted_api_enabled or settings.checkpoint_environment != "hosted":
        raise ValueError("hosted collection requires hosted mode")
    if settings.hosted_access_mode != "read_write":
        raise ValueError("hosted collection only runs in read_write mode")
    profile = profile_for_policy(request.source_policy)
    if profile is None or profile.name not in enabled_profiles(settings):
        raise ValueError("the request's source profile is not enabled")
    if not profile.trusted(request):
        raise ValueError("hosted request differs from its source profile")
    if profile.fixture is not None:
        if boundary is not None:
            raise ValueError("the fixture profile builds its own boundary")
        return await _collect_fixture(request, profile, settings)
    active = boundary or public_boundary()
    if active.kind is not ConnectorKind.PUBLIC:
        raise ValueError("hosted collection requires the public network boundary")
    if profile.dynamic_external:
        dynamic_policy = external_url_policy(
            request.seed_url,
            policy_id=profile.policy.policy_id,
            version=profile.policy.version,
        )
        return await collect(
            request,
            sources={dynamic_policy.policy_id: FeedSource(dynamic_policy)},
            boundary=active,
        )
    return await collect(
        request, sources={profile.policy.policy_id: profile.source(planner)}, boundary=active
    )


async def _collect_fixture(
    request: AcquisitionRequest, profile: HostedProfile, settings
) -> InvestigationRunResult:
    """The packaged corpus on an ephemeral loopback port, reachable only through the gated
    rehearsal boundary. No DNS query and no socket to anything but that port."""
    if not fixture_collection_on(settings):
        raise ValueError("hosted fixture collection is off")
    async with corpus_server(family=profile.fixture) as port:
        boundary = hosted_rehearsal_boundary(
            {rule.host: f"127.0.0.1:{port}" for rule in profile.policy.allowed_origins},
            environment=settings.checkpoint_environment,
            access_mode=settings.hosted_access_mode,
            release_stage=settings.hosted_release_stage,
            fixture_collection=settings.hosted_fixture_collection,
        )
        return await collect(
            request, sources={profile.policy.policy_id: profile.source(None)}, boundary=boundary
        )
