"""Citizen moderation requests: POST /moderation-requests and GET /me/moderation-requests."""

from uuid import UUID, uuid4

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
