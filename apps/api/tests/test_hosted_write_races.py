"""Hosted writes against a concurrent operator change, over HTTP, in both orders.

The API runs as the restricted runtime login and the operator change as the operator login, each
on its own connection. A third connection (the schema owner, test harness only) holds one row to
stop the request at a known point. A fourth watches ``pg_blocking_pids`` to know when a session
is really waiting on a lock, so nothing depends on a sleep being long enough.

Revoked first: the request is stopped before it loads the caller under lock. The operator's
change commits at once, and the request must refuse it, with nothing stored.

Write first: the request is stopped after it locked the caller's binding and principal. The
operator's change must wait until the write commits, and the next request is refused.

Found by the independent review of 6b01e23: the contribution route loaded the caller once,
without a lock, and accepted a contribution after the unbind had committed.
"""

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.rows import dict_row
from test_citizen_update_loop_integration import correction_for, demo  # noqa: F401
from test_hosted_api_integration import (  # noqa: F401
    ISSUER,
    PARTICIPANT_REQUIRED,
    SECOND_PAGE,
    SIGN_IN_REQUIRED,
    accounts,
    as_user,
    hosted,
    hosted_with_versions,
    invite,
    report,
)

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import admission, operator
from civiscope_api.settings import get_settings

pytestmark = pytest.mark.integration
WAIT_SECONDS = 15


@dataclass
class Write:
    caller: str
    send: Any
    # Holding this row stops the request before it loads the caller under lock.
    before_lock: tuple[str, tuple]
    # Holding this row stops the request after it locked the caller's binding and principal.
    after_lock: tuple[str, tuple]
    accepted: int


def _collection_case(env):
    """Alice's reported investigation, the manager granted on its collection, and the
    contributor eligible for an invitation there."""
    investigation = env.client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "investigation_id"
    ]
    manager = env.bundle["principals"]["manager"]["id"]
    contributor = env.bundle["principals"]["contributor"]["id"]
    with connection(env.operator_settings) as conn:
        for permission in ("investigation:read", "invitation:manage"):
            operator.grant(conn, UUID(manager), permission, collection_id="govuk-news")
        operator.grant(conn, UUID(contributor), "report:create", collection_id="govuk-news")
    return investigation, manager, contributor


def _investigation_lock(investigation):
    return "SELECT id FROM investigations WHERE id = %s FOR UPDATE", (investigation,)


def _grants_lock(principal):
    return "SELECT id FROM principal_permissions WHERE principal_id = %s FOR UPDATE", (principal,)


def contribution(env) -> Write:
    investigation, _, contributor = _collection_case(env)
    invitation = invite(env.client, investigation, contributor)
    return Write(
        "contributor",
        lambda: env.client.post(
            f"/investigations/{investigation}/contributions",
            json={"submitted_url": SECOND_PAGE, "idempotency_key": "race-contribution-01"},
            headers={**as_user("contributor"), "Civiscope-Invitation": invitation["token"]},
        ),
        before_lock=_investigation_lock(investigation),
        after_lock=(
            "SELECT id FROM invitation_capabilities WHERE id = %s FOR UPDATE",
            (invitation["invitation_id"],),
        ),
        accepted=202,
    )


def report_write(env) -> Write:
    return Write(
        "alice",
        lambda: env.client.post(
            "/reports", json=report("race-report-01"), headers=as_user("alice")
        ),
        # Reports load the caller under lock right after the admission lock.
        before_lock=("SELECT pg_advisory_xact_lock(%s)", (admission.ADMISSION_LOCK,)),
        after_lock=_grants_lock(env.participants["alice"]),
        accepted=202,
    )


def correction(env) -> Write:
    state = env.client.get(env.investigation, headers=as_user("reviewer")).json()
    body = correction_for(state)
    return Write(
        "reviewer",
        lambda: env.client.post(
            f"{env.investigation}/corrections", json=body, headers=as_user("reviewer")
        ),
        before_lock=_investigation_lock(env.bundle["investigation_id"]),
        after_lock=_grants_lock(env.bundle["principals"]["reviewer"]["id"]),
        accepted=202,
    )


