"""GET /me, POST /me/sessions/revoke and POST /me/close (citizen-platform-api.md, "Account"),
through the app with the deployment's grants. The last tests step through the lock order rule
for the two self-service changes: they load the caller without a lock and let the function
lock the account."""

import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from citizen_platform import (
    CITIZEN_FIXTURE,
    ISSUER,
    TERMS,
    address,
    caller,
    make_admin,
    suspend,
)
from fastapi.testclient import TestClient
from test_hosted_api_integration import as_user
from test_lock_order import Change, session, wait_until_blocked

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import accounts, policy
from civiscope_api.hosted import operator
from civiscope_api.main import create_app
from civiscope_api.review.store import ReviewError

pytestmark = pytest.mark.integration

CLOSE = {"confirm": "close"}


def client(platform, settings=None) -> TestClient:
    return TestClient(create_app(settings or platform.settings))


def sign_up(api: TestClient, subject: str) -> UUID:
    response = api.post(
        "/me/registration", headers=as_user(subject), json={"terms_version": TERMS, "locale": "en"}
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["principal_id"])


def answer(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]


def signed_in(firebase, subject: str, seconds_ago: int) -> None:
    firebase.account(subject, auth_time=int(time.time()) - seconds_ago)


def test_me_for_a_new_citizen(open_platform, firebase):
    api = client(open_platform)
    principal_id = sign_up(api, "alice")
    response = api.get("/me", headers=as_user("alice"))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    me = response.json()
    assert UUID(me.pop("principal_id")) == principal_id
    assert me.pop("handle").startswith("citizen-")
    assert me == {
        "locale": "en",
        "account_type": "citizen",
        "admin_permissions": [],
        "status": "active",
        "restriction": None,
        "trust": "new",
        "access_mode": "read_write",
        "stage": "rehearsal",
        "controls": dict.fromkeys(
            ("registration", "investigations", "contributions", "corrections", "comments"), True
        ),
        # The new tier's limits, nothing used yet, so nothing resets.
        "limits": {
            kind: {"used": 0, "limit": limit, "resets_at": None}
            for kind, limit in {
                "investigations": 1,
                "contributions": 3,
                "corrections": 2,
                "comments": 10,
                "moderation_requests": 5,
            }.items()
        },
        "collections": [{"collection_id": CITIZEN_FIXTURE.name, "work": "synthetic"}],
    }


def test_resets_at_follows_the_oldest_counted_action(open_platform, firebase):
    api = client(open_platform)
    principal_id = sign_up(api, "alice")
    with connection(open_platform.settings) as conn:
        created = conn.execute(
            """INSERT INTO moderation_requests (id, kind, requester_id, target_kind, target_id,
                   investigation_id, reason_code, idempotency_key, payload_fingerprint)
               VALUES (%s, 'flag', %s, 'investigation', %s, %s, 'spam', 'flag-key-1', 'fp')
               RETURNING created_at""",
            (uuid4(), principal_id, open_platform.investigation_id, open_platform.investigation_id),
        ).fetchone()["created_at"]
    limits = api.get("/me", headers=as_user("alice")).json()["limits"]
    assert limits["moderation_requests"]["used"] == 1
    assert datetime.fromisoformat(limits["moderation_requests"]["resets_at"]) == created + (
        timedelta(hours=24)
    )
    assert limits["comments"]["resets_at"] is None


def test_me_for_a_suspended_citizen(open_platform, firebase):
    api = client(open_platform)
    admin = make_admin(open_platform, "admin", "admin:accounts")
    bob = sign_up(api, "bob")
    ends_at = datetime.now(UTC) + timedelta(days=2)
    suspend(open_platform, admin, bob, ends_at=ends_at)
    me = api.get("/me", headers=as_user("bob")).json()
    assert me["status"] == "suspended"
    assert me["restriction"]["kind"] == "suspended"
    assert me["restriction"]["reason_code"] == "abuse"
    assert datetime.fromisoformat(me["restriction"]["ends_at"]) == ends_at
    # Everywhere else: suspended. Except cutting their own sessions.
    assert answer(api.get("/me/receipts", headers=as_user("bob"))) == (403, "Account suspended")
    assert api.post("/me/sessions/revoke", headers=as_user("bob")).status_code == 204


