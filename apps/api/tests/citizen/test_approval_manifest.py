"""What a source approval binds. The approval of govuk-news covers its approval manifest:
policy, publishers and paths, ordered feeds and indexes with their parser mappings, the planner
and its parameters, query, acquisition and execution limits, and behaviour samples. Changing
any of it must invalidate the approval, and a recorded approval must name the policy version it
approved, so a stored or queued run's policy version always means one reviewed behaviour.

No approval here is real: TEST_ONLY_RECORD names no review."""

import asyncio
import functools
import json
from dataclasses import dataclass, replace

import pytest
from approval_support import TEST_ONLY_RECORD, approved, with_policy

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import collector, fetch, planner, rank
from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.govuk import GOVUK_INDEX
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.planner import (
    GapQueryPlanner,
    JsonSearchIndex,
    PlannedSource,
    StopAction,
)
from civiscope_api.contracts import RunStatus, StopReason
from civiscope_api.contracts.acquisition import OriginRule
from civiscope_api.hosted import approval as approvals
from civiscope_api.hosted.approval import (
    MANIFEST_VERSION,
    SEALED_VERSION,
    ProfileApproval,
    approval_manifest,
    approval_problem,
    fingerprint_tag,
    profile_fingerprint,
)
from civiscope_api.hosted.sources import GOVUK_NEWS, PROFILES, profile_for_policy

ORIGINAL_PROPOSE = GapQueryPlanner.propose


def with_index(profile, **changes):
    index = replace(GOVUK_INDEX, **changes)
    policy = profile.policy
    return replace(
        profile, source=lambda chosen: PlannedSource(policy, index, chosen or GapQueryPlanner())
    )


def test_the_manifest_is_versioned_and_covers_what_the_profile_runs_with():
    manifest = approval_manifest(GOVUK_NEWS)
    assert manifest["manifest"] == "civiscope-source-approval"
    assert manifest["manifest_version"] == MANIFEST_VERSION
    assert set(manifest) == {
        "manifest", "manifest_version", "profile", "policy", "publishers", "documents",
        "discovery", "limits", "behaviour",
    }  # fmt: skip
    assert manifest["policy"]["policy_id"] == "govuk-news-hosted"
    assert manifest["policy"]["version"] == SEALED_VERSION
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
        "index parser mapping": ("profile", lambda p: with_index(p, link_key="url")),
        "index result count": ("profile", lambda p: with_index(p, max_results=50)),
        "index fixed parameters": ("profile", lambda p: with_index(p, fixed_params=())),
        "index parser code": ("parse", lambda parse: same_signature(
            lambda self, body, url, **kw: parse(self, body, url, **kw)[:1]
        )),
        "page prefixes": (
            "profile",
            lambda p: replace(p, page_prefixes=("/government/news/", "/guidance/")),
        ),
        "feeds": (
            "profile",
            lambda p: with_policy(p, p.policy.model_copy(update={"discovery_endpoints": ()})),
        ),
        "contribution budget": (
            "profile",
            lambda p: replace(p, budget=p.budget.model_copy(update={"max_retries_per_url": 2})),
        ),
    }  # fmt: skip


CHANGES = _changes()


def same_signature(change):
    """change in place of JsonSearchIndex.parse, with parse's signature: the manifest reads it to
    know the parser's modes (cross-domain discovery adds a strict one), so a bare lambda would
    change the fingerprint on its own and hide whether the change itself shows."""
    return functools.wraps(JsonSearchIndex.parse)(change)


@pytest.mark.parametrize("name", CHANGES)
def test_any_change_to_approved_behaviour_invalidates_the_approval(monkeypatch, name):
    profile = approved()
    kind, *change = CHANGES[name]
    if kind == "attr":
        module, attribute, value = change
        monkeypatch.setattr(module, attribute, value)
    elif kind == "propose":
        monkeypatch.setattr(GapQueryPlanner, "propose", change[0])
    elif kind == "parse":
        monkeypatch.setattr(JsonSearchIndex, "parse", change[0](JsonSearchIndex.parse))
    else:
        profile = change[0](profile)
    problem = approval_problem(profile)
    assert problem is not None and "changed since its approval" in problem, problem
    assert "new policy version" in problem


