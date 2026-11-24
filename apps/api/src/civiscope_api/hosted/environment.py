"""The database says whether it is hosted, and every process checks before using it.

``database_environment`` holds one row, ``hosted``, written once by the operator when a hosted
database is provisioned and never changed. A hosted process refuses a database without it. The
local demo, the development bootstrap, the local worker and the live pilot refuse a database with
it, wherever the connection comes from: an IAP tunnel makes the hosted database look like a
loopback address, so the address check alone is not enough.
"""

import psycopg

from civiscope_api.hosted import modes

MISMATCH_DETAIL = "Database environment mismatch"


class DatabaseEnvironmentError(RuntimeError):
    pass


def marked_environment(conn) -> str | None:
    present = conn.execute(
        "SELECT to_regclass('database_environment') IS NOT NULL AS present"
    ).fetchone()["present"]
    if not present:
        return None  # older schema: can't be hosted, hosting needs this revision
    row = conn.execute("SELECT environment FROM database_environment").fetchone()
    return row["environment"] if row else None


def check(conn, settings) -> None:
    marked = marked_environment(conn)
    if settings.hosted_api_enabled and marked != "hosted":
        raise DatabaseEnvironmentError("hosted mode needs a database marked hosted")
    if settings.hosted_api_enabled:
        problem = modes.check_login(conn, settings)
        if problem:
            raise DatabaseEnvironmentError(problem)
    if not settings.hosted_api_enabled and marked == "hosted":
        raise DatabaseEnvironmentError(
            "this database is marked hosted; the local demo, bootstrap and development tools "
            "refuse it"
        )


def check_at_startup(settings) -> None:
    """Hosted processes must reach a hosted database before they start. A local process starts
    without a database (some tests do), but refuses to start on a reachable hosted one; every
    later connection is checked again anyway."""
    from civiscope_api.checkpoint_store import connection

    try:
        with connection(settings):
            pass
    except psycopg.OperationalError:
        if settings.hosted_api_enabled:
            raise
