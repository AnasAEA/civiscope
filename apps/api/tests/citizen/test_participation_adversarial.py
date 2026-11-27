"""Package 2: permanent regression tests for concurrency races, third-citizen isolation,
read-only mode and suspended-account enforcement."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from citizen_platform import make_admin, platform_database, register, suspend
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


@pytest.mark.integration
def test_create_or_join_race_produces_single_investigation(open_platform, firebase):
    for name in ("u1", "u2", "u3", "u4"):
        register(open_platform.settings, name)
    settings = open_platform.settings.model_copy(
        update={"hosted_max_pending_jobs": 20, "hosted_max_pending_jobs_per_investigation": 10}
    )
    app = create_app(settings)
    shared_url = _SEEDS[0]

    def submit(name: str):
        c = TestClient(app)
        res = c.post(
            "/investigations",
            headers=_headers(name),
            json={
                "collection_id": COLLECTION,
                "submitted_url": shared_url,
                "title": f"Concurrent title from {name}",
                "idempotency_key": f"race_join_{name}_001",
            },
        )
        return res.status_code, res.json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, ["u1", "u2", "u3", "u4"]))

    assert [status for status, _ in results] == [202, 202, 202, 202]
    inv_ids = {body["investigation_id"] for _, body in results}
    assert len(inv_ids) == 1
    assert sum(1 for _, body in results if body["created"] is True) == 1
    assert sum(1 for _, body in results if body["created"] is False) == 3


@pytest.mark.integration
def test_follow_limit_race_at_199_of_200(open_platform, firebase):
    alice = register(open_platform.settings, "alice")
    alice_id = alice["registered_principal_id"]

    # Seed 199 followed investigations and 4 additional visible investigations to race on.
    race_ids: list[UUID] = []
    followed_one: UUID | None = None
    with connection(open_platform.owner) as conn:
        for idx in range(203):
            inv_id = uuid4()
            conn.execute(
                """INSERT INTO investigations
                       (id, collection_id, source_policy_id, source_policy_version,
                        seed_url, revision, applied_revision)
                   VALUES (%s, 'govuk-news', 'govuk-news-hosted', '2026-11-24', %s, 1, 0)""",
                (inv_id, f"https://www.gov.uk/government/news/follow-seed-{idx}"),
            )
            if idx < 199:
                conn.execute(
                    """INSERT INTO investigation_follows (principal_id, investigation_id)
                       VALUES (%s, %s)""",
                    (alice_id, inv_id),
                )
                if followed_one is None:
                    followed_one = inv_id
            else:
                race_ids.append(inv_id)

    app = create_app(open_platform.settings)

    def follow(inv_id: UUID):
        c = TestClient(app)
        res = c.put(f"/me/follows/{inv_id}", headers=_headers("alice"))
        return res.status_code, res.json() if res.content else None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(follow, race_ids))

    statuses = sorted(status for status, _ in results)
    assert statuses == [204, 422, 422, 422]
    assert all(
        body == {"detail": "Follow limit reached"} for status, body in results if status == 422
    )
    # Re-following an already followed case at 200 stays idempotent (204).
    client = TestClient(app)
    assert client.put(f"/me/follows/{followed_one}", headers=_headers("alice")).status_code == 204


@pytest.mark.integration
def test_comment_quota_race_at_9_of_10(published_open, firebase):
    register(published_open.settings, "alice")
    inv_id = published_open.investigation_id
    app = create_app(published_open.settings)
    client = TestClient(app)

    state = client.get(f"/investigations/{inv_id}", headers=_headers("alice")).json()
    ver_id = state["current_version"]["version_record_id"]

    # Fill 9 of 10 new-tier comments.
    for idx in range(9):
        res = client.post(
            f"/investigations/{inv_id}/comments",
            headers=_headers("alice"),
            json={
                "target": {"kind": "version", "version_record_id": ver_id},
                "stance": "context",
                "body": f"Comment number {idx}",
                "idempotency_key": f"quota_comment_prefill_{idx:02d}",
            },
        )
        assert res.status_code == 201, res.text

    def post_one(idx: int):
        c = TestClient(app)
        res = c.post(
            f"/investigations/{inv_id}/comments",
            headers=_headers("alice"),
            json={
                "target": {"kind": "version", "version_record_id": ver_id},
                "stance": "context",
                "body": f"Race comment {idx}",
                "idempotency_key": f"quota_comment_race_{idx:02d}",
            },
        )
        return res.status_code, res.headers.get("retry-after")

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(post_one, range(4)))

    statuses = sorted(status for status, _ in results)
    assert statuses == [201, 429, 429, 429]
    assert all(retry is not None for status, retry in results if status == 429)


@pytest.mark.integration
def test_third_citizen_isolation_read_only_and_suspended(published_open, firebase):
    alice = register(published_open.settings, "alice")
    bob = register(published_open.settings, "bob")
    charlie = register(published_open.settings, "charlie")
    admin_id = make_admin(published_open, "mod", "admin:accounts")
    inv_id = published_open.investigation_id

    client = TestClient(create_app(published_open.settings))
    secret_a = "PRIVATE-NOTE-ALICE-7712"
    secret_b = "PRIVATE-NOTE-BOB-8834"

    # Alice creates an investigation with a private note; Bob adds a contribution with a note.
    created = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={
            "collection_id": COLLECTION,
            "submitted_url": _SEEDS[1],
            "title": "Third citizen isolation check",
            "note": secret_a,
            "idempotency_key": "third_create_001",
        },
    )
    assert created.status_code == 202
    case_id = created.json()["investigation_id"]
    alice_receipt = created.json()["receipt_id"]

    contrib = client.post(
        f"/investigations/{case_id}/contributions",
        headers=_headers("bob"),
        json={
            "submitted_url": _PAGES[0],
            "note": secret_b,
            "idempotency_key": "third_contrib_001",
        },
    )
    assert contrib.status_code == 202
    bob_receipt = contrib.json()["receipt_id"]

    # On the published demo investigation, Bob creates a correction and a comment.
    state = client.get(f"/investigations/{inv_id}", headers=_headers("bob")).json()
    ver = state["current_version"]
    ver_id = ver["version_record_id"]
    art_id = ver["version"]["artifacts"][0]["version_id"]
    inferred_idx = next(
        i for i, r in enumerate(ver["version"]["relationships"]) if r["basis"] == "machine_inferred"
    )
    rel_id = ver["relationship_refs"][inferred_idx]["relationship_id"]
    corr = client.post(
        f"/investigations/{inv_id}/corrections",
        headers=_headers("bob"),
        json={
            "action": "reject",
            "target_version_record_id": ver_id,
            "relationship_id": rel_id,
            "reason": "Third citizen visibility check",
            "expected_machine_version_id": ver["machine_version_id"],
            "expected_revision": state["revision"],
            "idempotency_key": "third_corr_001",
        },
    )
    assert corr.status_code == 202
    corr_id = corr.json()["correction"]["correction_id"]
    assert (
        client.post(
            f"/investigations/{inv_id}/comments",
            headers=_headers("bob"),
            json={
                "target": {"kind": "version", "version_record_id": ver_id},
                "stance": "context",
                "body": "Public review comment",
                "idempotency_key": "third_comment_001",
            },
        ).status_code
        == 201
    )

    # Charlie inspects every content view: no principal UUIDs, author_id, private_token, or notes.
    forbidden_tokens = [
        str(alice["registered_principal_id"]),
        str(bob["registered_principal_id"]),
        str(charlie["registered_principal_id"]),
        '"author_id"',
        '"private_token"',
        secret_a,
        secret_b,
    ]
    content_paths = [
        "/investigations",
        f"/investigations/{case_id}",
        f"/investigations/{inv_id}",
        f"/investigations/{inv_id}/versions",
        f"/investigations/{inv_id}/versions/{ver_id}",
        f"/investigations/{inv_id}/versions/{ver_id}/artifacts/{art_id}",
        f"/investigations/{inv_id}/evidence-requests",
        f"/investigations/{inv_id}/versions/{ver_id}/evidence-requests",
        f"/investigations/{inv_id}/corrections?state=all",
        f"/investigations/{inv_id}/corrections/{corr_id}",
        f"/investigations/{inv_id}/comments",
    ]
    for path in content_paths:
        res = client.get(path, headers=_headers("charlie"))
        assert res.status_code == 200, f"{path} -> {res.status_code}: {res.text}"
        assert res.headers.get("cache-control") == "no-store"
        for token in forbidden_tokens:
            assert token not in res.text, f"leaked {token!r} in {path}"

    # Charlie cannot see Alice's or Bob's receipts, follows, or activity.
    assert client.get(f"/receipts/{alice_receipt}", headers=_headers("charlie")).status_code == 404
    assert client.get(f"/receipts/{bob_receipt}", headers=_headers("charlie")).status_code == 404
    assert client.get("/me/receipts", headers=_headers("charlie")).json()["items"] == []
    assert client.get("/me/follows", headers=_headers("charlie")).json()["items"] == []
    assert client.get("/me/activity", headers=_headers("charlie")).json()["items"] == []

    # Read-only mode: open reads pass, all P2 writes return 403 Hosted access is read-only.
    ro_client = TestClient(create_app(published_open.read_only_settings))
    for path in (
        "/investigations",
        f"/investigations/{inv_id}/comments",
        "/me/follows",
        "/me/activity",
    ):
        assert ro_client.get(path, headers=_headers("charlie")).status_code == 200
    for method, path, payload in (
        ("POST", "/investigations", {}),
        ("POST", f"/investigations/{inv_id}/contributions", {}),
        ("POST", f"/investigations/{inv_id}/corrections", {}),
        ("POST", f"/investigations/{inv_id}/comments", {}),
        ("PUT", f"/me/follows/{inv_id}", None),
    ):
        res = ro_client.request(method, path, headers=_headers("charlie"), json=payload)
        assert res.status_code == 403
        assert res.json() == {"detail": "Hosted access is read-only"}

    # Suspended citizen receives 403 Account suspended across P2 routes.
    suspend(published_open, admin_id, charlie["registered_principal_id"])
    for path in ("/investigations", f"/investigations/{inv_id}", "/me/follows", "/me/activity"):
        res = client.get(path, headers=_headers("charlie"))
        assert res.status_code == 403
        assert res.json() == {"detail": "Account suspended"}