def test_the_same_profile_keeps_its_fingerprint():
    assert approval_problem(approved()) is None
    rebuilt = replace(GOVUK_NEWS, source=GOVUK_NEWS.source)
    assert approval_problem(approved(rebuilt)) is None
    assert profile_fingerprint(GOVUK_NEWS) == profile_fingerprint(PROFILES["govuk-news"])


def test_an_approved_policy_version_names_its_fingerprint():
    profile = approved()
    assert profile.policy.version.endswith("." + fingerprint_tag(profile.approval.fingerprint))
    # The shipped version doesn't, so even a matching fingerprint can't be approved under it.
    unsealed = replace(
        GOVUK_NEWS,
        approval=ProfileApproval(
            TEST_ONLY_RECORD,
            profile_fingerprint(GOVUK_NEWS),
            MANIFEST_VERSION,
            GOVUK_NEWS.policy.version,
        ),
    )
    problem = approval_problem(unsealed)
    assert "doesn't name its fingerprint" in problem, problem


def test_one_policy_version_never_stands_for_two_behaviours(monkeypatch):
    """Review counterexample: change the planner, keep the policy version, record a fresh
    approval of the new fingerprint under that same version. Refused: the version names the
    old fingerprint."""
    first = approved()
    monkeypatch.setattr(planner, "QUERY_TERMS", 6)
    second_fingerprint = profile_fingerprint(first)
    assert second_fingerprint != first.approval.fingerprint
    reapproved = replace(first, approval=replace(first.approval, fingerprint=second_fingerprint))
    problem = approval_problem(reapproved)
    assert "doesn't name its fingerprint" in problem, problem


def test_the_policy_the_collector_uses_is_the_one_approved():
    """Review counterexample: the adapter collects under its own policy object. A wider one
    behind the same ID and version used to leave the fingerprint unchanged."""
    profile = approved()
    wider = profile.policy.model_copy(
        update={
            "allowed_origins": (
                *profile.policy.allowed_origins,
                profile.policy.allowed_origins[0].model_copy(update={"host": "elsewhere.example"}),
            )
        }
    )
    planned = profile.source(None)
    widened = replace(profile, source=lambda _chosen: replace(planned, policy=wider))
    assert widened.source(None).policy.ref == profile.policy.ref
    problem = approval_problem(widened)
    assert "collects under another policy" in problem, problem
    # And when profile and adapter change together, the fingerprint moves.
    both = with_policy(profile, wider)
    assert profile_fingerprint(both) != profile.approval.fingerprint


def test_an_approval_from_another_manifest_version_is_refused():
    problem = approval_problem(approved(manifest_version=MANIFEST_VERSION - 1))
    assert "manifest version" in problem


def test_a_new_policy_version_needs_its_own_approval():
    profile = approved()
    newer = profile.policy.model_copy(update={"version": "2026-12-02"})
    problem = approval_problem(with_policy(profile, newer))
    assert f"approved as policy version {profile.policy.version}, it is now 2026-12-02" in problem


def test_an_adapter_that_cannot_describe_itself_is_never_approvable():
    class Opaque:
        pass

    profile = with_policy(replace(approved(), source=lambda _planner: Opaque()), approved().policy)
    with pytest.raises(ValueError, match="can't describe itself"):
        profile_fingerprint(profile)
    assert "can't be fingerprinted" in approval_problem(profile)


class Described:
    """Another discovery adapter, shaped like CrossDomainSource: approval_scope(budget), indexes
    and a query builder."""

    def __init__(self, aliases, words=4, policy=GOVUK_NEWS.policy, indexes=(GOVUK_INDEX,)):
        self.policy = policy
        self.indexes = indexes
        self.aliases = aliases
        self.words = words

    def approval_scope(self, budget):
        return {
            "publishers": [
                {"name": "Example", "origin": {"scheme": "https", "host": host}}
                for host in ("www.example.org", *self.aliases)
            ],
            "indexes": [{"kind": "json_get", "parameters": {"endpoint": GOVUK_INDEX.endpoint}}],
            "transport": {"max_elapsed_seconds": budget.max_elapsed_seconds},
        }

    def queries(self, seed):
        return (" ".join((seed.title or seed.text).split()[: self.words]),)

    def publisher_for(self, url):
        return "Example" if self.policy.permits(url) else None


