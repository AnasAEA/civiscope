"""Admin moderation queue, resolutions, hide/restore, lock/unlock and action history."""

import time
from uuid import UUID, uuid4

import psycopg
import pytest
from citizen_platform import make_admin, register, suspend
from fastapi.testclient import TestClient
from test_hosted_api_integration import as_user

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import policy
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration


def _ensure_version_id(platform) -> UUID:
    with connection(platform.owner, environment_check=False) as conn:
        row = conn.execute(
            "SELECT version_record_id FROM machine_versions WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()
        if row is not None:
            return row["version_record_id"]
        job_id = conn.execute(
            "SELECT id FROM investigation_jobs WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()["id"]
        version_id = uuid4()
        conn.execute(
            """INSERT INTO machine_versions
                   (version_record_id, investigation_id, sequence, machine_version_id,
                    job_id, input_revision, id_scheme, version)
               VALUES (%s, %s, 1, 'mv-p3-test', %s, 1, 'test', '{}'::jsonb)""",
            (version_id, platform.investigation_id, job_id),
        )
        return version_id


def _insert_comment(platform, author_id: UUID, body: str = "comment body") -> UUID:
    comment_id = uuid4()
    version_id = _ensure_version_id(platform)
    with connection(platform.settings) as conn:
        conn.execute(
            """INSERT INTO comments
                   (id, investigation_id, author_id, target_kind, version_record_id,
                    stance, body, idempotency_key, payload_fingerprint)
               VALUES (%s, %s, %s, 'version', %s, 'context', %s, %s, 'fp-c')""",
            (comment_id, platform.investigation_id, author_id, version_id, body, uuid4().hex),
        )
    return comment_id


def _insert_correction(
    platform, author_id: UUID, *, action: str = "reject", prior_id: UUID | None = None
) -> UUID:
    correction_id = uuid4()
    version_id = _ensure_version_id(platform)
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO corrections
                   (id, investigation_id, action, target_version_record_id, relationship_id,
                    prior_correction_id, reason, author_id, accepted_revision,
                    idempotency_key, payload_fingerprint)
               VALUES (%s, %s, %s, %s, 'rel-p3-mod', %s,
                       'correction reason', %s, 1, %s, 'fp-corr')""",
            (
                correction_id,
                platform.investigation_id,
                action,
                version_id,
                prior_id,
                author_id,
                uuid4().hex,
            ),
        )
    return correction_id


def test_hide_restore_lock_unlock_and_action_history(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    moderator = make_admin(open_platform, "mod", "admin:moderation")
    keeper = make_admin(open_platform, "keeper", "admin:investigations")
    comment_id = _insert_comment(open_platform, alice, "spam comment text")
    correction_id = _insert_correction(open_platform, alice)

    client = TestClient(create_app(open_platform.settings))

    # Contribution hiding is P1 (422 in P0).
    bad_target = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": "contribution", "id": str(uuid4())},
            "action": "hide",
            "reason_code": "spam",
            "note": "not in P0",
        },
    )
    assert bad_target.status_code == 422

    # Lock on a comment is 422.
    bad_lock = client.post(
        "/admin/moderation-actions",
        headers=as_user("keeper"),
        json={
            "target": {"kind": "comment", "id": str(comment_id)},
            "action": "lock",
            "reason_code": "abuse",
            "note": "cannot lock comment",
        },
    )
    assert bad_lock.status_code == 422

    # Permission separation: mod cannot lock, keeper cannot hide.
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("mod"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "lock",
                "reason_code": "abuse",
                "note": "wrong perm",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("keeper"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "hide",
                "reason_code": "abuse",
                "note": "wrong perm",
            },
        ).status_code
        == 403
    )

    # Lock investigation (keeper), then hide investigation (mod): both flags stay true.
    r_lock = client.post(
        "/admin/moderation-actions",
        headers=as_user("keeper"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "lock",
            "reason_code": "abuse",
            "note": "cooling off",
        },
    )
    assert r_lock.status_code == 201, r_lock.text
    r_hide = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "hide",
            "reason_code": "personal_data",
            "note": "contains personal info",
        },
    )
    assert r_hide.status_code == 201, r_hide.text

    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
    assert (st.hidden, st.locked) == (True, True)

    # Restore investigation (keeps locked=True), then unlock (keeps hidden=False).
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("mod"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "restore",
                "reason_code": "other",
                "note": "cleared",
            },
        ).status_code
        == 201
    )
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
    assert (st.hidden, st.locked) == (False, True)

    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("keeper"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "unlock",
                "reason_code": "other",
                "note": "reopened",
            },
        ).status_code
        == 201
    )
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
    assert (st.hidden, st.locked) == (False, False)

    # Hide and restore comment and correction.
    for target_kind, target_id in (("comment", comment_id), ("correction", correction_id)):
        assert (
            client.post(
                "/admin/moderation-actions",
                headers=as_user("mod"),
                json={
                    "target": {"kind": target_kind, "id": str(target_id)},
                    "action": "hide",
                    "reason_code": "spam",
                    "note": "hiding item",
                },
            ).status_code
            == 201
        )
        with connection(open_platform.settings) as conn:
            assert policy.content_state(conn, target_kind, target_id).hidden is True
        assert (
            client.post(
                "/admin/moderation-actions",
                headers=as_user("mod"),
                json={
                    "target": {"kind": target_kind, "id": str(target_id)},
                    "action": "restore",
                    "reason_code": "other",
                    "note": "restoring item",
                },
            ).status_code
            == 201
        )
        with connection(open_platform.settings) as conn:
            assert policy.content_state(conn, target_kind, target_id).hidden is False

    # Action history lists actions with target summaries and filters.
    hist = client.get(
        f"/admin/moderation-actions?target_kind=comment&target_id={comment_id}",
        headers=as_user("mod"),
    )
    assert hist.status_code == 200, hist.text
    items = hist.json()["items"]
    assert [i["action"] for i in items] == ["restore", "hide"]
    assert items[0]["actor"]["handle"].startswith("citizen-")
    assert items[0]["target_summary"]["excerpt"] == "spam comment text"
    assert items[0]["target_summary"]["author"]["handle"].startswith("citizen-")

    # Audit events match every action.
    with connection(open_platform.settings) as conn:
        audit_actions = [
            r["action"]
            for r in conn.execute(
                """SELECT action FROM audit_events
                   WHERE actor_principal_id IN (%s, %s)
                     AND action IN ('content.hidden', 'content.restored',
                                    'investigation.locked', 'investigation.unlocked')
                   ORDER BY occurred_at""",
                (moderator, keeper),
            ).fetchall()
        ]
    assert audit_actions == [
        "investigation.locked",
        "content.hidden",
        "content.restored",
        "investigation.unlocked",
        "content.hidden",
        "content.restored",
        "content.hidden",
        "content.restored",
    ]


def test_moderation_queue_and_resolution_including_correction_dispute_409(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    make_admin(open_platform, "mod", "admin:moderation")
    make_admin(open_platform, "supermod", "admin:moderation", "admin:investigations")
    correction_id = _insert_correction(open_platform, alice)

    client = TestClient(create_app(open_platform.settings))

    # 1. Citizen flags investigation; moderator resolves as actioned (and invalid outcome is 422).
    flag_resp = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "spam",
            "note": "looks spammy",
            "idempotency_key": "q-flag-0001",
        },
    )
    assert flag_resp.status_code == 201
    flag_id = flag_resp.json()["request_id"]

    queue = client.get("/admin/moderation-requests?state=open&kind=flag", headers=as_user("mod"))
    assert queue.status_code == 200
    assert len(queue.json()["items"]) == 1
    assert queue.json()["items"][0]["request_id"] == flag_id
    assert queue.json()["items"][0]["reporter"]["handle"].startswith("citizen-")

    # 'upheld' does not apply to a flag.
    assert (
        client.post(
            f"/admin/moderation-requests/{flag_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "upheld", "note": "wrong outcome"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/admin/moderation-requests/{flag_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "actioned", "note": "handled"},
        ).status_code
        == 204
    )
    # Resolving twice returns 409.
    assert (
        client.post(
            f"/admin/moderation-requests/{flag_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "dismissed", "note": "too late"},
        ).status_code
        == 409
    )

    # 2. Correction dispute cannot be overturned while correction is active (409).
    dispute_corr = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "correction", "id": str(correction_id)},
            "reason_code": "wrong_correction",
            "note": "should be withdrawn",
            "idempotency_key": "q-dispute-corr-01",
        },
    )
    assert dispute_corr.status_code == 201
    dispute_corr_id = dispute_corr.json()["request_id"]

    still_active = client.post(
        f"/admin/moderation-requests/{dispute_corr_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "overturned", "note": "overturning"},
    )
    assert still_active.status_code == 409
    assert still_active.json() == {"detail": "Correction is still active"}

    # Verify P3 did NOT touch the corrections table.
    with connection(open_platform.settings) as conn:
        corr_count = conn.execute("SELECT count(*) AS n FROM corrections").fetchone()["n"]
    assert corr_count == 1

    # Once withdrawn (as P2's withdraw route does), overturned succeeds!
    _insert_correction(open_platform, alice, action="withdraw", prior_id=correction_id)
    overturned = client.post(
        f"/admin/moderation-requests/{dispute_corr_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "overturned", "note": "withdrawn first, now resolved"},
    )
    assert overturned.status_code == 204

    # 3. Overturning a hide moderation_action dispute writes the reversing restore action.
    hide_action = client.post(
        "/admin/moderation-actions",
        headers=as_user("mod"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "hide",
            "reason_code": "spam",
            "note": "hidden by mistake",
        },
    )
    assert hide_action.status_code == 201
    hide_action_id = hide_action.json()["action_id"]

    dispute_hide = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": hide_action_id},
            "reason_code": "other",
            "note": "please restore",
            "idempotency_key": "q-dispute-hide-01",
        },
    )
    assert dispute_hide.status_code == 201
    dispute_hide_id = dispute_hide.json()["request_id"]

    rev = client.post(
        f"/admin/moderation-requests/{dispute_hide_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "overturned", "note": "restoring case"},
    )
    assert rev.status_code == 204
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
        assert st.hidden is False

    # 4. Overturning a lock action dispute needs admin:investigations too.
    lock_action = client.post(
        "/admin/moderation-actions",
        headers=as_user("supermod"),
        json={
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "action": "lock",
            "reason_code": "abuse",
            "note": "locked temporarily",
        },
    )
    assert lock_action.status_code == 201
    lock_action_id = lock_action.json()["action_id"]

    dispute_lock = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": lock_action_id},
            "reason_code": "other",
            "note": "please unlock",
            "idempotency_key": "q-dispute-lock-01",
        },
    )
    assert dispute_lock.status_code == 201
    dispute_lock_id = dispute_lock.json()["request_id"]

    # mod (admin:moderation only) cannot overturn a lock action.
    assert (
        client.post(
            f"/admin/moderation-requests/{dispute_lock_id}/resolve",
            headers=as_user("mod"),
            json={"outcome": "overturned", "note": "no lock perm"},
        ).status_code
        == 403
    )
    # supermod (both permissions) can overturn it, unlocking the investigation.
    assert (
        client.post(
            f"/admin/moderation-requests/{dispute_lock_id}/resolve",
            headers=as_user("supermod"),
            json={"outcome": "overturned", "note": "unlocked on appeal"},
        ).status_code
        == 204
    )
    with connection(open_platform.settings) as conn:
        st = policy.content_state(conn, "investigation", open_platform.investigation_id)
        assert st.locked is False


def test_direct_runtime_mutations_and_suspended_moderator_refused(open_platform, firebase):
    acct_admin = make_admin(open_platform, "acct-admin", "admin:accounts")
    mod = make_admin(open_platform, "mod", "admin:moderation")
    client = TestClient(create_app(open_platform.settings))

    # Stale sign-in (>1h) refused for moderation write.
    firebase.sign_in("mod", at=int(time.time()) - 61 * 60)
    assert (
        client.post(
            "/admin/moderation-actions",
            headers=as_user("mod"),
            json={
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "action": "hide",
                "reason_code": "spam",
                "note": "stale session",
            },
        ).status_code
        == 403
    )

    # Operator revokes grant, then acct-admin suspends the former moderator: direct DB insert fails.
    with connection(open_platform.operator_settings) as conn:
        conn.execute("UPDATE admin_grants SET revoked_at = now() WHERE principal_id = %s", (mod,))
    suspend(open_platform, acct_admin, mod)
    with (
        connection(open_platform.settings) as conn,
        pytest.raises(psycopg.errors.RaiseException, match="admin:moderation"),
    ):
        conn.execute(
            """INSERT INTO moderation_actions
                   (id, target_kind, target_id, investigation_id, action, reason_code, note,
                    actor_id)
               VALUES (%s, 'investigation', %s, %s, 'hide', 'spam', 'direct bypass', %s)""",
            (uuid4(), open_platform.investigation_id, open_platform.investigation_id, mod),
        )
