"""Union assembly (#38, decision A): one investigation version from all its contributions.

Pure functions, no database. The store freezes which contributions a reassemble job includes
(its manifest); the worker loads their stored runs and calls ``union_run``. The result is an
ordinary ``InvestigationRunResult``, so the existing analysis and ``assemble_investigation`` build
the version exactly as for a single run.

Rules (approved by Anas on 18 November):

* Deterministic: contributions in manifest order (oldest first), each run's artifacts in run
  order. Same inputs, same union, same ``machine_version_id``.
* An artifact version supplied by several contributions appears once. The manifest keeps every
  supplying contribution and its attribution; this module only sees the evidence.
* Observed relationships (hyperlinks, identical passages) are recomputed across the whole union,
  so a link from a contributed page to a page collected earlier is observed.
* Every run's coverage limitations are kept. A failed, blocked or unfinished contribution adds an
  explicit limitation and makes the union partial: an incomplete collection is never "complete".
* Failed contributions never erase evidence collected by others.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from civiscope_api.acquisition.collector import observed_relationships
from civiscope_api.contracts import (
    AcquisitionRequest,
    AnalysisResult,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    InvestigationRunResult,
    RunStatus,
    StopReason,
)
from civiscope_api.investigation.orchestration import BASE_ANALYSIS_LIMITATION, RetrievalProvider
from civiscope_api.investigation.pipeline import _safe_method

ANCHOR_MISSING_LIMITATION = (
    "The investigation's original page could not be collected, so no related material is "
    "suggested: suggestions are always ranked against that page."
)
BLOCKED_REASONS = (StopReason.SEED_NOT_PERMITTED, StopReason.UNKNOWN_SOURCE_POLICY)


@dataclass(frozen=True)
class ContributionInput:
    """One included contribution: its terminal outcome and, if it stored one, its run."""

    contribution_id: str
    job_id: str
    outcome: str  # the contribution job's status: succeeded, partial, blocked or failed
    run: InvestigationRunResult | None


def _uncollected(inputs: Sequence[ContributionInput]) -> list[CoverageLimitation]:
    missing = [i for i in inputs if i.run is None or not i.run.artifacts]
    if not missing:
        return []
    return [
        CoverageLimitation(
            code=CoverageLimitationCode.FETCH_FAILURES,
            detail=f"{len(missing)} contribution(s) could not be collected, so their pages are "
            "not included. A failed collection does not show that a page does not exist.",
        )
    ]


def _status(
    inputs: Sequence[ContributionInput], has_artifacts: bool
) -> tuple[RunStatus, StopReason]:
    runs = [i.run for i in inputs if i.run is not None]
    if not has_artifacts:
        if runs and len(runs) == len(inputs) and all(r.status is RunStatus.BLOCKED for r in runs):
            return RunStatus.BLOCKED, runs[0].stop_reason
        reasons = [r.stop_reason for r in runs if r.stop_reason not in BLOCKED_REASONS]
        return RunStatus.FAILED, reasons[0] if reasons else StopReason.SEED_UNAVAILABLE
    if all(i.run is not None and i.run.status is RunStatus.COMPLETE for i in inputs):
        return RunStatus.COMPLETE, StopReason.FRONTIER_EXHAUSTED
    # Partial: the stop reason of the oldest contribution that collected something.
    return RunStatus.PARTIAL, next(r.stop_reason for r in runs if r.artifacts)


def union_run(
    request: AcquisitionRequest,
    inputs: Sequence[ContributionInput],
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> InvestigationRunResult:
    """All the evidence of an investigation as one run, identified by the reassemble job's request.

    ``inputs`` are in manifest order. Each run must belong to the request's investigation.
    """
    if not inputs:
        raise ValueError("a union needs at least one contribution")
    runs = [i.run for i in inputs if i.run is not None]
    for run in runs:
        if run.request.investigation_id != request.investigation_id:
            raise ValueError("a contribution run belongs to another investigation")
    artifacts = {}
    for run in runs:
        for artifact in run.artifacts:
            artifacts.setdefault(artifact.version_id, artifact)
    passage_structure = {}
    for run in runs:
        for entry in run.passage_structure:
            selected = artifacts.get(entry.version_id)
            if selected is None or entry.content_digest != selected.content_digest:
                continue
            if len(entry.passages) != len(selected.passages):
                continue
            key = (entry.version_id, entry.content_digest, entry.meta_version)
            passage_structure.setdefault(key, entry)
    document_metadata = {}
    for run in runs:
        for entry in run.document_metadata:
            selected = artifacts.get(entry.version_id)
            if selected is not None and entry.content_digest == selected.content_digest:
                document_metadata.setdefault((entry.version_id, entry.meta_version), entry)
    acquisitions = tuple(a for run in runs for a in run.acquisitions)
    limitations: dict[tuple[str, str], CoverageLimitation] = {}
    collected = (c for run in runs for c in run.coverage_limitations)
    for limitation in (*collected, *_uncollected(inputs)):
        limitations.setdefault((limitation.code.value, limitation.detail), limitation)
    status, stop_reason = _status(inputs, bool(artifacts))
    started = min((run.started_at for run in runs), default=None) or now()
    finished = max((run.finished_at for run in runs), default=started)
    return InvestigationRunResult(
        request=request,
        connector=runs[0].connector if runs else ConnectorKind.FIXTURE,
        status=status,
        stop_reason=stop_reason,
        started_at=started,
        finished_at=max(finished, started),
        acquisitions=acquisitions,
        artifacts=tuple(artifacts.values()),
        passage_structure=tuple(passage_structure.values()),
        document_metadata=tuple(document_metadata.values()),
        # Per-run discovery traces stay on each contribution's own receipt.
        discovery_trace=(),
        relationships=tuple(observed_relationships(acquisitions, artifacts)),
        budget=BudgetConsumption(
            page_fetch_attempts=sum(r.budget.page_fetch_attempts for r in runs),
            discovery_requests=sum(r.budget.discovery_requests for r in runs),
            retries=sum(r.budget.retries for r in runs),
            robots_requests=sum(r.budget.robots_requests for r in runs),
            http_requests=sum(r.budget.http_requests for r in runs),
            bytes_received=sum(r.budget.bytes_received for r in runs),
            elapsed_seconds=round(sum(r.budget.elapsed_seconds for r in runs), 3),
        ),
        coverage_limitations=tuple(limitations.values()),
    )


def unanchored_analysis(
    union: InvestigationRunResult, provider: RetrievalProvider
) -> AnalysisResult:
    """Observed relationships only, saying why: without the original page there is no anchor."""
    return AnalysisResult(
        method=_safe_method(provider),
        analysed_version_ids=tuple(artifact.version_id for artifact in union.artifacts),
        limitations=(BASE_ANALYSIS_LIMITATION, ANCHOR_MISSING_LIMITATION),
    )