def adapter_profile(*args, **kwargs):
    return replace(GOVUK_NEWS, source=lambda _planner: Described(*args, **kwargs))


def test_an_adapter_can_describe_itself_with_publishers_and_aliases():
    """The interface for other discovery adapters, the one CrossDomainSource implements in the
    cross-domain discovery work: approval_scope(budget) returns plain JSON with publishers and
    aliases, indexes in order and limits derived from the budget, and the approval binds it."""
    one = adapter_profile(["example.org"])
    manifest = approval_manifest(one)
    assert manifest["discovery"]["adapter"] == "Described"
    hosts = [publisher["origin"]["host"] for publisher in manifest["publishers"]]
    assert hosts == ["www.example.org", "example.org"]
    assert approval_problem(approved(one)) is None
    profile = approved(one)
    two = replace(profile, source=lambda _p: Described(["news.example.org"], policy=profile.policy))
    assert "changed since its approval" in approval_problem(two)


def test_an_adapter_is_sampled_beyond_what_it_declares(monkeypatch):
    """Review counterexample: a query builder or index parser that changes without any number
    in approval_scope changing. The manifest runs both on fixed inputs."""
    profile = approved(adapter_profile(["example.org"]))
    samples = approval_manifest(profile)["discovery"]["samples"]
    assert samples["queries"][0] == {"result": ["Ozone hole over Antarctica"]}
    assert samples["indexes"][0]["samples"]["parsed"][0]["result"]
    assert {check for _url, check in samples["publisher_for"]} == {"Example", None}
    other_queries = replace(
        profile, source=lambda _p: Described(["example.org"], words=5, policy=profile.policy)
    )
    assert "changed since its approval" in approval_problem(other_queries)
    parse = JsonSearchIndex.parse
    monkeypatch.setattr(
        JsonSearchIndex,
        "parse",
        same_signature(lambda self, body, url, **kw: parse(self, body, url, **kw)[:-1]),
    )
    assert "changed since its approval" in approval_problem(profile)


# Mapped like another kind of index (the Federal Register's in the cross-domain work): other
# result fields, dates without a time. Only the mapping matters here.
OTHER_INDEX = JsonSearchIndex(
    endpoint="https://registry.example/api/v1/documents.json",
    query_param="conditions[term]",
    fixed_params=(("per_page", "10"),),
    link_key="html_url",
    summary_key="abstract",
    date_key="publication_date",
    max_results=10,
)


def only_for_other_index(change):
    """JsonSearchIndex.parse, changed for OTHER_INDEX's mapping only."""
    parse = JsonSearchIndex.parse

    @same_signature
    def changed(self, body, url, **kw):
        if self.summary_key == OTHER_INDEX.summary_key:
            return change(parse, self, body, url, **kw)
        return parse(self, body, url, **kw)

    return changed


@pytest.mark.parametrize(
    "change",
    [
        lambda parse, index, body, url, **kw: parse(
            replace(index, summary_key="unused"), body, url, **kw
        ),
        lambda parse, index, body, url, **kw: parse(
            replace(index, date_key="unused"), body, url, **kw
        ),
        lambda parse, index, body, url, **kw: parse(index, body, url, **kw)[:-1],
    ],
    ids=["summaries ignored", "dates ignored", "last result dropped"],
)
def test_every_index_is_sampled_in_its_own_mapping(monkeypatch, change):
    """Review counterexample on the integration with #130: every index was sampled with one
    GOV.UK-shaped response, so an index mapped like the Federal Register's parsed nothing there
    and a change to how it reads its fields left the fingerprint as it was."""
    profile = approved(adapter_profile(["example.org"], indexes=(GOVUK_INDEX, OTHER_INDEX)))
    indexes = approval_manifest(profile)["discovery"]["samples"]["indexes"]
    for described in indexes:
        mapped = described["samples"]["parsed"][0]["result"]
        assert mapped[0]["url"].endswith("/sample/first-result") and len(mapped) > 3
    assert "What the first one is about" in indexes[1]["samples"]["parsed"][0]["result"][0]["hint"]
    monkeypatch.setattr(JsonSearchIndex, "parse", only_for_other_index(change))
    assert "changed since its approval" in approval_problem(profile)


