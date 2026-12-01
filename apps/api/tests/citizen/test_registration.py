"""POST /me/registration (citizen-platform-api.md, "Account"), as the runtime login with the
deployment's grants. The races are stepped on real locks, like test_lock_order.py: the first
registration holds its transaction open, the second must be seen waiting before the first
commits."""

import re
import time
from uuid import UUID

import psycopg
import pytest
from citizen_platform import (
    ISSUER,
    OTHER_ISSUER,
    TERMS,
    add_issuer,
    address,
    caller,
    make_admin,
    retire_issuer,
    suspend,
)
from fastapi.testclient import TestClient
from psycopg import sql
from test_hosted_api_integration import as_user
from test_lock_order import Change, session, wait_until_blocked

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import accounts, limits
from civiscope_api.hosted import operator
from civiscope_api.main import create_app
from civiscope_api.review.store import ReviewError

pytestmark = pytest.mark.integration

HANDLE = re.compile(r"^citizen-[a-z0-9]{8}$")


def body(**fields) -> dict:
    return {"terms_version": TERMS, "locale": "fr", **fields}


def client(platform, **settings) -> TestClient:
    return TestClient(create_app(platform.settings.model_copy(update=settings)))


def registered(platform, subject: str) -> dict:
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            """SELECT p.id, p.kind, p.enabled, p.identity_verified, p.enrollment, h.handle,
                      c.locale, c.terms_version,
                      (SELECT count(*) FROM admin_grants g WHERE g.principal_id = p.id) AS admin,
                      (SELECT count(*) FROM principal_permissions g
                       WHERE g.principal_id = p.id) AS grants,
                      (SELECT count(*) FROM audit_events a
                       WHERE a.object_id = p.id AND a.action = 'identity.registered') AS audited
               FROM principal_identities i JOIN principals p ON p.id = i.principal_id
               LEFT JOIN principal_handles h ON h.principal_id = p.id
               LEFT JOIN citizen_profiles c ON c.principal_id = p.id
               WHERE i.issuer = %s AND i.subject = %s""",
            (ISSUER, subject),
        ).fetchone()


def test_a_new_citizen_registers_once(open_platform, firebase):
    api = client(open_platform)
    first = api.post("/me/registration", headers=as_user("alice"), json=body())
    assert first.status_code == 201, first.text
    assert first.headers["cache-control"] == "no-store"
    answer = first.json()
    assert set(answer) == {"principal_id", "handle"} and HANDLE.fullmatch(answer["handle"])
    row = registered(open_platform, "alice")
    assert row["id"] == UUID(answer["principal_id"])
    # A self-service human, not verified, with no grant of any kind.
    assert (row["kind"], row["enabled"], row["identity_verified"], row["enrollment"]) == (
        "human",
        True,
        False,
        "self_service",
    )
    assert (row["admin"], row["grants"], row["audited"]) == (0, 0, 1)
    assert (row["locale"], row["terms_version"]) == ("fr", TERMS)
    # A replay: same answer, the locale ignored and the terms not checked.
    again = api.post(
        "/me/registration",
        headers=as_user("alice"),
        json=body(locale="en", terms_version="an-old-version"),
    )
    assert (again.status_code, again.json()) == (200, answer)
    assert registered(open_platform, "alice")["locale"] == "fr"
    assert registered(open_platform, "alice")["audited"] == 1


@pytest.mark.parametrize(
    ("fields", "status", "detail"),
    [
        ({"terms_version": "2025-01-old"}, 409, "Terms changed"),
        ({"locale": "de"}, 422, None),
        ({"locale": None}, 422, None),
        ({"terms_version": "with spaces"}, 422, None),
        ({"extra": "field"}, 422, None),
    ],
)
def test_a_new_registration_needs_current_terms_and_a_locale(
    open_platform, firebase, fields, status, detail
):
    response = client(open_platform).post(
        "/me/registration", headers=as_user("alice"), json=body(**fields)
    )
    assert response.status_code == status
    if detail:
        assert response.json() == {"detail": detail}
    assert registered(open_platform, "alice") is None


