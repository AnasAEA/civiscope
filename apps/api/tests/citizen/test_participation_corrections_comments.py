"""Package 2: citizen corrections (non-authoritative, disputed, authority, admin withdrawal,
closed-author inputs) and comments (targets, replies, retractions, hidden, pauses, locks)."""

import time
from uuid import UUID, uuid4

import pytest
from citizen_platform import ISSUER, make_admin, moderate, platform_database, register
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import work

from civiscope_api.checkpoint_store import connection
from civiscope_api.main import create_app


@pytest.fixture
def published_open(demo):
    local_settings, _, _ = demo
    work(local_settings)
    with platform_database(demo, open_marker=True) as platform:
        yield platform


def _headers(subject: str) -> dict:
    from test_hosted_api_integration import as_user

    return as_user(subject)


def _find_relationships(client: TestClient, inv_id: UUID, subject: str):
    state = client.get(f"/investigations/{inv_id}", headers=_headers(subject)).json()
    version_rec = state["current_version"]
    assert version_rec is not None
    rels = version_rec["version"]["relationships"]
    refs = version_rec["relationship_refs"]
    inferred_idx = next(i for i, r in enumerate(rels) if r["basis"] == "machine_inferred")
    observed_idx = next(i for i, r in enumerate(rels) if r["basis"] == "observed")
    return state, version_rec, refs[inferred_idx], refs[observed_idx]


