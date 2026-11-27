"""Citizen moderation requests: POST /moderation-requests and GET /me/moderation-requests."""

import threading
import time
from uuid import UUID, uuid4

import psycopg
import pytest
from citizen_platform import make_admin, moderate, register, suspend
from fastapi.testclient import TestClient
from test_hosted_api_integration import as_user

from civiscope_api.checkpoint_store import connection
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


def _insert_comment(platform, author_id: UUID, body: str = "needs verification") -> UUID:
    comment_id = uuid4()
    version_id = _ensure_version_id(platform)
    with connection(platform.settings) as conn:
        conn.execute(
            """INSERT INTO comments
                   (id, investigation_id, author_id, target_kind, version_record_id,
                    stance, body, idempotency_key, payload_fingerprint)
               VALUES (%s, %s, %s, 'version', %s, 'question', %s, %s, 'fp-comment')""",
            (comment_id, platform.investigation_id, author_id, version_id, body, uuid4().hex),
        )
    return comment_id


def _insert_correction(platform, author_id: UUID, reason: str = "machine link is wrong") -> UUID:
    correction_id = uuid4()
    version_id = _ensure_version_id(platform)
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO corrections
                   (id, investigation_id, action, target_version_record_id, relationship_id,
                    reason, author_id, accepted_revision, idempotency_key, payload_fingerprint)
               VALUES (%s, %s, 'reject', %s, 'rel-p3-test', %s, %s, 1, %s, 'fp-corr')""",
            (correction_id, platform.investigation_id, version_id, reason, author_id, uuid4().hex),
        )
    return correction_id


def _contribution_id(platform) -> UUID:
    with connection(platform.settings) as conn:
        return conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()["id"]


def test_flag_and_dispute_targets_and_validation(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    moderator = make_admin(open_platform, "moderator", "admin:moderation")
    comment_id = _insert_comment(open_platform, alice)
    correction_id = _insert_correction(open_platform, alice)
    contribution_id = _contribution_id(open_platform)
    action_id = moderate(open_platform, moderator, "comment", comment_id, "hide")

    client = TestClient(create_app(open_platform.settings))

    # Flagging an investigation works and returns 201 + no-store.
    r = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "misleading",
            "note": "  title seems wrong  ",
            "idempotency_key": "flag-inv-0001",
        },
    )
    assert r.status_code == 201, r.text
    assert r.headers.get("cache-control") == "no-store"
    body = r.json()
    assert body["state"] == "open"
    UUID(body["request_id"])

    # Flagging a contribution is allowed in P0.
    r = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "contribution", "id": str(contribution_id)},
            "reason_code": "spam",
            "idempotency_key": "flag-contrib-0001",
        },
    )
    assert r.status_code == 201, r.text

    # Disputing a correction works.
    r = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "correction", "id": str(correction_id)},
            "reason_code": "wrong_correction",
            "note": "evidence supports it",
            "idempotency_key": "dispute-corr-0001",
        },
    )
    assert r.status_code == 201, r.text

    # Disputing a moderation_action works even though it hid the comment.
    r = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": str(action_id)},
            "reason_code": "other",
            "note": "comment was on topic",
            "idempotency_key": "dispute-act-0001",
        },
    )
    assert r.status_code == 201, r.text

    # Flagging the hidden comment itself returns 404.
    r = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "comment", "id": str(comment_id)},
            "reason_code": "abuse",
            "idempotency_key": "flag-hidden-comment-0001",
        },
    )
    assert r.status_code == 404
    assert r.json() == {"detail": "Resource not found"}
    assert r.headers.get("cache-control") == "no-store"

    # Disputes only target corrections or moderation actions (422 otherwise).
    for invalid_target in ("investigation", "contribution", "comment"):
        r = client.post(
            "/moderation-requests",
            headers=as_user("alice"),
            json={
                "kind": "dispute",
                "target": {"kind": invalid_target, "id": str(open_platform.investigation_id)},
                "reason_code": "other",
                "idempotency_key": f"bad-dispute-{invalid_target}",
            },
        )
        assert r.status_code == 422

    # Empty or blank note is rejected (must be null/omitted or 1..1000 chars).
    r = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "spam",
            "note": "   ",
            "idempotency_key": "blank-note-0001",
        },
    )
    assert r.status_code == 422

    # Audit events recorded for flag and dispute without leaking note text.
    with connection(open_platform.settings) as conn:
        events = conn.execute(
            """SELECT action, detail FROM audit_events
               WHERE actor_principal_id = %s AND action IN ('flag.created', 'dispute.created')
               ORDER BY occurred_at""",
            (alice,),
        ).fetchall()
    assert [e["action"] for e in events] == [
        "flag.created",
        "flag.created",
        "dispute.created",
        "dispute.created",
    ]
    assert all("note" not in e["detail"] for e in events)


def test_idempotency_and_quota_on_moderation_requests(open_platform, firebase):
    register(open_platform.settings, "alice")
    client = TestClient(create_app(open_platform.settings))
    payload = {
        "kind": "flag",
        "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
        "reason_code": "spam",
        "note": "first note",
        "idempotency_key": "idem-key-00001",
    }
    first = client.post("/moderation-requests", headers=as_user("alice"), json=payload)
    assert first.status_code == 201
    replay = client.post("/moderation-requests", headers=as_user("alice"), json=payload)
    assert replay.status_code == 201
    assert replay.json() == first.json()

    conflict = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={**payload, "reason_code": "abuse"},
    )
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "Idempotency key payload conflict"}

    # New account limit is 5 moderation requests per 24h; replay did not consume a second slot.
    for idx in range(2, 6):
        r = client.post(
            "/moderation-requests",
            headers=as_user("alice"),
            json={**payload, "idempotency_key": f"idem-key-0000{idx}"},
        )
        assert r.status_code == 201, r.text

    sixth = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={**payload, "idempotency_key": "idem-key-00006"},
    )
    assert sixth.status_code == 429
    assert sixth.json() == {"detail": "Admission limit reached"}
    assert "retry-after" in sixth.headers


def test_personal_moderation_requests_tracking_and_read_only_mode(open_platform, firebase):
    register(open_platform.settings, "alice")
    register(open_platform.settings, "bob")
    moderator = make_admin(open_platform, "moderator", "admin:moderation")

    client = TestClient(create_app(open_platform.settings))
    created_ids = []
    for idx in range(3):
        r = client.post(
            "/moderation-requests",
            headers=as_user("alice"),
            json={
                "kind": "flag",
                "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
                "reason_code": "spam",
                "note": f"alice flag {idx}",
                "idempotency_key": f"alice-flag-000{idx}",
            },
        )
        assert r.status_code == 201
        created_ids.append(r.json()["request_id"])

    # Bob creates his own flag; Alice must never see it.
    bob_req = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "abuse",
            "idempotency_key": "bob-flag-0001",
        },
    )
    assert bob_req.status_code == 201

    # Resolve Alice's newest request.
    with connection(open_platform.settings) as conn:
        conn.execute(
            """INSERT INTO moderation_resolutions (request_id, outcome, note, resolved_by)
               VALUES (%s, 'dismissed', 'reviewed and fine', %s)""",
            (UUID(created_ids[-1]), moderator),
        )

    # Paginate Alice's requests (newest first, limit=2).
    page1 = client.get("/me/moderation-requests?limit=2", headers=as_user("alice"))
    assert page1.status_code == 200
    assert page1.headers.get("cache-control") == "no-store"
    data1 = page1.json()
    assert len(data1["items"]) == 2
    assert data1["items"][0]["request_id"] == created_ids[-1]
    assert data1["items"][0]["state"] == "dismissed"
    assert data1["items"][0]["resolution_note"] == "reviewed and fine"
    assert data1["items"][0]["resolved_at"] is not None
    assert "resolved_by" not in data1["items"][0]
    assert data1["items"][1]["state"] == "open"
    assert data1["items"][1]["resolution_note"] is None
    assert data1["next_before"] == data1["items"][-1]["request_id"]

    page2 = client.get(
        f"/me/moderation-requests?limit=2&before={data1['next_before']}",
        headers=as_user("alice"),
    )
    assert page2.status_code == 200
    data2 = page2.json()
    assert [item["request_id"] for item in data2["items"]] == [created_ids[0]]
    assert data2["next_before"] is None

    # Read-only mode: GET /me/moderation-requests works, POST /moderation-requests is refused.
    ro_client = TestClient(create_app(open_platform.read_only_settings))
    ro_get = ro_client.get("/me/moderation-requests", headers=as_user("alice"))
    assert ro_get.status_code == 200
    assert len(ro_get.json()["items"]) == 3

    ro_post = ro_client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "spam",
            "idempotency_key": "ro-flag-0001",
        },
    )
    assert ro_post.status_code == 403
    assert ro_post.json() == {"detail": "Hosted access is read-only"}


def test_suspended_and_unregistered_callers_refused(open_platform, firebase):
    admin = make_admin(open_platform, "admin", "admin:accounts")
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    client = TestClient(create_app(open_platform.settings))

    # Unregistered caller.
    r = client.get("/me/moderation-requests", headers=as_user("stranger"))
    assert r.status_code == 403
    assert r.json() == {"detail": "Registration required"}

    # Suspended caller.
    suspend(open_platform, admin, bob)
    r = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "investigation", "id": str(open_platform.investigation_id)},
            "reason_code": "spam",
            "idempotency_key": "susp-flag-0001",
        },
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "Account suspended"}
    r = client.get("/me/moderation-requests", headers=as_user("bob"))
    assert r.status_code == 403
    assert r.json() == {"detail": "Account suspended"}


def _attach_topic(platform, owner_id: UUID, title: str = "Citizen topic title") -> None:
    with connection(platform.settings) as conn:
        contrib = conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s LIMIT 1",
            (platform.investigation_id,),
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO investigation_topics
                   (investigation_id, title, created_by, founding_contribution_id)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (investigation_id) DO NOTHING""",
            (platform.investigation_id, title, owner_id, contrib),
        )