def invitation_issue(env) -> Write:
    investigation, manager, contributor = _collection_case(env)
    return Write(
        "manager",
        lambda: env.client.post(
            f"/investigations/{investigation}/invitations",
            json={"invitation_id": str(uuid4()), "recipient_principal_id": contributor},
            headers=as_user("manager"),
        ),
        before_lock=_investigation_lock(investigation),
        after_lock=_grants_lock(manager),
        accepted=201,
    )


def invitation_revoke(env) -> Write:
    investigation, manager, contributor = _collection_case(env)
    issued = invite(env.client, investigation, contributor)
    return Write(
        "manager",
        lambda: env.client.delete(
            f"/investigations/{investigation}/invitations/{issued['invitation_id']}",
            headers=as_user("manager"),
        ),
        before_lock=_investigation_lock(investigation),
        after_lock=_grants_lock(manager),
        accepted=204,
    )


WRITES = {
    "contribution": contribution,
    "report": report_write,
    "correction": correction,
    "invitation": invitation_issue,
    "invitation-revoke": invitation_revoke,
}
OPERATIONS = {
    "unbind": (
        lambda conn, subject, _: operator.unbind(conn, ISSUER, subject),
        PARTICIPANT_REQUIRED,
    ),
    "revoke-sessions": (
        lambda conn, subject, _: operator.revoke_sessions(conn, ISSUER, subject),
        SIGN_IN_REQUIRED,
    ),
    "disable": (
        lambda conn, _, principal: operator.set_enabled(conn, principal, False),
        PARTICIPANT_REQUIRED,
    ),
}


def environment_for(request, write: str):
    # A correction needs a published version to correct.
    return request.getfixturevalue("hosted_with_versions" if write == "correction" else "hosted")


class Background:
    def __init__(self, target):
        self.result, self.error = None, None
        self.thread = threading.Thread(target=self._run, args=(target,), daemon=True)
        self.thread.start()

    def _run(self, target):
        try:
            self.result = target()
        except BaseException as error:  # re-raised in join()
            self.error = error

    def join(self):
        self.thread.join(WAIT_SECONDS)
        assert not self.thread.is_alive(), "still running"
        if self.error is not None:
            raise self.error
        return self.result


def wait_for(condition, what: str):
    deadline = time.monotonic() + WAIT_SECONDS
    while not (value := condition()):
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.02)
    return value


@contextmanager
def observer(env):
    """Autocommit, so every query sees the current pg_stat_activity."""
    with psycopg.connect(
        str(env.owner.database_url), autocommit=True, row_factory=dict_row
    ) as conn:
        yield conn


@contextmanager
def holding(env, statement: str, args: tuple):
    """Hold one row (or the admission lock) until the block ends. Yields the holder's pid."""
    with psycopg.connect(str(env.owner.database_url)) as conn:
        conn.execute(statement, args)
        yield conn.info.backend_pid
        conn.commit()


def waiting_on(watch, pid: int) -> list[int]:
    rows = watch.execute(
        "SELECT pid FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", (pid,)
    ).fetchall()
    return [row["pid"] for row in rows]


def blockers_of(watch, pid: int) -> list[int]:
    return watch.execute("SELECT pg_blocking_pids(%s) AS pids", (pid,)).fetchone()["pids"]


def principal_of(watch, subject: str) -> UUID:
    return watch.execute(
        "SELECT principal_id FROM principal_identities WHERE subject = %s", (subject,)
    ).fetchone()["principal_id"]


def stored(watch) -> dict[str, int]:
    """Everything a write could leave behind, admission counts included (they are counted from
    these rows). Operator audit rows are left out: the operator's change adds one."""
    queries = {
        table: f"SELECT count(*) AS n FROM {table}"
        for table in ("reports", "receipts", "contributions", "corrections", "investigation_jobs")
    }
    queries |= {
        "invitations": "SELECT count(*) AS n FROM invitation_capabilities",
        "revoked_invitations": (
            "SELECT count(*) AS n FROM invitation_capabilities WHERE revoked_at IS NOT NULL"
        ),
        "principal_audit": "SELECT count(*) AS n FROM audit_events WHERE actor_kind = 'principal'",
    }
    return {name: watch.execute(query).fetchone()["n"] for name, query in queries.items()}


