"""Account changes against requests in progress, step by step, on real row locks.

A request in progress holds its identity FOR SHARE, then its principal FOR SHARE
(CitizenCaller.load). Each test stops a request between those two locks, starts the change,
waits until PostgreSQL shows the change blocked on a lock, and only then lets the request take
its principal. With identities locked before the principal everywhere, the change waits and the
request goes through. In the old order (principal first) this is the AB-BA deadlock H
reproduced on #101. No retries anywhere: a DeadlockDetected fails the test.
"""

import threading
import time
from uuid import uuid4

import psycopg
import pytest
from citizen_platform import (
    ISSUER,
    OTHER_ISSUER,
    add_issuer,
    caller,
    make_admin,
    register,
    suspend,
)
from psycopg.rows import dict_row

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import policy
from civiscope_api.hosted import operator
from civiscope_api.review.store import ReviewError

pytestmark = pytest.mark.integration

IDENTITY_SHARE = """SELECT 1 FROM principal_identities WHERE issuer = %s AND subject = %s
    FOR SHARE"""


def session(settings) -> psycopg.Connection:
    conn = psycopg.connect(str(settings.database_url), row_factory=dict_row)
    # A wait that never ends is a failure too, not a hung test.
    conn.execute("SET lock_timeout = '10s'")
    conn.commit()
    return conn


def wait_until_blocked(owner_settings, pid: int) -> None:
    """Until the backend ``pid`` waits on a lock. Fails after 10 seconds."""
    deadline = time.monotonic() + 10
    with connection(owner_settings, environment_check=False) as conn:
        while time.monotonic() < deadline:
            row = conn.execute(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", (pid,)
            ).fetchone()
            if row and row["wait_event_type"] == "Lock":
                return
            time.sleep(0.02)
    raise AssertionError(f"backend {pid} never waited on a lock")


class Change(threading.Thread):
    """Runs ``work(conn)`` in its own transaction and commits, keeping the result or error."""

    def __init__(self, conn, work):
        super().__init__(daemon=True)
        self.conn, self.work = conn, work
        self.result = self.error = None

    def run(self):
        try:
            self.result = self.work(self.conn)
            self.conn.commit()
        except Exception as error:  # noqa: BLE001 - checked by the test
            self.conn.rollback()
            self.error = error

    def finish(self):
        self.join(15)
        assert not self.is_alive(), "the change never finished"
        return self


def race(platform, request_subject: str, work, *, change_settings=None, request_issuer=ISSUER):
    """The request takes its identity, ``work`` starts and must block, the request takes its
    principal (the rest of load) and commits, then ``work`` finishes."""
    request = session(platform.settings)
    change_conn = session(change_settings or platform.settings)
    try:
        request.execute(IDENTITY_SHARE, (request_issuer, request_subject))
        change = Change(change_conn, work)
        change.start()
        wait_until_blocked(platform.owner, change_conn.info.backend_pid)
        principal = caller(platform.settings, request_subject, issuer=request_issuer).load(
            request, True
        )
        request.commit()
        change.finish()
        return principal, change
    finally:
        request.close()
        change_conn.close()


def identity(platform, subject: str, issuer: str = ISSUER) -> dict:
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            """SELECT i.revoked_at, i.tokens_valid_after, p.closed_at, p.enabled
               FROM principal_identities i JOIN principals p ON p.id = i.principal_id
               WHERE i.issuer = %s AND i.subject = %s""",
            (issuer, subject),
        ).fetchone()


def test_revoke_own_sessions_waits_for_a_request_in_progress(open_platform):
    register(open_platform.settings, "alice")
    _, change = race(
        open_platform,
        "alice",
        lambda conn: conn.execute("SELECT revoke_own_sessions(%s, 'alice')", (ISSUER,)),
    )
    assert change.error is None
    assert identity(open_platform, "alice")["tokens_valid_after"] is not None


def test_close_waits_for_a_request_in_progress(open_platform):
    register(open_platform.settings, "alice")
    _, change = race(
        open_platform,
        "alice",
        lambda conn: conn.execute("SELECT close_citizen_account(%s, 'alice')", (ISSUER,)),
    )
    assert change.error is None
    row = identity(open_platform, "alice")
    assert row["closed_at"] and row["revoked_at"] and not row["enabled"]


def cut_as(admin_subject: str, target_id, settings):
    """What package 3's route does: the administrator's own rows, then the function."""

    def work(conn):
        admin = policy.require_admin(
            conn, caller(settings, admin_subject), "admin:accounts", write=True
        )
        conn.execute("SELECT admin_cut_sessions(%s, %s)", (admin["id"], target_id))

    return work