def test_moderation_action_dispute_and_flag_authorization_adversarial(open_platform, firebase):
    """Unauthorized citizens supplied with real action IDs cannot dispute or flag them."""
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    register(open_platform.settings, "bob")
    mod = make_admin(open_platform, "mod", "admin:moderation", "admin:investigations")
    _attach_topic(open_platform, alice)
    comment_id = _insert_comment(open_platform, alice, "alice comment")
    correction_id = _insert_correction(open_platform, alice, "alice correction")
    client = TestClient(create_app(open_platform.settings))

    # Hide Alice's investigation, correction and comment.
    inv_hide = moderate(open_platform, mod, "investigation", open_platform.investigation_id, "hide")
    corr_hide = moderate(open_platform, mod, "correction", correction_id, "hide")
    comm_hide = moderate(open_platform, mod, "comment", comment_id, "hide")

    # Bob (unauthorized) supplied with Alice's real hide action IDs gets 404 for both dispute
    # and flag (no kind="flag" bypass).
    for idx, aid in enumerate((inv_hide, corr_hide, comm_hide)):
        for kind in ("dispute", "flag"):
            r = client.post(
                "/moderation-requests",
                headers=as_user("bob"),
                json={
                    "kind": kind,
                    "target": {"kind": "moderation_action", "id": str(aid)},
                    "reason_code": "other",
                    "idempotency_key": f"bob-unauth-{kind}-{idx}",
                },
            )
            assert r.status_code == 404, (kind, aid, r.text)
            assert r.json() == {"detail": "Resource not found"}

    # Lock on a hidden investigation: neither Bob nor Alice can dispute the lock while hidden.
    hidden_lock = moderate(
        open_platform, mod, "investigation", open_platform.investigation_id, "lock"
    )
    for who in ("bob", "alice"):
        for kind in ("dispute", "flag"):
            r = client.post(
                "/moderation-requests",
                headers=as_user(who),
                json={
                    "kind": kind,
                    "target": {"kind": "moderation_action", "id": str(hidden_lock)},
                    "reason_code": "other",
                    "idempotency_key": f"{who}-hidden-lock-{kind}",
                },
            )
            assert r.status_code == 404, (who, kind, r.text)

    # Alice (owner) can dispute her currently effective hides on comment and correction.
    r_comm = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": str(comm_hide)},
            "reason_code": "other",
            "idempotency_key": "alice-comm-hide-01",
        },
    )
    assert r_comm.status_code == 201, r_comm.text
    r_corr = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": str(corr_hide)},
            "reason_code": "other",
            "idempotency_key": "alice-corr-hide-01",
        },
    )
    assert r_corr.status_code == 201, r_corr.text

    # Restore investigation: now Bob can dispute the active lock (visible + locked),
    # while the restore action itself and the superseded inv_hide return 404.
    inv_restore = moderate(
        open_platform, mod, "investigation", open_platform.investigation_id, "restore"
    )
    for kind in ("dispute", "flag"):
        assert (
            client.post(
                "/moderation-requests",
                headers=as_user("alice"),
                json={
                    "kind": kind,
                    "target": {"kind": "moderation_action", "id": str(inv_restore)},
                    "reason_code": "other",
                    "idempotency_key": f"alice-restore-{kind}",
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/moderation-requests",
                headers=as_user("alice"),
                json={
                    "kind": kind,
                    "target": {"kind": "moderation_action", "id": str(inv_hide)},
                    "reason_code": "other",
                    "idempotency_key": f"alice-old-hide-{kind}",
                },
            ).status_code
            == 404
        )

    # Bob disputes the active lock on the now-visible investigation -> 201.
    r_lock = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": str(hidden_lock)},
            "reason_code": "other",
            "idempotency_key": "bob-visible-lock-01",
        },
    )
    assert r_lock.status_code == 201, r_lock.text

    # Supersede comm_hide (restore + hide2) and unlock the investigation:
    # - new disputes against superseded comm_hide, old lock, unlock, and unknown UUID get 404;
    # - authorized idempotent replays for comm_hide and hidden_lock still return 201!
    moderate(open_platform, mod, "comment", comment_id, "restore")
    moderate(open_platform, mod, "comment", comment_id, "hide")
    inv_unlock = moderate(
        open_platform, mod, "investigation", open_platform.investigation_id, "unlock"
    )
    for idx, aid in enumerate((comm_hide, hidden_lock, inv_unlock, uuid4())):
        for kind in ("dispute", "flag"):
            r = client.post(
                "/moderation-requests",
                headers=as_user("alice"),
                json={
                    "kind": kind,
                    "target": {"kind": "moderation_action", "id": str(aid)},
                    "reason_code": "other",
                    "idempotency_key": f"alice-stale-{kind}-{idx}",
                },
            )
            assert r.status_code == 404, (kind, aid, r.text)

    # Authorized idempotent replays still succeed even after the actions were superseded/unlocked.
    replay_comm = client.post(
        "/moderation-requests",
        headers=as_user("alice"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": str(comm_hide)},
            "reason_code": "other",
            "idempotency_key": "alice-comm-hide-01",
        },
    )
    assert replay_comm.status_code == 201
    assert replay_comm.json() == r_comm.json()

    replay_lock = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "dispute",
            "target": {"kind": "moderation_action", "id": str(hidden_lock)},
            "reason_code": "other",
            "idempotency_key": "bob-visible-lock-01",
        },
    )
    assert replay_lock.status_code == 201
    assert replay_lock.json() == r_lock.json()