def test_me_for_administrators(open_platform, firebase):
    api = client(open_platform)
    make_admin(open_platform, "admin", "admin:config", "admin:audit")
    me = api.get("/me", headers=as_user("admin")).json()
    assert (me["account_type"], me["admin_permissions"]) == (
        "administrator",
        ["admin:audit", "admin:config"],
    )
    # One of the first administrators, bound by the operator: a handle, no citizen profile.
    with connection(open_platform.operator_settings) as conn:
        bound = operator.bind(conn, ISSUER, "first-admin", None, True)
        operator.grant_admin(conn, bound, "admin:moderation")
    me = api.get("/me", headers=as_user("first-admin")).json()
    assert UUID(me["principal_id"]) == bound
    assert me["handle"].startswith("citizen-") and me["locale"] is None
    assert me["admin_permissions"] == ["admin:moderation"]


def test_me_in_read_only_mode(open_platform, firebase):
    sign_up(client(open_platform), "alice")
    me = client(open_platform, open_platform.read_only_settings).get(
        "/me", headers=as_user("alice")
    )
    assert me.status_code == 200, me.text
    assert (me.json()["access_mode"], me.json()["collections"]) == ("read_only", [])


def test_google_only_refuses_password_sessions_of_registered_accounts(open_platform, firebase):
    """HOSTED_SIGN_IN_PROVIDERS left at Google only. A citizen and an administrator who registered
    with Google, then a session of the same accounts signed in with the password they also have
    linked: refused on every route, and nothing it asked for happened."""
    api = client(open_platform)
    alice = sign_up(api, "alice")
    make_admin(open_platform, "admin", "admin:accounts")
    for subject in ("alice", "admin"):
        firebase.account(
            subject,
            providers=[("google.com", address(subject)), ("password", address(subject))],
        )
        assert api.get("/me", headers=as_user(subject)).status_code == 200
        firebase.account(subject, sign_in_provider="password")
    refused = (401, "Valid sign-in required")
    assert answer(api.get("/me", headers=as_user("alice"))) == refused
    assert answer(api.post("/me/sessions/revoke", headers=as_user("alice"))) == refused
    assert answer(api.post("/me/close", headers=as_user("alice"), json=CLOSE)) == refused
    assert answer(api.get("/admin/accounts", headers=as_user("admin"))) == refused
    # Still open, sessions not cut: the Google session of the same accounts works as before.
    row = closed(open_platform, alice)
    assert row["enabled"] and row["closed_at"] is None and row["revoked_at"] is None
    for subject in ("alice", "admin"):
        firebase.account(subject, sign_in_provider="google.com")
    assert api.get("/me", headers=as_user("alice")).status_code == 200
    assert api.get("/admin/accounts", headers=as_user("admin")).status_code == 200
    # With password listed, the same password session is a normal session again.
    full = open_platform.settings.model_copy(
        update={"hosted_sign_in_providers": ("google.com", "password")}
    )
    firebase.account("alice", sign_in_provider="password")
    assert client(open_platform, full).get("/me", headers=as_user("alice")).status_code == 200


def test_me_before_registration(open_platform, firebase):
    assert answer(client(open_platform).get("/me", headers=as_user("alice"))) == (
        403,
        "Registration required",
    )


def test_sign_out_everywhere(open_platform, firebase):
    api = client(open_platform)
    sign_up(api, "alice")
    response = api.post("/me/sessions/revoke", headers=as_user("alice"))
    assert response.status_code == 204
    assert response.headers["cache-control"] == "no-store"
    # This session too, and every other one signed in before now.
    assert answer(api.get("/me", headers=as_user("alice"))) == (401, "Valid sign-in required")
    firebase.account("alice", auth_time=int(time.time()) + 2)
    assert api.get("/me", headers=as_user("alice")).status_code == 200


