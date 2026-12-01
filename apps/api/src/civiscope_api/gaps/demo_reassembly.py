"""Reusable rules-v4 initial publication and V1-to-V2 reassembly for isolated demo runs.

Pure functions over typed contracts: no database, network, or Docker dependency. Built so the
isolated public-web runner can assemble V1 and reassembled V2+ publications while keeping stable
request IDs, immutable historical versions, addressed candidate associations, exact spans, and
honest failed-contribution accounting.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    InvestigationRunResult,
    MachineInvestigationVersion,
    RunStatus,
)
from civiscope_api.gaps import contracts as gap_contracts
from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import EvidenceRequestSet
from civiscope_api.gaps.rules import AddressedContribution, Publication, derive_requests
from civiscope_api.investigation.orchestration import RetrievalProvider, assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import SeedAnchoredBM25, with_anchor
from civiscope_api.reassembly import ContributionInput, unanchored_analysis, union_run
from civiscope_api.review.requests import EvidenceRequestsResponse, _references_within_publication

_DEMO_RECORD_NAMESPACE = "civiscope-public-link-demo"


@dataclass(frozen=True, slots=True)
class DemoContribution:
    """One citizen contribution to include when reassembling a version.

    ``run`` may be None when collection failed before producing a format-1 result; the union still
    records the failed contribution, preserves earlier evidence, and attaches any addressed
    candidate as ``not_collected``.
    """

    run: InvestigationRunResult | None
    addressed: tuple[AddressedContribution, ...] = ()
    outcome: str | None = None
    contribution_id: str | None = None
    job_id: str | None = None


@dataclass(frozen=True, slots=True)
class AssembledPublication:
    """One immutable assembled version and its rules-v4 evidence requests."""

    version_number: int
    version_record_id: str | None
    run: InvestigationRunResult
    machine_version: MachineInvestigationVersion | None
    evidence_requests: EvidenceRequestsResponse | None


def _norm(url: str) -> str:
    return normalize_url(url) or url


def _anchor_version_id(run: InvestigationRunResult) -> str | None:
    """Find the stored artifact for the investigation's own seed URL, including redirects."""
    seed = _norm(run.request.seed_url)
    artifact_ids = {artifact.version_id for artifact in run.artifacts}
    for artifact in run.artifacts:
        if _norm(artifact.source_url) == seed:
            return artifact.version_id
    for acquisition in run.acquisitions:
        if acquisition.artifact_version_id not in artifact_ids:
            continue
        redirects = acquisition.response.redirect_chain if acquisition.response else ()
        urls = (acquisition.requested_url, acquisition.final_url, *redirects)
        if any(url and _norm(url) == seed for url in urls):
            return acquisition.artifact_version_id
    return None


def _require_rules_v4() -> None:
    if getattr(getattr(gap_contracts, "CLAIM_RULES", None), "version", None) != "4":
        raise ValueError("demo publication assembly requires claim rules v4")


def _record_id_for(
    *,
    investigation_id: str,
    machine_version_id: str,
    version_number: int,
    addressed: Sequence[AddressedContribution],
    previous_version_record_id: str | None,
    included_run_count: int,
) -> str:
    # Keep V1's existing deterministic ID format when there are no addressed contributions so
    # existing replay fixtures keep identical record IDs.
    if version_number == 1 and not addressed and previous_version_record_id is None:
        return str(uuid5(NAMESPACE_URL, f"{_DEMO_RECORD_NAMESPACE}:{machine_version_id}"))
    addressed_key = "|".join(f"{item.request_id}={_norm(item.submitted_url)}" for item in addressed)
    seed = (
        f"{_DEMO_RECORD_NAMESPACE}:{investigation_id}:{machine_version_id}:"
        f"v{version_number}:prev={previous_version_record_id or ''}:runs={included_run_count}:"
        f"addr={addressed_key}"
    )
    return str(uuid5(NAMESPACE_URL, seed))


