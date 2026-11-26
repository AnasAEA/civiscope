"""Migration 0011 and the grants file against PostgreSQL, logged in as the deployed roles.

What the runtime can't do by itself (create accounts, close them, cut sessions) goes through the
four SECURITY DEFINER functions, owned by civiscope_registrar and executable by the runtime only.
Everything else the triggers check, whoever writes.
"""

import threading
from uuid import uuid4

import psycopg
import pytest
from citizen_platform import (
    ISSUER,
    OTHER_ISSUER,
    TERMS,
    make_admin,
    moderate,
    register,
    suspend,
)

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import modes
from civiscope_api.hosted.environment import DatabaseEnvironmentError

pytestmark = pytest.mark.integration

DEFINER_FUNCTIONS = {
    "register_citizen(text,text,text,text)",
    "revoke_own_sessions(text,text)",
    "close_citizen_account(text,text)",
    "admin_cut_sessions(uuid,uuid)",
}
FUNCTION_ACL = """SELECT p.oid::regprocedure::text AS signature, p.prosecdef,
        pg_get_userbyid(p.proowner) AS owner, p.proacl::text AS acl,
        -- No ACL means the default one, where PUBLIC (grantee 0) can execute.
        p.proacl IS NULL OR EXISTS (SELECT 1 FROM aclexplode(p.proacl) a WHERE a.grantee = 0)
            AS public,
        has_function_privilege('civiscope_runtime', p.oid, 'EXECUTE') AS runtime,
        has_function_privilege('civiscope_read_only', p.oid, 'EXECUTE') AS read_only,
        has_function_privilege('civiscope_operator', p.oid, 'EXECUTE') AS operator
    FROM pg_proc p WHERE p.pronamespace = (SELECT oid FROM pg_namespace
                                           WHERE nspname = current_schema())"""


def functions(settings) -> dict[str, dict]:
    with connection(settings, environment_check=False) as conn:
        rows = conn.execute(FUNCTION_ACL).fetchall()
    return {row["signature"].replace(", ", ","): row for row in rows}


def run(settings, statement: str, params=()):
    with connection(settings) as conn:
        return conn.execute(statement, params)


def test_only_the_runtime_executes_the_definer_functions(open_platform):
    found = functions(open_platform.owner)
    definers = {name for name, row in found.items() if row["prosecdef"]}
    assert definers == DEFINER_FUNCTIONS
    for name in DEFINER_FUNCTIONS:
        row = found[name]
        assert row["owner"] == "civiscope_registrar"
        assert (row["runtime"], row["read_only"], row["operator"]) == (True, False, False)
        assert not row["public"]


def test_earlier_functions_keep_their_default_privileges(open_platform):
    """No blanket REVOKE: functions from earlier migrations still have the default ACL (NULL,
    meaning PUBLIC can execute), so nothing that calls them changes."""
    changed = {name for name, row in functions(open_platform.owner).items() if row["acl"]}
    assert changed - DEFINER_FUNCTIONS == {
        name
        for name in changed
        if name.startswith("citizen_")  # 0011's trigger functions, revoked one by one
    }
    earlier = [
        name
        for name, row in functions(open_platform.owner).items()
        if not name.startswith("citizen_") and name not in DEFINER_FUNCTIONS
    ]
    assert earlier  # refuse_history_change, forbid_environment_change, ...
    assert all(functions(open_platform.owner)[name]["acl"] is None for name in earlier)


def test_read_only_login_refuses_an_executable_definer_function(open_platform):
    with connection(open_platform.read_only_settings) as conn:
        assert modes.check_login(conn, open_platform.read_only_settings) is None
    run(
        open_platform.owner,
        "GRANT EXECUTE ON FUNCTION register_citizen(text, text, text, text) TO civiscope_read_only",
    )
    with (
        connection(open_platform.read_only_settings, environment_check=False) as conn,
    ):
        problem = modes.check_login(conn, open_platform.read_only_settings)
    assert "register_citizen(text,text,text,text)" in problem.replace(", ", ",")


