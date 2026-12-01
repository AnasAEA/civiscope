"""Authorized, publication-scoped and current-applied evidence-request reads."""

from uuid import UUID

from pydantic import ValidationError

from civiscope_api import checkpoint_store
from civiscope_api.contracts import InvestigationRunResult, MachineInvestigationVersion
from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import EvidenceRequestSet, RequestComparison, Unavailable
from civiscope_api.gaps.rules import unavailable
from civiscope_api.gaps.store import (
    read_current_requests,
    read_requests,
)
from civiscope_api.review.store import Credential, ReviewError, authorize_scope
from civiscope_api.settings import Settings


class EvidenceRequestsResponse(EvidenceRequestSet):
    """evidence-request-1 set plus its transition from the previous publication."""

    applied_revision: int | None = None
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
                if (
                    ref.quote is not None
                    and artifact.text[ref.span.start : ref.span.end] != ref.quote
                ):
                    return False
        for item in req.candidate.items:
            if (
                item.artifact_version_id is not None
                and item.artifact_version_id not in manifest_ids
            ):
                return False
    return bool(manifest_ids)


def _validate_against_job(
    conn,
    investigation_id: UUID,
    version_record_id: UUID,
    job_id: UUID,
    current: EvidenceRequestSet,
) -> EvidenceRequestSet:
    if current.state != "available":
        return current
    row = conn.execute(
        """SELECT m.version, j.result
           FROM machine_versions m
           JOIN investigation_jobs j
             ON j.id = %s AND j.investigation_id = m.investigation_id
           WHERE m.investigation_id = %s AND m.version_record_id = %s""",
        (job_id, investigation_id, version_record_id),
    ).fetchone()
    if row is None or row["result"] is None:
        return unavailable(
            str(investigation_id),
            Unavailable.PROVENANCE_MISSING,
            machine_version_id=current.machine_version_id,
            version_record_id=str(version_record_id),
        )
    try:
        version = MachineInvestigationVersion.model_validate(row["version"])
        run = InvestigationRunResult.model_validate(row["result"])
    except ValidationError:
        return unavailable(
            str(investigation_id),
            Unavailable.PROVENANCE_MISMATCH,
            machine_version_id=current.machine_version_id,
            version_record_id=str(version_record_id),
        )
    if not _references_within_publication(current, version, run):
        return unavailable(
            str(investigation_id),
            Unavailable.PROVENANCE_MISMATCH,
            machine_version_id=current.machine_version_id,
            version_record_id=str(version_record_id),
        )
    return current


def _validated_parent_set(
    conn, investigation_id: UUID, parent_version_record_id: UUID | None, *, include_claims: bool
) -> EvidenceRequestSet | None:
    if parent_version_record_id is None:
        return None
    parent_row = conn.execute(
        """SELECT job_id FROM machine_versions
           WHERE investigation_id = %s AND version_record_id = %s""",
        (investigation_id, parent_version_record_id),
    ).fetchone()
    parent = read_requests(
        conn, investigation_id, parent_version_record_id, include_claims=include_claims
    )
    if parent_row is None or parent is None:
        return unavailable(
            str(investigation_id),
            Unavailable.PROVENANCE_MISSING,
            version_record_id=str(parent_version_record_id),
        )
    return _validate_against_job(
        conn, investigation_id, parent_version_record_id, parent_row["job_id"], parent
    )


def read_evidence_requests(
    settings: Settings,
    token: Credential,
    investigation_id: UUID,
    version_record_id: UUID,
) -> EvidenceRequestsResponse:
    """Return the strictly version-bound evidence requests for one immutable publication."""
    with checkpoint_store.connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        row = conn.execute(
            """SELECT job_id, input_revision, previous_version_record_id FROM machine_versions
               WHERE investigation_id = %s AND version_record_id = %s""",
            (investigation_id, version_record_id),
        ).fetchone()
        if row is None:
            raise ReviewError(404, "Resource not found")

        current = read_requests(
            conn,
            investigation_id,
            version_record_id,
            include_claims=settings.claim_evidence_requests,
        )
        if current is None:
            raise ReviewError(404, "Resource not found")
        current = _validate_against_job(
            conn, investigation_id, version_record_id, row["job_id"], current
        )
        previous = _validated_parent_set(
            conn,
            investigation_id,
            row["previous_version_record_id"],
            include_claims=settings.claim_evidence_requests,
        )
        comparison = compare_request_status(previous, current)

        return EvidenceRequestsResponse(
            **current.model_dump(),
            applied_revision=row["input_revision"],
            comparison=comparison,
        )


def read_current_evidence_requests(
    settings: Settings,
    token: Credential,
    investigation_id: UUID,
) -> EvidenceRequestsResponse:
    """Return evidence requests for the investigation's latest applied job.

    Covers both new publications and unchanged reruns (where ``applied_job_id`` advanced after
    an addressed contribution re-submitted an already-stored source without changing
    ``machine_version_id``). Always compares against the current publication's parent
    (``previous_version_record_id``), with provenance validated on both sides.
    """
    with checkpoint_store.connection(settings) as conn:
        investigation, _, _ = authorize_scope(conn, token, investigation_id)
        current, record_id, job_id = read_current_requests(
            conn, investigation_id, include_claims=settings.claim_evidence_requests
        )
        if current is None or record_id is None or job_id is None:
            empty = unavailable(str(investigation_id), Unavailable.PROVENANCE_MISSING)
            return EvidenceRequestsResponse(
                **empty.model_dump(),
                applied_revision=investigation["applied_revision"],
                comparison=None,
            )

        row = conn.execute(
            """SELECT previous_version_record_id FROM machine_versions
               WHERE investigation_id = %s AND version_record_id = %s""",
            (investigation_id, record_id),
        ).fetchone()
        parent_id = row["previous_version_record_id"] if row is not None else None
        current = _validate_against_job(conn, investigation_id, record_id, job_id, current)
        previous = _validated_parent_set(
            conn, investigation_id, parent_id, include_claims=settings.claim_evidence_requests
        )
        comparison = compare_request_status(previous, current)

        return EvidenceRequestsResponse(
            **current.model_dump(),
            applied_revision=investigation["applied_revision"],
            comparison=comparison,
        )
