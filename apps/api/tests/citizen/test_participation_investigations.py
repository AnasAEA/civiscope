"""Package 2: open investigation browsing/creation, open contributions, quotas and pauses."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from citizen_platform import register
from fastapi.testclient import TestClient

from civiscope_api.checkpoint_corpus import load_corpus
from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen import limits
from civiscope_api.hosted.sources import CITIZEN_FIXTURE, CITIZEN_FIXTURE_FAMILY
from civiscope_api.main import create_app

COLLECTION = CITIZEN_FIXTURE.name
_MANIFEST = load_corpus(CITIZEN_FIXTURE_FAMILY)
_SEEDS = _MANIFEST.seed_urls
_PAGES = tuple(
    doc.url
    for doc in _MANIFEST.documents
    if doc.content_type == "text/html"
    and doc.role != "seed"
    and doc.role != "out-of-policy-control"
)


def _headers(subject: str) -> dict:
    from test_hosted_api_integration import as_user

    return as_user(subject)


def _pause(settings, admin_id: UUID, key: str, enabled: bool = False) -> None:
    with connection(settings) as conn:
        conn.execute(
            "UPDATE platform_controls SET enabled = %s, updated_by = %s WHERE key = %s",
            (enabled, admin_id, key),
        )


def _seed_url(n: int = 0) -> str:
    return _SEEDS[n]


def _page_url(n: int = 0) -> str:
    return _PAGES[n]


@pytest.mark.integration
def test_create_browse_join_and_idempotency(open_platform, firebase):
    alice = register(open_platform.settings, "alice")
    bob = register(open_platform.settings, "bob")
    client = TestClient(create_app(open_platform.settings))

    # Create a new investigation with leading/trailing whitespace in title and a private note.
    secret_note = "PRIVATE-NOTE-ALICE-ONLY-9941"
    url = _seed_url(0)
    payload = {
        "collection_id": COLLECTION,
        "submitted_url": url,
        "title": "   River blue sludge investigation   ",
        "note": secret_note,
        "idempotency_key": "create_inv_key_001",
    }
    res = client.post("/investigations", headers=_headers("alice"), json=payload)
    assert res.status_code == 202, res.text
    assert res.headers.get("cache-control") == "no-store"
    body = res.json()
    assert body["created"] is True
    inv_id = body["investigation_id"]
    receipt_id = body["receipt_id"]
    assert res.headers["location"] == f"/receipts/{receipt_id}"

    # Replay with same key and body returns the same answer.
    replay = client.post("/investigations", headers=_headers("alice"), json=payload)
    assert replay.status_code == 202
    assert replay.json() == body

    # Replay with same key and different title conflicts.
    conflict = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={**payload, "title": "Different title for same key"},
    )
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "Idempotency key payload conflict"}

    # Browse investigations: trimmed title, handle instead of UUID, no private note.
    listing = client.get("/investigations", headers=_headers("bob"))
    assert listing.status_code == 200
    assert listing.headers.get("cache-control") == "no-store"
    items = listing.json()["items"]
    assert len(items) == 1
    item = items[0]
    assert item["investigation_id"] == inv_id
    assert item["title"] == "River blue sludge investigation"
    assert item["created_by"] == {"handle": alice["registered_handle"]}
    assert item["locked"] is False
    assert item["following"] is False
    assert str(alice["registered_principal_id"]) not in listing.text
    assert secret_note not in listing.text

    # Single investigation read includes title, created_by handle, locked, following.
    detail = client.get(f"/investigations/{inv_id}", headers=_headers("bob"))
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["title"] == "River blue sludge investigation"
    assert detail_json["created_by"] == {"handle": alice["registered_handle"]}
    assert detail_json["locked"] is False
    assert detail_json["following"] is False
    assert str(alice["registered_principal_id"]) not in detail.text
    assert secret_note not in detail.text

    # Second citizen submitting the same URL joins the existing investigation (created=False),
    # title is ignored, and it counts as a contribution, NOT an investigation.
    join = client.post(
        "/investigations",
        headers=_headers("bob"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": url,
            "title": "Bob title should be ignored",
            "note": "PRIVATE-NOTE-BOB-ONLY-8821",
            "idempotency_key": "join_inv_key_001",
        },
    )
    assert join.status_code == 202, join.text
    join_body = join.json()
    assert join_body["created"] is False
    assert join_body["investigation_id"] == inv_id

    # Reusing the join idempotency_key with a different URL conflicts with 409.
    join_conflict = client.post(
        "/investigations",
        headers=_headers("bob"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": _seed_url(1),
            "title": "Different case reusing join key",
            "idempotency_key": "join_inv_key_001",
        },
    )
    assert join_conflict.status_code == 409
    assert join_conflict.json() == {"detail": "Idempotency key payload conflict"}

    # Verify quota accounting: alice has 1 investigation / 0 contributions;
    # bob has 0 investigations / 1 contribution.
    with connection(open_platform.settings) as conn:
        alice_p = conn.execute(
            "SELECT * FROM principals WHERE id = %s", (alice["registered_principal_id"],)
        ).fetchone()
        bob_p = conn.execute(
            "SELECT * FROM principals WHERE id = %s", (bob["registered_principal_id"],)
        ).fetchone()
        alice_usage = limits.usage(conn, open_platform.settings, alice_p)
        bob_usage = limits.usage(conn, open_platform.settings, bob_p)
    assert alice_usage["investigations"].used == 1
    assert alice_usage["contributions"].used == 0
    assert bob_usage["investigations"].used == 0
    assert bob_usage["contributions"].used == 1

    # Out-of-profile URL refused with 422.
    bad_url = client.post(
        "/investigations",
        headers=_headers("bob"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": "https://example.org/not-in-profile",
            "title": "Out of profile attempt",
            "idempotency_key": "bad_url_key_001",
        },
    )
    assert bad_url.status_code == 422
    assert bad_url.json() == {"detail": "URL is outside the collection's source profile"}


@pytest.mark.integration
def test_open_contributions_without_invitation_and_no_invitation_routes(open_platform, firebase):
    register(open_platform.settings, "alice")
    register(open_platform.settings, "bob")
    client = TestClient(create_app(open_platform.settings))

    # Invitation routes are not installed in open mode.
    inv_id = open_platform.investigation_id
    assert (
        client.post(
            f"/investigations/{inv_id}/invitations", headers=_headers("alice"), json={}
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/investigations/{inv_id}/invitations/{inv_id}", headers=_headers("alice")
        ).status_code
        == 404
    )

    # Create an open investigation in citizen-fixture and contribute without any invitation header.
    created = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": _seed_url(2),
            "title": "Public procurement review",
            "idempotency_key": "contrib_inv_001",
        },
    )
    assert created.status_code == 202
    case_id = created.json()["investigation_id"]

    contrib_payload = {
        "submitted_url": _page_url(0),
        "note": "BOB-PRIVATE-CONTRIB-NOTE",
        "idempotency_key": "contrib_key_001",
    }
    res = client.post(
        f"/investigations/{case_id}/contributions",
        headers=_headers("bob"),
        json=contrib_payload,
    )
    assert res.status_code == 202, res.text
    cbody = res.json()
    assert cbody["investigation_id"] == case_id
    assert cbody["accepted_revision"] == 2
    assert "private_token" not in cbody
    assert res.headers["location"] == f"/receipts/{cbody['receipt_id']}"

    # Replay returns same answer; different payload returns 409.
    assert (
        client.post(
            f"/investigations/{case_id}/contributions",
            headers=_headers("bob"),
            json=contrib_payload,
        ).json()
        == cbody
    )
    assert (
        client.post(
            f"/investigations/{case_id}/contributions",
            headers=_headers("bob"),
            json={
                **contrib_payload,
                "submitted_url": _page_url(1),
            },
        ).status_code
        == 409
    )

    # Non-existent evidence_request_id -> 409 Evidence request is not open.
    bad_req = client.post(
        f"/investigations/{case_id}/contributions",
        headers=_headers("bob"),
        json={
            "submitted_url": _page_url(2),
            "evidence_request_id": "erq_" + "0" * 32,
            "idempotency_key": "contrib_key_002",
        },
    )
    assert bad_req.status_code == 409
    assert bad_req.json() == {"detail": "Evidence request is not open"}

    # Bob sees his own contribution receipt; Alice cannot see it.
    bob_receipts = client.get("/me/receipts", headers=_headers("bob"))
    assert bob_receipts.status_code == 200
    assert len(bob_receipts.json()["items"]) == 1
    assert bob_receipts.json()["items"][0]["kind"] == "contribution"
    assert bob_receipts.json()["items"][0]["receipt_id"] == cbody["receipt_id"]

    bob_detail = client.get(f"/receipts/{cbody['receipt_id']}", headers=_headers("bob"))
    assert bob_detail.status_code == 200
    alice_probe = client.get(f"/receipts/{cbody['receipt_id']}", headers=_headers("alice"))
    assert alice_probe.status_code == 404


@pytest.mark.integration
def test_pauses_locks_and_quota_race(open_platform, firebase):
    from citizen_platform import make_admin, moderate

    register(open_platform.settings, "alice")
    register(open_platform.settings, "bob")
    admin_id = make_admin(
        open_platform, "admin", "admin:config", "admin:investigations", "admin:moderation"
    )
    # New tier default allows 1 investigation; allow 2 concurrent attempts to race.
    settings = open_platform.settings.model_copy(
        update={
            "hosted_active_reports_per_principal": 5,
            "hosted_max_pending_jobs": 20,
        }
    )
    app = create_app(settings)
    client = TestClient(app)

    # Pause investigations -> 403 Paused by administrators.
    _pause(settings, admin_id, "investigations", False)
    paused = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": _seed_url(0),
            "title": "Blocked while paused",
            "idempotency_key": "paused_inv_001",
        },
    )
    assert paused.status_code == 403
    assert paused.json() == {"detail": "Paused by administrators"}
    _pause(settings, admin_id, "investigations", True)

    # Concurrent quota race: new account has limit 1 investigation/24h.
    # Two parallel POST /investigations with different URLs must admit at most 1.
    def submit_one(idx: int) -> int:
        c = TestClient(app)
        return c.post(
            "/investigations",
            headers=_headers("alice"),
            json={
                "collection_id": COLLECTION,
                "submitted_url": _seed_url(idx),
                "title": f"Concurrent case number {idx}",
                "idempotency_key": f"race_inv_key_{idx:03d}",
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(submit_one, [1, 2]))
    assert statuses == [202, 429]

    # Find the created investigation and test pause + lock on contributions.
    case_id = client.get("/investigations", headers=_headers("bob")).json()["items"][0][
        "investigation_id"
    ]

    _pause(settings, admin_id, "contributions", False)
    paused_c = client.post(
        f"/investigations/{case_id}/contributions",
        headers=_headers("bob"),
        json={
            "submitted_url": _page_url(3),
            "idempotency_key": "paused_contrib_001",
        },
    )
    assert paused_c.status_code == 403
    assert paused_c.json() == {"detail": "Paused by administrators"}
    _pause(settings, admin_id, "contributions", True)

    # Lock the investigation: contributions and joining via POST /investigations return 409.
    open_platform.investigation_id = UUID(case_id)
    moderate(open_platform, admin_id, "investigation", UUID(case_id), "lock")
    locked_c = client.post(
        f"/investigations/{case_id}/contributions",
        headers=_headers("bob"),
        json={
            "submitted_url": _page_url(4),
            "idempotency_key": "locked_contrib_001",
        },
    )
    assert locked_c.status_code == 409
    assert locked_c.json() == {"detail": "Investigation is locked"}
