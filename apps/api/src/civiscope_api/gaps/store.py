"""Read one stored publication and derive its requests. Read-only.

This does NO authorization. The route calls ``authorize_scope`` for ``investigation:read`` first,
on the same connection, and only then calls these functions. Nothing here is written back:
requests are computed on every read.
"""

from uuid import UUID

import psycopg
from pydantic import ValidationError

from civiscope_api.checkpoint_store import ID_SCHEME
from civiscope_api.contracts import InvestigationRunResult, MachineInvestigationVersion
from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import EvidenceRequestSet, RequestComparison, Unavailable
from civiscope_api.gaps.rules import (
    AddressedContribution,
    Publication,
    derive_requests,
    unavailable,
)


def _run(value) -> InvestigationRunResult | None:
    if value is None:
        return None
    try:
        return InvestigationRunResult.model_validate(value)
    except ValidationError:
        return None


def _included_runs(conn, investigation_id: UUID, job: dict, run: InvestigationRunResult):
    """The runs of the contributions the publishing job assembled, in manifest order.

    A publication backfilled by migration 0005 was published by its contribution job, whose own
    run is the only one. None when a listed run is missing or invalid.
    """
    if job["kind"] == "contribution":
        return (run,)
    manifest = job["assembly_manifest"] or {}
    entries = manifest.get("contributions")
    if not entries:
        return None
    rows = {
        str(row["id"]): row
        for row in conn.execute(
            """SELECT id, result FROM investigation_jobs
               WHERE investigation_id = %s AND id = ANY(%s::uuid[])""",
            (investigation_id, [entry["job_id"] for entry in entries]),
        )
    }
    runs = []
    for entry in entries:
        row = rows.get(entry["job_id"])
        if row is None:
            return None
        if row["result"] is None:
            continue  # a contribution that stored no run adds no trace and no link
        included = _run(row["result"])
        if included is None:
            return None
        runs.append(included)
    return tuple(runs)


def _addressed_contributions(
    conn: psycopg.Connection, investigation_id: UUID, job: dict
) -> tuple[AddressedContribution, ...]:
    """Addressed contributions frozen in the publishing job's manifest.

    Uses the durable ``evidence_request_id`` recorded on each contribution (frozen in the
    assembly manifest at claim time) and the job's own requested seed URL, never free-text notes.
    """
    if job["kind"] == "contribution":
        return ()
    manifest = job["assembly_manifest"] or {}
    entries = manifest.get("contributions")
    if not entries:
        return ()
    addressed_entries = [
        entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("evidence_request_id"), str)
    ]
    if not addressed_entries:
        return ()
    rows = {
        str(row["id"]): row
        for row in conn.execute(
            """SELECT id, request->>'seed_url' AS submitted_url
               FROM investigation_jobs
               WHERE investigation_id = %s AND id = ANY(%s::uuid[])""",
            (investigation_id, [entry["job_id"] for entry in addressed_entries]),
        )
    }
    addressed: list[AddressedContribution] = []
    for entry in addressed_entries:
        row = rows.get(entry["job_id"])
        if row is not None and row["submitted_url"]:
            addressed.append(
                AddressedContribution(
                    request_id=entry["evidence_request_id"],
                    submitted_url=row["submitted_url"],
                )
            )
    return tuple(addressed)


def _load_for_job(
    conn: psycopg.Connection,
    investigation_id: UUID,
    version_record_id: UUID,
    row: dict,
    job_id: UUID,
) -> EvidenceRequestSet:
    ids = {
        "machine_version_id": row["machine_version_id"],
        "version_record_id": str(row["version_record_id"]),
    }
    if row["id_scheme"] != ID_SCHEME:
        return unavailable(str(investigation_id), Unavailable.LEGACY_PUBLICATION, **ids)
    try:
        version = MachineInvestigationVersion.model_validate(row["version"])
    except ValidationError:
        return unavailable(str(investigation_id), Unavailable.PROVENANCE_MISMATCH, **ids)
    if version.machine_version_id != row["machine_version_id"] or version.investigation_id != str(
        investigation_id
    ):
        return unavailable(str(investigation_id), Unavailable.PROVENANCE_MISMATCH, **ids)
    job = conn.execute(
        """SELECT kind, result, assembly_manifest FROM investigation_jobs
           WHERE investigation_id = %s AND id = %s""",
        (investigation_id, job_id),
    ).fetchone()
    run = _run(job["result"]) if job else None
    if run is None:
        return unavailable(str(investigation_id), Unavailable.PROVENANCE_MISSING, **ids)
    return derive_requests(
        Publication(
            version=version,
            run=run,
            included_runs=_included_runs(conn, investigation_id, job, run),
            addressed=_addressed_contributions(conn, investigation_id, job),
            version_record_id=str(row["version_record_id"]),
        )
    )