def _verify_spans_and_provenance(
    run: InvestigationRunResult,
    version: MachineInvestigationVersion,
    requests: EvidenceRequestSet,
) -> None:
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    for relationship in version.relationships:
        if not all(
            span.artifact_version_id in artifacts
            and artifacts[span.artifact_version_id].supports(span)
            for span in relationship.supporting_spans
        ):
            raise ValueError("analysis produced an invalid relationship evidence span")
    if requests.state != "available":
        raise ValueError(
            "evidence requests unavailable for assembled publication: "
            f"{requests.unavailable_reason}"
        )
    if not _references_within_publication(requests, version, run):
        raise ValueError("evidence request spans or quotes do not match the stored publication")


def validate_addressed_request(
    addressed: AddressedContribution,
    previous_requests: EvidenceRequestSet | None,
) -> None:
    """Ensure an addressed contribution names a non-empty URL and a known request ID."""
    if not addressed.request_id.strip():
        raise ValueError("addressed contribution requires a non-empty request_id")
    if not addressed.submitted_url.strip():
        raise ValueError("addressed contribution requires a non-empty submitted_url")
    if previous_requests is not None:
        known_ids = {item.request_id for item in previous_requests.requests}
        if addressed.request_id not in known_ids:
            raise ValueError(
                f"addressed request_id {addressed.request_id!r} was not found in the previous "
                "publication"
            )


def _assemble_version(
    run: InvestigationRunResult,
    *,
    included_runs: tuple[InvestigationRunResult, ...],
    addressed: tuple[AddressedContribution, ...],
    previous_version: MachineInvestigationVersion | None,
    previous_requests: EvidenceRequestSet | None,
    previous_version_record_id: str | None,
    version_number: int,
    retrieval: RetrievalProvider | None,
    now: Callable[[], datetime] | None,
    explicit_record_id: str | None = None,
) -> AssembledPublication:
    if not run.artifacts:
        return AssembledPublication(
            version_number=version_number,
            version_record_id=None,
            run=run,
            machine_version=None,
            evidence_requests=None,
        )

    _require_rules_v4()
    provider = retrieval or SeedAnchoredBM25()
    anchor_id = _anchor_version_id(run)
    if anchor_id is not None:
        analysis = analyze(run, with_anchor(provider, anchor_id))
    else:
        analysis = unanchored_analysis(run, provider)

    assemble_kwargs: dict[str, object] = {"previous": previous_version}
    if now is not None:
        assemble_kwargs["now"] = now
    version = assemble_investigation(run, analysis, **assemble_kwargs)

    record_id = explicit_record_id or _record_id_for(
        investigation_id=version.investigation_id,
        machine_version_id=version.machine_version_id,
        version_number=version_number,
        addressed=addressed,
        previous_version_record_id=previous_version_record_id,
        included_run_count=len(included_runs),
    )
    if previous_version_record_id is not None and record_id == previous_version_record_id:
        raise ValueError("reassembled publication must have a distinct version_record_id")

    request_set = derive_requests(
        Publication(
            version,
            run,
            included_runs,
            addressed=addressed,
            version_record_id=record_id,
        ),
        include_claims=True,
    )
    _verify_spans_and_provenance(run, version, request_set)

    response = EvidenceRequestsResponse(
        **request_set.model_dump(),
        applied_revision=version_number,
        comparison=compare_request_status(previous_requests, request_set),
    )
    return AssembledPublication(
        version_number=version_number,
        version_record_id=record_id,
        run=run,
        machine_version=version,
        evidence_requests=response,
    )


