"""Truncation priority, displacement, deterministic ordering, and incomplete comparisons."""

from datetime import UTC, datetime

from conftest import SEED, stored_publication

from civiscope_api.contracts import (
    AcquisitionResult,
    ConnectorKind,
    DiscoveryMethod,
    ExtractionStatus,
    FailureDetail,
    FailureStage,
    FetchStatus,
    OutgoingLink,
    TextSpan,
)
from civiscope_api.contracts.common import canonical_json
from civiscope_api.gaps import (
    GapState,
    RequestChange,
    RequestKind,
    compare_request_status,
    derive_requests,
)
from civiscope_api.gaps.contracts import KIND_ORDER, Incomplete, request_id_for
from civiscope_api.gaps.rules import MAX_DOCUMENT_REQUESTS


def _with_document_gaps(journey, *, missing_urls: list[str], failed_urls: list[str]):
    """Clone V1's union run with extra out-of-policy links (missing_primary_source) and
    failed acquisitions (inaccessible_document) while preserving version/run integrity."""
    union = journey.v1.union
    seed_acq = next(a for a in union.acquisitions if a.requested_url == SEED)
    extra_links = tuple(
        OutgoingLink(url=url, anchor_text="ref", span=TextSpan(start=0, end=5), in_policy=False)
        for url in missing_urls
    )
    acquisitions = []
    for acq in union.acquisitions:
        if acq is seed_acq:
            acq = acq.model_copy(update={"outgoing_links": (*acq.outgoing_links, *extra_links)})
        acquisitions.append(acq)

    now = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
    for url in failed_urls:
        acquisitions.append(
            AcquisitionResult(
                requested_url=url,
                fetch_status=FetchStatus.HTTP_ERROR,
                discovery_method=DiscoveryMethod.HYPERLINK,
                discovery_parent_url=SEED,
                depth=1,
                connector=ConnectorKind.FIXTURE,
                source_policy=union.request.source_policy,
                extraction_status=ExtractionStatus.NOT_ATTEMPTED,
                collected_at=now,
                failure=FailureDetail(stage=FailureStage.FETCH, message="HTTP 503"),
            )
        )
    updated_union = union.model_copy(update={"acquisitions": tuple(acquisitions)})
    return stored_publication(journey.v1.version, updated_union, journey.v1.runs)


def test_inaccessible_documents_are_prioritized_over_missing_primary_sources(journey):
    """When total document requests exceed MAX_DOCUMENT_REQUESTS (25), inaccessible_document
    requests are kept ahead of missing_primary_source requests, and the final set stays
    deterministically ordered by (KIND_ORDER, request_id)."""
    missing_urls = [f"http://missing-{i:02d}.example/doc.html" for i in range(25)]
    failed_urls = [f"http://failed-{i:02d}.example/doc.html" for i in range(5)]

    result = derive_requests(
        _with_document_gaps(journey, missing_urls=missing_urls, failed_urls=failed_urls)
    )
    assert Incomplete.REQUESTS_TRUNCATED in result.incomplete

    doc_requests = [
        r
        for r in result.requests
        if r.kind in (RequestKind.MISSING_PRIMARY_SOURCE, RequestKind.INACCESSIBLE_DOCUMENT)
    ]
    assert len(doc_requests) == MAX_DOCUMENT_REQUESTS

    inaccessible = [r for r in doc_requests if r.kind is RequestKind.INACCESSIBLE_DOCUMENT]
    missing = [r for r in doc_requests if r.kind is RequestKind.MISSING_PRIMARY_SOURCE]

    # All 5 inaccessible documents survive; 20 of the 25 missing primary sources fill the rest.
    assert len(inaccessible) == 5
    assert {r.target.url for r in inaccessible} == set(failed_urls)
    assert len(missing) == MAX_DOCUMENT_REQUESTS - 5

    # The kept missing primary sources are the lowest 20 by request_id (deterministic).
    expected_missing_ids = sorted(
        request_id_for(journey.v1.version.investigation_id, "document", url) for url in missing_urls
    )[: MAX_DOCUMENT_REQUESTS - 5]
    assert [r.request_id for r in missing] == expected_missing_ids

    # Final EvidenceRequestSet ordering remains (KIND_ORDER[kind], request_id).
    order = [(KIND_ORDER[r.kind], r.request_id) for r in result.requests]
    assert order == sorted(order)

    # Shuffling input order produces byte-identical output.
    shuffled = derive_requests(
        _with_document_gaps(
            journey,
            missing_urls=list(reversed(missing_urls)),
            failed_urls=list(reversed(failed_urls)),
        )
    )
    assert canonical_json(shuffled.model_dump(mode="json")) == canonical_json(
        result.model_dump(mode="json")
    )


