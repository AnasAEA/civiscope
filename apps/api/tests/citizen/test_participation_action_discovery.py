"""Package 2: moderation action discovery on GET /me/activity and GET /investigations/{id}.

Verifies direct ownership isolation, no inherited hide IDs, state-dimension semantics
(superseded actions, cross-dimension hide/lock independence), restoration/unlock clearing,
and zero leakage of admin notes, reason codes, actor IDs or request_ids.
"""

from uuid import UUID, uuid4

import pytest
from citizen_platform import make_admin, platform_database, register
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import work

from civiscope_api.checkpoint_corpus import load_corpus
from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted.sources import CITIZEN_FIXTURE, CITIZEN_FIXTURE_FAMILY
from civiscope_api.main import create_app

COLLECTION = CITIZEN_FIXTURE.name
_MANIFEST = load_corpus(CITIZEN_FIXTURE_FAMILY)
_SEEDS = _MANIFEST.seed_urls
_PAGES = tuple(
    doc.url
    for doc in _MANIFEST.documents
    if doc.content_type == "text/html" and doc.role not in ("seed", "out-of-policy-control")
)


@pytest.fixture
def published_open(demo):
    local_settings, _, _ = demo
    work(local_settings)
    with platform_database(demo, open_marker=True) as platform:
        yield platform


def _headers(subject: str) -> dict:
    from test_hosted_api_integration import as_user

    return as_user(subject)


