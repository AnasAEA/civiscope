"""What a source approval binds. The approval of govuk-news covers its approval manifest:
policy, publishers and paths, ordered feeds and indexes with their parser mappings, the planner
and its parameters, query, acquisition and execution limits, and behaviour samples. Changing
any of it must invalidate the approval, and a recorded approval must name the policy version it
approved, so a stored or queued run's policy version always means one reviewed behaviour.

No approval here is real: TEST_ONLY_RECORD names no review."""

import asyncio
import json
from dataclasses import dataclass, replace

import pytest

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import collector, fetch, planner, rank
from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.govuk import GOVUK_INDEX
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.planner import GapQueryPlanner, PlannedSource, StopAction
from civiscope_api.contracts import RunStatus, StopReason
from civiscope_api.hosted import approval as approvals
from civiscope_api.hosted.approval import (
    MANIFEST_VERSION,
    ProfileApproval,
    approval_manifest,
    approval_problem,
    profile_fingerprint,
)
from civiscope_api.hosted.sources import GOVUK_NEWS, PROFILES, profile_for_policy

TEST_ONLY_RECORD = "https://github.com/AnasAEA/civiscope/issues/999999#issuecomment-999999"
ORIGINAL_PROPOSE = GapQueryPlanner.propose


def approved(profile=GOVUK_NEWS, **fields):
    values = {
        "record": TEST_ONLY_RECORD,
        "fingerprint": profile_fingerprint(profile),
        "manifest_version": MANIFEST_VERSION,
        "policy_version": profile.policy.version,
        **fields,
    }
    return replace(profile, approval=ProfileApproval(**values))


def with_source(profile, make):
    return replace(profile, source=lambda chosen: make(chosen or GapQueryPlanner()))


def with_index(**changes):
    index = replace(GOVUK_INDEX, **changes)
    return with_source(GOVUK_NEWS, lambda chosen: PlannedSource(GOVUK_NEWS.policy, index, chosen))


def test_the_manifest_is_versioned_and_covers_what_the_profile_runs_with():
    manifest = approval_manifest(GOVUK_NEWS)
    assert manifest["manifest"] == "civiscope-source-approval"
    assert manifest["manifest_version"] == MANIFEST_VERSION
    assert set(manifest) == {
        "manifest", "manifest_version", "profile", "policy", "publishers", "documents",
        "discovery", "limits", "behaviour",
    }  # fmt: skip
    assert manifest["policy"]["policy_id"] == "govuk-news-hosted"
    discovery = manifest["discovery"]
    assert discovery["feeds"] == ["https://www.gov.uk/search/news-and-communications.atom"]
    (index,) = discovery["indexes"]
    assert index["endpoint"] == "https://www.gov.uk/api/search.json"
    assert index["parser"]["link_key"] == "link" and index["samples"]["parsed"]
    assert discovery["planner"]["algorithm"] == "civiscope-gap-query-planner"
    assert set(manifest["limits"]) == {"acquisition", "execution"}
    assert manifest["limits"]["execution"]["live_collection_timeout_seconds"] == 20.0
    assert manifest["behaviour"]["accepts_page"] == [
        "https://www.gov.uk/government/news/a-sample-page",
        "https://www.gov.uk/government/speeches/a-sample-speech",
    ]
    # Plain JSON all the way down, and the same text every time.
    assert approvals.canonical(manifest) == approvals.canonical(approval_manifest(GOVUK_NEWS))
    json.loads(approvals.canonical(manifest))


def _changes():
    """Each one changes behaviour the approval covered, without touching the policy version."""

    @dataclass(frozen=True)
    class LongerRedirects(fetch.FetchLimits):
        max_redirects: int = 9

    def other_query(self, state):
        action = ORIGINAL_PROPOSE(self, state)
        return action if isinstance(action, StopAction) else action.model_copy(
            update={"query": action.query + " extra"}
        )  # fmt: skip

    return {
        "planner query terms": ("attr", planner, "QUERY_TERMS", 6),
        "planner revision": ("attr", planner, "GAP_QUERY_PLANNER_REVISION", 2),
        "planner rounds": ("attr", planner, "MAX_ROUNDS", 3),
        "planner seed terms": ("attr", planner, "PLANNER_SEED_TERMS", 60),
        "planned source revision": ("attr", planner, "PLANNED_SOURCE_REVISION", 2),
        "planner output, same numbers": ("propose", other_query),
        "discovery relevance": ("attr", collector, "MIN_DISCOVERY_RELEVANCE", 0.1),
        "seed term limit": ("attr", rank, "SEED_TERM_LIMIT", 80),
        "fetch limits": ("attr", fetch, "FetchLimits", LongerRedirects),
        "live collection timeout": ("attr", worker, "LIVE_COLLECTION_TIMEOUT_SECONDS", 40.0),
        "attempts": ("attr", checkpoint_store, "MAX_ATTEMPTS", 5),
        "index parser mapping": ("profile", with_index(link_key="url")),
        "index result count": ("profile", with_index(max_results=50)),
        "index fixed parameters": ("profile", with_index(fixed_params=())),
        "page prefixes": (
            "profile",
            replace(GOVUK_NEWS, page_prefixes=("/government/news/", "/guidance/")),
        ),
        "feeds": (
            "profile",
            replace(
                GOVUK_NEWS, policy=GOVUK_NEWS.policy.model_copy(update={"discovery_endpoints": ()})
            ),
        ),  # fmt: skip
        "contribution budget": (
            "profile",
            replace(
                GOVUK_NEWS, budget=GOVUK_NEWS.budget.model_copy(update={"max_retries_per_url": 2})
            ),
        ),  # fmt: skip
    }