def publish_initial_version(
    run: InvestigationRunResult,
    *,
    included_runs: tuple[InvestigationRunResult, ...] | None = None,
    retrieval: RetrievalProvider | None = None,
    now: Callable[[], datetime] | None = None,
    version_record_id: str | None = None,
) -> AssembledPublication:
    """Assemble V1 from an initial capture and derive its rules-v4 evidence requests."""
    return _assemble_version(
        run,
        included_runs=(run,) if included_runs is None else included_runs,
        addressed=(),
        previous_version=None,
        previous_requests=None,
        previous_version_record_id=None,
        version_number=1,
        retrieval=retrieval,
        now=now,
        explicit_record_id=version_record_id,
    )


def _outcome_for(run: InvestigationRunResult | None, explicit: str | None) -> str:
    if explicit:
        return explicit
    if run is None:
        return "failed"
    return "succeeded" if run.status is RunStatus.COMPLETE else run.status.value


def reassemble_version(
    initial_run: InvestigationRunResult,
    contributions: Sequence[DemoContribution],
    *,
    addressed: Sequence[AddressedContribution] = (),
    previous_version: MachineInvestigationVersion | None = None,
    previous_requests: EvidenceRequestSet | None = None,
    previous_version_record_id: str | None = None,
    version_number: int | None = None,
    reassemble_run_id: str | None = None,
    retrieval: RetrievalProvider | None = None,
    now: Callable[[], datetime] | None = None,
) -> AssembledPublication:
    """Reassemble V2+ from the initial capture plus contributions in manifest order.

    Never mutates ``initial_run``, ``contributions``, ``previous_version``, or
    ``previous_requests``. Failed contributions (either a run with zero artifacts or ``run=None``)
    preserve all earlier artifacts, mark the union partial with ``FETCH_FAILURES``, and record
    addressed candidates as ``not_collected`` while keeping the gap open.
    """
    if not contributions and not addressed:
        raise ValueError("reassemble_version requires at least one contribution or addressed item")

    revision = version_number if version_number is not None else len(contributions) + 1
    if revision < 2:
        raise ValueError(f"reassembled version_number must be at least 2, got {revision}")

    base = initial_run.request
    inputs: list[ContributionInput] = [
        ContributionInput(
            contribution_id="report",
            job_id=initial_run.run_id,
            outcome=_outcome_for(initial_run, None),
            run=initial_run,
        )
    ]
    included_runs: list[InvestigationRunResult] = [initial_run]
    all_addressed: list[AddressedContribution] = []

    for index, item in enumerate(contributions, start=1):
        if item.run is not None:
            if item.run.request.investigation_id != base.investigation_id:
                raise ValueError(
                    "contribution run belongs to investigation "
                    f"{item.run.request.investigation_id!r}, expected {base.investigation_id!r}"
                )
            included_runs.append(item.run)
        inputs.append(
            ContributionInput(
                contribution_id=item.contribution_id or f"demo-contribution-{index}",
                job_id=item.job_id
                or (item.run.run_id if item.run is not None else f"failed-{index}"),
                outcome=_outcome_for(item.run, item.outcome),
                run=item.run,
            )
        )
        all_addressed.extend(item.addressed)

    all_addressed.extend(addressed)
    deduped_addressed: list[AddressedContribution] = []
    seen_addressed: set[tuple[str, str]] = set()
    for entry in all_addressed:
        validate_addressed_request(entry, None)
        key = (entry.request_id, _norm(entry.submitted_url))
        if key not in seen_addressed:
            seen_addressed.add(key)
            deduped_addressed.append(entry)

    union_request = base.model_copy(update={"run_id": reassemble_run_id or f"run-{uuid4().hex}"})
    union = union_run(union_request, tuple(inputs))
    prev_record_id = previous_version_record_id or (
        previous_requests.version_record_id if previous_requests is not None else None
    )
    return _assemble_version(
        union,
        included_runs=tuple(included_runs),
        addressed=tuple(deduped_addressed),
        previous_version=previous_version,
        previous_requests=previous_requests,
        previous_version_record_id=prev_record_id,
        version_number=revision,
        retrieval=retrieval,
        now=now,
    )