def test_concurrent_state_change_during_dispute_submission(open_platform, firebase):
    """A dispute waits on content_states FOR SHARE while an admin restore commits, then sees
    the restored state and refuses with 404 instead of creating a stale dispute."""
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    mod = make_admin(open_platform, "mod", "admin:moderation")
    comment_id = _insert_comment(open_platform, alice, "contested comment")
    hide_id = moderate(open_platform, mod, "comment", comment_id, "hide")
    app = create_app(open_platform.settings)

    # Admin starts restoring the comment and holds content_states FOR UPDATE before committing.
    admin_conn = psycopg.connect(str(open_platform.settings.database_url))
    admin_conn.execute(
        "SELECT 1 FROM content_states WHERE target_kind = 'comment' AND target_id = %s FOR UPDATE",
        (comment_id,),
    )
    restore_id = uuid4()
    admin_conn.execute(
        """INSERT INTO moderation_actions
               (id, target_kind, target_id, investigation_id, action, reason_code, note, actor_id)
           VALUES (%s, 'comment', %s, %s, 'restore', 'other', 'restored', %s)""",
        (restore_id, comment_id, open_platform.investigation_id, mod),
    )
    admin_conn.execute(
        """UPDATE content_states SET hidden = false, last_action_id = %s
           WHERE target_kind = 'comment' AND target_id = %s""",
        (restore_id, comment_id),
    )

    result: list[int] = []

    def submit_dispute() -> None:
        r = TestClient(app).post(
            "/moderation-requests",
            headers=as_user("alice"),
            json={
                "kind": "dispute",
                "target": {"kind": "moderation_action", "id": str(hide_id)},
                "reason_code": "other",
                "idempotency_key": "concurrent-restore-01",
            },
        )
        result.append(r.status_code)

    thread = threading.Thread(target=submit_dispute)
    thread.start()
    time.sleep(1.0)
    admin_conn.commit()
    admin_conn.close()
    thread.join(30)

    assert result == [404]
    with connection(open_platform.settings) as conn:
        count = conn.execute(
            "SELECT count(*) AS n FROM moderation_requests WHERE target_id = %s", (hide_id,)
        ).fetchone()["n"]
    assert count == 0