RUNTIME_REFUSED = [
    "INSERT INTO admin_grants (principal_id, permission) VALUES (%(p)s, 'admin:config')",
    "INSERT INTO identity_issuers (issuer, label) VALUES ('https://securetoken.google.com/"
    "civiscope-evil', 'x')",
    "INSERT INTO platform_mode (mode) VALUES ('open')",
    "INSERT INTO principal_handles (principal_id, handle) VALUES (%(p)s, 'citizen-aaaaaaaa')",
    "INSERT INTO citizen_profiles (principal_id, locale, terms_version) VALUES (%(p)s, 'fr', 'x')",
    "UPDATE principals SET closed_at = now() WHERE id = %(p)s",
    "UPDATE principals SET identity_verified = true WHERE id = %(p)s",
    "UPDATE principal_identities SET tokens_valid_after = now() WHERE principal_id = %(p)s",
    "UPDATE admin_grants SET revoked_at = now()",
    "DELETE FROM moderation_actions",
    "UPDATE comments SET body = 'changed'",
    "DELETE FROM citizen_profiles",
]


@pytest.mark.parametrize("statement", RUNTIME_REFUSED)
def test_runtime_never_writes_authority_tables(open_platform, statement):
    principal_id = register(open_platform.settings, "alice")["registered_principal_id"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(open_platform.settings, statement, {"p": principal_id})


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO comment_retractions (comment_id, retracted_by) VALUES (%(p)s, %(p)s)",
        "INSERT INTO account_restrictions (id, principal_id, kind, reason_code, note, actor_id) "
        "VALUES (%(p)s, %(p)s, 'suspended', 'x', 'x', %(p)s)",
        "UPDATE platform_controls SET enabled = false",
        "SELECT * FROM register_citizen('a', 'b', 'c', 'fr')",
    ],
)
def test_operator_does_not_participate_or_moderate(open_platform, statement):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        run(open_platform.operator_settings, statement, {"p": uuid4()})


def test_registration_creates_one_account_with_a_handle(open_platform):
    first = register(open_platform.settings, "alice", locale="en")
    again = register(open_platform.settings, "alice")
    assert first["created"] and not again["created"]
    assert again["registered_principal_id"] == first["registered_principal_id"]
    assert again["registered_handle"] == first["registered_handle"]
    with connection(open_platform.owner, environment_check=False) as conn:
        principal = conn.execute(
            "SELECT * FROM principals WHERE id = %s", (first["registered_principal_id"],)
        ).fetchone()
        profile = conn.execute(
            "SELECT * FROM citizen_profiles WHERE principal_id = %s", (principal["id"],)
        ).fetchone()
        audit = conn.execute(
            "SELECT action FROM audit_events WHERE object_id = %s", (principal["id"],)
        ).fetchall()
    assert principal["enrollment"] == "self_service"
    assert principal["enabled"] and not principal["identity_verified"]
    assert (profile["locale"], profile["terms_version"]) == ("en", TERMS)
    assert [row["action"] for row in audit] == ["identity.registered"]


def test_parallel_first_registrations_make_one_account(open_platform):
    results, errors = [], []
    barrier = threading.Barrier(4)

    def attempt():
        barrier.wait()
        try:
            results.append(register(open_platform.settings, "racer"))
        except Exception as error:  # noqa: BLE001 - reported below
            errors.append(error)

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len({row["registered_principal_id"] for row in results}) == 1
    assert sorted(row["created"] for row in results) == [False, False, False, True]


@pytest.mark.parametrize(("collisions", "sqlstate"), [(4, None), (5, "CV004")])
def test_registration_retries_a_taken_handle(open_platform, collisions, sqlstate):
    """A test-only trigger makes the first handle inserts collide."""
    with connection(open_platform.owner, environment_check=False) as conn:
        schema = conn.execute("SELECT current_schema() AS s").fetchone()["s"]
        conn.execute(
            psycopg.sql.SQL(
                """CREATE SEQUENCE {schema}.handle_collisions;
                   GRANT USAGE ON SEQUENCE {schema}.handle_collisions TO civiscope_registrar;
                   CREATE FUNCTION {schema}.collide() RETURNS trigger LANGUAGE plpgsql AS $$
                   BEGIN
                       IF nextval('{schema}.handle_collisions') <= {collisions} THEN
                           RAISE unique_violation USING MESSAGE = 'test collision';
                       END IF;
                       RETURN NEW;
                   END $$;
                   CREATE TRIGGER collide BEFORE INSERT ON {schema}.principal_handles
                       FOR EACH ROW EXECUTE FUNCTION {schema}.collide();"""
            ).format(
                schema=psycopg.sql.Identifier(schema),
                collisions=psycopg.sql.Literal(collisions),
            )
        )
    if sqlstate is None:
        assert register(open_platform.settings, "unlucky")["created"]
    else:
        with pytest.raises(psycopg.Error) as refused:
            register(open_platform.settings, "unlucky")
        assert refused.value.sqlstate == sqlstate
        # Nothing half-made stays behind.
        with connection(open_platform.owner, environment_check=False) as conn:
            assert (
                conn.execute(
                    "SELECT count(*) AS n FROM principal_identities WHERE subject = 'unlucky'"
                ).fetchone()["n"]
                == 0
            )