def _act(
    settings,
    admin_id: UUID,
    investigation_id: UUID,
    target_kind: str,
    target_id: UUID,
    action: str,
    *,
    note: str = "INTERNAL-ADMIN-NOTE-DO-NOT-LEAK",
    reason_code: str = "abuse",
    request_id: UUID | None = None,
) -> UUID:
    action_id = uuid4()
    with connection(settings) as conn:
        conn.execute(
            """INSERT INTO moderation_actions
                   (id, target_kind, target_id, investigation_id, action, reason_code, note,
                    actor_id, request_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                action_id,
                target_kind,
                target_id,
                investigation_id,
                action,
                reason_code,
                note,
                admin_id,
                request_id,
            ),
        )
        hidden = action == "hide"
        locked = action == "lock"
        conn.execute(
            """INSERT INTO content_states (target_kind, target_id, hidden, locked, last_action_id)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (target_kind, target_id) DO UPDATE SET
                   hidden = CASE WHEN %s IN ('hide', 'restore') THEN EXCLUDED.hidden
                                 ELSE content_states.hidden END,
                   locked = CASE WHEN %s IN ('lock', 'unlock') THEN EXCLUDED.locked
                                 ELSE content_states.locked END,
                   last_action_id = EXCLUDED.last_action_id""",
            (target_kind, target_id, hidden, locked, action_id, action, action),
        )
    return action_id


@pytest.mark.integration
def test_activity_moderation_action_id_isolation_inherited_hides_and_restore(
    published_open, firebase
):
    register(published_open.settings, "alice")
    bob = register(published_open.settings, "bob")
    admin_id = make_admin(published_open, "mod", "admin:moderation", "admin:investigations")
    client = TestClient(create_app(published_open.settings))

    # Alice creates an investigation; Bob contributes to it.
    created = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": _SEEDS[0],
            "title": "Action discovery isolation test",
            "idempotency_key": "disc_create_001",
        },
    )
    assert created.status_code == 202
    case_id = UUID(created.json()["investigation_id"])

    contrib = client.post(
        f"/investigations/{case_id}/contributions",
        headers=_headers("bob"),
        json={
            "submitted_url": _PAGES[0],
            "idempotency_key": "disc_contrib_001",
        },
    )
    assert contrib.status_code == 202
    contrib_id = contrib.json()["contribution_id"]

    # Insert a flag by Bob to prove someone else's request_id is never leaked to Alice.
    flag_id = uuid4()
    with connection(published_open.settings) as conn:
        conn.execute(
            """INSERT INTO moderation_requests
                   (id, kind, requester_id, target_kind, target_id, investigation_id,
                    reason_code, note, idempotency_key, payload_fingerprint)
               VALUES (%s, 'flag', %s, 'investigation', %s, %s,
                       'spam', 'REPORTER-FLAG-NOTE-SECRET', 'flag_disc_001', 'fp_flag_1')""",
            (flag_id, bob["registered_principal_id"], case_id, case_id),
        )

    # Before any moderation, moderation_action_id is None for both Alice and Bob.
    alice_act = client.get("/me/activity", headers=_headers("alice")).json()["items"]
    inv_item = next(a for a in alice_act if a["kind"] == "investigation")
    assert inv_item["moderation_action_id"] is None

    # Hide Alice's investigation (first hide, then superseded second hide).
    secret_note = "SECRET-MOD-NOTE-9911"
    hide1 = _act(
        published_open.settings,
        admin_id,
        case_id,
        "investigation",
        case_id,
        "hide",
        note=secret_note,
        request_id=flag_id,
    )
    hide2 = _act(
        published_open.settings,
        admin_id,
        case_id,
        "investigation",
        case_id,
        "hide",
        note=secret_note,
        request_id=flag_id,
    )
    # Lock then unlock while still hidden: content_states.last_action_id becomes unlock,
    # but visibility dimension must still report hide2!
    _act(published_open.settings, admin_id, case_id, "investigation", case_id, "lock")
    _act(published_open.settings, admin_id, case_id, "investigation", case_id, "unlock")

    alice_res = client.get("/me/activity", headers=_headers("alice"))
    assert alice_res.status_code == 200
    assert str(admin_id) not in alice_res.text
    assert secret_note not in alice_res.text
    assert str(flag_id) not in alice_res.text
    assert "REPORTER-FLAG-NOTE-SECRET" not in alice_res.text
    inv_item = next(a for a in alice_res.json()["items"] if a["kind"] == "investigation")
    assert inv_item["title"] is None
    assert inv_item["moderation_action_id"] == str(hide2)
    assert inv_item["moderation_action_id"] != str(hide1)

    # Bob's contribution under Alice's hidden investigation gets title=None AND
    # moderation_action_id=None (never inherits the investigation's hide action ID).
    bob_act = client.get("/me/activity", headers=_headers("bob")).json()["items"]
    bob_contrib = next(a for a in bob_act if a["id"] == contrib_id)
    assert bob_contrib["title"] is None
    assert bob_contrib["moderation_action_id"] is None

    # Restore Alice's investigation: moderation_action_id returns to None.
    _act(published_open.settings, admin_id, case_id, "investigation", case_id, "restore")
    alice_restored = client.get("/me/activity", headers=_headers("alice")).json()["items"]
    inv_item = next(a for a in alice_restored if a["kind"] == "investigation")
    assert inv_item["title"] == "Action discovery isolation test"
    assert inv_item["moderation_action_id"] is None


@pytest.mark.integration
def test_comment_and_correction_direct_moderation_vs_inherited_investigation_hide(
    published_open, firebase
):
    register(published_open.settings, "alice")
    register(published_open.settings, "bob")
    admin_id = make_admin(published_open, "mod", "admin:moderation")
    inv_id = published_open.investigation_id
    client = TestClient(create_app(published_open.settings))

    state = client.get(f"/investigations/{inv_id}", headers=_headers("bob")).json()
    ver = state["current_version"]
    ver_id = ver["version_record_id"]
    inferred_idx = next(
        i for i, r in enumerate(ver["version"]["relationships"]) if r["basis"] == "machine_inferred"
    )
    rel_id = ver["relationship_refs"][inferred_idx]["relationship_id"]

    # Bob posts a comment and a correction on the published investigation.
    c_res = client.post(
        f"/investigations/{inv_id}/comments",
        headers=_headers("bob"),
        json={
            "target": {"kind": "version", "version_record_id": ver_id},
            "stance": "context",
            "body": "Bob comment for direct hide test",
            "idempotency_key": "disc_comment_001",
        },
    )
    assert c_res.status_code == 201
    comment_id = UUID(c_res.json()["comment_id"])

    corr_res = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("bob"),
        json={
            "action": "reject",
            "target_version_record_id": ver_id,
            "relationship_id": rel_id,
            "reason": "Bob correction for direct hide test",
            "expected_machine_version_id": ver["machine_version_id"],
            "expected_revision": state["revision"],
            "idempotency_key": "disc_corr_001",
        },
    )
    assert corr_res.status_code == 202
    corr_id = UUID(corr_res.json()["correction"]["correction_id"])

    # Hide the parent investigation only: Bob's comment and correction must NOT inherit it.
    _act(published_open.settings, admin_id, inv_id, "investigation", inv_id, "hide")
    bob_items = {
        a["id"]: a for a in client.get("/me/activity", headers=_headers("bob")).json()["items"]
    }
    assert bob_items[str(comment_id)]["moderation_action_id"] is None
    assert bob_items[str(corr_id)]["moderation_action_id"] is None

    # Restore investigation, then directly hide Bob's comment twice and Bob's correction once.
    _act(published_open.settings, admin_id, inv_id, "investigation", inv_id, "restore")
    c_hide1 = _act(published_open.settings, admin_id, inv_id, "comment", comment_id, "hide")
    c_hide2 = _act(published_open.settings, admin_id, inv_id, "comment", comment_id, "hide")
    corr_hide = _act(published_open.settings, admin_id, inv_id, "correction", corr_id, "hide")

    bob_items = {
        a["id"]: a for a in client.get("/me/activity", headers=_headers("bob")).json()["items"]
    }
    assert bob_items[str(comment_id)]["state"] == "hidden"
    assert bob_items[str(comment_id)]["moderation_action_id"] == str(c_hide2)
    assert bob_items[str(comment_id)]["moderation_action_id"] != str(c_hide1)
    assert bob_items[str(corr_id)]["moderation_action_id"] == str(corr_hide)

    # Alice never sees Bob's activity or action IDs.
    assert client.get("/me/activity", headers=_headers("alice")).json()["items"] == []

    # Restore both: moderation_action_id clears back to None.
    _act(published_open.settings, admin_id, inv_id, "comment", comment_id, "restore")
    _act(published_open.settings, admin_id, inv_id, "correction", corr_id, "restore")
    bob_items = {
        a["id"]: a for a in client.get("/me/activity", headers=_headers("bob")).json()["items"]
    }
    assert bob_items[str(comment_id)]["moderation_action_id"] is None
    assert bob_items[str(corr_id)]["moderation_action_id"] is None


@pytest.mark.integration
def test_lock_action_id_on_investigation_read_superseded_cross_dimension_and_unlock(
    open_platform, firebase
):
    register(open_platform.settings, "alice")
    register(open_platform.settings, "bob")
    admin_id = make_admin(open_platform, "mod", "admin:moderation", "admin:investigations")
    client = TestClient(create_app(open_platform.settings))

    created = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": _SEEDS[1],
            "title": "Lock action discovery test",
            "idempotency_key": "disc_lock_001",
        },
    )
    assert created.status_code == 202
    case_id = UUID(created.json()["investigation_id"])

    # Unlocked initially -> locked=False, lock_action_id=None.
    initial = client.get(f"/investigations/{case_id}", headers=_headers("bob")).json()
    assert initial["locked"] is False
    assert initial["lock_action_id"] is None

    # Lock once, then supersede with a second lock.
    secret_lock_note = "SECRET-LOCK-NOTE-4455"
    lock1 = _act(
        open_platform.settings,
        admin_id,
        case_id,
        "investigation",
        case_id,
        "lock",
        note=secret_lock_note,
    )
    lock2 = _act(
        open_platform.settings,
        admin_id,
        case_id,
        "investigation",
        case_id,
        "lock",
        note=secret_lock_note,
    )
    # Hide then restore while locked: content_states.last_action_id is restore,
    # but lock dimension must still return lock2!
    _act(open_platform.settings, admin_id, case_id, "investigation", case_id, "hide")
    _act(open_platform.settings, admin_id, case_id, "investigation", case_id, "restore")

    bob_res = client.get(f"/investigations/{case_id}", headers=_headers("bob"))
    assert bob_res.status_code == 200
    assert str(admin_id) not in bob_res.text
    assert secret_lock_note not in bob_res.text
    bob_json = bob_res.json()
    assert bob_json["locked"] is True
    assert bob_json["lock_action_id"] == str(lock2)
    assert bob_json["lock_action_id"] != str(lock1)

    # Creator also sees the active lock action ID in /me/activity while locked and visible.
    alice_act = client.get("/me/activity", headers=_headers("alice")).json()["items"]
    assert alice_act[0]["moderation_action_id"] == str(lock2)

    # Unlock: lock_action_id and moderation_action_id both clear to None.
    _act(open_platform.settings, admin_id, case_id, "investigation", case_id, "unlock")
    unlocked = client.get(f"/investigations/{case_id}", headers=_headers("bob")).json()
    assert unlocked["locked"] is False
    assert unlocked["lock_action_id"] is None
    alice_act_after = client.get("/me/activity", headers=_headers("alice")).json()["items"]
    assert alice_act_after[0]["moderation_action_id"] is None
