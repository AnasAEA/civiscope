"""Join comparisons to the evidence requests from one published investigation."""

from collections.abc import Mapping

from civiscope_api.claim_comparison import (
    ClaimComparisons,
    ComparisonClaim,
    EvidenceCandidate,
    compare_claim,
)
from civiscope_api.contracts import ArtifactVersion, EvidenceSpan


def _reference_span(reference: dict, artifacts: Mapping[str, ArtifactVersion]) -> EvidenceSpan:
    ref = reference["span"]
    artifact = artifacts.get(reference["artifact_version_id"])
    if artifact is None or ref is None:
        raise ValueError("a claim comparison reference needs a stored artifact and span")
    span = artifact.span(ref["start"], ref["end"])
    if reference.get("quote") is not None and reference["quote"] != span.quote:
        raise ValueError("request quote does not match stored text")
    return span


def compare_requests(
    response: dict,
    *,
    version_record_id: str,
    machine_version_id: str,
    artifacts: Mapping[str, ArtifactVersion],
) -> ClaimComparisons:
    """Use the request IDs and exact references emitted by the request rules for this version."""
    if (
        response.get("contract") != "evidence-request-1"
        or response.get("version_record_id") != version_record_id
        or response.get("machine_version_id") != machine_version_id
    ):
        raise ValueError("evidence requests must come from the same publication")
    results = []
    for request in response["requests"]:
        if request["kind"] != "claim_primary_evidence":
            continue
        refs = request["references"]
        claim_refs = [ref for ref in refs if ref["role"] == "claim_passage"]
        if len(claim_refs) != 1 or claim_refs[0].get("quote") is None:
            raise ValueError("a claim request must contain one exact claim quote")
        span = _reference_span(claim_refs[0], artifacts)
        claim = ComparisonClaim(
            claim_id=request["request_id"],
            request_id=request["request_id"],
            text=span.quote,
            span=span,
        )
        candidates = [
            EvidenceCandidate(
                span=_reference_span(ref, artifacts), repeated_claim=ref["role"] == "repeated_claim"
            )
            for ref in refs
            if ref["role"] in ("related_passage", "repeated_claim")
        ]
        results.append(compare_claim(claim, candidates, artifacts))
    return ClaimComparisons(version_record_id=version_record_id, comparisons=tuple(results))
