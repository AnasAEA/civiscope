"""V1 to V2 to V3 on boue_bleue_toxique: IDs stay, candidates are acknowledged, gaps stay open."""

from conftest import (
    LOGIN_WALL,
    PARAPHRASE,
    PROVIDER,
    SEED,
    STATEMENT,
    V1_RECORD,
    contribution_run,
    narrowed_run,
    publish,
    stored_publication,
)

from civiscope_api.contracts.common import canonical_json
from civiscope_api.gaps import (
    AddressedContribution,
    GapState,
    RequestChange,
    RequestKind,
    Unavailable,
    compare_request_status,
    derive_requests,
    unavailable,
)
from civiscope_api.gaps.contracts import GapRule
from civiscope_api.investigation.orchestration import assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import with_anchor


def dump(requests) -> str:
    return canonical_json(requests.model_dump(mode="json"))


def changes(comparison) -> dict:
    return {t.kind: t.change for t in comparison.transitions}


def test_a_relevant_contribution_is_a_candidate_and_the_gap_stays_open(journey):
    before = journey.v1.requests.get(journey.corroboration_id)
    after = journey.v2.requests.get(journey.corroboration_id)
    assert before.candidate.state == "none"
    assert after.candidate.state == "received"
    [candidate] = after.candidate.items
    assert (candidate.basis.value, candidate.collection) == ("addressed", "stored")
    stored = {a.version_id: a.source_url for a in journey.v2.version.artifacts}
    assert stored[candidate.artifact_version_id] == PARAPHRASE
    # Supplying a source is not proof: no rule can show that it is independent.
    assert after.gap.state is GapState.OPEN

    comparison = compare_request_status(journey.v1.requests, journey.v2.requests)
    [transition] = [t for t in comparison.transitions if t.request_id == journey.corroboration_id]
    assert transition.change is RequestChange.CANDIDATE_RECEIVED
    assert (transition.previous_gap, transition.current_gap) == (GapState.OPEN, GapState.OPEN)
    assert transition.new_candidates == after.candidate.items


def test_request_ids_carry_from_v1_to_v3(journey):
    ids = [{r.request_id for r in p.requests.requests} for p in (journey.v1, journey.v2)]
    assert ids[0] == ids[1]
    assert ids[0] < {r.request_id for r in journey.v3.requests.requests}


def test_an_unrelated_contribution_does_not_change_other_requests(journey):
    # The English article answers the corroboration request, not the date conflict.
    date_v1, date_v2 = (
        next(r for r in p.requests.requests if r.kind is RequestKind.CONFLICTING_PUBLICATION_DATE)
        for p in (journey.v1, journey.v2)
    )
    assert date_v1 == date_v2
    # The login wall contribution changes neither the date conflict nor corroboration.
    assert changes(compare_request_status(journey.v2.requests, journey.v3.requests)) == {
        RequestKind.INACCESSIBLE_DOCUMENT: RequestChange.OPENED,
        RequestKind.CONFLICTING_PUBLICATION_DATE: RequestChange.UNCHANGED,
        RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION: RequestChange.UNCHANGED,
    }


def test_an_unaddressed_contribution_is_not_a_candidate(journey):
    # Same V2 evidence, but the contribution did not name a request. BM25 relates the English
    # article to the report, as it relates every page, and that alone is not candidate evidence.
    plain = publish([journey.seed, journey.paraphrase], "job-v2-plain", journey.v1.version)
    request = plain.requests.get(journey.corroboration_id)
    assert request.candidate.state == "none"
    assert request.gap.state is GapState.OPEN


def test_a_failed_collection_does_not_close_any_gap(journey):
    addressed = (AddressedContribution(journey.corroboration_id, LOGIN_WALL),)
    v2 = publish(
        [journey.seed, journey.login_wall], "job-v2-failed", journey.v1.version, addressed=addressed
    )
    request = v2.requests.get(journey.corroboration_id)
    [candidate] = request.candidate.items
    assert (candidate.collection, candidate.artifact_version_id) == ("not_collected", None)
    assert request.gap.state is GapState.OPEN
    comparison = compare_request_status(journey.v1.requests, v2.requests)
    assert all(t.current_gap is not GapState.RESOLVED for t in comparison.transitions)


def test_a_stored_document_resolves_its_request_in_the_next_version(journey):
    # The report's links are not followed at depth 0; contributing one of them resolves it.
    depth0 = narrowed_run("job-depth-0", max_depth=0)
    v1 = publish([depth0], "job-d-v1")
    statement = contribution_run(STATEMENT, "job-st")
    v2 = publish([depth0, statement], "job-d-v2", v1.version)
    comparison = compare_request_status(v1.requests, v2.requests)
    resolved = [t for t in comparison.transitions if t.change is RequestChange.RESOLVED]
    assert len(resolved) == 1
    request = v2.requests.get(resolved[0].request_id)
    assert request.gap.rule is GapRule.DOCUMENT_STORED
    assert v1.requests.get(resolved[0].request_id).gap.state is GapState.OPEN


def test_historical_v1_keeps_its_own_requests(journey):
    before = dump(journey.v1.requests)
    frozen = journey.v1.version.model_dump(mode="json")
    again = derive_requests(journey.v1.publication(version_record_id=V1_RECORD))
    assert dump(again) == before
    assert journey.v1.version.model_dump(mode="json") == frozen
    # Comparing again gives the same transitions: nothing was written back into V1.
    first = compare_request_status(journey.v1.requests, journey.v2.requests)
    assert compare_request_status(journey.v1.requests, journey.v2.requests) == first
    assert journey.v1.requests.get(journey.corroboration_id).candidate.state == "none"


def test_the_first_publication_opens_every_request(journey):
    comparison = compare_request_status(None, journey.v1.requests)
    assert comparison.comparable
    assert {t.change for t in comparison.transitions} == {RequestChange.OPENED}


def test_a_request_whose_evidence_disappears_is_withdrawn_not_resolved(journey):
    # A reviewer rejects the identical-passage relationships: the date rule no longer holds.
    shared = {
        r.relationship_id
        for r in journey.v1.version.relationships
        if r.relationship_type.value == "shared_text"
    }
    union = journey.v2.union
    version = assemble_investigation(
        union,
        analyze(union, _anchored(journey)),
        previous=journey.v2.version,
        rejected_relationship_ids=shared,
    )
    corrected = derive_requests(stored_publication(version, union, journey.v2.runs))
    comparison = compare_request_status(journey.v2.requests, corrected)
    [date] = [
        t for t in comparison.transitions if t.kind is RequestKind.CONFLICTING_PUBLICATION_DATE
    ]
    assert date.change is RequestChange.WITHDRAWN
    assert (date.previous_gap, date.current_gap) == (GapState.OPEN, GapState.UNKNOWN)


def test_an_unavailable_publication_is_not_compared(journey):
    legacy = unavailable(journey.v1.version.investigation_id, Unavailable.LEGACY_PUBLICATION)
    comparison = compare_request_status(legacy, journey.v2.requests)
    assert not comparison.comparable
    assert {t.change for t in comparison.transitions} == {RequestChange.NOT_COMPARABLE}


def _anchored(journey):
    anchor = next(
        a.artifact_version_id for a in journey.v2.union.acquisitions if a.requested_url == SEED
    )
    return with_anchor(PROVIDER, anchor)