def test_dispute_on_correction_withdrawal_refused_and_replay_preserves_submission_state(
    open_platform, firebase
):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    register(open_platform.settings, "bob")
    mod = make_admin(open_platform, "mod", "admin:moderation")
    c1 = _insert_correction(open_platform, alice, "initial rejection")
    version_id = _ensure_version_id(open_platform)
    c_withdraw = uuid4()
    with connection(open_platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO corrections
                   (id, investigation_id, action, target_version_record_id, relationship_id,
                    prior_correction_id, reason, author_id, accepted_revision,
                    idempotency_key, payload_fingerprint)
               VALUES (%s, %s, 'withdraw', %s, 'rel-p3-test', %s,
                       'withdrawing correction', %s, 2, %s, 'fp-wd')""",
            (c_withdraw, open_platform.investigation_id, version_id, c1, alice, uuid4().hex),
        )
    client = TestClient(create_app(open_platform.settings))

    # Disputing a withdrawal event is refused with 422 (no meaningful overturn is possible).
    dispute_wd = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "dispute",
            "target": {"kind": "correction", "id": str(c_withdraw)},
            "reason_code": "wrong_correction",
            "idempotency_key": "dispute-wd-0001",
        },
    )
    assert dispute_wd.status_code == 422, dispute_wd.text
    assert dispute_wd.json() == {"detail": "Withdrawal corrections cannot be disputed"}

    # Flagging a withdrawal event (e.g. for abusive reason text) is still allowed.
    flag_wd = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "correction", "id": str(c_withdraw)},
            "reason_code": "abuse",
            "idempotency_key": "flag-wd-0001",
        },
    )
    assert flag_wd.status_code == 201, flag_wd.text
    req_id = flag_wd.json()["request_id"]

    # Resolve the flag as dismissed: POST replay still returns the original submission state
    # ("open"), while GET /me/moderation-requests returns the current state ("dismissed").
    res = client.post(
        f"/admin/moderation-requests/{req_id}/resolve",
        headers=as_user("mod"),
        json={"outcome": "dismissed", "note": "reason text is fine"},
    )
    assert res.status_code == 204
    replay = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "correction", "id": str(c_withdraw)},
            "reason_code": "abuse",
            "idempotency_key": "flag-wd-0001",
        },
    )
    assert replay.status_code == 201
    assert replay.json() == {"request_id": req_id, "state": "open"}
    tracked = client.get("/me/moderation-requests", headers=as_user("bob")).json()["items"]
    assert next(i["state"] for i in tracked if i["request_id"] == req_id) == "dismissed"

    # Hiding the withdrawal correction causes a dispute attempt to return 404 (not 422),
    # so hidden corrections never leak their action kind.
    moderate(open_platform, mod, "correction", c_withdraw, "hide")
    hidden_wd = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "dispute",
            "target": {"kind": "correction", "id": str(c_withdraw)},
            "reason_code": "wrong_correction",
            "idempotency_key": "dispute-hidden-wd-0001",
        },
    )
    assert hidden_wd.status_code == 404
    assert hidden_wd.json() == {"detail": "Resource not found"}


def _insert_withdrawal(platform, author_id: UUID, prior_id: UUID) -> UUID:
    wd_id = uuid4()
    with connection(platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO corrections
                   (id, investigation_id, action, target_version_record_id, relationship_id,
                    prior_correction_id, reason, author_id, accepted_revision,
                    idempotency_key, payload_fingerprint)
               VALUES (%s, %s, 'withdraw', %s, 'rel-p3-test', %s,
                       'withdrawn', %s, 2, %s, 'fp-wd')""",
            (
                wd_id,
                platform.investigation_id,
                _ensure_version_id(platform),
                prior_id,
                author_id,
                uuid4().hex,
            ),
        )
    return wd_id


