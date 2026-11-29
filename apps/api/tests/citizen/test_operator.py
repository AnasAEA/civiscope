"""The operator's open-platform commands, through the command line as the operator session runs
them: the operator's own login with the deployment's grants, the API's identity project.
Provisioning day in order: mark-open, add-issuer, bind the first administrator, grant-admin."""

import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from citizen_platform import ISSUER, OTHER_ISSUER, register, run_operator
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row
from test_hosted_api_integration import as_user
from test_hosted_config import PROJECT
from test_lock_order import Change, session, wait_until_blocked

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import operator
from civiscope_api.hosted.environment import TRANSITION_LOCK, DatabaseEnvironmentError
from civiscope_api.main import create_app
from civiscope_api.receipts import token_digest
from civiscope_api.review.bootstrap import provision

pytestmark = pytest.mark.integration


def audit(platform, action: str) -> list[dict]:
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            """SELECT actor_kind, actor_role IS NOT NULL AS by_role, object_id, detail
               FROM audit_events WHERE action = %s ORDER BY occurred_at, id""",
            (action,),
        ).fetchall()


def query(platform, statement: str, *params):
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(statement, params).fetchall()


def test_provisioning_day(fresh_platform, firebase, capsys):
    platform = fresh_platform
    # The API refuses the database until both steps are done.
    with pytest.raises(DatabaseEnvironmentError, match="marked open"):
        create_app(platform.settings)
    assert run_operator(platform, "mark-open") == 0
    with pytest.raises(DatabaseEnvironmentError, match="listed, current issuer"):
        create_app(platform.settings)
    assert run_operator(platform, "add-issuer", "--project", PROJECT, "--label", "citizen") == 0
    assert capsys.readouterr().out.strip() == ISSUER
    create_app(platform.settings)

    assert run_operator(platform, "bind", "--subject", "first-admin", "--verified") == 0
    admin_id = capsys.readouterr().out.strip()
    handle = query(platform, "SELECT handle FROM principal_handles")
    assert len(handle) == 1 and handle[0]["handle"].startswith("citizen-")
    for permission in ("admin:accounts", "admin:config"):
        assert run_operator(
            platform, "grant-admin", "--principal", admin_id, "--permission", permission
        ) == (0)
    # Granting again changes nothing.
    assert (
        run_operator(
            platform, "grant-admin", "--principal", admin_id, "--permission", "admin:config"
        )
        == 0
    )
    me = TestClient(create_app(platform.settings)).get("/me", headers=as_user("first-admin"))
    assert me.json()["admin_permissions"] == ["admin:accounts", "admin:config"]

    assert (
        run_operator(
            platform, "revoke-admin", "--principal", admin_id, "--permission", "admin:config"
        )
        == 0
    )
    assert (
        run_operator(
            platform, "revoke-admin", "--principal", admin_id, "--permission", "admin:config"
        )
        == 2
    )
    assert "no such admin grant" in capsys.readouterr().err
    me = TestClient(create_app(platform.settings)).get("/me", headers=as_user("first-admin"))
    assert me.json()["admin_permissions"] == ["admin:accounts"]

    # Every change has its audit row, written by the operator role.
    for action, count in (
        ("platform.marked", 1),
        ("issuer.added", 1),
        ("identity.bound", 1),
        ("admin.granted", 2),
        ("admin.revoked", 1),
    ):
        rows = audit(platform, action)
        assert len(rows) == count, action
        assert all(row["actor_kind"] == "operator" and row["by_role"] for row in rows)
    assert audit(platform, "issuer.added")[0]["detail"] == {"issuer": ISSUER}
    assert audit(platform, "admin.revoked")[0]["detail"] == {"permission": "admin:config"}


def test_mark_open_once(fresh_platform, capsys):
    assert run_operator(fresh_platform, "mark-open", participation="invited") == 2
    assert "HOSTED_PARTICIPATION=open only" in capsys.readouterr().err
    assert run_operator(fresh_platform, "mark-open") == 0
    assert run_operator(fresh_platform, "mark-open") == 2
    assert "already marked open" in capsys.readouterr().err


def test_a_used_rehearsal_never_becomes_open(invited_platform, capsys):
    assert run_operator(invited_platform, "mark-open") == 2
    assert "fresh database" in capsys.readouterr().err
    assert query(invited_platform, "SELECT * FROM platform_mode") == []


def test_open_commands_need_an_open_database(fresh_platform, capsys):
    for command in (
        ["add-issuer", "--project", PROJECT, "--label", "citizen"],
        ["bind", "--subject", "someone"],
    ):
        assert run_operator(fresh_platform, *command) == 2
        assert "needs a database marked open" in capsys.readouterr().err
    assert query(fresh_platform, "SELECT * FROM identity_issuers") == []


