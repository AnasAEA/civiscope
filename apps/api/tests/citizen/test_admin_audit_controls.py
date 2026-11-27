"""Admin audit, platform controls, granular permission matrix and read-only mode."""

import time
from uuid import uuid4

import psycopg
import pytest
from citizen_platform import OTHER_ISSUER, add_issuer, make_admin, register, retire_issuer
from fastapi.testclient import TestClient
from test_hosted_api_integration import as_user

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import controls
from civiscope_api.hosted import audit
from civiscope_api.main import create_app
from civiscope_api.review.store import ReviewError

pytestmark = pytest.mark.integration


def test_admin_audit_listing_and_filters(open_platform, firebase):
    make_admin(open_platform, "auditor", "admin:audit")
    make_admin(open_platform, "config-admin", "admin:config")
    alice = register(open_platform.settings, "alice")
    alice_handle = alice["registered_handle"]

    # Record an operator audit row and a citizen flag audit row.
    with connection(open_platform.operator_settings) as conn:
        audit.record(conn, "platform.marked")
    client = TestClient(create_app(open_platform.settings))
    assert (
        client.post(
            "/moderation-requests",
            headers=as_user("alice"),
            json={
                "kind": "flag",
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "reason_code": "spam",
                "idempotency_key": "audit-flag-0001",
            },
        ).status_code
        == 201
    )
    assert (
        client.put(
            "/admin/controls/comments",
            headers=as_user("config-admin"),
            json={"enabled": False},
        ).status_code
        == 204
    )

    # Filter by operator actor.
    op_rows = client.get("/admin/audit?actor=operator", headers=as_user("auditor"))
    assert op_rows.status_code == 200, op_rows.text
    assert op_rows.headers.get("cache-control") == "no-store"
    assert any(
        item["actor"] == "operator" and item["action"] == "platform.marked"
        for item in op_rows.json()["items"]
    )

    # Filter by handle + action + investigation_id.
    alice_rows = client.get(
        f"/admin/audit?actor={alice_handle}&action=flag.created"
        f"&investigation_id={open_platform.investigation_id}",
        headers=as_user("auditor"),
    )
    assert alice_rows.status_code == 200
    items = alice_rows.json()["items"]
    assert len(items) == 1
    assert items[0]["actor"] == {"handle": alice_handle}
    assert items[0]["action"] == "flag.created"

    # Unknown actor handle returns an empty page (not 500).
    empty = client.get("/admin/audit?actor=citizen-00000000", headers=as_user("auditor"))
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "next_before": None}

    # Pagination works.
    p1 = client.get("/admin/audit?limit=2", headers=as_user("auditor"))
    assert p1.status_code == 200
    assert len(p1.json()["items"]) == 2
    assert p1.json()["next_before"] is not None
    p2 = client.get(
        f"/admin/audit?limit=2&before={p1.json()['next_before']}",
        headers=as_user("auditor"),
    )
    assert p2.status_code == 200
    assert len(p2.json()["items"]) >= 1


def test_platform_controls_pause_resume_and_direct_mutation_refused(open_platform, firebase):
    config_admin = make_admin(open_platform, "config-admin", "admin:config")
    citizen = register(open_platform.settings, "alice")["registered_principal_id"]
    client = TestClient(create_app(open_platform.settings))

    r = client.get("/admin/controls", headers=as_user("config-admin"))
    assert r.status_code == 200
    assert r.json() == dict.fromkeys(controls.KEYS, True)

    # Pause comments, verify require_enabled enforces it, then resume.
    assert (
        client.put(
            "/admin/controls/comments",
            headers=as_user("config-admin"),
            json={"enabled": False},
        ).status_code
        == 204
    )
    assert client.get("/admin/controls", headers=as_user("config-admin")).json()["comments"] is (
        False
    )
    with connection(open_platform.settings) as conn, pytest.raises(ReviewError) as refused:
        controls.require_enabled(conn, open_platform.settings, "comments")
    assert (refused.value.status, refused.value.detail) == (403, "Paused by administrators")

    assert (
        client.put(
            "/admin/controls/comments",
            headers=as_user("config-admin"),
            json={"enabled": True},
        ).status_code
        == 204
    )
    assert client.get("/admin/controls", headers=as_user("config-admin")).json()["comments"] is True

    # Unknown control key returns 404.
    assert (
        client.put(
            "/admin/controls/unknown",
            headers=as_user("config-admin"),
            json={"enabled": False},
        ).status_code
        == 404
    )

    # Audit rows recorded for both changes.
    with connection(open_platform.settings) as conn:
        events = conn.execute(
            """SELECT detail FROM audit_events
               WHERE actor_principal_id = %s AND action = 'controls.changed'
               ORDER BY occurred_at""",
            (config_admin,),
        ).fetchall()
    assert [e["detail"] for e in events] == [
        {"key": "comments", "enabled": False},
        {"key": "comments", "enabled": True},
    ]

    # Direct runtime-role mutation by non-admin or retired-issuer admin is refused by trigger.
    with (
        connection(open_platform.settings) as conn,
        pytest.raises(psycopg.errors.RaiseException, match="admin:config"),
    ):
        conn.execute(
            "UPDATE platform_controls SET enabled = false, updated_by = %s WHERE key = 'comments'",
            (citizen,),
        )
    add_issuer(open_platform)
    retired = make_admin(open_platform, "retired-cfg", "admin:config", issuer=OTHER_ISSUER)
    retire_issuer(open_platform)
    with (
        connection(open_platform.settings) as conn,
        pytest.raises(psycopg.errors.RaiseException, match="admin:config"),
    ):
        conn.execute(
            "UPDATE platform_controls SET enabled = false, updated_by = %s WHERE key = 'comments'",
            (retired,),
        )


