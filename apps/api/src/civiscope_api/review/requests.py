"""Authorized, publication-scoped evidence-request reads over civiscope_api.gaps.store."""

from uuid import UUID

from civiscope_api import checkpoint_store
from civiscope_api.contracts import InvestigationRunResult, MachineInvestigationVersion
from civiscope_api.gaps.contracts import EvidenceRequestSet, RequestComparison, Unavailable
from civiscope_api.gaps.rules import unavailable
from civiscope_api.gaps.store import read_request_changes, read_requests
from civiscope_api.review.store import ReviewError, authorize_scope
from civiscope_api.settings import Settings


class EvidenceRequestsResponse(EvidenceRequestSet):
    """evidence-request-1 set for one immutable publication, plus its transition from parent."""

    comparison: RequestComparison | None = None


def _references_within_publication(
    result: EvidenceRequestSet,
    version: MachineInvestigationVersion,
    run: InvestigationRunResult,
) -> bool:
    manifest_ids = {ref.version_id for ref in version.artifacts}
    run_artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    codes = {limitation.code for limitation in version.coverage_limitations}
    for req in result.requests:
        if not set(req.limitation_codes) <= codes:
            return False
        for ref in req.references:
            if ref.artifact_version_id not in manifest_ids:
                return False
            if ref.span is not None:
                artifact = run_artifacts.get(ref.artifact_version_id)
                if artifact is None or not 0 <= ref.span.start < ref.span.end <= len(artifact.text):
                    return False
        for item in req.candidate.items:
            if (
                item.artifact_version_id is not None
                and item.artifact_version_id not in manifest_ids
            ):
                return False
    return bool(manifest_ids)


def read_evidence_requests(
    settings: Settings,
    token: str,
    investigation_id: UUID,
    version_record_id: UUID,
) -> EvidenceRequestsResponse:
    """Return the version-bound evidence requests for one immutable publication."""
    with checkpoint_store.connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        current = read_requests(conn, investigation_id, version_record_id)
        if current is None:
            raise ReviewError(404, "Resource not found")

        if current.state == "available":
            row = conn.execute(
                """SELECT m.version, j.result
                   FROM machine_versions m
                   JOIN investigation_jobs j
                     ON j.id = m.job_id AND j.investigation_id = m.investigation_id
                   WHERE m.investigation_id = %s AND m.version_record_id = %s""",
                (investigation_id, version_record_id),
            ).fetchone()
            if row is None or row["result"] is None:
                current = unavailable(
                    str(investigation_id),
                    Unavailable.PROVENANCE_MISSING,
                    machine_version_id=current.machine_version_id,
                    version_record_id=str(version_record_id),
                )
            else:
                version = MachineInvestigationVersion.model_validate(row["version"])
                run = InvestigationRunResult.model_validate(row["result"])
                if not _references_within_publication(current, version, run):
                    current = unavailable(
                        str(investigation_id),
                        Unavailable.PROVENANCE_MISMATCH,
                        machine_version_id=current.machine_version_id,
                        version_record_id=str(version_record_id),
                    )

        comparison = read_request_changes(conn, investigation_id, version_record_id)
        if current.state == "unavailable" and comparison is not None and comparison.comparable:
            comparison = comparison.model_copy(update={"comparable": False, "transitions": ()})

        return EvidenceRequestsResponse(
            **current.model_dump(),
            comparison=comparison,
        )