def test_issuers(open_platform, capsys):
    other = "civiscope-other"
    assert run_operator(open_platform, "add-issuer", "--project", other, "--label", "other") == 0
    assert run_operator(open_platform, "add-issuer", "--project", other, "--label", "again") == 2
    assert "already listed" in capsys.readouterr().err
    for project in ("https://securetoken.google.com/x", "UPPER-case", "ab"):
        assert run_operator(open_platform, "add-issuer", "--project", project, "--label", "x") == 2
        assert "not a Google Cloud project ID" in capsys.readouterr().err
    assert run_operator(open_platform, "retire-issuer", "--project", other) == 0
    assert run_operator(open_platform, "retire-issuer", "--project", other) == 2
    assert "no listed, current issuer" in capsys.readouterr().err
    # Retired stays retired: it can't be listed again.
    assert run_operator(open_platform, "add-issuer", "--project", other, "--label", "back") == 2
    rows = query(
        open_platform, "SELECT retired_at FROM identity_issuers WHERE issuer = %s", OTHER_ISSUER
    )
    assert rows[0]["retired_at"] is not None


def test_the_operator_still_works_once_the_apis_issuer_is_retired(open_platform, firebase):
    """Retiring the API's own project is the emergency stop: the API refuses the database. The
    operator must still be able to list a replacement."""
    assert run_operator(open_platform, "retire-issuer", "--project", PROJECT) == 0
    with pytest.raises(DatabaseEnvironmentError, match="listed, current issuer"):
        create_app(open_platform.settings)
    replacement = "civiscope-replacement"
    assert (
        run_operator(open_platform, "add-issuer", "--project", replacement, "--label", "new") == 0
    )
    create_app(
        open_platform.settings.model_copy(update={"hosted_identity_project_id": replacement})
    )


def test_admin_grants_need_a_verified_open_person(open_platform, capsys):
    citizen = register(open_platform.settings, "alice")["registered_principal_id"]
    arguments = ("--principal", str(citizen), "--permission", "admin:audit")
    assert run_operator(open_platform, "grant-admin", *arguments) == 2
    assert "enabled, verified, open person" in capsys.readouterr().err
    unknown = ("--principal", "00000000-0000-4000-8000-000000000000", "--permission", "admin:audit")
    assert run_operator(open_platform, "grant-admin", *unknown) == 2
    assert "unknown principal" in capsys.readouterr().err
    assert query(open_platform, "SELECT * FROM admin_grants") == []
    assert audit(open_platform, "admin.granted") == []


def test_bind_in_an_open_database(open_platform):
    with connection(open_platform.operator_settings) as conn:
        bound = operator.bind(conn, ISSUER, "first-admin", "first", True)
    assert query(open_platform, "SELECT 1 FROM principal_handles WHERE principal_id = %s", bound)
    # An identity of an unlisted issuer is refused by the 0011 trigger, nothing is left.
    with (
        pytest.raises(operator.OperatorError, match="listed, current issuer"),
        connection(open_platform.operator_settings) as conn,
    ):
        operator.bind(conn, OTHER_ISSUER, "someone", None, True)
    assert (
        query(open_platform, "SELECT 1 FROM principal_identities WHERE subject = 'someone'") == []
    )


def test_bind_in_an_invited_database_is_unchanged(invited_platform):
    with connection(invited_platform.operator_settings) as conn:
        bound = operator.bind(conn, ISSUER, "reviewer", None, True)
    assert (
        query(invited_platform, "SELECT 1 FROM principal_handles WHERE principal_id = %s", bound)
        == []
    )


def test_bind_retries_a_handle_collision(open_platform):
    with connection(open_platform.owner, environment_check=False) as conn:
        conn.execute(
            sql.SQL(
                """CREATE SEQUENCE bind_collisions;
                CREATE FUNCTION collide_bind() RETURNS trigger LANGUAGE plpgsql
                SECURITY DEFINER SET search_path FROM CURRENT AS $$
                BEGIN
                    IF nextval('bind_collisions') <= 2 THEN
                        RAISE unique_violation USING CONSTRAINT = 'principal_handles_handle_key';
                    END IF;
                    RETURN NEW;
                END $$;
                CREATE TRIGGER collide_bind BEFORE INSERT ON principal_handles
                FOR EACH ROW EXECUTE FUNCTION collide_bind();"""
            )
        )
    with connection(open_platform.operator_settings) as conn:
        bound = operator.bind(conn, ISSUER, "first-admin", None, True)
    assert query(open_platform, "SELECT 1 FROM principal_handles WHERE principal_id = %s", bound)
    assert query(open_platform, "SELECT last_value FROM bind_collisions")[0]["last_value"] == 3