def answer(response) -> tuple[int, str | None]:
    return response.status_code, response.json().get("detail")


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("write", WRITES)
def test_change_committed_first_is_refused_with_nothing_stored(request, write, operation):
    env = environment_for(request, write)
    spec = WRITES[write](env)
    change, refusal = OPERATIONS[operation]
    with observer(env) as watch:
        principal = principal_of(watch, spec.caller)
        before = stored(watch)
        with holding(env, *spec.before_lock) as holder:
            sent = Background(spec.send)
            wait_for(lambda: waiting_on(watch, holder), "the request to wait on the held row")
            # The request holds nothing on the caller yet, so the change commits right away.
            with connection(env.operator_settings) as conn:
                conn.execute("SET lock_timeout = '5s'")
                change(conn, spec.caller, principal)
        response = sent.join()
        assert answer(response) == refusal, response.text
        assert stored(watch) == before


@pytest.mark.parametrize("operation", OPERATIONS)
@pytest.mark.parametrize("write", WRITES)
def test_change_waits_for_the_write_in_progress(request, write, operation):
    env = environment_for(request, write)
    spec = WRITES[write](env)
    change, refusal = OPERATIONS[operation]
    with observer(env) as watch:
        principal = principal_of(watch, spec.caller)
        operator_pid = {}

        def operate():
            with connection(env.operator_settings) as conn:
                operator_pid["pid"] = conn.info.backend_pid
                change(conn, spec.caller, principal)

        with holding(env, *spec.after_lock) as holder:
            sent = Background(spec.send)
            (request_pid,) = wait_for(lambda: waiting_on(watch, holder), "the request to wait")
            operating = Background(operate)
            # The request already holds the caller's binding and principal.
            wait_for(
                lambda: (
                    "pid" in operator_pid and request_pid in blockers_of(watch, operator_pid["pid"])
                ),
                "the operator to wait for the request",
            )
        response = sent.join()
        operating.join()
    assert response.status_code == spec.accepted, response.text
    assert answer(env.client.get("/me", headers=as_user(spec.caller))) == refusal


def test_grant_removal_never_holds_the_grant_while_waiting_for_the_investigation(hosted):  # noqa: F811
    """Lock order: every write takes the investigation, then the caller's grants. Removing an
    investigation grant used to take the grant first and the investigation second (through the
    audit row's reference), so a write in between and the operator could wait for each other."""
    investigation = hosted.bundle["investigation_id"]
    reviewer = hosted.bundle["principals"]["reviewer"]["id"]
    grant = (
        "SELECT id FROM principal_permissions WHERE principal_id = %s AND investigation_id = %s "
        "AND permission = 'correction:write' FOR SHARE NOWAIT"
    )
    with observer(hosted) as watch:
        operator_pid = {}

        def remove():
            with connection(hosted.operator_settings) as conn:
                operator_pid["pid"] = conn.info.backend_pid
                operator.revoke_grant(
                    conn, UUID(reviewer), "correction:write", investigation_id=investigation
                )

        with holding(hosted, *_investigation_lock(investigation)) as holder:
            removing = Background(remove)
            wait_for(
                lambda: "pid" in operator_pid and holder in blockers_of(watch, operator_pid["pid"]),
                "the operator to wait for the investigation",
            )
            # While it waits, the grant is still free for the write holding the investigation.
            with psycopg.connect(str(hosted.owner.database_url)) as other:
                assert other.execute(grant, (reviewer, investigation)).fetchone() is not None
                other.rollback()
        removing.join()
    with connection(hosted.settings) as conn:
        left = conn.execute(grant.replace(" FOR SHARE NOWAIT", ""), (reviewer, investigation))
        assert left.fetchone() is None


