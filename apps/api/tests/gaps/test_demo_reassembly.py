"""Regression tests for reusable rules-v4 V1-to-V2 demo reassembly."""

import json
from datetime import UTC, datetime

import pytest

from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    AcquisitionResult,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    ExtractionStatus,
    FailureDetail,
    FetchStatus,
    InvestigationRunResult,
    ResponseMetadata,
    RunStatus,
    SourcePolicyRef,
    StopReason,
)
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.gaps.contracts import (
    CandidateBasis,
    GapRule,
    GapState,
    ReferenceRole,
    RequestChange,
    RequestKind,
)
from civiscope_api.gaps.demo_reassembly import (
    DemoContribution,
    publish_initial_version,
    reassemble_version,
    validate_addressed_request,
)
from civiscope_api.gaps.rules import AddressedContribution

T1 = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 1, 14, 5, tzinfo=UTC)
T3 = datetime(2026, 12, 1, 14, 10, tzinfo=UTC)
POLICY = SourcePolicyRef(policy_id="public-link-demo", version="2")

SEED_URL = "https://report.example/climate-2024"
CONTRIB_URL = "https://series.example/era5-2024"
REDIRECT_SRC = "https://short.example/era5"
FAILED_URL = "https://paywalled.example/private-report"
CLAIM_QUOTE = (
    "All six datasets place 2024 as the warmest year on record. "
    "But not all show the temperature anomaly above 1.5°C due to differing methodologies."
)


def _request(run_id: str, seed_url: str, *, inv_id: str = "demo-inv-1") -> AcquisitionRequest:
    return AcquisitionRequest(
        run_id=run_id,
        investigation_id=inv_id,
        seed_url=seed_url,
        source_policy=POLICY,
        max_depth=0,
        budget=AcquisitionBudget(
            max_page_fetches=5,
            max_discovery_requests=0,
            max_elapsed_seconds=20,
            max_response_bytes=500_000,
        ),
    )


def _artifact_run(
    run_id: str,
    url: str,
    text: str,
    *,
    requested_url: str | None = None,
    redirect_chain: tuple[str, ...] = (),
    inv_id: str = "demo-inv-1",
    at: datetime = T1,
    title: str = "Source",
) -> InvestigationRunResult:
    req_url = requested_url or url
    artifact = example_artifact(url, text, title=title)
    artifact = artifact.model_copy(
        update={
            "provenance": artifact.provenance.model_copy(
                update={
                    "run_id": run_id,
                    "requested_url": req_url,
                    "source_policy": POLICY,
                    "connector": ConnectorKind.PUBLIC,
                    "discovery_method": DiscoveryMethod.SEED,
                    "collected_at": at,
                }
            )
        }
    )
    acquisition = AcquisitionResult(
        requested_url=req_url,
        final_url=url,
        fetch_status=FetchStatus.FETCHED,
        discovery_method=DiscoveryMethod.SEED,
        depth=0,
        connector=ConnectorKind.PUBLIC,
        source_policy=POLICY,
        response=ResponseMetadata(
            http_status=200,
            content_type="text/html; charset=utf-8",
            body_bytes=len(text.encode("utf-8")),
            redirect_chain=redirect_chain,
        ),
        extraction_status=ExtractionStatus.EXTRACTED,
        artifact_version_id=artifact.version_id,
        title=title,
        content_digest=artifact.content_digest,
        collected_at=at,
    )
    return InvestigationRunResult(
        request=_request(run_id, req_url, inv_id=inv_id),
        connector=ConnectorKind.PUBLIC,
        status=RunStatus.COMPLETE,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=at,
        finished_at=at,
        acquisitions=(acquisition,),
        artifacts=(artifact,),
        budget=BudgetConsumption(
            page_fetch_attempts=1,
            discovery_requests=0,
            retries=0,
            http_requests=1,
            bytes_received=0,
            elapsed_seconds=0,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Bounded public-link demo run.",
            ),
        ),
    )