def test_displaced_document_request_is_not_comparable_never_withdrawn(journey):
    """When a new inaccessible_document displaces a previously listed missing_primary_source
    past the 25-document cap, compare_request_status reports NOT_COMPARABLE (never WITHDRAWN
    or RESOLVED) with comparable=False and does not imply reviewer intervention."""
    # V1: 25 missing_primary_source requests (exact limit, not truncated).
    missing_urls = [f"http://missing-{i:02d}.example/doc.html" for i in range(25)]
    v1_set = derive_requests(
        _with_document_gaps(journey, missing_urls=missing_urls, failed_urls=[])
    )
    assert Incomplete.REQUESTS_TRUNCATED not in v1_set.incomplete

    # V2: 1 inaccessible_document added -> total 26 -> truncated to 25, displacing the highest
    # request_id missing_primary_source from V1.
    failed_urls = ["http://failed-00.example/doc.html"]
    v2_set = derive_requests(
        _with_document_gaps(journey, missing_urls=missing_urls, failed_urls=failed_urls)
    )
    assert Incomplete.REQUESTS_TRUNCATED in v2_set.incomplete

    v1_ids = {r.request_id for r in v1_set.requests}
    v2_ids = {r.request_id for r in v2_set.requests}
    displaced_ids = v1_ids - v2_ids
    assert len(displaced_ids) == 1
    [displaced_id] = displaced_ids

    comparison = compare_request_status(v1_set, v2_set)
    assert comparison.comparable is False

    by_id = {t.request_id: t for t in comparison.transitions}
    displaced = by_id[displaced_id]
    assert displaced.change is RequestChange.NOT_COMPARABLE
    assert displaced.previous_gap is GapState.OPEN
    assert displaced.current_gap is GapState.UNKNOWN
    assert "reviewer" not in displaced.detail.lower()
    assert "truncated" in displaced.detail.lower()
    assert not any(t.change is RequestChange.WITHDRAWN for t in comparison.transitions)
    assert not any(t.change is RequestChange.RESOLVED for t in comparison.transitions)

    # The newly added inaccessible_document is still reported as OPENED (V1 was not truncated).
    inacc_id = request_id_for(journey.v1.version.investigation_id, "document", failed_urls[0])
    assert by_id[inacc_id].change is RequestChange.OPENED

    # Non-document requests (date conflict, corroboration) remain UNCHANGED.
    for kind in (
        RequestKind.CONFLICTING_PUBLICATION_DATE,
        RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION,
    ):
        [req] = [r for r in v2_set.requests if r.kind is kind]
        assert by_id[req.request_id].change is RequestChange.UNCHANGED


def test_reappearing_request_after_truncated_previous_is_not_comparable(journey):
    """If V1 was truncated and V2 has fewer document requests so a previously omitted request
    appears in V2, compare_request_status marks that document transition NOT_COMPARABLE rather
    than claiming it was newly OPENED."""
    missing_urls = [f"http://missing-{i:02d}.example/doc.html" for i in range(26)]
    v1_set = derive_requests(
        _with_document_gaps(journey, missing_urls=missing_urls, failed_urls=[])
    )
    assert Incomplete.REQUESTS_TRUNCATED in v1_set.incomplete

    # Drop the first missing URL (by request_id) in V2 so the 26th request now fits within 25.
    all_missing_ids = sorted(
        (request_id_for(journey.v1.version.investigation_id, "document", url), url)
        for url in missing_urls
    )
    dropped_id, dropped_url = all_missing_ids[0]
    reappeared_id, _ = all_missing_ids[-1]
    remaining_urls = [url for url in missing_urls if url != dropped_url]

    v2_set = derive_requests(
        _with_document_gaps(journey, missing_urls=remaining_urls, failed_urls=[])
    )
    assert Incomplete.REQUESTS_TRUNCATED not in v2_set.incomplete
    assert v2_set.get(reappeared_id) is not None
    assert v1_set.get(reappeared_id) is None

    comparison = compare_request_status(v1_set, v2_set)
    assert comparison.comparable is False
    by_id = {t.request_id: t for t in comparison.transitions}
    assert by_id[reappeared_id].change is RequestChange.NOT_COMPARABLE
    assert by_id[reappeared_id].previous_gap is None
    assert by_id[reappeared_id].current_gap is GapState.OPEN
    # V2 is NOT truncated, so the genuinely removed request (dropped_id) is WITHDRAWN.
    assert by_id[dropped_id].change is RequestChange.WITHDRAWN


def test_non_document_withdrawal_is_still_reported_when_documents_are_truncated(journey):
    """Truncation only affects document requests: a genuinely withdrawn date-conflict request
    (not a document kind) is still reported as WITHDRAWN even when document requests hit the cap."""
    missing_urls = [f"http://missing-{i:02d}.example/doc.html" for i in range(26)]
    v1_set = derive_requests(
        _with_document_gaps(journey, missing_urls=missing_urls, failed_urls=[])
    )
    assert Incomplete.REQUESTS_TRUNCATED in v1_set.incomplete

    # Remove the date-conflict request from V2 while keeping the exact same 25 truncated docs.
    v2_without_date = v1_set.model_copy(
        update={
            "requests": tuple(
                r for r in v1_set.requests if r.kind is not RequestKind.CONFLICTING_PUBLICATION_DATE
            )
        }
    )
    comparison = compare_request_status(v1_set, v2_without_date)
    [date_transition] = [
        t for t in comparison.transitions if t.kind is RequestKind.CONFLICTING_PUBLICATION_DATE
    ]
    assert date_transition.change is RequestChange.WITHDRAWN
    assert date_transition.current_gap is GapState.UNKNOWN
    assert comparison.comparable is True