def test_granular_permission_matrix_and_read_only_refuses_all_admin_routes(open_platform, firebase):
    register(open_platform.settings, "citizen")
    make_admin(open_platform, "only-accounts", "admin:accounts")
    make_admin(open_platform, "only-moderation", "admin:moderation")
    make_admin(open_platform, "only-investigations", "admin:investigations")
    make_admin(open_platform, "only-audit", "admin:audit")
    make_admin(open_platform, "only-config", "admin:config")

    dummy = str(uuid4())
    inv = str(open_platform.investigation_id)
    routes = [
        ("GET", "/admin/accounts", None, "only-accounts"),
        ("GET", f"/admin/accounts/{dummy}", None, "only-accounts"),
        (
            "POST",
            f"/admin/accounts/{dummy}/restrictions",
            {"kind": "suspended", "reason_code": "abuse", "note": "test"},
            "only-accounts",
        ),
        ("POST", f"/admin/restrictions/{dummy}/lift", {"note": "test"}, "only-accounts"),
        ("POST", f"/admin/accounts/{dummy}/sessions/revoke", None, "only-accounts"),
        ("GET", "/admin/moderation-requests", None, "only-moderation"),
        (
            "POST",
            f"/admin/moderation-requests/{dummy}/resolve",
            {"outcome": "dismissed", "note": "test"},
            "only-moderation",
        ),
        (
            "POST",
            "/admin/moderation-actions",
            {
                "target": {"kind": "investigation", "id": inv},
                "action": "hide",
                "reason_code": "spam",
                "note": "test",
            },
            "only-moderation",
        ),
        ("GET", "/admin/moderation-actions", None, "only-moderation"),
        (
            "POST",
            "/admin/moderation-actions",
            {
                "target": {"kind": "investigation", "id": inv},
                "action": "lock",
                "reason_code": "abuse",
                "note": "test",
            },
            "only-investigations",
        ),
        ("GET", "/admin/audit", None, "only-audit"),
        ("GET", "/admin/controls", None, "only-config"),
        ("PUT", "/admin/controls/comments", {"enabled": False}, "only-config"),
    ]
    all_admins = [
        "only-accounts",
        "only-moderation",
        "only-investigations",
        "only-audit",
        "only-config",
    ]

    client = TestClient(create_app(open_platform.settings))
    ro_client = TestClient(create_app(open_platform.read_only_settings))

    for method, path, body, owner in routes:
        # Plain citizen gets 403 Administrator access required.
        r_cit = client.request(method, path, headers=as_user("citizen"), json=body)
        assert r_cit.status_code == 403, (method, path, r_cit.text)
        assert r_cit.json() == {"detail": "Administrator access required"}
        assert r_cit.headers.get("cache-control") == "no-store"

        # Every admin without that exact permission gets 403 Administrator access required.
        for other in all_admins:
            if other == owner:
                continue
            r_other = client.request(method, path, headers=as_user(other), json=body)
            assert r_other.status_code == 403, (method, path, other, r_other.text)
            assert r_other.json() == {"detail": "Administrator access required"}

        # Read-only mode refuses every admin route with 403 Hosted access is read-only.
        r_ro = ro_client.request(method, path, headers=as_user(owner), json=body)
        assert r_ro.status_code == 403, (method, path, r_ro.text)
        assert r_ro.json() == {"detail": "Hosted access is read-only"}
        assert r_ro.headers.get("cache-control") == "no-store"

    # Recent sign-in for audit (12h) and config (1h write, 12h read).
    now = int(time.time())
    firebase.account("only-config", auth_time=now - 61 * 60)
    assert (
        client.put(
            "/admin/controls/comments",
            headers=as_user("only-config"),
            json={"enabled": False},
        ).status_code
        == 403
    )
    assert client.get("/admin/controls", headers=as_user("only-config")).status_code == 200
    firebase.account("only-audit", auth_time=now - (12 * 3600 + 60))
    assert client.get("/admin/audit", headers=as_user("only-audit")).status_code == 403


def test_audit_returns_503_for_principal_without_handle_never_operator(open_platform, firebase):
    make_admin(open_platform, "auditor", "admin:audit")
    unhandled_id = uuid4()
    with connection(open_platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO principals (id, kind, credential_digest, enabled, identity_verified)
               VALUES (%s, 'human', NULL, true, true)""",
            (unhandled_id,),
        )
        audit.record(conn, "flag.created", actor_principal_id=unhandled_id)

    client = TestClient(create_app(open_platform.settings))
    resp = client.get(
        f"/admin/audit?actor={unhandled_id}",
        headers=as_user("auditor"),
    )
    assert resp.status_code == 503
    assert resp.json() == {"detail": "Stored account failed validation"}