def test_the_maximum_session_age(open_platform, firebase):
    api = client(open_platform)
    sign_up(api, "alice")
    signed_in(firebase, "alice", 31 * 24 * 3600)
    assert answer(api.get("/me", headers=as_user("alice"))) == (401, "Valid sign-in required")
    short = open_platform.settings.model_copy(update={"hosted_max_session_age_seconds": 3600})
    signed_in(firebase, "alice", 3700)
    assert client(open_platform, short).get("/me", headers=as_user("alice")).status_code == 401
    signed_in(firebase, "alice", 3500)
    assert client(open_platform, short).get("/me", headers=as_user("alice")).status_code == 200


def closed(platform, principal_id: UUID) -> dict:
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            """SELECT p.enabled, p.closed_at, i.revoked_at, h.handle,
                      EXISTS (SELECT 1 FROM citizen_profiles c
                              WHERE c.principal_id = p.id) AS profile,
                      EXISTS (SELECT 1 FROM investigation_follows f
                              WHERE f.principal_id = p.id) AS follows,
                      EXISTS (SELECT 1 FROM audit_events a WHERE a.object_id = p.id
                              AND a.action = 'account.closed') AS audited
               FROM principals p JOIN principal_identities i ON i.principal_id = p.id
               JOIN principal_handles h ON h.principal_id = p.id WHERE p.id = %s""",
            (principal_id,),
        ).fetchone()


def test_closing_needs_a_sign_in_in_the_last_five_minutes(open_platform, firebase):
    api = client(open_platform)
    alice = sign_up(api, "alice")
    with connection(open_platform.settings) as conn:
        conn.execute(
            "INSERT INTO investigation_follows (principal_id, investigation_id) VALUES (%s, %s)",
            (alice, open_platform.investigation_id),
        )
    handle = closed(open_platform, alice)["handle"]
    signed_in(firebase, "alice", 6 * 60)
    response = api.post("/me/close", headers=as_user("alice"), json=CLOSE)
    assert answer(response) == (403, "Recent sign-in required")
    assert api.post("/me/close", headers=as_user("alice"), json={"confirm": "yes"}).status_code == (
        422
    )
    signed_in(firebase, "alice", 4 * 60)
    response = api.post("/me/close", headers=as_user("alice"), json=CLOSE)
    assert response.status_code == 204, response.text
    row = closed(open_platform, alice)
    assert not row["enabled"] and row["closed_at"] and row["revoked_at"]
    # The handle stays with the content; the profile and the follows are gone.
    assert row["handle"] == handle
    assert (row["profile"], row["follows"], row["audited"]) == (False, False, True)
    for request in (
        api.get("/me", headers=as_user("alice")),
        api.post("/me/close", headers=as_user("alice"), json=CLOSE),
        api.post(
            "/me/registration",
            headers=as_user("alice"),
            json={"terms_version": TERMS, "locale": "fr"},
        ),
    ):
        assert answer(request) == (403, "Account closed")


def test_who_cannot_close(open_platform, firebase):
    api = client(open_platform)
    admin = make_admin(open_platform, "admin", "admin:accounts")
    with connection(open_platform.operator_settings) as conn:
        operator.bind(conn, ISSUER, "enrolled", None, False)
    bob = sign_up(api, "bob")
    suspend(open_platform, admin, bob)
    for subject in ("admin", "enrolled"):
        response = api.post("/me/close", headers=as_user(subject), json=CLOSE)
        assert answer(response) == (403, "Account closure needs the operator"), subject
    # Without even a recent sign-in: nobody reauthenticates only to hear that.
    signed_in(firebase, "enrolled", 3600)
    response = api.post("/me/close", headers=as_user("enrolled"), json=CLOSE)
    assert answer(response) == (403, "Account closure needs the operator")
    response = api.post("/me/close", headers=as_user("bob"), json=CLOSE)
    assert answer(response) == (403, "Account suspended")
    assert closed(open_platform, admin)["closed_at"] is None
    assert closed(open_platform, bob)["closed_at"] is None