@pytest.mark.integration
def test_citizen_corrections_authority_disputed_self_review_and_closed_author(
    published_open, firebase
):
    bob = register(published_open.settings, "bob")
    admin_id = make_admin(published_open, "mod", "admin:moderation", "admin:investigations")
    inv_id = published_open.investigation_id
    reporter_id = UUID(published_open.bundle["principals"]["reporter"]["id"])

    # Bind the existing demo reporter (who supplied the founding contribution) to an open-platform
    # identity and handle so we can test self-review and then closing the author's account.
    with connection(published_open.operator_settings) as conn:
        conn.execute(
            """INSERT INTO principal_identities (principal_id, issuer, subject)
               VALUES (%s, %s, 'reporter_alice')""",
            (reporter_id, ISSUER),
        )
        conn.execute(
            "INSERT INTO principal_handles (principal_id, handle) VALUES (%s, 'citizen-rep00001')",
            (reporter_id,),
        )

    client = TestClient(create_app(published_open.settings))
    state, version_rec, inferred, observed = _find_relationships(client, inv_id, "bob")
    base_req = {
        "target_version_record_id": version_rec["version_record_id"],
        "expected_machine_version_id": version_rec["machine_version_id"],
        "expected_revision": state["revision"],
    }

    # 1. Reject on an observed relationship is refused with 422.
    obs_res = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("bob"),
        json={
            **base_req,
            "action": "reject",
            "relationship_id": observed["relationship_id"],
            "reason": "Trying to reject an observed hyperlink",
            "idempotency_key": "corr_observed_001",
        },
    )
    assert obs_res.status_code == 422
    assert obs_res.json() == {"detail": "Only machine suggestions can be rejected"}

    # 2. Self-review by the reporter on her own contributed evidence is refused with 403.
    self_res = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("reporter_alice"),
        json={
            **base_req,
            "action": "reject",
            "relationship_id": inferred["relationship_id"],
            "reason": "Self review attempt",
            "idempotency_key": "corr_self_001",
        },
    )
    assert self_res.status_code == 403
    assert self_res.json() == {"detail": "Self-review is not permitted"}

    # 3. Close/disable the reporter's account (and unverify): her inputs MUST remain correctable
    # by Bob in open mode!
    with connection(published_open.owner) as conn:
        conn.execute(
            """UPDATE principals
               SET enabled = false, identity_verified = false, closed_at = clock_timestamp()
               WHERE id = %s""",
            (reporter_id,),
        )

    # 4. Bob rejects the machine_inferred relationship: succeeds with handle, authority="citizen",
    # disputed=False, and no author_id UUID.
    rej = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("bob"),
        json={
            **base_req,
            "action": "reject",
            "relationship_id": inferred["relationship_id"],
            "reason": "Different municipal event",
            "idempotency_key": "corr_bob_reject_001",
        },
    )
    assert rej.status_code == 202, rej.text
    corr = rej.json()["correction"]
    corr_id = UUID(corr["correction_id"])
    assert "author_id" not in corr
    assert corr["author"] == {"handle": bob["registered_handle"]}
    assert corr["authority"] == "citizen"
    assert corr["disputed"] is False
    assert corr["active"] is True
    assert str(bob["registered_principal_id"]) not in rej.text

    # Original machine version is preserved untouched.
    hist_ver = client.get(
        f"/investigations/{inv_id}/versions/{version_rec['version_record_id']}",
        headers=_headers("bob"),
    )
    assert hist_ver.status_code == 200
    assert any(
        r["relationship_id"] == inferred["relationship_id"]
        for r in hist_ver.json()["relationship_refs"]
    )

    # 5. Insert an open dispute directly -> disputed=True, authority="citizen".
    dispute_id = uuid4()
    with connection(published_open.settings) as conn:
        conn.execute(
            """INSERT INTO moderation_requests
                   (id, kind, requester_id, target_kind, target_id, investigation_id,
                    reason_code, note, idempotency_key, payload_fingerprint)
               VALUES (%s, 'dispute', %s, 'correction', %s, %s,
                       'wrong_correction', 'Disputing rejection', 'disp_key_0001', 'fp1')""",
            (dispute_id, admin_id, corr_id, inv_id),
        )
    disputed_read = client.get(
        f"/investigations/{inv_id}/corrections/{corr_id}", headers=_headers("bob")
    )
    assert disputed_read.status_code == 200
    assert disputed_read.json()["disputed"] is True
    assert disputed_read.json()["authority"] == "citizen"

    # 6. Resolve the dispute as 'upheld' -> disputed=False, authority="admin_upheld".
    with connection(published_open.settings) as conn:
        conn.execute(
            """INSERT INTO moderation_resolutions (request_id, outcome, note, resolved_by)
               VALUES (%s, 'upheld', 'Rejection stands', %s)""",
            (dispute_id, admin_id),
        )
    upheld_read = client.get(
        f"/investigations/{inv_id}/corrections/{corr_id}", headers=_headers("bob")
    )
    assert upheld_read.status_code == 200
    assert upheld_read.json()["disputed"] is False
    assert upheld_read.json()["authority"] == "admin_upheld"

    # 7. Hide the correction -> disappears from list, single read (404), AND active_correction_ids!
    moderate(published_open, admin_id, "correction", corr_id, "hide")
    assert (
        client.get(
            f"/investigations/{inv_id}/corrections/{corr_id}", headers=_headers("bob")
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/investigations/{inv_id}/corrections?state=all", headers=_headers("bob")
        ).json()["items"]
        == []
    )
    inv_state = client.get(f"/investigations/{inv_id}", headers=_headers("bob")).json()
    assert str(corr_id) not in inv_state["active_correction_ids"]

    # Restore it so we can test withdrawal permissions.
    moderate(published_open, admin_id, "correction", corr_id, "restore")

    # 8. Lock the investigation: Bob cannot withdraw (409),
    # admin with stale sign-in (>1h) gets 403 Recent sign-in required,
    # admin with fresh sign-in CAN withdraw even on a locked investigation!
    moderate(published_open, admin_id, "investigation", inv_id, "lock")
    cur_state = client.get(f"/investigations/{inv_id}", headers=_headers("bob")).json()
    withdraw_req = {
        "action": "withdraw",
        "target_version_record_id": version_rec["version_record_id"],
        "relationship_id": inferred["relationship_id"],
        "prior_correction_id": str(corr_id),
        "reason": "Moderator withdrawal",
        "expected_machine_version_id": version_rec["machine_version_id"],
        "expected_revision": cur_state["revision"],
        "idempotency_key": "corr_withdraw_001",
    }
    bob_locked = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("bob"),
        json=withdraw_req,
    )
    assert bob_locked.status_code == 409
    assert bob_locked.json() == {"detail": "Investigation is locked"}

    firebase.account("mod", auth_time=int(time.time()) - 7200)
    stale_admin = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("mod"),
        json=withdraw_req,
    )
    assert stale_admin.status_code == 403
    assert stale_admin.json() == {"detail": "Recent sign-in required"}

    firebase.account("mod", auth_time=int(time.time()) - 5)
    fresh_admin = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("mod"),
        json=withdraw_req,
    )
    assert fresh_admin.status_code == 202, fresh_admin.text
    assert fresh_admin.json()["correction"]["action"] == "withdraw"
    assert fresh_admin.json()["correction"]["active"] is False