def test_an_index_whose_parser_finds_nothing_is_never_approvable(monkeypatch):
    profile = approved()
    monkeypatch.setattr(JsonSearchIndex, "parse", lambda self, body, url, **kw: [])
    problem = approval_problem(profile)
    assert "can't be fingerprinted" in problem and "doesn't find" in problem
    with pytest.raises(ValueError, match="in its own mapping"):
        profile_fingerprint(profile)


def test_the_index_parser_revision_is_bound(monkeypatch):
    profile = approved()
    monkeypatch.setattr(
        planner, "JSON_SEARCH_INDEX_REVISION", planner.JSON_SEARCH_INDEX_REVISION + 1
    )
    assert "changed since its approval" in approval_problem(profile)


def test_a_publisher_check_that_changes_for_one_origin_changes_the_fingerprint(monkeypatch):
    """Found on the integration with #130: for an origin whose prefix has no trailing slash, every
    sample URL fell outside the prefix, so a publisher_for change for that origin didn't show."""
    town = OriginRule(scheme="https", host="town.example", path_prefixes=("/news",))
    policy = GOVUK_NEWS.policy.model_copy(
        update={"allowed_origins": (*GOVUK_NEWS.policy.allowed_origins, town)}
    )
    profile = approved(
        replace(GOVUK_NEWS, policy=policy, source=lambda _p: Described([], policy=policy))
    )
    original = Described.publisher_for
    monkeypatch.setattr(
        Described,
        "publisher_for",
        lambda self, url: None if "town.example" in url else original(self, url),
    )
    assert "changed since its approval" in approval_problem(profile)


def test_an_adapter_without_indexes_or_queries_is_never_approvable():
    class ScopeOnly:
        policy = GOVUK_NEWS.policy

        def approval_scope(self, budget):
            return {"planner": {"version": "v1"}}

    profile = replace(GOVUK_NEWS, source=lambda _planner: ScopeOnly())
    with pytest.raises(ValueError, match="no indexes or query builder"):
        profile_fingerprint(profile)


def test_a_job_queued_under_another_policy_version_runs_nothing(monkeypatch):
    """A job carries the policy version it was queued under, and an approved version names its
    fingerprint. So a job queued by one reviewed build finds no profile in a build that behaves
    differently, and stops before any fetch."""
    first = approved()
    request = first.seed_request(
        "job-1", "investigation-1", "https://www.gov.uk/government/news/a-sample-page"
    )
    # The next build queries differently: the first approval no longer holds, and its own
    # approval comes with another version.
    monkeypatch.setattr(planner, "QUERY_TERMS", 6)
    assert "changed since its approval" in approval_problem(first)
    second = approved(GOVUK_NEWS)
    assert approval_problem(second) is None
    assert second.policy.version != first.policy.version
    monkeypatch.setitem(PROFILES, GOVUK_NEWS.name, second)
    assert profile_for_policy(request.source_policy) is None

    async def no_lookup(host, _port):
        raise AssertionError(f"{host} was looked up for a request that must not run")

    result = asyncio.run(
        collect(
            request,
            sources={second.policy.policy_id: second.source(None)},
            boundary=public_boundary(no_lookup),
        )
    )
    assert result.status is RunStatus.BLOCKED
    assert result.stop_reason is StopReason.UNKNOWN_SOURCE_POLICY
    assert result.budget.page_fetch_attempts == 0 and result.budget.discovery_requests == 0
