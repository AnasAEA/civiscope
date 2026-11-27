"""Admin account routes: listing, detail, suspend/lift, session cut, lock order, operator guard."""

import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from citizen_platform import (
    OTHER_ISSUER,
    add_issuer,
    caller,
    make_admin,
    register,
    retire_issuer,
    suspend,
)
from fastapi.testclient import TestClient
from test_hosted_api_integration import as_user
from test_lock_order import race, session

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import policy
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration


def test_list_and_get_accounts_with_filters_and_activity_counts(open_platform, firebase):
    admin = make_admin(open_platform, "acct-admin", "admin:accounts")
    alice_reg = register(open_platform.settings, "alice")
    bob_reg = register(open_platform.settings, "bob")
    alice_id = alice_reg["registered_principal_id"]
    bob_id = bob_reg["registered_principal_id"]

    # Give Alice one open moderation request and suspend Bob.
    with connection(open_platform.settings) as conn:
        conn.execute(
            """INSERT INTO moderation_requests
                   (id, kind, requester_id, target_kind, target_id, investigation_id,
                    reason_code, idempotency_key, payload_fingerprint)
               VALUES (%s, 'flag', %s, 'investigation', %s, %s, 'spam', 'flag-acct-01', 'fp')""",
            (uuid4(), alice_id, open_platform.investigation_id, open_platform.investigation_id),
        )
    restriction_id = suspend(open_platform, admin, bob_id)

    client = TestClient(create_app(open_platform.settings))

    # Filter by handle.
    by_handle = client.get(
        f"/admin/accounts?handle={alice_reg['registered_handle']}",
        headers=as_user("acct-admin"),
    )
    assert by_handle.status_code == 200, by_handle.text
    assert by_handle.headers.get("cache-control") == "no-store"
    items = by_handle.json()["items"]
    assert len(items) == 1
    assert items[0]["principal_id"] == str(alice_id)
    assert items[0]["account_type"] == "citizen"
    assert items[0]["enrollment"] == "self_service"
    assert items[0]["status"] == "active"
    assert items[0]["open_requests"] == 1
    assert "email" not in items[0]

    # Filter by status=suspended.
    suspended_list = client.get("/admin/accounts?status=suspended", headers=as_user("acct-admin"))
    assert suspended_list.status_code == 200
    assert [i["principal_id"] for i in suspended_list.json()["items"]] == [str(bob_id)]

    # Pagination across all accounts.
    page1 = client.get("/admin/accounts?limit=2", headers=as_user("acct-admin"))
    assert page1.status_code == 200
    assert len(page1.json()["items"]) == 2
    assert page1.json()["next_before"] is not None
    page2 = client.get(
        f"/admin/accounts?limit=2&before={page1.json()['next_before']}",
        headers=as_user("acct-admin"),
    )
    assert page2.status_code == 200
    assert len(page2.json()["items"]) >= 1

    # Detail view includes restriction history (with actor handle) and activity counts.
    detail = client.get(f"/admin/accounts/{bob_id}", headers=as_user("acct-admin"))
    assert detail.status_code == 200, detail.text
    d = detail.json()
    assert d["status"] == "suspended"
    assert len(d["restrictions"]) == 1
    assert d["restrictions"][0]["restriction_id"] == str(restriction_id)
    assert d["restrictions"][0]["actor"]["handle"].startswith("citizen-")
    assert d["restrictions"][0]["lifted_at"] is None
    assert d["activity_counts"] == {
        "investigations": 0,
        "contributions": 0,
        "corrections": 0,
        "comments": 0,
        "moderation_requests": 0,
    }

    # Unknown account returns 404.
    missing = client.get(f"/admin/accounts/{uuid4()}", headers=as_user("acct-admin"))
    assert missing.status_code == 404


