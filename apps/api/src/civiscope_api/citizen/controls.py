"""The administrators' pause switches (``platform_controls``, five rows seeded by 0011).

A write checks its switch with ``require_enabled``, which share-locks the row: an administrator's
pause then waits for the writes already in progress, and every write after it sees it. Call it
after ``authorize`` (admission lock, investigation, account, then the switch), so the lock
order stays the same everywhere.
"""

from civiscope_api.review.store import ReviewError

KEYS = ("registration", "investigations", "contributions", "corrections", "comments")


def controls(conn) -> dict[str, bool]:
    """For GET /me and the admin page. A missing row counts as paused: 0011 seeds all five and
    nothing can delete them, so a missing one means the database is not what we expect."""
    rows = conn.execute("SELECT key, enabled FROM platform_controls").fetchall()
    found = {row["key"]: row["enabled"] for row in rows}
    return {key: found.get(key, False) for key in KEYS}


def require_enabled(conn, settings, key: str) -> None:
    if key not in KEYS:
        raise ValueError(f"unknown platform control {key}")
    row = conn.execute(
        "SELECT enabled FROM platform_controls WHERE key = %s FOR SHARE", (key,)
    ).fetchone()
    enabled = row is not None and row["enabled"]
    if key == "registration":
        # The deployment's own switch comes first; the administrators' pause on top.
        if not (settings.hosted_registration_enabled and enabled):
            raise ReviewError(403, "Registration is closed")
    elif not enabled:
        raise ReviewError(403, "Paused by administrators")