def _failed_run(
    run_id: str,
    url: str,
    *,
    status: FetchStatus = FetchStatus.HTTP_ERROR,
    http_status: int | None = 403,
    inv_id: str = "demo-inv-1",
    at: datetime = T2,
) -> InvestigationRunResult:
    acquisition = AcquisitionResult(
        requested_url=url,
        final_url=None,
        fetch_status=status,
        discovery_method=DiscoveryMethod.SEED,
        depth=0,
        connector=ConnectorKind.PUBLIC,
        source_policy=POLICY,
        response=(
            ResponseMetadata(http_status=http_status, body_bytes=0)
            if http_status is not None
            else None
        ),
        extraction_status=ExtractionStatus.NOT_ATTEMPTED,
        failure=FailureDetail(
            stage="fetch",
            message=f"HTTP {http_status}" if http_status is not None else "Fetch failed",
        ),
        collected_at=at,
    )
    return InvestigationRunResult(
        request=_request(run_id, url, inv_id=inv_id),
        connector=ConnectorKind.PUBLIC,
        status=RunStatus.FAILED,
        stop_reason=StopReason.SEED_UNAVAILABLE,
        started_at=at,
        finished_at=at,
        acquisitions=(acquisition,),
        artifacts=(),
        budget=BudgetConsumption(
            page_fetch_attempts=1,
            discovery_requests=0,
            retries=0,
            http_requests=1,
            bytes_received=0,
            elapsed_seconds=0,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Bounded public-link demo run.",
            ),
        ),
    )


def test_v1_to_v2_reassembly_preserves_ids_immutable_v1_exact_spans_and_open_gap():
    # Include an emoji before the claim so code-point span alignment is exercised.
    seed_text = f"🌍 Climate summary\n{CLAIM_QUOTE}"
    contrib_text = (
        "The ERA5 dataset places 2024 as the warmest year on record with a global "
        "temperature anomaly of 1.60°C above the pre-industrial baseline."
    )
    v1_run = _artifact_run("run-v1", SEED_URL, seed_text, at=T1, title="Climate report")
    v1 = publish_initial_version(v1_run, now=lambda: T1)
    v1_snapshot = json.dumps(
        {
            "version_record_id": v1.version_record_id,
            "machine_version": v1.machine_version.model_dump(mode="json"),
            "evidence_requests": v1.evidence_requests.model_dump(mode="json"),
        },
        sort_keys=True,
    )

    assert v1.version_number == 1
    assert v1.machine_version is not None
    assert v1.evidence_requests is not None
    assert v1.evidence_requests.rules.version == "4"
    assert v1.evidence_requests.applied_revision == 1
    claim_v1 = next(
        req
        for req in v1.evidence_requests.requests
        if req.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    )
    claim_ref_v1 = next(
        ref for ref in claim_v1.references if ref.role is ReferenceRole.CLAIM_PASSAGE
    )
    assert seed_text[claim_ref_v1.span.start : claim_ref_v1.span.end] == CLAIM_QUOTE
    assert claim_ref_v1.quote == CLAIM_QUOTE
    assert claim_v1.candidate.state == "none"
    assert claim_v1.gap.state is GapState.OPEN

    contrib_run = _artifact_run(
        "run-contrib-1",
        CONTRIB_URL,
        contrib_text,
        requested_url=REDIRECT_SRC,
        redirect_chain=(REDIRECT_SRC, CONTRIB_URL),
        at=T2,
        title="ERA5 record",
    )
    addressed = AddressedContribution(request_id=claim_v1.request_id, submitted_url=REDIRECT_SRC)
    validate_addressed_request(addressed, v1.evidence_requests)

    v2 = reassemble_version(
        v1_run,
        (DemoContribution(run=contrib_run, addressed=(addressed,)),),
        previous_version=v1.machine_version,
        previous_requests=v1.evidence_requests,
        previous_version_record_id=v1.version_record_id,
        reassemble_run_id="run-v2",
        now=lambda: T2,
    )

    # Historical V1 must stay completely immutable.
    v1_after = json.dumps(
        {
            "version_record_id": v1.version_record_id,
            "machine_version": v1.machine_version.model_dump(mode="json"),
            "evidence_requests": v1.evidence_requests.model_dump(mode="json"),
        },
        sort_keys=True,
    )
    assert v1_after == v1_snapshot

    assert v2.version_number == 2
    assert v2.version_record_id != v1.version_record_id
    assert v2.machine_version is not None
    assert v2.machine_version.changes is not None
    assert v2.machine_version.changes.previous_version_id == v1.machine_version.machine_version_id
    assert v2.evidence_requests is not None
    assert v2.evidence_requests.rules.version == "4"
    assert v2.evidence_requests.applied_revision == 2
    assert v2.evidence_requests.version_record_id == v2.version_record_id

    # Claim request ID stays stable, candidate arrives via redirect, gap stays open.
    claim_v2 = next(
        req for req in v2.evidence_requests.requests if req.request_id == claim_v1.request_id
    )
    assert claim_v2.gap.state is GapState.OPEN
    assert claim_v2.gap.rule is GapRule.NEEDS_REVIEW
    assert claim_v2.candidate.state == "received"
    assert len(claim_v2.candidate.items) == 1
    candidate = claim_v2.candidate.items[0]
    assert candidate.basis is CandidateBasis.ADDRESSED
    assert candidate.collection == "stored"
    assert candidate.artifact_version_id == contrib_run.artifacts[0].version_id
    assert candidate.label == "series.example"

    # Exact related passage span on the newly contributed artifact.
    related = [ref for ref in claim_v2.references if ref.role is ReferenceRole.RELATED_PASSAGE]
    assert len(related) == 1
    assert related[0].artifact_version_id == contrib_run.artifacts[0].version_id
    assert contrib_text[related[0].span.start : related[0].span.end] == contrib_text

    # Transition is candidate_received while gap remains open.
    assert v2.evidence_requests.comparison is not None
    assert v2.evidence_requests.comparison.comparable is True
    transition = next(
        t
        for t in v2.evidence_requests.comparison.transitions
        if t.request_id == claim_v1.request_id
    )
    assert transition.change is RequestChange.CANDIDATE_RECEIVED
    assert transition.previous_gap is GapState.OPEN
    assert transition.current_gap is GapState.OPEN
    assert transition.new_candidates == (candidate,)