def test_the_token_checks_come_first(open_platform, firebase):
    api = client(open_platform)
    firebase.account("unverified", token_email_verified=False)
    firebase.account("phone", sign_in_provider="phone")
    # Google only here (the default): a password session is refused from the token.
    firebase.account("password", sign_in_provider="password")
    firebase.account(
        "linked",
        providers=[("google.com", address("linked")), ("password", address("someone-else"))],
    )
    firebase.account("old", auth_time=int(time.time()) - 31 * 24 * 3600)
    expected = {
        "unverified": (403, "Email verification required"),
        "phone": (401, "Valid sign-in required"),
        "password": (401, "Valid sign-in required"),
        "linked": (403, "Sign-in methods need review"),
        "old": (401, "Valid sign-in required"),
    }
    for subject, (status, detail) in expected.items():
        response = api.post("/me/registration", headers=as_user(subject), json=body())
        assert (response.status_code, response.json()) == (status, {"detail": detail}), subject
        assert registered(open_platform, subject) is None
    # Capitals in the token's address, not in the record's: still the same address.
    firebase.account("mixed", token_email=address("Mixed.Case"), email=address("mixed.case"))
    assert api.post("/me/registration", headers=as_user("mixed"), json=body()).status_code == 201


def test_retired_issuers_identities_and_closed_accounts(open_platform, firebase):
    api = client(open_platform)
    assert api.post("/me/registration", headers=as_user("alice"), json=body()).status_code == 201
    with connection(open_platform.operator_settings) as conn:
        operator.unbind(conn, ISSUER, "alice")
    assert api.post("/me/registration", headers=as_user("alice"), json=body()).json() == {
        "detail": "Participant access required"
    }

    assert api.post("/me/registration", headers=as_user("bob"), json=body()).status_code == 201
    with connection(open_platform.settings) as conn:
        conn.execute("SELECT close_citizen_account(%s, 'bob')", (ISSUER,))
    assert api.post("/me/registration", headers=as_user("bob"), json=body()).json() == {
        "detail": "Account closed"
    }

    # Another project's identities, once that issuer is retired: refused by register_citizen.
    add_issuer(open_platform, retired=True)
    with (
        connection(open_platform.settings) as conn,
        pytest.raises(ReviewError) as refused,
    ):
        accounts.register(
            conn,
            open_platform.settings,
            caller(open_platform.settings, "dave", issuer=OTHER_ISSUER),
            accounts.Registration(terms_version=TERMS, locale="fr"),
        )
    assert (refused.value.status, refused.value.detail) == (401, "Valid sign-in required")

    # The API's own issuer retired: the operator's stop. Every connection refuses the database.
    retire_issuer(open_platform, ISSUER)
    response = api.post("/me/registration", headers=as_user("carol"), json=body())
    assert response.status_code == 503
    assert registered(open_platform, "carol") is None


def pause_registration(platform, enabled: bool) -> None:
    admin = make_admin(platform, f"config-{time.time_ns()}", "admin:config")
    with connection(platform.settings) as conn:
        conn.execute(
            "UPDATE platform_controls SET enabled = %s, updated_by = %s WHERE key = 'registration'",
            (enabled, admin),
        )


def test_paused_or_switched_off_registration(open_platform, firebase):
    api = client(open_platform)
    assert api.post("/me/registration", headers=as_user("alice"), json=body()).status_code == 201
    pause_registration(open_platform, False)
    response = api.post("/me/registration", headers=as_user("bob"), json=body())
    assert (response.status_code, response.json()) == (403, {"detail": "Registration is closed"})
    # Someone already registered gets their account back, paused or not.
    assert api.post("/me/registration", headers=as_user("alice"), json=body()).status_code == 200
    pause_registration(open_platform, True)
    switched_off = client(open_platform, hosted_registration_enabled=False)
    response = switched_off.post("/me/registration", headers=as_user("bob"), json=body())
    assert response.json() == {"detail": "Registration is closed"}
    assert switched_off.post(
        "/me/registration", headers=as_user("alice"), json=body()
    ).status_code == (200)
    assert registered(open_platform, "bob") is None


def test_the_hourly_rate(open_platform, firebase):
    api = client(open_platform, hosted_registrations_per_hour=2)
    for subject in ("alice", "bob"):
        assert api.post("/me/registration", headers=as_user(subject), json=body()).status_code == (
            201
        )
    response = api.post("/me/registration", headers=as_user("carol"), json=body())
    assert response.status_code == 429
    assert response.json() == {"detail": "Admission limit reached"}
    assert int(response.headers["retry-after"]) > 0
    # Replays don't count and aren't refused.
    assert api.post("/me/registration", headers=as_user("alice"), json=body()).status_code == 200


