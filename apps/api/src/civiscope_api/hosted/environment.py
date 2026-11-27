"""The database says whether it is hosted, and every process checks before using it.

``database_environment`` holds one row, ``hosted``, written once by the operator when a hosted
database is provisioned and never changed. A hosted process refuses a database without it. The
local demo, the development bootstrap, the local worker and the live pilot refuse a database with
it, wherever the connection comes from: an IAP tunnel makes the hosted database look like a
loopback address, so the address check alone is not enough.

The open citizen platform adds a second marker, ``platform_mode`` (``open``, migration 0011). An
open API refuses a database without it, an invited API refuses a database with it, so the open
platform and the rehearsal never share a database. An open API also needs its Firebase project
listed as a current issuer.

Marking and enrolling never overlap. The operator's mark-hosted and mark-open take
``TRANSITION_LOCK`` exclusively, then check that the database is still fresh, then write the
marker. Everything that could enroll someone or start using the database takes it shared, then
reads the markers: every connection checked here (API, worker, local demo and bootstrap) and
every other operator command. So a marking waits for the writes in progress and then sees them,
and a write that waited for a marking sees the new marker and is refused. It is a transaction
lock: it goes with the commit or rollback of the transaction that took it, which for a checked
connection is its first one, the one that does the work. First in the lock order, before the
admission lock and any row.
"""

import psycopg

from civiscope_api.hosted import modes

MISMATCH_DETAIL = "Database environment mismatch"
# pg_advisory_xact_lock key. Any constant works as long as only these functions use it.
TRANSITION_LOCK = 4_102_041_200


class DatabaseEnvironmentError(RuntimeError):
    pass


def hold_markers(conn) -> None:
    """Shared: the markers can't change until this transaction ends."""
    conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (TRANSITION_LOCK,))


def lock_markers(conn) -> None:
    """Exclusive, for mark-hosted and mark-open: waits for every transaction holding them."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (TRANSITION_LOCK,))


def marked_environment(conn) -> str | None:
    present = conn.execute(
        "SELECT to_regclass('database_environment') IS NOT NULL AS present"
    ).fetchone()["present"]
    if not present:
        return None  # older schema: can't be hosted, hosting needs this revision
    row = conn.execute("SELECT environment FROM database_environment").fetchone()
    return row["environment"] if row else None


def marked_platform(conn) -> str | None:
    row = conn.execute("SELECT to_regclass('platform_mode') IS NOT NULL AS present").fetchone()
    if not row["present"]:
        return None  # before 0011: can't be open
    row = conn.execute("SELECT mode FROM platform_mode").fetchone()
    return row["mode"] if row else None


def check_platform(conn, settings) -> None:
    platform = marked_platform(conn)
    if settings.hosted_participation == "open":
        if platform != "open":
            raise DatabaseEnvironmentError("open participation needs a database marked open")
        issuer = f"https://securetoken.google.com/{settings.hosted_identity_project_id}"
        row = conn.execute(
            "SELECT retired_at FROM identity_issuers WHERE issuer = %s", (issuer,)
        ).fetchone()
        if row is None or row["retired_at"] is not None:
            raise DatabaseEnvironmentError(
                "the configured identity project is not a listed, current issuer"
            )
    elif platform == "open":
        raise DatabaseEnvironmentError(
            "this database is marked open; an invited API and its tools refuse it"
        )


def check(conn, settings) -> None:
    hold_markers(conn)
    marked = marked_environment(conn)
    if settings.hosted_api_enabled and marked != "hosted":
        raise DatabaseEnvironmentError("hosted mode needs a database marked hosted")
    if settings.hosted_api_enabled:
        check_platform(conn, settings)
        problem = modes.check_login(conn, settings)
        if problem:
            raise DatabaseEnvironmentError(problem)
    if not settings.hosted_api_enabled and marked == "hosted":
        raise DatabaseEnvironmentError(
            "this database is marked hosted; the local demo, bootstrap and development tools "
            "refuse it"
        )
    # On its own too: an open marker without the hosted one is not a state the operator's
    # commands produce, but local tools must not take such a database for a local one.
    if not settings.hosted_api_enabled and marked_platform(conn) is not None:
        raise DatabaseEnvironmentError(
            "this database is marked open; the local demo, bootstrap and development tools "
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