def in_progress(platform, subject: str):
    """A request of ``subject`` in progress: its identity and principal held FOR SHARE, the way
    every authorized write holds them (CitizenCaller.load with lock=True)."""
    request = session(platform.settings)
    caller(platform.settings, subject).load(request, True)
    return request


@pytest.mark.parametrize("change", [accounts.revoke, accounts.close])
def test_a_self_service_change_takes_no_lock_before_its_function(open_platform, firebase, change):
    """Another request of the same person holds its rows FOR SHARE. The change starts and waits
    for the account lock. That request then changes the account itself (FOR UPDATE on its own
    rows). It can, because the change holds nothing: had it loaded its caller with lock=True,
    both would hold FOR SHARE and wait for each other, a deadlock PostgreSQL ends by failing
    one. That request cut the sessions, so the change, checked again under the lock, is
    refused."""
    sign_up(client(open_platform), "alice")
    other = in_progress(open_platform, "alice")
    change_conn = session(open_platform.settings)
    try:
        running = Change(
            change_conn, lambda conn: change(conn, caller(open_platform.settings, "alice"))
        )
        running.start()
        wait_until_blocked(open_platform.owner, change_conn.info.backend_pid)
        other.execute("SELECT revoke_own_sessions(%s, 'alice')", (ISSUER,))
        other.commit()
        running.finish()
    finally:
        other.close()
        change_conn.close()
    assert isinstance(running.error, ReviewError), running.error
    assert (running.error.status, running.error.detail) == (401, "Valid sign-in required")
    assert account_state(open_platform, "alice")["closed_at"] is None


def account_state(platform, subject: str) -> dict:
    with connection(platform.owner, environment_check=False) as conn:
        return conn.execute(
            """SELECT p.closed_at, i.revoked_at, i.tokens_valid_after,
                      (SELECT count(*) FROM audit_events a WHERE a.object_id = p.id
                       AND a.action IN ('sessions.revoked', 'sessions.cut')) AS cuts
               FROM principal_identities i JOIN principals p ON p.id = i.principal_id
               WHERE i.issuer = %s AND i.subject = %s""",
            (ISSUER, subject),
        ).fetchone()


def self_cut(platform, conn, target_id) -> None:
    """The person signs out everywhere from another session (signed in just now)."""
    accounts.revoke(conn, caller(platform.settings, "alice"))


def admin_cut(platform, conn, target_id) -> None:
    """What package 3's route will do: the administrator's own rows, then the function."""
    admin = policy.require_admin(
        conn, caller(platform.settings, "admin"), "admin:accounts", write=True
    )
    conn.execute("SELECT admin_cut_sessions(%s, %s)", (admin["id"], target_id))


@pytest.mark.parametrize("cut", [self_cut, admin_cut])
@pytest.mark.parametrize("change", [accounts.revoke, accounts.close])
def test_a_change_queued_behind_a_session_cut_uses_no_cut_session(
    open_platform, firebase, cut, change
):
    """D's finding on #105: the change passed its first check, then waited for the cut to
    release the account. Once the cut commits, the session it uses is older than the cut-off,
    so the check under the lock refuses it: nothing closed, the cut-off not moved again, one
    audit row for the cut only."""
    make_admin(open_platform, "admin", "admin:accounts")
    alice = sign_up(client(open_platform), "alice")
    # The old session: signed in before the cut, still recent enough to close.
    old_session = caller(open_platform.settings, "alice", auth_time=int(time.time()) - 30)
    cutter, queued = session(open_platform.settings), session(open_platform.settings)
    try:
        cut(open_platform, cutter, alice)
        running = Change(queued, lambda conn: change(conn, old_session))
        running.start()
        wait_until_blocked(open_platform.owner, queued.info.backend_pid)
        cutter.commit()
        after_cut = account_state(open_platform, "alice")
        running.finish()
    finally:
        cutter.close()
        queued.close()
    assert isinstance(running.error, ReviewError), running.error
    assert (running.error.status, running.error.detail) == (401, "Valid sign-in required")
    state = account_state(open_platform, "alice")
    assert state["closed_at"] is None and state["revoked_at"] is None
    assert state["tokens_valid_after"] == after_cut["tokens_valid_after"]
    assert state["cuts"] == 1


