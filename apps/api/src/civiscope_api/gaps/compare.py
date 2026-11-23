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
    RequestChange,
    RequestComparison,
    RequestTransition,
)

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


def _transition(
    previous: EvidenceRequest | None, current: EvidenceRequest | None
) -> RequestTransition:
    request = current or previous
    assert request is not None
    if previous is None:
        return _make(request, RequestChange.OPENED, None, current.gap.state)
    if current is None:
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


def _make(request, change, before, after, new_candidates=()) -> RequestTransition:
    if change is RequestChange.CANDIDATE_RECEIVED:
        detail = (
            f"Candidate evidence was received. The gap is still {after.value}: receiving a "
            "source does not resolve it."
        )
    elif change is RequestChange.STATE_CHANGED:
        detail = f"The gap changed from {before.value} to {after.value}."
    else:
        detail = DETAILS[change]
    return RequestTransition(
        request_id=request.request_id,
        kind=request.kind,
        change=change,
        previous_gap=before,
        current_gap=after,
        new_candidates=new_candidates,
        detail=detail,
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
    before = {r.request_id: r for r in previous.requests} if previous else {}
    after = {r.request_id: r for r in current.requests}
    kinds = {r.request_id: r.kind for r in (*before.values(), *after.values())}
    order = sorted(kinds, key=lambda request_id: (KIND_ORDER[kinds[request_id]], request_id))
    return RequestComparison(
        **common,
        comparable=True,
        transitions=tuple(_transition(before.get(i), after.get(i)) for i in order),
    )