def test_refused_withdrawal_dispute_writes_nothing_and_consumes_no_quota(open_platform, firebase):
    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    register(open_platform.settings, "bob")
    c1 = _insert_correction(open_platform, alice, "initial rejection")
    wd = _insert_withdrawal(open_platform, alice, c1)
    limits = dict(open_platform.settings.hosted_open_limits)
    limits["moderation_requests"] = (1, 1)
    client = TestClient(
        create_app(open_platform.settings.model_copy(update={"hosted_open_limits": limits}))
    )

    def counts() -> tuple[int, int]:
        with connection(open_platform.owner, environment_check=False) as conn:
            reqs = conn.execute("SELECT count(*) AS n FROM moderation_requests").fetchone()["n"]
            auds = conn.execute(
                """SELECT count(*) AS n FROM audit_events
                   WHERE action IN ('dispute.created', 'flag.created')"""
            ).fetchone()["n"]
        return reqs, auds

    before = counts()
    for n in range(3):
        r = client.post(
            "/moderation-requests",
            headers=as_user("bob"),
            json={
                "kind": "dispute",
                "target": {"kind": "correction", "id": str(wd)},
                "reason_code": "wrong_correction",
                "idempotency_key": f"wd-noquota-dispute-{n}",
            },
        )
        assert r.status_code == 422, r.text
        assert r.json() == {"detail": "Withdrawal corrections cannot be disputed"}
    assert counts() == before

    # The single quota slot is still free after three refused disputes.
    flag = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "correction", "id": str(wd)},
            "reason_code": "abuse",
            "idempotency_key": "wd-noquota-flag-1",
        },
    )
    assert flag.status_code == 201, flag.text

    # At quota: target refusal (422) still precedes quota (429).
    at_quota = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "dispute",
            "target": {"kind": "correction", "id": str(wd)},
            "reason_code": "wrong_correction",
            "idempotency_key": "wd-atquota-dispute",
        },
    )
    assert at_quota.status_code == 422, at_quota.text
    assert at_quota.json() == {"detail": "Withdrawal corrections cannot be disputed"}

    over_quota_flag = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={
            "kind": "flag",
            "target": {"kind": "correction", "id": str(wd)},
            "reason_code": "abuse",
            "idempotency_key": "wd-noquota-flag-2",
        },
    )
    assert over_quota_flag.status_code == 429, over_quota_flag.text