def read_requests(
    conn: psycopg.Connection, investigation_id: UUID, version_record_id: UUID
) -> EvidenceRequestSet | None:
    """The requests of one immutable publication, or None when the publication does not exist."""
    row = conn.execute(
        """SELECT version_record_id, machine_version_id, id_scheme, version, job_id
           FROM machine_versions WHERE investigation_id = %s AND version_record_id = %s""",
        (investigation_id, version_record_id),
    ).fetchone()
    if row is None:
        return None
    return _load_for_job(conn, investigation_id, version_record_id, row, row["job_id"])


def read_current_requests(
    conn: psycopg.Connection, investigation_id: UUID
) -> tuple[EvidenceRequestSet | None, UUID | None, UUID | None]:
    """Requests for the investigation's latest applied job, covering unchanged reruns too.

    When a contribution addresses a request using an already-stored source, reassembly updates
    ``applied_job_id`` without creating a new ``machine_versions`` row (so ``machine_version_id``
    never changes artificially). Reading from ``applied_job_id`` makes that addressed candidate
    visible immediately after processing, while ``read_requests(conn, id, record_id)`` keeps
    every historical publication strictly bound to its own publishing ``job_id``.

    Returns ``(request_set, version_record_id, applied_job_id)``.
    """
    inv = conn.execute(
        """SELECT current_version_record_id, applied_job_id
           FROM investigations WHERE id = %s""",
        (investigation_id,),
    ).fetchone()
    if inv is None or inv["current_version_record_id"] is None:
        return None, None, None
    record_id = inv["current_version_record_id"]
    row = conn.execute(
        """SELECT version_record_id, machine_version_id, id_scheme, version, job_id
           FROM machine_versions WHERE investigation_id = %s AND version_record_id = %s""",
        (investigation_id, record_id),
    ).fetchone()
    if row is None:
        return None, None, None
    job_id = inv["applied_job_id"] or row["job_id"]
    return _load_for_job(conn, investigation_id, record_id, row, job_id), record_id, job_id


def read_request_changes(
    conn: psycopg.Connection, investigation_id: UUID, version_record_id: UUID
) -> RequestComparison | None:
    """How the requests changed from the publication's parent to it. None if it doesn't exist."""
    current = read_requests(conn, investigation_id, version_record_id)
    if current is None:
        return None
    parent = conn.execute(
        """SELECT previous_version_record_id FROM machine_versions
           WHERE investigation_id = %s AND version_record_id = %s""",
        (investigation_id, version_record_id),
    ).fetchone()["previous_version_record_id"]
    previous = read_requests(conn, investigation_id, parent) if parent else None
    return compare_request_status(previous, current)


def read_current_request_changes(
    conn: psycopg.Connection, investigation_id: UUID
) -> RequestComparison | None:
    """Transition into the investigation's latest applied state.

    When ``applied_job_id`` is an unchanged rerun on top of ``current_version_record_id``, compares
    against the published ``current_version_record_id`` baseline so the newly applied addressed
    candidate shows as ``candidate_received``; otherwise compares against the parent publication.
    """
    current, record_id, applied_job_id = read_current_requests(conn, investigation_id)
    if current is None or record_id is None:
        return None
    row = conn.execute(
        """SELECT job_id, previous_version_record_id FROM machine_versions
           WHERE investigation_id = %s AND version_record_id = %s""",
        (investigation_id, record_id),
    ).fetchone()
    if applied_job_id is not None and applied_job_id != row["job_id"]:
        previous = read_requests(conn, investigation_id, record_id)
    elif row["previous_version_record_id"] is not None:
        previous = read_requests(conn, investigation_id, row["previous_version_record_id"])
    else:
        previous = None
    return compare_request_status(previous, current)
