"""Per-account quotas of the open platform (citizen-platform.md, "Quotas").

One module counts, for both the refusals and the ``limits`` of GET /me, so the two can't
disagree. Counts are rolling 24 hours over append-only rows.

``admit`` must run inside the write's own transaction, after ``admission.lock(conn)``: two
requests then can't both see the last free place, and the lock goes with the commit or rollback.
It checks that the lock is held and raises RuntimeError otherwise, because a count without it
is a race, not a quota.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from civiscope_api.citizen.policy import trust
from civiscope_api.hosted.admission import ADMISSION_LOCK, AdmissionRefused
from civiscope_api.settings import OPEN_LIMIT_KINDS

WINDOW = timedelta(hours=24)

# The caller's rows in the window. Contributions leave out the ones that founded an
# investigation, whatever their attribution kind: those count as investigations.
COUNTS = {
    "investigations": """SELECT count(*) AS used, min(created_at) AS oldest
        FROM investigation_topics
        WHERE created_by = %(principal)s AND created_at > now() - interval '24 hours'""",
    "contributions": """SELECT count(*) AS used, min(c.created_at) AS oldest
        FROM contributions c
        WHERE c.contributor_principal_id = %(principal)s
          AND c.created_at > now() - interval '24 hours'
          AND NOT EXISTS (SELECT 1 FROM investigation_topics t
                          WHERE t.founding_contribution_id = c.id)""",
    "corrections": """SELECT count(*) AS used, min(created_at) AS oldest FROM corrections
        WHERE author_id = %(principal)s AND created_at > now() - interval '24 hours'""",
    "comments": """SELECT count(*) AS used, min(created_at) AS oldest FROM comments
        WHERE author_id = %(principal)s AND created_at > now() - interval '24 hours'""",
    "moderation_requests": """SELECT count(*) AS used, min(created_at) AS oldest
        FROM moderation_requests
        WHERE requester_id = %(principal)s AND created_at > now() - interval '24 hours'""",
}
# Service-wide, last hour, on top of the per-account limit.
HOURLY = {
    "investigations": (
        "hosted_open_investigations_per_hour",
        """SELECT count(*) AS n FROM investigation_topics
           WHERE created_at > now() - interval '1 hour'""",
    ),
    "comments": (
        "hosted_open_comments_per_hour",
        "SELECT count(*) AS n FROM comments WHERE created_at > now() - interval '1 hour'",
    ),
}
REGISTRATIONS_LAST_HOUR = """SELECT count(*) AS n FROM principals
    WHERE enrollment = 'self_service' AND created_at > now() - interval '1 hour'"""


@dataclass(frozen=True)
class Usage:
    used: int
    limit: int
    # When the oldest counted action leaves the window. None when nothing is counted.
    resets_at: datetime | None


def limit_for(settings, kind: str, tier: str) -> int:
    standard, new = settings.hosted_open_limits[kind]
    return new if tier == "new" else standard


def _usage(conn, settings, principal: dict, kind: str) -> Usage:
    row = conn.execute(COUNTS[kind], {"principal": principal["id"]}).fetchone()
    resets_at = row["oldest"] + WINDOW if row["used"] else None
    return Usage(row["used"], limit_for(settings, kind, trust(principal)), resets_at)


def usage(conn, settings, principal: dict) -> dict[str, Usage]:
    """For GET /me. Reads only, no lock needed."""
    return {kind: _usage(conn, settings, principal, kind) for kind in OPEN_LIMIT_KINDS}


def holds_admission_lock(conn) -> bool:
    """True when this transaction holds hosted/admission.py's advisory lock. A one-key advisory
    lock shows in pg_locks with the key's high half in classid and its low half in objid."""
    return conn.execute(
        """SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted
               AND pid = pg_backend_pid() AND objsubid = 1
               AND classid::bigint = %s AND objid::bigint = %s) AS held""",
        (ADMISSION_LOCK >> 32, ADMISSION_LOCK & 0xFFFFFFFF),
    ).fetchone()["held"]


def _require_lock(conn) -> None:
    if not holds_admission_lock(conn):
        raise RuntimeError(
            "citizen limits are checked inside the write's transaction, after admission.lock(conn)"
        )


def admit(conn, settings, principal: dict, kind: str) -> None:
    """Raise AdmissionRefused when ``principal`` may not add one more ``kind`` now."""
    if kind not in COUNTS:
        raise ValueError(f"unknown limit kind {kind}")
    _require_lock(conn)
    current = _usage(conn, settings, principal, kind)
    if current.used >= current.limit:
        raise AdmissionRefused
    if kind in HOURLY:
        setting, query = HOURLY[kind]
        if conn.execute(query).fetchone()["n"] >= getattr(settings, setting):
            raise AdmissionRefused


def admit_registration(conn, settings) -> None:
    """The hourly registration rate across the service."""
    _require_lock(conn)
    if conn.execute(REGISTRATIONS_LAST_HOUR).fetchone()["n"] >= (
        settings.hosted_registrations_per_hour
    ):
        raise AdmissionRefused