# Marking and enrolling never overlap (D's finding on #105). Each test keeps one transaction
# open, starts the other, waits until PostgreSQL shows it blocked, then commits the first.


def invited(settings):
    return settings.model_copy(
        update={"hosted_participation": "invited", "hosted_registration_enabled": False}
    )


def invited_bind(platform):
    """What the operator's bind command does on a rehearsal database."""

    def work(conn):
        operator.check_database(conn, invited(platform.operator_settings), "bind")
        return operator.bind(conn, ISSUER, "reviewer", None, True)

    return work


def marking_open(platform, *, list_issuer: bool = False):
    """What the mark-open command does (and add-issuer, in the same transaction)."""

    def work(conn):
        operator.check_database(conn, platform.operator_settings, "mark-open")
        operator.mark_open(conn)
        if list_issuer:
            operator.add_issuer(conn, PROJECT, "citizen")

    return work


def stepped(platform, settings, first, second, *, blocked=None) -> Change:
    """``first`` runs and keeps its transaction open, ``second`` must wait for it, then
    ``first`` commits and ``second`` finishes. ``blocked`` finds the waiting backend when
    ``second`` opens its own connection."""
    holder, waiter = session(settings), session(settings)
    try:
        first(holder)
        change = Change(waiter, second)
        change.start()
        (blocked or (lambda: wait_until_blocked(platform.owner, waiter.info.backend_pid)))()
        holder.commit()
        change.finish()
    finally:
        holder.close()
        waiter.close()
    return change


def counts(platform) -> dict:
    return query(
        platform,
        """SELECT (SELECT count(*) FROM platform_mode) AS marked,
                  (SELECT count(*) FROM principals) AS principals,
                  (SELECT count(*) FROM principal_handles) AS handles""",
    )[0]


def test_mark_open_waits_for_an_invited_bind(fresh_platform):
    change = stepped(
        fresh_platform,
        fresh_platform.operator_settings,
        invited_bind(fresh_platform),
        marking_open(fresh_platform),
    )
    assert isinstance(change.error, operator.OperatorError)
    assert "fresh database" in str(change.error)
    assert counts(fresh_platform) == {"marked": 0, "principals": 1, "handles": 0}


def test_an_invited_bind_waits_for_mark_open(fresh_platform):
    change = stepped(
        fresh_platform,
        fresh_platform.operator_settings,
        marking_open(fresh_platform),
        invited_bind(fresh_platform),
    )
    assert isinstance(change.error, DatabaseEnvironmentError)
    assert "marked open" in str(change.error)
    assert counts(fresh_platform) == {"marked": 1, "principals": 0, "handles": 0}


def test_a_direct_bind_waits_for_mark_open_and_gets_a_handle(fresh_platform):
    """Not only through the command line: bind() takes the lock itself (the reverse order is the
    next test)."""
    change = stepped(
        fresh_platform,
        fresh_platform.operator_settings,
        marking_open(fresh_platform, list_issuer=True),
        lambda conn: operator.bind(conn, ISSUER, "first-admin", None, True),
    )
    # The bind waited, saw the open marker and gave the account its handle.
    assert change.error is None, change.error
    assert counts(fresh_platform) == {"marked": 1, "principals": 1, "handles": 1}


def test_a_direct_mark_open_sees_a_bind_in_progress(fresh_platform):
    change = stepped(
        fresh_platform,
        fresh_platform.operator_settings,
        lambda conn: operator.bind(conn, ISSUER, "reviewer", None, True),
        operator.mark_open,
    )
    assert isinstance(change.error, operator.OperatorError)
    assert counts(fresh_platform)["marked"] == 0


class Command(threading.Thread):
    """An operator command on its own thread, so the test can still let go of the lock when the
    command never gives up."""

    def __init__(self, platform, *argv: str):
        super().__init__(daemon=True)
        self.platform, self.argv = platform, argv
        self.code = self.elapsed = None

    def run(self):
        started = time.monotonic()
        self.code = run_operator(self.platform, *self.argv)
        self.elapsed = time.monotonic() - started