def test_legacy_withdrawal_dispute_replays_with_original_id_and_open_state(open_platform, firebase):
    from civiscope_api.citizen.moderation import ModerationRequestCreate, _payload_fingerprint

    alice = register(open_platform.settings, "alice")["registered_principal_id"]
    bob = register(open_platform.settings, "bob")["registered_principal_id"]
    c1 = _insert_correction(open_platform, alice, "initial rejection")
    wd = _insert_withdrawal(open_platform, alice, c1)
    client = TestClient(create_app(open_platform.settings))

    legacy_body = {
        "kind": "dispute",
        "target": {"kind": "correction", "id": str(wd)},
        "reason_code": "wrong_correction",
        "idempotency_key": "wd-legacy-replay-01",
    }
    legacy_id = uuid4()
    fingerprint = _payload_fingerprint(ModerationRequestCreate(**legacy_body))
    with connection(open_platform.owner, environment_check=False) as conn:
        conn.execute(
            """INSERT INTO moderation_requests
                   (id, kind, requester_id, target_kind, target_id, investigation_id,
                    reason_code, note, idempotency_key, payload_fingerprint)
               VALUES (%s, 'dispute', %s, 'correction', %s, %s, 'wrong_correction', NULL,
                       'wd-legacy-replay-01', %s)""",
            (legacy_id, bob, wd, open_platform.investigation_id, fingerprint),
        )

    # Replaying the pre-amendment withdrawal dispute returns 201 with original ID and "open".
    replay = client.post("/moderation-requests", headers=as_user("bob"), json=legacy_body)
    assert replay.status_code == 201, replay.text
    assert replay.json() == {"request_id": str(legacy_id), "state": "open"}

    # Same key with another payload gets 409 before target checks.
    conflict = client.post(
        "/moderation-requests",
        headers=as_user("bob"),
        json={**legacy_body, "kind": "flag", "reason_code": "abuse"},
    )
    assert conflict.status_code == 409, conflict.text

    # A refused key stores nothing and can be reused for a valid flag.
    refused_body = {**legacy_body, "idempotency_key": "wd-refused-reuse-01"}
    assert (
        client.post("/moderation-requests", headers=as_user("bob"), json=refused_body).status_code
        == 422
    )
    assert (
        client.post(
            "/moderation-requests",
            headers=as_user("bob"),
            json={**refused_body, "kind": "flag", "reason_code": "abuse"},
        ).status_code
        == 201
    )