@pytest.mark.integration
def test_comments_replies_retractions_hidden_and_links(published_open, firebase):
    alice = register(published_open.settings, "alice")
    register(published_open.settings, "bob")
    admin_id = make_admin(published_open, "mod", "admin:moderation")
    inv_id = published_open.investigation_id
    client = TestClient(create_app(published_open.settings))

    state = client.get(f"/investigations/{inv_id}", headers=_headers("alice")).json()
    ver_id = state["current_version"]["version_record_id"]

    # Too many links (>2) rejected with 422.
    too_many = client.post(
        f"/investigations/{inv_id}/comments",
        headers=_headers("alice"),
        json={
            "target": {"kind": "version", "version_record_id": ver_id},
            "stance": "context",
            "body": "See https://a.example https://b.example https://c.example",
            "idempotency_key": "comment_links_001",
        },
    )
    assert too_many.status_code == 422

    # Create comment on version.
    c1_payload = {
        "target": {"kind": "version", "version_record_id": ver_id},
        "stance": "context",
        "body": "Check https://a.example and https://b.example for dates.",
        "idempotency_key": "comment_key_001",
    }
    c1 = client.post(
        f"/investigations/{inv_id}/comments", headers=_headers("alice"), json=c1_payload
    )
    assert c1.status_code == 201, c1.text
    c1_body = c1.json()
    assert c1_body["author"] == {"handle": alice["registered_handle"]}
    assert c1_body["state"] == "visible"
    assert str(alice["registered_principal_id"]) not in c1.text

    # Idempotency replay & conflict.
    assert (
        client.post(
            f"/investigations/{inv_id}/comments", headers=_headers("alice"), json=c1_payload
        ).json()
        == c1_body
    )
    assert (
        client.post(
            f"/investigations/{inv_id}/comments",
            headers=_headers("alice"),
            json={**c1_payload, "body": "Different body"},
        ).status_code
        == 409
    )

    # Bob replies to Alice's comment.
    c2 = client.post(
        f"/investigations/{inv_id}/comments",
        headers=_headers("bob"),
        json={
            "target": {"kind": "version", "version_record_id": ver_id},
            "reply_to": c1_body["comment_id"],
            "stance": "supports",
            "body": "Confirmed the timeline matches.",
            "idempotency_key": "comment_key_002",
        },
    )
    assert c2.status_code == 201
    c2_body = c2.json()
    assert c2_body["reply_to"] == c1_body["comment_id"]

    # Bob cannot retract Alice's comment (403); Alice can retract her own (204, idempotent).
    assert (
        client.post(
            f"/comments/{c1_body['comment_id']}/retract", headers=_headers("bob")
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/comments/{c1_body['comment_id']}/retract", headers=_headers("alice")
        ).status_code
        == 204
    )
    assert (
        client.post(
            f"/comments/{c1_body['comment_id']}/retract", headers=_headers("alice")
        ).status_code
        == 204
    )

    # Retracted comment stays in list with state="retracted" and empty body.
    listed = client.get(f"/investigations/{inv_id}/comments", headers=_headers("bob")).json()[
        "items"
    ]
    by_id = {c["comment_id"]: c for c in listed}
    assert by_id[c1_body["comment_id"]]["state"] == "retracted"
    assert by_id[c1_body["comment_id"]]["body"] == ""

    # Hide Alice's comment: omitted from list, but Bob's reply stays and keeps reply_to.
    moderate(published_open, admin_id, "comment", UUID(c1_body["comment_id"]), "hide")
    after_hide = client.get(f"/investigations/{inv_id}/comments", headers=_headers("bob")).json()[
        "items"
    ]
    assert [c["comment_id"] for c in after_hide] == [c2_body["comment_id"]]
    assert after_hide[0]["reply_to"] == c1_body["comment_id"]

    # Lock the investigation: Bob cannot retract his comment while locked (409).
    lock_admin = make_admin(published_open, "locker", "admin:investigations")
    moderate(published_open, lock_admin, "investigation", inv_id, "lock")
    locked_retract = client.post(
        f"/comments/{c2_body['comment_id']}/retract", headers=_headers("bob")
    )
    assert locked_retract.status_code == 409
    assert locked_retract.json() == {"detail": "Investigation is locked"}
