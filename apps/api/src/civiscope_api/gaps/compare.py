"""How each evidence request changed from one publication to the next.

Both inputs are derived sets, each computed from its own stored publication only, so the earlier
set never changes when a later publication appears. A request that disappears is reported as
withdrawn with an unknown gap, never as resolved.
"""

from civiscope_api.gaps.contracts import (
    KIND_ORDER,
    EvidenceRequest,
    EvidenceRequestSet,
    GapState,
    Incomplete,
    RequestChange,
    RequestComparison,
    RequestKind,
    RequestTransition,
)

DOCUMENT_KINDS = frozenset({RequestKind.MISSING_PRIMARY_SOURCE, RequestKind.INACCESSIBLE_DOCUMENT})

DETAILS = {
    RequestChange.OPENED: "First identified in this publication.",
    RequestChange.UNCHANGED: "Unchanged since the previous publication.",
    RequestChange.EVIDENCE_CHANGED: "The supporting evidence changed. The gap state did not.",
    RequestChange.RESOLVED: "The requested page is now stored in this publication.",
    RequestChange.REOPENED: "The gap was resolved in the previous publication and is open again.",
    RequestChange.WITHDRAWN: "The evidence behind this request is no longer in the publication, "
    "for example because a reviewer rejected the relationship it relied on. This is not a "
    "resolution.",
    RequestChange.NOT_COMPARABLE: "Requests for one of the two publications are unavailable, so "
    "this request cannot be compared.",
}
TRUNCATED_OMITTED_DETAIL = (
    "Document requests were truncated to the per-publication limit, so this request may have "
    "been displaced rather than resolved or withdrawn."
)
TRUNCATED_APPEARED_DETAIL = (
    "Document requests were truncated in the previous publication, so whether this request is "
    "newly opened or was previously omitted cannot be determined."
)


def _transition(
    previous: EvidenceRequest | None,
    current: EvidenceRequest | None,
    *,
    previous_truncated: bool = False,
    current_truncated: bool = False,
) -> RequestTransition:
    request = current or previous
    assert request is not None
    if previous is None:
        if previous_truncated and current.kind in DOCUMENT_KINDS:
            return _make(
                request,
                RequestChange.NOT_COMPARABLE,
                None,
                current.gap.state,
                detail=TRUNCATED_APPEARED_DETAIL,
            )
        return _make(request, RequestChange.OPENED, None, current.gap.state)
    if current is None:
        if current_truncated and previous.kind in DOCUMENT_KINDS:
            return _make(
                request,
                RequestChange.NOT_COMPARABLE,
                previous.gap.state,
                GapState.UNKNOWN,
                detail=TRUNCATED_OMITTED_DETAIL,
            )
        if previous.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE:
            return _make(
                request,
                RequestChange.WITHDRAWN,
                previous.gap.state,
                GapState.UNKNOWN,
                detail="This version no longer lists the claim in its extracted requests. "
                "Its review state is unknown.",
            )
        return _make(request, RequestChange.WITHDRAWN, previous.gap.state, GapState.UNKNOWN)

    before, after = previous.gap.state, current.gap.state
    new_candidates = tuple(c for c in current.candidate.items if c not in previous.candidate.items)
    if before is not GapState.RESOLVED and after is GapState.RESOLVED:
        change = RequestChange.RESOLVED
    elif before is GapState.RESOLVED and after is GapState.OPEN:
        change = RequestChange.REOPENED
    elif before is not after:
        change = RequestChange.STATE_CHANGED
    elif new_candidates:
        change = RequestChange.CANDIDATE_RECEIVED
    elif previous != current:
        change = RequestChange.EVIDENCE_CHANGED
    else:
        change = RequestChange.UNCHANGED
    return _make(request, change, before, after, new_candidates)


def _make(
    request, change, before, after, new_candidates=(), *, detail: str | None = None
) -> RequestTransition:
    if detail is not None:
        text = detail
    elif change is RequestChange.CANDIDATE_RECEIVED:
        text = (
            f"Candidate evidence was received. The gap is still {after.value}: receiving a "
            "source does not resolve it."
        )
    elif change is RequestChange.STATE_CHANGED:
        text = f"The gap changed from {before.value} to {after.value}."
    else:
        text = DETAILS[change]
    return RequestTransition(
        request_id=request.request_id,
        kind=request.kind,
        change=change,
        previous_gap=before,
        current_gap=after,
        new_candidates=new_candidates,
        detail=text,
    )


def compare_request_status(
    previous: EvidenceRequestSet | None, current: EvidenceRequestSet
) -> RequestComparison:
    """Transitions from ``previous`` (None for a first publication) to ``current``."""
    if previous is not None and previous.investigation_id != current.investigation_id:
        raise ValueError("the two publications belong to different investigations")
    common = {
        "investigation_id": current.investigation_id,
        "previous_machine_version_id": previous.machine_version_id if previous else None,
        "current_machine_version_id": current.machine_version_id,
    }
    unavailable = current.state == "unavailable" or (
        previous is not None and previous.state == "unavailable"
    )
    if unavailable:
        return RequestComparison(
            **common,
            comparable=False,
            transitions=tuple(
                _make(r, RequestChange.NOT_COMPARABLE, None, r.gap.state) for r in current.requests
            ),
        )
    previous_truncated = (
        previous is not None and Incomplete.REQUESTS_TRUNCATED in previous.incomplete
    )
    current_truncated = Incomplete.REQUESTS_TRUNCATED in current.incomplete
    before = {r.request_id: r for r in previous.requests} if previous else {}
    after = {r.request_id: r for r in current.requests}
    kinds = {r.request_id: r.kind for r in (*before.values(), *after.values())}
    order = sorted(kinds, key=lambda request_id: (KIND_ORDER[kinds[request_id]], request_id))
    transitions = tuple(
        _transition(
            before.get(i),
            after.get(i),
            previous_truncated=previous_truncated,
            current_truncated=current_truncated,
        )
        for i in order
    )
    comparable = not any(t.change is RequestChange.NOT_COMPARABLE for t in transitions)
    return RequestComparison(
        **common,
        comparable=comparable,
        transitions=transitions,
    )