def test_mark_open_gives_up_after_the_lock_timeout(fresh_platform, capsys):
    """A's probe on #105: the operator sets its lock_timeout before it waits for the transition
    lock, so a marking behind a checked request gives up after 5 seconds, changes nothing, and
    the next try goes through."""
    request = session(fresh_platform.settings)
    try:
        # What every checked connection holds for its first transaction.
        request.execute("SELECT pg_advisory_xact_lock_shared(%s)", (TRANSITION_LOCK,))
        marking = Command(fresh_platform, "mark-open")
        marking.start()
        marking.join(9)
        gave_up = not marking.is_alive()
    finally:
        request.rollback()
        request.close()
    marking.join(15)
    assert gave_up, "mark-open still waiting after 9 s: no lock_timeout before the transition lock"
    assert marking.code == 3 and 4.5 < marking.elapsed < 8, (marking.code, marking.elapsed)
    assert "nothing was changed, run the command again" in capsys.readouterr().err
    assert counts(fresh_platform)["marked"] == 0
    assert run_operator(fresh_platform, "mark-open") == 0


def local_platform(database):
    """A fresh local database, before mark-hosted: the local tools may use it."""
    return SimpleNamespace(owner=database)


def development_principal(conn) -> None:
    """What the development bootstrap writes first (review/bootstrap.py)."""
    conn.execute(
        """INSERT INTO principals (id, kind, credential_digest, identity_verified)
           VALUES (%s, 'human', %s, true)""",
        (uuid4(), token_digest("prn_" + uuid4().hex)),
    )


def test_mark_hosted_waits_for_a_local_tool(database):
    """The local tool's checked connection holds the lock for the transaction that writes."""
    platform = local_platform(database)
    waiter = session(database)
    try:
        with connection(database) as conn:
            development_principal(conn)
            change = Change(waiter, operator.mark_hosted)
            change.start()
            wait_until_blocked(database, waiter.info.backend_pid)
        change.finish()
    finally:
        waiter.close()
    assert isinstance(change.error, operator.OperatorError)
    assert "development credentials" in str(change.error)
    assert query(platform, "SELECT * FROM database_environment") == []


def advisory_waiter(settings, *, lock_key: int = TRANSITION_LOCK, timeout: float = 10.0):
    """For a second transaction that opens its own connection: wait until some backend waits on
    the specific advisory lock ``lock_key`` (``TRANSITION_LOCK`` by default).

    Uses an autocommit observer connection so PostgreSQL's default
    ``stats_fetch_consistency = 'cache'`` does not freeze ``pg_stat_activity`` at the first poll.
    """

    def wait():
        deadline = time.monotonic() + timeout
        with psycopg.connect(
            str(settings.database_url), autocommit=True, row_factory=dict_row
        ) as conn:
            while time.monotonic() < deadline:
                row = conn.execute(
                    """SELECT count(*) AS n
                       FROM pg_locks l
                       JOIN pg_stat_activity a ON a.pid = l.pid
                       WHERE l.locktype = 'advisory'
                         AND NOT l.granted
                         AND l.objsubid = 1
                         AND ((l.classid::bigint << 32) | l.objid::bigint) = %s
                         AND a.wait_event_type = 'Lock'
                         AND a.wait_event = 'advisory'""",
                    (lock_key,),
                ).fetchone()
                if row["n"]:
                    return
                time.sleep(0.02)
        raise AssertionError("nothing waited on the transition lock")

    return wait


def test_advisory_waiter_ignores_unrelated_advisory_lock(database):
    """An unrelated contended advisory lock must not satisfy the transition-lock observer."""
    other_lock = TRANSITION_LOCK + 1
    holder, waiter = session(database), session(database)
    try:
        holder.execute("SELECT pg_advisory_xact_lock(%s)", (other_lock,))
        change = Change(
            waiter,
            lambda conn: conn.execute("SELECT pg_advisory_xact_lock_shared(%s)", (other_lock,)),
        )
        change.start()
        advisory_waiter(database, lock_key=other_lock, timeout=2.0)()
        with pytest.raises(AssertionError, match="nothing waited on the transition lock"):
            advisory_waiter(database, timeout=0.3)()
        holder.rollback()
        change.finish()
    finally:
        holder.close()
        waiter.close()
    assert change.error is None, change.error


def test_the_development_bootstrap_waits_for_mark_hosted(database, tmp_path):
    platform = local_platform(database)
    local = database.model_copy(update={"development_identity_enabled": True})
    change = stepped(
        platform,
        database,
        operator.mark_hosted,
        lambda _conn: provision(local, tmp_path / "bundle.json"),
        blocked=advisory_waiter(database),
    )
    assert isinstance(change.error, DatabaseEnvironmentError)
    assert "marked hosted" in str(change.error)
    assert query(platform, "SELECT count(*) AS n FROM principals")[0]["n"] == 0
