"""Opt-in comparison of one claim against selected, stored evidence spans."""

import re
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.claim_comparison.rules import (
    Difference,
    Reading,
    compare_readings,
    normalized,
    read_claim,
    read_evidence,
)
from civiscope_api.claim_comparison.statements import Statement, compare_passage, read_statement
from civiscope_api.contracts import ArtifactVersion, EvidenceSpan, MethodRef
from civiscope_api.contracts.common import ContractModel, Identifier, ShortText

Status = Literal["supports", "contradicts", "abstains"]
Relationship = Literal["supports", "contradicts", "insufficient", "repeated"]
METHOD = MethodRef(name="civiscope-bounded-claim-comparison", version="2")
MAX_CANDIDATES = 32


class ComparisonClaim(ContractModel):
    claim_id: Identifier
    text: Annotated[str, StringConstraints(min_length=1, max_length=600)]
    request_id: Identifier | None = None
    span: EvidenceSpan | None = None

    @model_validator(mode="after")
    def _check_quote(self) -> Self:
        if not self.text.strip():
            raise ValueError("claim text must contain an assertion")
        if self.span is not None and self.span.quote != self.text:
            raise ValueError("claim text must equal the stored quote")
        if self.request_id is not None and self.span is None:
            raise ValueError("a request-bound claim needs its exact stored span")
        return self


class EvidenceCandidate(ContractModel):
    span: EvidenceSpan
    repeated_claim: bool = False


class EvidenceComparison(ContractModel):
    relationship: Relationship
    reason: Identifier
    detail: ShortText
    span: EvidenceSpan
    uncertainty: ShortText | None = None
    source_independence: Literal["unknown", "shared_wording", "same_story", "reported_claim"] = (
        "unknown"
    )


class ClaimComparison(ContractModel):
    claim: ComparisonClaim
    status: Status
    reason: Identifier
    evidence: tuple[EvidenceComparison, ...]


class ClaimComparisons(ContractModel):
    contract: Literal["claim-comparison-1"] = "claim-comparison-1"
    version_record_id: Identifier
    method: MethodRef = METHOD
    comparisons: tuple[ClaimComparison, ...] = Field(max_length=32)


def _artifact_for(span: EvidenceSpan, artifacts: Mapping[str, ArtifactVersion]) -> ArtifactVersion:
    artifact = artifacts.get(span.artifact_version_id)
    if artifact is None or not artifact.supports(span):
        raise ValueError(f"span does not match stored artifact {span.artifact_version_id}")
    return artifact


def _difference(
    claim: Reading | Statement | None, artifact: ArtifactVersion, quote: str
) -> Difference:
    if isinstance(claim, Statement):
        return compare_passage(claim, quote)
    if claim is None:
        return Difference("insufficient", "unsupported_claim", "The claim is outside these rules.")
    text = normalized(quote)
    if claim.metric == "dataset_threshold" and (
        urlsplit(artifact.source_url).hostname != "public.wmo.int"
        and not re.search(r"\bwmo\b|world meteorological organization", text)
    ):
        return Difference("insufficient", "scope_mismatch", "The WMO dataset group is absent.")
    if reading := read_evidence(text, claim.metric):
        return compare_readings(claim, reading)
    if claim.metric == "dataset_threshold":
        if "long-term" in text or "longer period" in text:
            return Difference(
                "insufficient",
                "period_mismatch",
                "The passage addresses a longer-term temperature target.",
            )
        if "consolidated" in text:
            return Difference(
                "insufficient",
                "scope_mismatch",
                "A consolidated estimate does not give each dataset's result.",
            )
    if claim.metric == "orbit_change" and ("benchmark" in text or "minimum" in text):
        return Difference(
            "insufficient", "scope_mismatch", "The passage gives a success benchmark."
        )
    return Difference(
        "insufficient",
        "claim_not_addressed",
        "The passage does not give the claimed measurement or event.",
    )


def _summary(evidence: Sequence[EvidenceComparison]) -> tuple[Status, str]:
    relationships = {item.relationship for item in evidence}
    if {"supports", "contradicts"} <= relationships or any(
        item.reason == "conflicting_evidence" for item in evidence
    ):
        return "abstains", "conflicting_evidence"
    if "contradicts" in relationships:
        return "contradicts", "matching_scope_with_difference"
    if "supports" in relationships:
        return "supports", "matching_scope_and_assertion"
    if relationships == {"repeated"}:
        return "abstains", "repeated_wording_only"
    return "abstains", "insufficient_evidence" if evidence else "no_evidence"


def compare_claim(
    claim: ComparisonClaim,
    candidates: Sequence[EvidenceCandidate],
    artifacts: Mapping[str, ArtifactVersion],
) -> ClaimComparison:
    """The caller supplies candidate passages in reading order from one stored publication."""
    if len(candidates) > MAX_CANDIDATES:
        raise ValueError(f"claim comparison accepts at most {MAX_CANDIDATES} candidate passages")
    reported_artifact = _artifact_for(claim.span, artifacts) if claim.span is not None else None
    repeated_spans = {candidate.span for candidate in candidates if candidate.repeated_claim}
    reading = read_claim(claim.text) or read_statement(claim.text)
    claim_key = re.escape(normalized(claim.text).rstrip("."))
    repeat_pattern = re.compile(rf"(?<!\w){claim_key}(?!\w)")
    evidence: list[EvidenceComparison] = []
    seen_text: set[str] = set()
    seen_spans: set[tuple[str, int, int]] = set()
    for candidate in candidates:
        span = candidate.span
        artifact = _artifact_for(span, artifacts)
        location = (span.artifact_version_id, span.start, span.end)
        if location in seen_spans:
            continue
        seen_spans.add(location)
        key = normalized(span.quote)
        if reported_artifact is not None and artifact.artifact_id == reported_artifact.artifact_id:
            continue
        if span in repeated_spans or (reported_artifact is not None and repeat_pattern.search(key)):
            reason = "repeated_claim"
        elif key in seen_text:
            reason = "repeated_passage"
        else:
            reason = None
        if reason:
            evidence.append(
                EvidenceComparison(
                    relationship="repeated",
                    reason=reason,
                    detail="This wording repeats the claim or another passage.",
                    span=span,
                    source_independence="shared_wording",
                )
            )
            continue
        seen_text.add(key)
        result = _difference(reading, artifact, span.quote)
        evidence.append(
            EvidenceComparison(
                relationship=result.relationship,
                reason=result.reason,
                detail=result.detail,
                span=span,
                uncertainty=result.uncertainty,
            )
        )
    status, reason = _summary(evidence)
    return ClaimComparison(claim=claim, status=status, reason=reason, evidence=tuple(evidence))