def test_admin_cut_waits_for_the_target(open_platform):
    make_admin(open_platform, "admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    _, change = race(open_platform, "bob", cut_as("admin", bob, open_platform.settings))
    assert change.error is None
    assert identity(open_platform, "bob")["tokens_valid_after"] is not None


def test_an_account_has_one_identity(open_platform):
    """0009 keeps principal_id unique in principal_identities, so the identities a change locks
    are one row per account. The functions still lock them in (issuer, subject) order."""
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    add_issuer(open_platform)
    with (
        connection(open_platform.owner, environment_check=False) as conn,
        pytest.raises(psycopg.errors.UniqueViolation, match="principal_id"),
    ):
        conn.execute(
            """INSERT INTO principal_identities (issuer, subject, principal_id)
               VALUES (%s, 'bob-second', %s)""",
            (OTHER_ISSUER, bob),
        )


def test_suspension_waits_for_the_target(open_platform):
    """policy.lock_account, as package 3 will call it before suspending."""
    admin_id = make_admin(open_platform, "admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]

    def work(conn):
        policy.require_admin(
            conn, caller(open_platform.settings, "admin"), "admin:accounts", write=True
        )
        policy.lock_account(conn, bob)
        conn.execute("SELECT admin_cut_sessions(%s, %s)", (admin_id, bob))

    _, change = race(open_platform, "bob", work)
    assert change.error is None
    suspend(open_platform, admin_id, bob)


def test_administrators_acting_on_each_other_are_refused_without_waiting(open_platform):
    """Both hold their own rows (require_admin for a write), then target each other. Refused
    before any lock, so neither waits for the other."""
    first = make_admin(open_platform, "first", "admin:accounts")
    second = make_admin(open_platform, "second", "admin:accounts")
    one, two = session(open_platform.settings), session(open_platform.settings)
    try:
        for conn in (one, two):
            conn.execute("SET lock_timeout = '1s'")
        a = policy.require_admin(
            one, caller(open_platform.settings, "first"), "admin:accounts", write=True
        )
        b = policy.require_admin(
            two, caller(open_platform.settings, "second"), "admin:accounts", write=True
        )
        for conn, actor, target in ((one, a["id"], second), (two, b["id"], first)):
            with pytest.raises(psycopg.Error) as refused:
                conn.execute("SELECT admin_cut_sessions(%s, %s)", (actor, target))
            assert refused.value.sqlstate == "CV021"
            conn.rollback()
        a = policy.require_admin(
            one, caller(open_platform.settings, "first"), "admin:accounts", write=True
        )
        b = policy.require_admin(
            two, caller(open_platform.settings, "second"), "admin:accounts", write=True
        )
        for conn, target in ((one, second), (two, first)):
            with pytest.raises(ReviewError) as refused:
                policy.lock_account(conn, target)
            assert refused.value.status == 403
    finally:
        one.close()
        two.close()


def test_close_sees_an_unbind_committed_while_it_waited(open_platform):
    """The operator unbinds first. Close waits for it, then reads revoked_at under its lock:
    refused, and the operator's revocation time stays."""
    register(open_platform.settings, "alice")
    operator_conn = session(open_platform.operator_settings)
    closer = session(open_platform.settings)
    try:
        operator.unbind(operator_conn, ISSUER, "alice")
        unbound_at = operator_conn.execute(
            "SELECT revoked_at FROM principal_identities WHERE subject = 'alice'"
        ).fetchone()["revoked_at"]
        change = Change(
            closer,
            lambda conn: conn.execute("SELECT close_citizen_account(%s, 'alice')", (ISSUER,)),
        )
        change.start()
        wait_until_blocked(open_platform.owner, closer.info.backend_pid)
        operator_conn.commit()
        change.finish()
    finally:
        operator_conn.close()
        closer.close()
    assert change.error is not None and change.error.sqlstate == "CV005"
    row = identity(open_platform, "alice")
    assert row["revoked_at"] == unbound_at
    assert row["closed_at"] is None


def test_unbind_waits_for_a_close_in_progress(open_platform):
    """Close first: the operator's unbind waits, then finds nothing left to unbind."""
    register(open_platform.settings, "alice")
    closer = session(open_platform.settings)
    operator_conn = session(open_platform.operator_settings)
    try:
        closer.execute("SELECT close_citizen_account(%s, 'alice')", (ISSUER,))
        closed_revocation = closer.execute(
            "SELECT revoked_at FROM principal_identities WHERE subject = 'alice'"
        ).fetchone()["revoked_at"]
        change = Change(operator_conn, lambda conn: operator.unbind(conn, ISSUER, "alice"))
        change.start()
        wait_until_blocked(open_platform.owner, operator_conn.info.backend_pid)
        closer.commit()
        change.finish()
    finally:
        closer.close()
        operator_conn.close()
    assert isinstance(change.error, operator.OperatorError)
    assert identity(open_platform, "alice")["revoked_at"] == closed_revocation


def test_parallel_closes_of_one_account(open_platform):
    """Two closes of the same account: the second waits on the identity, then sees it closed."""
    register(open_platform.settings, "alice")
    first, second = session(open_platform.settings), session(open_platform.settings)
    try:
        first.execute("SELECT close_citizen_account(%s, 'alice')", (ISSUER,))
        change = Change(
            second,
            lambda conn: conn.execute("SELECT close_citizen_account(%s, 'alice')", (ISSUER,)),
        )
        change.start()
        wait_until_blocked(open_platform.owner, second.info.backend_pid)
        first.commit()
        change.finish()
    finally:
        first.close()
        second.close()
    assert change.error is not None and change.error.sqlstate in ("CV001", "CV005")


def test_lock_account_refuses_unknown_accounts(open_platform):
    with connection(open_platform.settings) as conn, pytest.raises(ReviewError) as refused:
        policy.lock_account(conn, uuid4())
    assert refused.value.status == 404