def register_in(conn, platform, subject: str, **settings):
    """The route's transaction, kept open until the test commits it."""
    return accounts.register(
        conn,
        platform.settings.model_copy(update=settings),
        caller(platform.settings, subject),
        accounts.Registration(terms_version=TERMS, locale="fr"),
    )


def test_the_hourly_rate_race(open_platform):
    """Two registrations for the last place: the second waits on the admission lock, then
    counts the first one and is refused."""
    first, second = session(open_platform.settings), session(open_platform.settings)
    try:
        with connection(open_platform.settings) as conn:
            register_in(conn, open_platform, "alice")
        assert register_in(first, open_platform, "bob", hosted_registrations_per_hour=2)["created"]
        change = Change(
            second,
            lambda conn: register_in(conn, open_platform, "carol", hosted_registrations_per_hour=2),
        )
        change.start()
        wait_until_blocked(open_platform.owner, second.info.backend_pid)
        first.commit()
        change.finish()
    finally:
        first.close()
        second.close()
    assert isinstance(change.error, ReviewError) and change.error.status == 429
    assert registered(open_platform, "carol") is None


def test_parallel_first_registrations_of_one_uid(open_platform):
    """The second waits for the first, then gets the first one's account as a replay."""
    first, second = session(open_platform.settings), session(open_platform.settings)
    try:
        created = register_in(first, open_platform, "alice")
        change = Change(second, lambda conn: register_in(conn, open_platform, "alice"))
        change.start()
        wait_until_blocked(open_platform.owner, second.info.backend_pid)
        first.commit()
        change.finish()
    finally:
        first.close()
        second.close()
    assert change.error is None
    assert created["created"] and not change.result["created"]
    assert change.result["registered_principal_id"] == created["registered_principal_id"]
    assert change.result["registered_handle"] == created["registered_handle"]


def test_parallel_calls_of_the_function_itself(open_platform):
    """Without the route's admission lock, register_citizen's own lock decides."""
    query = "SELECT * FROM register_citizen(%s, 'alice', %s, 'fr')"
    first, second = session(open_platform.settings), session(open_platform.settings)
    try:
        created = first.execute(query, (ISSUER, TERMS)).fetchone()
        change = Change(second, lambda conn: conn.execute(query, (ISSUER, TERMS)).fetchone())
        change.start()
        wait_until_blocked(open_platform.owner, second.info.backend_pid)
        first.commit()
        change.finish()
    finally:
        first.close()
        second.close()
    assert change.error is None and not change.result["created"]
    assert change.result["registered_principal_id"] == created["registered_principal_id"]


def collide(platform, times: int, sequence: str) -> None:
    """The next ``times`` handle inserts fail as a collision would. A sequence counts them: a
    sequence isn't rolled back with the savepoint the retry runs in."""
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute(
            sql.SQL(
                """CREATE SEQUENCE {seq};
                CREATE FUNCTION collide_handle() RETURNS trigger LANGUAGE plpgsql
                SECURITY DEFINER SET search_path FROM CURRENT AS $$
                BEGIN
                    IF nextval({name}) <= {times} THEN
                        RAISE unique_violation USING CONSTRAINT = 'principal_handles_handle_key',
                            MESSAGE = 'duplicate handle (test)';
                    END IF;
                    RETURN NEW;
                END $$;
                CREATE TRIGGER collide_handle BEFORE INSERT ON principal_handles
                FOR EACH ROW EXECUTE FUNCTION collide_handle();"""
            ).format(
                seq=sql.Identifier(sequence),
                name=sql.Literal(sequence),
                times=sql.Literal(times),
            )
        )


def drop_collisions(platform, sequence: str) -> None:
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute("DROP TRIGGER collide_handle ON principal_handles")
        conn.execute("DROP FUNCTION collide_handle()")
        conn.execute(sql.SQL("DROP SEQUENCE {}").format(sql.Identifier(sequence)))