def test_functions_refuse_a_database_that_is_not_open(invited_platform):
    for statement in (
        f"SELECT * FROM register_citizen('{ISSUER}', 'alice', 'v1', 'fr')",
        f"SELECT revoke_own_sessions('{ISSUER}', 'alice')",
        f"SELECT close_citizen_account('{ISSUER}', 'alice')",
        f"SELECT admin_cut_sessions('{uuid4()}', '{uuid4()}')",
    ):
        with pytest.raises(psycopg.Error) as refused:
            run(invited_platform.settings, statement)
        assert refused.value.sqlstate == "CV002", statement


def add_other_issuer(platform, *, retired: bool) -> None:
    with connection(platform.operator_settings) as conn:
        conn.execute(
            "INSERT INTO identity_issuers (issuer, label) VALUES (%s, 'other')", (OTHER_ISSUER,)
        )
        if retired:
            conn.execute(
                "UPDATE identity_issuers SET retired_at = now() WHERE issuer = %s", (OTHER_ISSUER,)
            )


def test_registration_needs_a_listed_current_issuer(open_platform):
    with pytest.raises(psycopg.Error) as refused:
        register(open_platform.settings, "alice", issuer=OTHER_ISSUER)
    assert refused.value.sqlstate == "CV003"
    add_other_issuer(open_platform, retired=True)
    with pytest.raises(psycopg.Error) as refused:
        register(open_platform.settings, "alice", issuer=OTHER_ISSUER)
    assert refused.value.sqlstate == "CV003"


def test_retiring_the_configured_issuer_stops_the_api(open_platform):
    """The API's own project retired: every connection is refused, not only registration."""
    run(open_platform.operator_settings, "UPDATE identity_issuers SET retired_at = now()")
    with pytest.raises(DatabaseEnvironmentError, match="listed, current issuer"):
        register(open_platform.settings, "alice")


def test_open_database_only_binds_listed_issuers(open_platform):
    """The operator's bind goes through the same rule as registration."""
    with pytest.raises(psycopg.errors.RaiseException, match="listed, current issuer"):
        run(
            open_platform.operator_settings,
            """WITH p AS (INSERT INTO principals (id, kind, credential_digest, enabled,
                                                 identity_verified)
                          VALUES (gen_random_uuid(), 'human', NULL, true, true) RETURNING id)
               INSERT INTO principal_identities (issuer, subject, principal_id)
               SELECT %s, 'outsider', id FROM p""",
            (OTHER_ISSUER,),
        )


def test_issuers_are_retired_once_and_never_removed(open_platform):
    add_other_issuer(open_platform, retired=True)
    with pytest.raises(psycopg.errors.RaiseException, match="only ever retired"):
        run(
            open_platform.operator_settings,
            "UPDATE identity_issuers SET retired_at = now() WHERE issuer = %s",
            (OTHER_ISSUER,),
        )
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        run(open_platform.owner, "DELETE FROM identity_issuers")


def test_closing_an_account(open_platform):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    run(
        open_platform.settings,
        "INSERT INTO investigation_follows VALUES (%s, %s)",
        (alice, open_platform.investigation_id),
    )
    closed = run(
        open_platform.settings, "SELECT close_citizen_account(%s, 'alice') AS id", (ISSUER,)
    ).fetchone()["id"]
    assert closed == alice
    with connection(open_platform.owner, environment_check=False) as conn:
        row = conn.execute(
            """SELECT p.enabled, p.closed_at, i.revoked_at, h.handle,
                      (SELECT count(*) FROM citizen_profiles WHERE principal_id = p.id) AS profiles,
                      (SELECT count(*) FROM investigation_follows WHERE principal_id = p.id)
                          AS follows
               FROM principals p JOIN principal_identities i ON i.principal_id = p.id
               JOIN principal_handles h ON h.principal_id = p.id WHERE p.id = %s""",
            (alice,),
        ).fetchone()
    assert not row["enabled"] and row["closed_at"] and row["revoked_at"]
    assert row["handle"].startswith("citizen-")  # kept: old contributions still show it
    assert (row["profiles"], row["follows"]) == (0, 0)
    for statement in (
        f"SELECT close_citizen_account('{ISSUER}', 'alice')",
        f"SELECT * FROM register_citizen('{ISSUER}', 'alice', 'v1', 'fr')",
        f"SELECT revoke_own_sessions('{ISSUER}', 'alice')",
    ):
        with pytest.raises(psycopg.Error) as refused:
            run(open_platform.settings, statement)
        assert refused.value.sqlstate == "CV001", statement
    with pytest.raises(psycopg.errors.RaiseException, match="closing is final"):
        run(open_platform.owner, "UPDATE principals SET closed_at = NULL WHERE id = %s", (alice,))


