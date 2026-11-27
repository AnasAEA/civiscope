"""Admission limits for hosted writes that create acquisition work (GAP-6).

Each check runs in the write's own transaction, after one transaction-scoped advisory lock that
every hosted admission takes first. Two requests can't both see the last free place, and the lock
is released with the commit or rollback that ends the write.
"""

from uuid import UUID

# pg_advisory_xact_lock key. Any constant works as long as only admission uses it.
ADMISSION_LOCK = 4_102_041_124
REFUSED_DETAIL = "Admission limit reached"
RETRY_AFTER_SECONDS = 60


class AdmissionRefused(Exception):
    pass


def lock(conn) -> None:
    """Take before any row lock of the write, so the lock order is always the same."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADMISSION_LOCK,))


def _pending_jobs(conn, kind: str, investigation_id: UUID | None = None) -> int:
    """Queued or running jobs of one kind. 'contribution' jobs fetch pages (the first report's
    included); 'reassemble' jobs only rebuild a version from what was already stored."""
    return conn.execute(
        """SELECT count(*) AS n FROM investigation_jobs WHERE kind = %s
           AND status IN ('queued', 'running')
           AND (%s::uuid IS NULL OR investigation_id = %s)""",
        (kind, investigation_id, investigation_id),
    ).fetchone()["n"]


def _accepted_in_last_day(conn, principal_id: UUID, attribution_kind: str) -> int:
    return conn.execute(
        """SELECT count(*) AS n FROM contributions WHERE contributor_principal_id = %s
           AND attribution_kind = %s AND created_at > now() - interval '24 hours'""",
        (principal_id, attribution_kind),
    ).fetchone()["n"]


def _active_reports(conn, principal_id: UUID) -> int:
    """The caller's reports whose first collection has not finished yet."""
    return conn.execute(
        """SELECT count(*) AS n FROM contributions c
           JOIN investigation_jobs j ON j.report_id = c.report_id
           WHERE c.contributor_principal_id = %s AND c.attribution_kind = 'hosted_identity'
             AND j.status IN ('queued', 'running')""",
        (principal_id,),
    ).fetchone()["n"]


def admit_report(conn, settings, principal_id: UUID) -> None:
    if (
        _accepted_in_last_day(conn, principal_id, "hosted_identity")
        >= settings.hosted_reports_per_principal_per_day
        or _active_reports(conn, principal_id) >= settings.hosted_active_reports_per_principal
        or _pending_jobs(conn, "contribution") >= settings.hosted_max_pending_jobs
    ):
        raise AdmissionRefused


def admit_contribution(conn, settings, principal_id: UUID, investigation_id: UUID) -> None:
    if (
        _accepted_in_last_day(conn, principal_id, "invitation")
        >= settings.hosted_contributions_per_principal_per_day
        or _pending_jobs(conn, "contribution", investigation_id)
        >= settings.hosted_max_pending_jobs_per_investigation
        or _pending_jobs(conn, "contribution") >= settings.hosted_max_pending_jobs
    ):
        raise AdmissionRefused


def admit_correction(conn, settings, principal_id: UUID, investigation_id: UUID) -> None:
    """A correction wakes at most one reassembly per investigation (new inputs coalesce into a
    waiting one), so it only needs a free place in the reassembly backlog when none is waiting
    for this investigation yet. The backlog uses the same bound as collections."""
    corrections = conn.execute(
        """SELECT count(*) AS n FROM corrections WHERE author_id = %s
           AND created_at > now() - interval '24 hours'""",
        (principal_id,),
    ).fetchone()["n"]
    waiting = conn.execute(
        """SELECT EXISTS (SELECT 1 FROM investigation_jobs WHERE investigation_id = %s
           AND kind = 'reassemble' AND status IN ('queued', 'running')) AS waiting""",
        (investigation_id,),
    ).fetchone()["waiting"]
    if corrections >= settings.hosted_corrections_per_principal_per_day or (
        not waiting and _pending_jobs(conn, "reassemble") >= settings.hosted_max_pending_jobs
    ):
        raise AdmissionRefused


def admit_open_investigation(conn, settings, principal: dict) -> None:
    """Open-platform admission for creating a new investigation: citizen quota, hourly rate,
    active reports cap, and service-wide pending contribution job cap."""
    from civiscope_api.citizen import limits

    limits.admit(conn, settings, principal, "investigations")
    if (
        _active_reports(conn, principal["id"]) >= settings.hosted_active_reports_per_principal
        or _pending_jobs(conn, "contribution") >= settings.hosted_max_pending_jobs
    ):
        raise AdmissionRefused


def admit_open_contribution(conn, settings, principal: dict, investigation_id: UUID) -> None:
    """Open-platform admission for a contribution or a report joining an existing investigation."""
    from civiscope_api.citizen import limits

    limits.admit(conn, settings, principal, "contributions")
    if (
        _pending_jobs(conn, "contribution", investigation_id)
        >= settings.hosted_max_pending_jobs_per_investigation
        or _pending_jobs(conn, "contribution") >= settings.hosted_max_pending_jobs
    ):
        raise AdmissionRefused


def admit_open_correction(conn, settings, principal: dict, investigation_id: UUID) -> None:
    """Open-platform admission for a citizen correction: citizen quota and reassembly backlog."""
    from civiscope_api.citizen import limits

    limits.admit(conn, settings, principal, "corrections")
    waiting = conn.execute(
        """SELECT EXISTS (SELECT 1 FROM investigation_jobs WHERE investigation_id = %s
           AND kind = 'reassemble' AND status IN ('queued', 'running')) AS waiting""",
        (investigation_id,),
    ).fetchone()["waiting"]
    if not waiting and _pending_jobs(conn, "reassemble") >= settings.hosted_max_pending_jobs:
        raise AdmissionRefused


def admit_open_comment(conn, settings, principal: dict) -> None:
    """Open-platform admission for a citizen comment: per-account and hourly service limits."""
    from civiscope_api.citizen import limits

    limits.admit(conn, settings, principal, "comments")