def test_a_handle_collision_is_retried(open_platform, firebase):
    api = client(open_platform)
    collide(open_platform, 4, "four_collisions")
    try:
        response = api.post("/me/registration", headers=as_user("alice"), json=body())
        assert response.status_code == 201, response.text
        assert HANDLE.fullmatch(response.json()["handle"])
    finally:
        drop_collisions(open_platform, "four_collisions")
    collide(open_platform, 5, "five_collisions")
    try:
        response = api.post("/me/registration", headers=as_user("bob"), json=body())
        # After 5 tries: nothing written, and the citizen is told to try later.
        assert (response.status_code, response.json()) == (
            503,
            {"detail": "Citizen accounts are unavailable"},
        )
        assert registered(open_platform, "bob") is None
    finally:
        drop_collisions(open_platform, "five_collisions")


def test_the_runtime_still_cannot_write_accounts(open_platform):
    """Registration goes through the function only: the runtime login has no direct way."""
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        connection(open_platform.settings) as conn,
    ):
        conn.execute(
            """INSERT INTO principals (id, kind, enabled, identity_verified, enrollment)
               VALUES (gen_random_uuid(), 'human', true, false, 'self_service')"""
        )


def test_a_replay_is_checked_like_any_request(open_platform, firebase):
    """D's finding on #105: a replay answered 200 with the account to a session that every
    other route refuses. It still skips the pause, the terms and the hourly rate."""
    api = client(open_platform)
    for subject in ("alice", "bob", "carol"):
        assert api.post("/me/registration", headers=as_user(subject), json=body()).status_code == (
            201
        )
    # Signed out everywhere, then the old session refreshed: a new iat, the old auth_time.
    assert api.post("/me/sessions/revoke", headers=as_user("alice")).status_code == 204
    firebase.account("alice", issued_at=int(time.time()) + 1)
    response = api.post("/me/registration", headers=as_user("alice"), json=body())
    assert (response.status_code, response.json()) == (401, {"detail": "Valid sign-in required"})
    assert api.get("/me", headers=as_user("alice")).status_code == 401

    # Disabled by the operator in the database (the Firebase account is still fine).
    bob = registered(open_platform, "bob")["id"]
    with connection(open_platform.operator_settings) as conn:
        operator.set_enabled(conn, bob, False)
    response = api.post("/me/registration", headers=as_user("bob"), json=body())
    assert (response.status_code, response.json()) == (
        403,
        {"detail": "Participant access required"},
    )

    admin = make_admin(open_platform, "admin", "admin:accounts")
    suspend(open_platform, admin, registered(open_platform, "carol")["id"])
    response = api.post("/me/registration", headers=as_user("carol"), json=body())
    assert (response.status_code, response.json()) == (403, {"detail": "Account suspended"})

    # An authorized replay still gets its account back while registration is paused, with old
    # terms and over the hourly rate.
    firebase.account("alice", auth_time=int(time.time()) + 2)
    pause_registration(open_platform, False)
    full = client(open_platform, hosted_registrations_per_hour=1)
    response = full.post(
        "/me/registration", headers=as_user("alice"), json=body(terms_version="2025-01-old")
    )
    assert response.status_code == 200, response.text
    assert response.json()["handle"] == registered(open_platform, "alice")["handle"]


@pytest.mark.parametrize("disabled", [False, True])
def test_a_registration_that_loses_to_a_bind_is_checked_as_a_replay(
    open_platform, firebase, monkeypatch, disabled
):
    """A's probe on #105: the identity is unknown when the route looks, then the operator binds
    it (and maybe disables it) before register_citizen runs. The function answers created =
    false, and the route loads the caller like on any replay."""
    admit_registration = limits.admit_registration
    bound = {}

    def bind_meanwhile(conn, settings):
        with connection(open_platform.operator_settings) as op:
            operator.check_database(op, open_platform.operator_settings, "bind")
            bound["id"] = operator.bind(op, ISSUER, "dave", None, True)
            if disabled:
                operator.set_enabled(op, bound["id"], False)
        return admit_registration(conn, settings)

    monkeypatch.setattr(limits, "admit_registration", bind_meanwhile)
    response = client(open_platform).post("/me/registration", headers=as_user("dave"), json=body())
    row = registered(open_platform, "dave")
    if disabled:
        assert (response.status_code, response.json()) == (
            403,
            {"detail": "Participant access required"},
        )
    else:
        assert response.status_code == 200, response.text
        assert response.json() == {"principal_id": str(bound["id"]), "handle": row["handle"]}
    # The operator's account, with nothing registered on top of it.
    assert row["id"] == bound["id"] and row["enrollment"] == "operator"
    assert (row["locale"], row["audited"]) == (None, 0)
