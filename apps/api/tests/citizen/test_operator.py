"""The operator's open-platform commands, through the command line as the operator session runs
them: the operator's own login with the deployment's grants, the API's identity project.
Provisioning day in order: mark-open, add-issuer, bind the first administrator, grant-admin."""

import pytest
from citizen_platform import ISSUER, OTHER_ISSUER, register, run_operator
from fastapi.testclient import TestClient
from psycopg import sql
from test_hosted_api_integration import as_user
from test_hosted_config import PROJECT

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import operator
from civiscope_api.hosted.environment import DatabaseEnvironmentError
from civiscope_api.main import create_app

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