CHANGES = _changes()


@pytest.mark.parametrize("name", CHANGES)
def test_any_change_to_approved_behaviour_invalidates_the_approval(monkeypatch, name):
    profile = approved()
    kind, *change = CHANGES[name]
    if kind == "attr":
        module, attribute, value = change
        monkeypatch.setattr(module, attribute, value)
    elif kind == "propose":
        monkeypatch.setattr(GapQueryPlanner, "propose", change[0])
    else:
        profile = replace(change[0], approval=profile.approval)
    problem = approval_problem(profile)
    assert problem is not None and "changed since its approval" in problem, problem
    assert "new policy version" in problem


def test_the_same_profile_keeps_its_fingerprint():
    assert approval_problem(approved()) is None
    rebuilt = replace(GOVUK_NEWS, source=GOVUK_NEWS.source)
    assert approval_problem(approved(rebuilt)) is None
    assert profile_fingerprint(GOVUK_NEWS) == profile_fingerprint(PROFILES["govuk-news"])


def test_an_approval_from_another_manifest_version_is_refused():
    problem = approval_problem(approved(manifest_version=MANIFEST_VERSION - 1))
    assert "manifest version" in problem


def test_a_new_policy_version_needs_its_own_approval():
    newer = GOVUK_NEWS.policy.model_copy(update={"version": "2026-12-01"})
    changed = replace(approved(), policy=newer)
    problem = approval_problem(changed)
    assert "approved as policy version 2026-11-24, it is now 2026-12-01" in problem


def test_an_adapter_that_cannot_describe_itself_is_never_approvable():
    class Opaque:
        policy = GOVUK_NEWS.policy

    profile = replace(approved(), source=lambda _planner: Opaque())
    with pytest.raises(ValueError, match="can't describe itself"):
        profile_fingerprint(profile)
    assert "can't be fingerprinted" in approval_problem(profile)


def test_an_adapter_can_describe_itself_with_publishers_and_aliases():
    """The interface for other discovery adapters, the one CrossDomainSource implements in the
    cross-domain discovery work: approval_scope(budget) returns plain JSON with publishers and
    aliases, indexes in order and limits derived from the budget, and the approval binds it."""
    seen_budgets = []

    class Described:
        def __init__(self, aliases):
            self.aliases = aliases

        def approval_scope(self, budget):
            seen_budgets.append(budget)
            return {
                "publishers": [
                    {"name": "Example", "origin": {"scheme": "https", "host": host}}
                    for host in ("www.example.org", *self.aliases)
                ],
                "indexes": [
                    {"kind": "json_get", "parameters": {"endpoint": "https://a.example/s"}}
                ],
                "transport": {"max_elapsed_seconds": budget.max_elapsed_seconds},
            }

    one = replace(GOVUK_NEWS, source=lambda _planner: Described(["example.org"]))
    two = replace(GOVUK_NEWS, source=lambda _planner: Described(["news.example.org"]))
    manifest = approval_manifest(one)
    assert manifest["discovery"]["adapter"] == "Described"
    hosts = [publisher["origin"]["host"] for publisher in manifest["publishers"]]
    assert hosts == ["www.example.org", "example.org"]
    assert seen_budgets[-1] is GOVUK_NEWS.budget
    assert approval_problem(approved(one)) is None
    assert "changed since its approval" in approval_problem(
        replace(approved(one), source=two.source)
    )


def test_a_job_queued_under_another_policy_version_runs_nothing():
    older = {"policy_id": GOVUK_NEWS.policy.policy_id, "version": "2026-11-01"}
    assert profile_for_policy(older) is None
    request = GOVUK_NEWS.seed_request(
        "job-1", "investigation-1", "https://www.gov.uk/government/news/a-sample-page"
    )
    request = request.model_copy(
        update={"source_policy": request.source_policy.model_copy(update={"version": "2026-11-01"})}
    )

    async def no_lookup(host, _port):
        raise AssertionError(f"{host} was looked up for a request that must not run")

    result = asyncio.run(
        collect(
            request,
            sources={GOVUK_NEWS.policy.policy_id: GOVUK_NEWS.source(None)},
            boundary=public_boundary(no_lookup),
        )
    )
    assert result.status is RunStatus.BLOCKED
    assert result.stop_reason is StopReason.UNKNOWN_SOURCE_POLICY
    assert result.budget.page_fetch_attempts == 0 and result.budget.discovery_requests == 0