@pytest.mark.parametrize("change", [accounts.revoke, accounts.close])
def test_a_change_queued_behind_a_suspension_or_closure(open_platform, firebase, change):
    """The same recheck stops a change queued behind a suspension (close refused, revoke still
    allowed: a stolen session must stop) or behind a closure (both refused)."""
    admin = make_admin(open_platform, "admin", "admin:accounts")
    alice = sign_up(client(open_platform), "alice")
    suspending, queued = session(open_platform.settings), session(open_platform.settings)
    try:
        policy.require_admin(
            suspending, caller(open_platform.settings, "admin"), "admin:accounts", write=True
        )
        policy.lock_account(suspending, alice)
        suspending.execute(
            """INSERT INTO account_restrictions
                   (id, principal_id, kind, reason_code, note, actor_id)
               VALUES (gen_random_uuid(), %s, 'suspended', 'abuse', 'test', %s)""",
            (alice, admin),
        )
        running = Change(queued, lambda conn: change(conn, caller(open_platform.settings, "alice")))
        running.start()
        wait_until_blocked(open_platform.owner, queued.info.backend_pid)
        suspending.commit()
        running.finish()
    finally:
        suspending.close()
        queued.close()
    if change is accounts.close:
        assert (running.error.status, running.error.detail) == (403, "Account suspended")
        assert account_state(open_platform, "alice")["closed_at"] is None
    else:
        assert running.error is None, running.error

    sign_up(client(open_platform), "bob")
    closing, queued = session(open_platform.settings), session(open_platform.settings)
    try:
        accounts.close(closing, caller(open_platform.settings, "bob"))
        running = Change(queued, lambda conn: change(conn, caller(open_platform.settings, "bob")))
        running.start()
        wait_until_blocked(open_platform.owner, queued.info.backend_pid)
        closing.commit()
        running.finish()
    finally:
        closing.close()
        queued.close()
    assert (running.error.status, running.error.detail) == (403, "Account closed")
    assert account_state(open_platform, "bob")["cuts"] == 0


def test_close_checks_the_five_minutes_again_after_waiting(open_platform, firebase):
    """A's probe on #105: the close passes the window, then waits for the account behind another
    request of the same person until the window is over. The check under the lock refuses it and
    the account stays open."""
    sign_up(client(open_platform), "alice")
    # Inside the window by 4 seconds when the close starts, outside once it gets the lock.
    signed_in_at = int(time.time()) - policy.CLOSE_SIGN_IN_SECONDS + 4
    late = caller(open_platform.settings, "alice", auth_time=signed_in_at)
    other, queued = in_progress(open_platform, "alice"), session(open_platform.settings)
    try:
        running = Change(queued, lambda conn: accounts.close(conn, late))
        running.start()
        wait_until_blocked(open_platform.owner, queued.info.backend_pid)
        time.sleep(max(0.0, signed_in_at + policy.CLOSE_SIGN_IN_SECONDS + 1 - time.time()))
        other.commit()
        running.finish()
    finally:
        other.close()
        queued.close()
    assert isinstance(running.error, ReviewError), running.error
    assert (running.error.status, running.error.detail) == (403, "Recent sign-in required")
    assert account_state(open_platform, "alice")["closed_at"] is None