def test_closing_is_refused_for_admins_operator_accounts_and_suspensions(open_platform):
    make_admin(open_platform, "admin", "admin:accounts")
    with pytest.raises(psycopg.Error) as refused:
        run(open_platform.settings, f"SELECT close_citizen_account('{ISSUER}', 'admin')")
    assert refused.value.sqlstate == "CV010"
    moderator = make_admin(open_platform, "moderator", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    suspend(open_platform, moderator, bob)
    with pytest.raises(psycopg.Error) as refused:
        run(open_platform.settings, f"SELECT close_citizen_account('{ISSUER}', 'bob')")
    assert refused.value.sqlstate == "CV011"


def test_own_session_cut_off_only_moves_forward(open_platform):
    register(open_platform.settings, "alice")
    cut = "SELECT tokens_valid_after AS t FROM principal_identities WHERE subject = 'alice'"
    run(open_platform.settings, f"SELECT revoke_own_sessions('{ISSUER}', 'alice')")
    first = run(open_platform.settings, cut).fetchone()["t"]
    run(open_platform.settings, f"SELECT revoke_own_sessions('{ISSUER}', 'alice')")
    assert run(open_platform.settings, cut).fetchone()["t"] > first
    with pytest.raises(psycopg.Error) as refused:
        run(open_platform.settings, f"SELECT revoke_own_sessions('{ISSUER}', 'nobody')")
    assert refused.value.sqlstate == "CV006"


def test_admin_cut_sessions(open_platform):
    admin = make_admin(open_platform, "admin", "admin:accounts")
    other_admin = make_admin(open_platform, "other", "admin:audit")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    for actor, target, sqlstate in (
        (bob, admin, "CV020"),
        (admin, other_admin, "CV021"),
        (admin, uuid4(), "CV007"),
    ):
        with pytest.raises(psycopg.Error) as refused:
            run(open_platform.settings, "SELECT admin_cut_sessions(%s, %s)", (actor, target))
        assert refused.value.sqlstate == sqlstate
    run(open_platform.settings, "SELECT admin_cut_sessions(%s, %s)", (admin, bob))
    row = run(
        open_platform.settings,
        """SELECT i.tokens_valid_after, a.actor_principal_id FROM principal_identities i
           JOIN audit_events a ON a.object_id = i.principal_id AND a.action = 'sessions.cut'
           WHERE i.principal_id = %s""",
        (bob,),
    ).fetchone()
    assert row["tokens_valid_after"] is not None and row["actor_principal_id"] == admin


def test_admin_grants_come_from_the_operator_for_verified_people(open_platform):
    citizen = register(open_platform.settings, "alice")["registered_principal_id"]
    with pytest.raises(psycopg.errors.RaiseException, match="verified, open person"):
        run(
            open_platform.operator_settings,
            "INSERT INTO admin_grants (principal_id, permission) VALUES (%s, 'admin:audit')",
            (citizen,),
        )
    admin = make_admin(open_platform, "admin", "admin:audit")
    with connection(open_platform.owner, environment_check=False) as conn:
        grant = conn.execute(
            "SELECT granted_by_role FROM admin_grants WHERE principal_id = %s", (admin,)
        ).fetchone()
    assert grant["granted_by_role"].startswith("civiscope_operator_")
    revoke = "UPDATE admin_grants SET revoked_at = now() WHERE principal_id = %s"
    run(open_platform.operator_settings, revoke, (admin,))
    with pytest.raises(psycopg.errors.RaiseException, match="only ever revoked"):
        run(open_platform.operator_settings, revoke, (admin,))


def test_restrictions_need_an_active_accounts_admin_and_lift_once(open_platform):
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    carol = register(open_platform.settings, "carol")["registered_principal_id"]
    with pytest.raises(psycopg.errors.RaiseException, match="admin:accounts"):
        suspend(open_platform, carol, bob)
    admin = make_admin(open_platform, "admin", "admin:accounts")
    other_admin = make_admin(open_platform, "other", "admin:audit")
    with pytest.raises(psycopg.errors.RaiseException, match="managed by the operator"):
        suspend(open_platform, admin, other_admin)
    restriction = suspend(open_platform, admin, bob)
    lift = "UPDATE account_restrictions SET lifted_at = now(), lifted_by = %s WHERE id = %s"
    with pytest.raises(psycopg.errors.RaiseException, match="admin:accounts"):
        run(open_platform.settings, lift, (carol, restriction))
    run(open_platform.settings, lift, (admin, restriction))
    with pytest.raises(psycopg.errors.RaiseException, match="only ever lifted"):
        run(open_platform.settings, lift, (admin, restriction))
    # A suspended administrator's grants stop counting.
    holder = make_admin(open_platform, "holder", "admin:accounts")
    run(
        open_platform.operator_settings,
        "UPDATE admin_grants SET revoked_at = now() WHERE principal_id = %s",
        (other_admin,),
    )
    suspend(open_platform, admin, other_admin)
    with pytest.raises(psycopg.errors.RaiseException, match="admin:accounts"):
        suspend(open_platform, other_admin, holder)


def test_platform_controls_need_admin_config(open_platform):
    citizen = register(open_platform.settings, "alice")["registered_principal_id"]
    pause = "UPDATE platform_controls SET enabled = false, updated_by = %s WHERE key = 'comments'"
    with pytest.raises(psycopg.errors.RaiseException, match="admin:config"):
        run(open_platform.settings, pause, (citizen,))
    admin = make_admin(open_platform, "admin", "admin:config")
    run(open_platform.settings, pause, (admin,))
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        run(open_platform.owner, "DELETE FROM platform_controls WHERE key = 'comments'")


def test_moderation_actions_and_states(open_platform):
    investigation = open_platform.investigation_id
    citizen = register(open_platform.settings, "alice")["registered_principal_id"]
    with pytest.raises(psycopg.errors.RaiseException, match="admin:investigations"):
        moderate(open_platform, citizen, "investigation", investigation, "lock")
    moderator = make_admin(open_platform, "moderator", "admin:moderation")
    with pytest.raises(psycopg.errors.RaiseException, match="admin:investigations"):
        moderate(open_platform, moderator, "investigation", investigation, "lock")
    with pytest.raises(psycopg.errors.RaiseException, match="not in this investigation"):
        moderate(open_platform, moderator, "comment", uuid4(), "hide")
    moderate(open_platform, moderator, "investigation", investigation, "hide")
    keeper = make_admin(open_platform, "keeper", "admin:investigations")
    moderate(open_platform, keeper, "investigation", investigation, "lock")
    state = run(open_platform.settings, "SELECT hidden, locked FROM content_states").fetchone()
    assert (state["hidden"], state["locked"]) == (True, True)
    # A state that doesn't follow its action, or an older action, is refused.
    with pytest.raises(psycopg.errors.RaiseException, match="new action on the same target"):
        run(open_platform.settings, "UPDATE content_states SET hidden = false")
    first = run(
        open_platform.settings,
        "SELECT id FROM moderation_actions ORDER BY created_at LIMIT 1",
    ).fetchone()["id"]
    with pytest.raises(psycopg.errors.RaiseException, match="newest action"):
        run(open_platform.settings, "UPDATE content_states SET last_action_id = %s", (first,))


def test_append_only_participation(open_platform):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    request_id = uuid4()
    run(
        open_platform.settings,
        """INSERT INTO moderation_requests (id, kind, requester_id, target_kind, target_id,
               investigation_id, reason_code, idempotency_key, payload_fingerprint)
           VALUES (%s, 'flag', %s, 'investigation', %s, %s, 'spam', 'key-00000001', 'fp')""",
        (request_id, alice, open_platform.investigation_id, open_platform.investigation_id),
    )
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        run(open_platform.owner, "UPDATE moderation_requests SET note = 'x'")
    with pytest.raises(psycopg.errors.RaiseException, match="admin:moderation"):
        run(
            open_platform.settings,
            """INSERT INTO moderation_resolutions (request_id, outcome, note, resolved_by)
               VALUES (%s, 'dismissed', 'no', %s)""",
            (request_id, alice),
        )
    moderator = make_admin(open_platform, "moderator", "admin:moderation")
    with pytest.raises(psycopg.errors.RaiseException, match="does not apply"):
        run(
            open_platform.settings,
            """INSERT INTO moderation_resolutions (request_id, outcome, note, resolved_by)
               VALUES (%s, 'upheld', 'no', %s)""",
            (request_id, moderator),
        )
