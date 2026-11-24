"""Missing or unsupported provenance gives unavailable, incomplete or withheld, never a guess."""

from conftest import INVESTIGATION, LOGIN_WALL, SEED, narrowed_run, publish, stored_publication

from civiscope_api.gaps import GapState, RequestKind, Unavailable, derive_requests
from civiscope_api.gaps.contracts import AttemptOutcome, GapRule, Incomplete


def test_a_run_that_does_not_match_the_version_is_refused(journey):
    # The V1 version read with V2's run: the stored evidence differs from the manifest.
    mismatched = derive_requests(stored_publication(journey.v1.version, journey.v2.union, ()))
    assert mismatched.state == "unavailable"
    assert mismatched.unavailable_reason is Unavailable.PROVENANCE_MISMATCH
    assert mismatched.requests == ()


def test_a_run_with_other_coverage_is_refused(journey):
    other = journey.v1.union.model_copy(update={"coverage_limitations": ()})
    result = derive_requests(stored_publication(journey.v1.version, other, journey.v1.runs))
    assert result.unavailable_reason is Unavailable.PROVENANCE_MISMATCH


def test_without_the_included_runs_depth_skips_are_not_attempted_and_say_so():
    run = narrowed_run("job-depth-0", max_depth=0)
    published = publish([run], "job-depth-0-v1")
    without = derive_requests(published.publication(included_runs=None))
    assert without.incomplete == (Incomplete.DISCOVERY_TRACE_UNAVAILABLE,)
    requests = [r for r in without.requests if r.kind is RequestKind.MISSING_PRIMARY_SOURCE]
    assert len(requests) == 3
    assert {r.attempts[0].outcome for r in requests} == {AttemptOutcome.NOT_ATTEMPTED}
    # Same gaps, same IDs: only the explanation is less precise.
    assert {r.request_id for r in requests} == {
        r.request_id
        for r in published.requests.requests
        if r.kind is RequestKind.MISSING_PRIMARY_SOURCE
    }


def test_a_link_outside_the_extracted_text_is_not_a_citation(journey):
    seed = journey.seed
    acquisitions = []
    for acquisition in seed.acquisitions:
        if acquisition.requested_url == SEED:
            links = tuple(
                link.model_copy(update={"span": None, "in_policy": False})
                for link in acquisition.outgoing_links
            )
            acquisition = acquisition.model_copy(update={"outgoing_links": links})
        acquisitions.append(acquisition)
    union = journey.v1.union.model_copy(update={"acquisitions": tuple(acquisitions)})
    result = derive_requests(stored_publication(journey.v1.version, union, ()))
    assert not [r for r in result.requests if r.kind is RequestKind.MISSING_PRIMARY_SOURCE]


def test_a_submitted_url_nobody_else_named_is_withheld(journey):
    # Without the seed run's trace, the login-walled URL is known only from the contribution.
    result = derive_requests(
        stored_publication(journey.v3.version, journey.v3.union, (journey.login_wall,))
    )
    [request] = [r for r in result.requests if r.kind is RequestKind.INACCESSIBLE_DOCUMENT]
    assert (request.target.url, request.target.host) == (None, None)
    assert LOGIN_WALL not in result.model_dump_json()
    assert "premium" not in result.model_dump_json()
    assert request.title == "Find a readable copy of a contributed page"
    # With the trace, the collector had seen it in the publisher's feed, so it can be named.
    assert journey.v3.requests.get(request.request_id).target.url == LOGIN_WALL


def test_without_the_reported_page_corroboration_is_unknown(journey):
    # Only a contribution was collected: the report's own page never was.
    published = publish([journey.paraphrase], "job-no-seed")
    [request] = [
        r
        for r in published.requests.requests
        if r.kind is RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION
    ]
    assert request.gap.state is GapState.UNKNOWN
    assert request.gap.rule is GapRule.REPORTED_PAGE_MISSING
    assert request.references == ()
    assert published.requests.investigation_id == INVESTIGATION
