"""The boue_bleue_toxique training family, collected and published the way the worker does it.

Each run goes through the real collector against the fixture server, the union goes through
``reassembly.union_run`` and the version through BM25 and ``assemble_investigation``. Only the
database is left out: the rules read what a publication stores, and these are those objects.
"""

import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from civiscope_api import reassembly
from civiscope_api.acquisition import FeedSource, collect, fixture_boundary
from civiscope_api.checkpoint_corpus import (
    FIXTURE_FAMILIES,
    acquisition_request,
    collect_corpus,
    contribution_request,
    corpus_server,
    load_corpus,
)
from civiscope_api.contracts import (
    AcquisitionRequest,
    InvestigationRunResult,
    MachineInvestigationVersion,
    SourcePolicy,
)
from civiscope_api.gaps import (
    AddressedContribution,
    EvidenceRequestSet,
    Publication,
    derive_requests,
)
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import provider_for_mode, with_anchor

# Reuse the synthetic site from the acquisition tests for pages written in a test.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acquisition"))

FAMILY = FIXTURE_FAMILIES[1]
INVESTIGATION = "0b5e7a3c-41a1-4e41-9e41-b00eb1e00041"
SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
PARAPHRASE = "http://global-eco.example/english_paraphrase.html"
LOGIN_WALL = "http://premium.eco-lanceur.example/source_cassee.html"
STATEMENT = "http://chem-industrie.example/dementi_officiel.html"
ARCHIVE = "http://archives.eco-lanceur.example/date_contradictoire.html"
COPY = "http://info-region.example/copie_exacte.html"

# Paths opened while a test records them (see test_isolation). An audit hook can't be removed,
# so it stays installed and only records when asked to.
OPENED: list[str] | None = None


def _audit(event: str, args: tuple) -> None:
    if OPENED is not None and event == "open" and args and isinstance(args[0], str | bytes):
        OPENED.append(str(args[0]))


sys.addaudithook(_audit)


@dataclass(frozen=True)
class Published:
    version: MachineInvestigationVersion
    union: InvestigationRunResult
    runs: tuple[InvestigationRunResult, ...]
    requests: EvidenceRequestSet

    def publication(self, **changes) -> Publication:
        return stored_publication(self.version, self.union, self.runs, **changes)


def stored_publication(version, union, runs, **changes) -> Publication:
    """What the reader loads: the version, its stored union run and the runs it includes."""
    return Publication(
        **{"version": version, "run": union, "included_runs": tuple(runs), **changes}
    )


def manifest():
    return load_corpus(FAMILY)


def seed_run(job: str = "job-seed") -> InvestigationRunResult:
    return asyncio.run(
        collect_corpus(acquisition_request(job, INVESTIGATION, SEED, FAMILY), "test", family=FAMILY)
    )


def contribution_run(url: str, job: str) -> InvestigationRunResult:
    request = contribution_request(job, INVESTIGATION, url, FAMILY)
    return asyncio.run(collect_corpus(request, "test", family=FAMILY))


def narrowed_run(
    job: str, *, max_depth: int = 2, max_pages: int = 8, without_hosts: Sequence[str] = ()
) -> InvestigationRunResult:
    """The seed run with a smaller depth, page budget or policy, through the same collector.

    ``collect_corpus`` only accepts the trusted request, so this calls ``collect`` the way it does.
    """
    corpus = manifest()
    policy = corpus.policy
    if without_hosts:
        policy = SourcePolicy.model_validate(
            {
                **policy.model_dump(),
                "allowed_origins": [
                    rule.model_dump()
                    for rule in policy.allowed_origins
                    if rule.host not in without_hosts
                ],
                "discovery_endpoints": [
                    endpoint.model_dump()
                    for endpoint in policy.discovery_endpoints
                    if all(host not in endpoint.url for host in without_hosts)
                ],
            }
        )
    trusted = acquisition_request(job, INVESTIGATION, SEED, FAMILY)
    request = AcquisitionRequest.model_validate(
        {
            **trusted.model_dump(),
            "max_depth": max_depth,
            "budget": {**trusted.budget.model_dump(), "max_page_fetches": max_pages},
        }
    )

    async def run():
        async with corpus_server(None, FAMILY) as port:
            return await collect(
                request,
                sources={policy.policy_id: FeedSource(policy)},
                boundary=fixture_boundary(
                    {rule.host: f"127.0.0.1:{port}" for rule in corpus.policy.allowed_origins},
                    environment="test",
                ),
            )

    return asyncio.run(run())


PROVIDER = provider_for_mode("bm25")


def publish(
    runs: Sequence[InvestigationRunResult],
    job: str,
    previous: MachineInvestigationVersion | None = None,
    *,
    addressed: Sequence[AddressedContribution] = (),
    provider=PROVIDER,
    record: str | None = None,
) -> Published:
    """What a reassemble job builds and stores, then the requests read from it."""
    inputs = [
        reassembly.ContributionInput(
            f"contribution-{index}",
            run.run_id,
            "succeeded" if run.status.value == "complete" else run.status.value,
            run,
        )
        for index, run in enumerate(runs)
    ]
    union = reassembly.union_run(acquisition_request(job, INVESTIGATION, SEED, FAMILY), inputs)
    anchor = next(
        (a.artifact_version_id for a in union.acquisitions if a.requested_url == SEED), None
    )
    retrieval = with_anchor(provider, anchor) if anchor else provider
    version = assemble_investigation(union, analyze(union, retrieval), previous=previous)
    publication = stored_publication(
        version, union, runs, addressed=tuple(addressed), version_record_id=record
    )
    return Published(version, union, tuple(runs), derive_requests(publication))


@dataclass(frozen=True)
class Journey:
    """V1 from the report, V2 after the English article, V3 after the login-walled page."""

    seed: InvestigationRunResult
    paraphrase: InvestigationRunResult
    login_wall: InvestigationRunResult
    v1: Published
    v2: Published
    v3: Published
    corroboration_id: str


V1_RECORD = "7d1c5f0e-0001-4a41-8e41-000000000001"
V2_RECORD = "7d1c5f0e-0002-4a41-8e41-000000000002"
V3_RECORD = "7d1c5f0e-0003-4a41-8e41-000000000003"


def corroboration_id(requests: EvidenceRequestSet) -> str:
    return next(
        r.request_id
        for r in requests.requests
        if r.kind.value == "insufficient_independent_corroboration"
    )


@pytest.fixture(scope="session")
def journey() -> Journey:
    return build_journey()


def journey_inputs() -> list[Publication]:
    """The three stored publications, collected again from the fixture files."""
    built = build_journey()
    return [published.publication() for published in (built.v1, built.v2, built.v3)]


def build_journey() -> Journey:
    seed = seed_run()
    paraphrase = contribution_run(PARAPHRASE, "job-paraphrase")
    login_wall = contribution_run(LOGIN_WALL, "job-login-wall")
    v1 = publish([seed], "job-v1", record=V1_RECORD)
    wanted = corroboration_id(v1.requests)
    # The contributor named the corroboration request when submitting the English article.
    addressed = (AddressedContribution(wanted, PARAPHRASE),)
    v2 = publish([seed, paraphrase], "job-v2", v1.version, addressed=addressed, record=V2_RECORD)
    v3 = publish(
        [seed, paraphrase, login_wall],
        "job-v3",
        v2.version,
        addressed=addressed,
        record=V3_RECORD,
    )
    return Journey(seed, paraphrase, login_wall, v1, v2, v3, wanted)