def test_failed_contribution_run_preserves_v1_evidence_and_records_not_collected_candidate():
    v1_run = _artifact_run("run-v1", SEED_URL, CLAIM_QUOTE, at=T1, title="Climate report")
    v1 = publish_initial_version(v1_run, now=lambda: T1)
    claim_v1 = next(
        req
        for req in v1.evidence_requests.requests
        if req.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    )

    failed = _failed_run("run-failed", FAILED_URL, status=FetchStatus.HTTP_ERROR, http_status=403)
    addressed = AddressedContribution(request_id=claim_v1.request_id, submitted_url=FAILED_URL)

    v2 = reassemble_version(
        v1_run,
        (DemoContribution(run=failed, addressed=(addressed,)),),
        previous_version=v1.machine_version,
        previous_requests=v1.evidence_requests,
        previous_version_record_id=v1.version_record_id,
        reassemble_run_id="run-v2-failed",
        now=lambda: T2,
    )

    assert v2.version_record_id != v1.version_record_id
    assert [a.version_id for a in v2.run.artifacts] == [a.version_id for a in v1_run.artifacts]
    assert v2.run.status is RunStatus.PARTIAL
    assert any(
        lim.code is CoverageLimitationCode.FETCH_FAILURES for lim in v2.run.coverage_limitations
    )

    claim_v2 = next(
        req for req in v2.evidence_requests.requests if req.request_id == claim_v1.request_id
    )
    assert claim_v2.gap.state is GapState.OPEN
    assert claim_v2.candidate.state == "received"
    assert len(claim_v2.candidate.items) == 1
    candidate = claim_v2.candidate.items[0]
    assert candidate.basis is CandidateBasis.ADDRESSED
    assert candidate.collection == "not_collected"
    assert candidate.artifact_version_id is None
    assert candidate.label is None

    # Failed contribution for an unobserved URL must not leak the submitted URL on document targets.
    inaccessible = [
        req
        for req in v2.evidence_requests.requests
        if req.kind is RequestKind.INACCESSIBLE_DOCUMENT
    ]
    assert inaccessible and all(req.target.url is None for req in inaccessible)

    transition = next(
        t
        for t in v2.evidence_requests.comparison.transitions
        if t.request_id == claim_v1.request_id
    )
    assert transition.change is RequestChange.CANDIDATE_RECEIVED
    assert transition.previous_gap is GapState.OPEN
    assert transition.current_gap is GapState.OPEN