def test_suspend_lift_and_revoke_sessions_workflow(open_platform, firebase):
    admin = make_admin(open_platform, "acct-admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    client = TestClient(create_app(open_platform.settings))

    # P1 'restricted' kind is rejected with 422 in P0.
    bad_kind = client.post(
        f"/admin/accounts/{bob}/restrictions",
        headers=as_user("acct-admin"),
        json={"kind": "restricted", "reason_code": "spam", "note": "read only"},
    )
    assert bad_kind.status_code == 422

    # Suspend Bob with a future ends_at.
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    created = client.post(
        f"/admin/accounts/{bob}/restrictions",
        headers=as_user("acct-admin"),
        json={
            "kind": "suspended",
            "reason_code": "abuse",
            "note": "repeated spam",
            "ends_at": future,
        },
    )
    assert created.status_code == 201, created.text
    restriction_id = created.json()["restriction_id"]

    # Bob is now refused on citizen routes.
    assert client.get("/me/moderation-requests", headers=as_user("bob")).status_code == 403

    # Lift the restriction.
    lifted = client.post(
        f"/admin/restrictions/{restriction_id}/lift",
        headers=as_user("acct-admin"),
        json={"note": "appeal accepted"},
    )
    assert lifted.status_code == 204
    assert lifted.headers.get("cache-control") == "no-store"

    # Lifting again returns 409.
    again = client.post(
        f"/admin/restrictions/{restriction_id}/lift",
        headers=as_user("acct-admin"),
        json={"note": "duplicate lift"},
    )
    assert again.status_code == 409

    # Bob can act again.
    assert client.get("/me/moderation-requests", headers=as_user("bob")).status_code == 200

    # Cut Bob's sessions.
    cut = client.post(
        f"/admin/accounts/{bob}/sessions/revoke",
        headers=as_user("acct-admin"),
    )
    assert cut.status_code == 204
    # Bob's pre-cut token gets 401; a fresh sign-in works.
    assert client.get("/me/moderation-requests", headers=as_user("bob")).status_code == 401
    firebase.account("bob", auth_time=int(time.time()) + 1)
    assert client.get("/me/moderation-requests", headers=as_user("bob")).status_code == 200

    # All three mutations have audit rows attributed to acct-admin.
    with connection(open_platform.settings) as conn:
        rows = conn.execute(
            """SELECT action, actor_principal_id, object_id FROM audit_events
               WHERE object_id = %s
                 AND action IN ('account.suspended', 'account.lifted', 'sessions.cut')
               ORDER BY occurred_at""",
            (bob,),
        ).fetchall()
    assert [(r["action"], r["actor_principal_id"]) for r in rows] == [
        ("account.suspended", admin),
        ("account.lifted", admin),
        ("sessions.cut", admin),
    ]


def test_admin_accounts_remain_under_operator_control(open_platform, firebase):
    make_admin(open_platform, "acct-admin", "admin:accounts")
    other_admin = make_admin(open_platform, "other-admin", "admin:audit")
    client = TestClient(create_app(open_platform.settings))

    r_suspend = client.post(
        f"/admin/accounts/{other_admin}/restrictions",
        headers=as_user("acct-admin"),
        json={"kind": "suspended", "reason_code": "abuse", "note": "cannot suspend admin"},
    )
    assert r_suspend.status_code == 403
    assert r_suspend.json() == {"detail": "Administrator accounts are managed by the operator"}

    r_cut = client.post(
        f"/admin/accounts/{other_admin}/sessions/revoke",
        headers=as_user("acct-admin"),
    )
    assert r_cut.status_code == 403
    assert r_cut.json() == {"detail": "Administrator accounts are managed by the operator"}


def test_recent_sign_in_and_revoked_suspended_or_retired_issuer_admin(open_platform, firebase):
    make_admin(open_platform, "acct-admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    client = TestClient(create_app(open_platform.settings))
    now = int(time.time())

    # 59 minutes ago: write allowed.
    firebase.account("acct-admin", auth_time=now - 59 * 60)
    r_ok = client.post(
        f"/admin/accounts/{bob}/sessions/revoke",
        headers=as_user("acct-admin"),
    )
    assert r_ok.status_code == 204

    # 61 minutes ago: write refused (403 Recent sign-in required), read still allowed.
    firebase.account("acct-admin", auth_time=now - 61 * 60)
    r_stale = client.post(
        f"/admin/accounts/{bob}/sessions/revoke",
        headers=as_user("acct-admin"),
    )
    assert r_stale.status_code == 403
    assert r_stale.json() == {"detail": "Recent sign-in required"}
    assert client.get("/admin/accounts", headers=as_user("acct-admin")).status_code == 200

    # 12h01m ago: read refused too.
    firebase.account("acct-admin", auth_time=now - (12 * 3600 + 60))
    r_stale_read = client.get("/admin/accounts", headers=as_user("acct-admin"))
    assert r_stale_read.status_code == 403
    assert r_stale_read.json() == {"detail": "Recent sign-in required"}

    # Fresh sign-in, then operator revokes admin grant: API and direct DB insert both refuse.
    firebase.account("acct-admin", auth_time=now - 60)
    with connection(open_platform.operator_settings) as conn:
        conn.execute(
            """UPDATE admin_grants SET revoked_at = now()
               WHERE principal_id = (
                   SELECT principal_id FROM principal_identities WHERE subject = 'acct-admin'
               )"""
        )
    assert client.get("/admin/accounts", headers=as_user("acct-admin")).status_code == 403

    # Retired issuer admin: DB triggers and policy refuse direct mutations.
    add_issuer(open_platform)
    retired_admin = make_admin(open_platform, "ext-admin", "admin:accounts", issuer=OTHER_ISSUER)
    retire_issuer(open_platform)
    with (
        connection(open_platform.settings) as conn,
        pytest.raises(psycopg.errors.RaiseException, match="admin:accounts"),
    ):
        conn.execute(
            """INSERT INTO account_restrictions
                   (id, principal_id, kind, reason_code, note, actor_id)
               VALUES (%s, %s, 'suspended', 'abuse', 'direct attempt', %s)""",
            (uuid4(), bob, retired_admin),
        )


def test_concurrent_suspend_and_lift_follow_lock_order(open_platform):
    """Suspend and lift through policy.lock_account wait for target's in-progress request
    without deadlocking."""
    admin = make_admin(open_platform, "acct-admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    restriction_id = uuid4()

    def do_suspend(conn):
        actor = policy.require_admin(
            conn, caller(open_platform.settings, "acct-admin"), "admin:accounts", write=True
        )
        policy.lock_account(conn, bob)
        conn.execute(
            """INSERT INTO account_restrictions
                   (id, principal_id, kind, reason_code, note, actor_id)
               VALUES (%s, %s, 'suspended', 'abuse', 'concurrent test', %s)""",
            (restriction_id, bob, actor["id"]),
        )

    _, change = race(open_platform, "bob", do_suspend)
    assert change.error is None

    # Lift also waits on the target's identity-before-principal lock order.
    def do_lift(conn):
        actor = policy.require_admin(
            conn, caller(open_platform.settings, "acct-admin"), "admin:accounts", write=True
        )
        policy.lock_account(conn, bob)
        conn.execute(
            "UPDATE account_restrictions SET lifted_at = now(), lifted_by = %s WHERE id = %s",
            (actor["id"], restriction_id),
        )

    # Bob is suspended, so simulate an in-progress /me or /me/sessions/revoke holding identity lock.
    req = session(open_platform.settings)
    lift_conn = session(open_platform.settings)
    try:
        req.execute(
            "SELECT 1 FROM principal_identities WHERE subject = 'bob' FOR SHARE",
        )
        from test_lock_order import Change, wait_until_blocked

        c = Change(lift_conn, do_lift)
        c.start()
        wait_until_blocked(open_platform.owner, lift_conn.info.backend_pid)
        caller(open_platform.settings, "bob").load(req, True, allow_suspended=True)
        req.commit()
        c.finish()
        assert c.error is None
    finally:
        req.close()
        lift_conn.close()

    with connection(open_platform.settings) as conn:
        row = conn.execute(
            "SELECT lifted_by FROM account_restrictions WHERE id = %s", (restriction_id,)
        ).fetchone()
    assert row["lifted_by"] == admin