def test_operator_gives_up_on_a_stuck_request(hosted, monkeypatch, capsys):  # noqa: F811
    """A request that never commits must not hang the operator: it stops after its lock timeout,
    changes nothing, and says so."""
    monkeypatch.setattr(operator, "LOCK_TIMEOUT", "200ms")
    environment = {
        "DATABASE_URL": str(hosted.operator_settings.database_url),
        "CHECKPOINT_ENVIRONMENT": "hosted",
        "CHECKPOINT_ENABLED": "false",
        "HOSTED_API_ENABLED": "true",
        "HOSTED_IDENTITY_PROJECT_ID": hosted.settings.hosted_identity_project_id,
    }
    stuck = "SELECT subject FROM principal_identities WHERE subject = 'reviewer' FOR SHARE"
    try:
        with monkeypatch.context() as patch, holding(hosted, stuck, ()):
            for name, value in environment.items():
                patch.setenv(name, value)
            get_settings.cache_clear()
            assert operator.main(["unbind", "--subject", "reviewer"]) == 3
    finally:
        get_settings.cache_clear()
    assert "nothing was changed" in capsys.readouterr().err
    assert hosted.client.get("/me", headers=as_user("reviewer")).status_code == 200


def test_hosted_connections_end_a_transaction_left_idle(hosted):  # noqa: F811
    with connection(hosted.settings) as conn:
        timeout = conn.execute("SHOW idle_in_transaction_session_timeout").fetchone()
    assert timeout["idle_in_transaction_session_timeout"] == "30s"
    with connection(hosted.local_settings, environment_check=False) as conn:
        timeout = conn.execute("SHOW idle_in_transaction_session_timeout").fetchone()
    assert timeout["idle_in_transaction_session_timeout"] == "0"


def test_runtime_cannot_unrevoke_an_invitation(hosted):  # noqa: F811
    investigation, _, contributor = _collection_case(hosted)
    issued = invite(hosted.client, investigation, contributor)
    path = f"/investigations/{investigation}/invitations/{issued['invitation_id']}"
    assert hosted.client.delete(path, headers=as_user("manager")).status_code == 204
    for value in ("NULL", "now() + interval '1 day'"):
        with (
            pytest.raises(psycopg.errors.RaiseException, match="revocation is final"),
            connection(hosted.settings) as conn,
        ):
            conn.execute(
                f"UPDATE invitation_capabilities SET revoked_at = {value} WHERE id = %s",
                (issued["invitation_id"],),
            )
    # Revoking again is still a harmless 204, and the invitation stays unusable.
    assert hosted.client.delete(path, headers=as_user("manager")).status_code == 204
    response = hosted.client.post(
        f"/investigations/{investigation}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": "after-revoke-01"},
        headers={**as_user("contributor"), "Civiscope-Invitation": issued["token"]},
    )
    assert answer(response) == (403, "Invitation is not usable")


def test_runtime_cannot_write_operator_audit_rows(hosted):  # noqa: F811
    forged = (
        "INSERT INTO audit_events (id, actor_kind, actor_role, action) "
        "VALUES (gen_random_uuid(), 'operator', %s, 'grant.added')"
    )
    with (
        pytest.raises(psycopg.errors.RaiseException, match="operator role only"),
        connection(hosted.settings) as conn,
    ):
        conn.execute(forged, ("civiscope_operator",))
    # An operator row names the login that wrote it, whatever the insert says.
    with connection(hosted.operator_settings) as conn:
        conn.execute(forged, ("someone-else",))
        row = conn.execute(
            "SELECT actor_role, session_user AS login FROM audit_events "
            "WHERE actor_kind = 'operator' ORDER BY occurred_at DESC LIMIT 1"
        ).fetchone()
    assert row["actor_role"] == row["login"] != "someone-else"
    # The runtime still records what its callers do.
    accepted = hosted.client.post("/reports", json=report(), headers=as_user("alice"))
    assert accepted.status_code == 202
    with connection(hosted.settings) as conn:
        kinds = conn.execute(
            "SELECT actor_kind FROM audit_events WHERE action = 'report.accepted'"
        ).fetchall()
    assert [row["actor_kind"] for row in kinds] == ["principal"]