def test_failed_contribution_without_run_object_still_produces_distinct_v2_and_not_collected():
    v1_run = _artifact_run("run-v1", SEED_URL, CLAIM_QUOTE, at=T1, title="Climate report")
    v1 = publish_initial_version(v1_run, now=lambda: T1)
    claim_v1 = next(
        req
        for req in v1.evidence_requests.requests
        if req.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    )

    addressed = AddressedContribution(request_id=claim_v1.request_id, submitted_url=FAILED_URL)
    v2 = reassemble_version(
        v1_run,
        (DemoContribution(run=None, outcome="failed", addressed=(addressed,)),),
        previous_version=v1.machine_version,
        previous_requests=v1.evidence_requests,
        previous_version_record_id=v1.version_record_id,
        reassemble_run_id="run-v2-none",
        now=lambda: T2,
    )

    assert v2.version_record_id != v1.version_record_id
    assert [a.version_id for a in v2.run.artifacts] == [a.version_id for a in v1_run.artifacts]
    assert v2.run.status is RunStatus.PARTIAL
    assert any(
        lim.code is CoverageLimitationCode.FETCH_FAILURES for lim in v2.run.coverage_limitations
    )
    claim_v2 = next(
        req for req in v2.evidence_requests.requests if req.request_id == claim_v1.request_id
    )
    assert claim_v2.candidate.state == "received"
    assert claim_v2.candidate.items[0].collection == "not_collected"
    assert claim_v2.candidate.items[0].artifact_version_id is None
    assert claim_v2.gap.state is GapState.OPEN


def test_multi_version_carryover_and_validation_errors():
    v1_run = _artifact_run("run-v1", SEED_URL, CLAIM_QUOTE, at=T1, title="Climate report")
    v1 = publish_initial_version(v1_run, now=lambda: T1)
    claim_v1 = next(
        req
        for req in v1.evidence_requests.requests
        if req.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    )

    with pytest.raises(ValueError, match="not found in the previous publication"):
        validate_addressed_request(
            AddressedContribution(request_id="erq_missing", submitted_url=CONTRIB_URL),
            v1.evidence_requests,
        )

    other_inv_run = _artifact_run(
        "run-other", CONTRIB_URL, "Other investigation text.", inv_id="demo-inv-other", at=T2
    )
    with pytest.raises(ValueError, match="belongs to investigation"):
        reassemble_version(v1_run, (DemoContribution(run=other_inv_run),))

    # V2 fails, then V3 succeeds: both addressed candidates stay recorded in V3.
    failed = _failed_run("run-failed", FAILED_URL, at=T2)
    addr_fail = AddressedContribution(request_id=claim_v1.request_id, submitted_url=FAILED_URL)
    v2 = reassemble_version(
        v1_run,
        (DemoContribution(run=failed, addressed=(addr_fail,)),),
        previous_version=v1.machine_version,
        previous_requests=v1.evidence_requests,
        previous_version_record_id=v1.version_record_id,
        reassemble_run_id="run-v2",
        now=lambda: T2,
    )

    contrib_run = _artifact_run(
        "run-ok",
        CONTRIB_URL,
        "ERA5 confirms 2024 was the warmest year on record at 1.60°C above baseline.",
        at=T3,
    )
    addr_ok = AddressedContribution(request_id=claim_v1.request_id, submitted_url=CONTRIB_URL)
    v3 = reassemble_version(
        v1_run,
        (
            DemoContribution(run=failed, addressed=(addr_fail,)),
            DemoContribution(run=contrib_run, addressed=(addr_ok,)),
        ),
        previous_version=v2.machine_version,
        previous_requests=v2.evidence_requests,
        previous_version_record_id=v2.version_record_id,
        reassemble_run_id="run-v3",
        now=lambda: T3,
    )

    assert len({v1.version_record_id, v2.version_record_id, v3.version_record_id}) == 3
    assert v3.version_number == 3
    assert v3.machine_version.changes is not None
    assert v3.machine_version.changes.previous_version_id == v2.machine_version.machine_version_id
    claim_v3 = next(
        req for req in v3.evidence_requests.requests if req.request_id == claim_v1.request_id
    )
    collections = {item.collection for item in claim_v3.candidate.items}
    assert collections == {"not_collected", "stored"}
    assert claim_v3.gap.state is GapState.OPEN
