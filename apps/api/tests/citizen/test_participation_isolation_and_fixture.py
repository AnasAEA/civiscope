"""Package 2: hidden-content leakage across all assembled/historical views, two-citizen
isolation (follows, activity, receipts), and synthetic citizen fixture corpus validation."""

import asyncio
from uuid import UUID, uuid4

import pytest
from citizen_platform import ISSUER, make_admin, moderate, platform_database, register
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import work
from test_hosted_config import AUDIENCE, PROJECT, WORKLOAD_SUBJECT

from civiscope_api.checkpoint_corpus import contributable, load_corpus
from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import public_requests
from civiscope_api.hosted.routes import work_of
from civiscope_api.hosted.sources import (
    CITIZEN_FIXTURE,
    CITIZEN_FIXTURE_FAMILY,
    PROFILES,
    collect_hosted,
)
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


@pytest.mark.integration
def test_hidden_investigation_404_everywhere_including_historical_and_public_refs(
    published_open, firebase
):
    register(published_open.settings, "bob")
    admin_id = make_admin(published_open, "mod", "admin:moderation")
    inv_id = published_open.investigation_id
    reporter_id = UUID(published_open.bundle["principals"]["reporter"]["id"])

    # Give the demo reporter an open-platform identity + handle, and add a topic for the case.
    with connection(published_open.operator_settings) as conn:
        conn.execute(
            """INSERT INTO principal_identities (principal_id, issuer, subject)
               VALUES (%s, %s, 'reporter_alice')""",
            (reporter_id, ISSUER),
        )
        conn.execute(
            "INSERT INTO principal_handles (principal_id, handle) VALUES (%s, 'citizen-rep00002')",
            (reporter_id,),
        )
    with connection(published_open.settings) as conn:
        contrib = conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s LIMIT 1", (inv_id,)
        ).fetchone()
        conn.execute(
            """INSERT INTO investigation_topics
                   (investigation_id, title, created_by, founding_contribution_id)
               VALUES (%s, 'Water notice topic', %s, %s)""",
            (inv_id, reporter_id, contrib["id"]),
        )

    client = TestClient(create_app(published_open.settings))
    state = client.get(f"/investigations/{inv_id}", headers=_headers("bob")).json()
    ver_id = state["current_version"]["version_record_id"]
    art_id = state["current_version"]["version"]["artifacts"][0]["version_id"]
    reqs = client.get(f"/investigations/{inv_id}/evidence-requests", headers=_headers("bob")).json()
    req_id = reqs["requests"][0]["request_id"]

    # Publish a public request ref pointing to this investigation.
    ref = public_requests.new_ref()
    with connection(published_open.owner) as conn:
        conn.execute(
            """INSERT INTO public_request_refs (ref, investigation_id, evidence_request_id)
               VALUES (%s, %s, %s)""",
            (ref, inv_id, req_id),
        )
    assert client.get(f"/public-requests/{ref}", headers=_headers("bob")).status_code == 200

    # Bob follows the investigation and comments on it.
    assert client.put(f"/me/follows/{inv_id}", headers=_headers("bob")).status_code == 204
    comment = client.post(
        f"/investigations/{inv_id}/comments",
        headers=_headers("bob"),
        json={
            "target": {"kind": "version", "version_record_id": ver_id},
            "stance": "question",
            "body": "Any follow-up?",
            "idempotency_key": "hide_comment_001",
        },
    )
    assert comment.status_code == 201
    assert len(client.get("/me/follows", headers=_headers("bob")).json()["items"]) == 1

    # Now hide the investigation.
    moderate(published_open, admin_id, "investigation", inv_id, "hide")

    # Every read and write route under the investigation AND /public-requests/{ref} must be 404!
    routes_404 = [
        ("GET", f"/investigations/{inv_id}"),
        ("GET", f"/investigations/{inv_id}/versions"),
        ("GET", f"/investigations/{inv_id}/versions/{ver_id}"),
        ("GET", f"/investigations/{inv_id}/versions/{ver_id}/artifacts/{art_id}"),
        ("GET", f"/investigations/{inv_id}/evidence-requests"),
        ("GET", f"/investigations/{inv_id}/versions/{ver_id}/evidence-requests"),
        ("GET", f"/investigations/{inv_id}/corrections"),
        ("GET", f"/investigations/{inv_id}/corrections/{uuid4()}"),
        ("GET", f"/investigations/{inv_id}/comments"),
        ("GET", f"/public-requests/{ref}"),
        ("PUT", f"/me/follows/{inv_id}"),
    ]
    for method, path in routes_404:
        res = client.request(method, path, headers=_headers("bob"))
        assert res.status_code == 404, f"{method} {path} returned {res.status_code}: {res.text}"
        assert res.json() == {"detail": "Resource not found"}

    # Write routes under hidden investigation also return 404.
    assert (
        client.post(
            f"/investigations/{inv_id}/contributions",
            headers=_headers("bob"),
            json={
                "submitted_url": "https://www.gov.uk/government/news/hidden-contrib",
                "idempotency_key": "hidden_contrib_001",
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/investigations/{inv_id}/comments",
            headers=_headers("bob"),
            json={
                "target": {"kind": "version", "version_record_id": ver_id},
                "stance": "context",
                "body": "After hide",
                "idempotency_key": "hidden_comment_002",
            },
        ).status_code
        == 404
    )

    # Omitted from GET /investigations and GET /me/follows.
    assert client.get("/investigations", headers=_headers("bob")).json()["items"] == []
    assert client.get("/me/follows", headers=_headers("bob")).json()["items"] == []

    # In GET /me/activity, title is null when the investigation is hidden.
    bob_activity = client.get("/me/activity", headers=_headers("bob")).json()["items"]
    assert any(a["kind"] == "comment" and a["title"] is None for a in bob_activity)

    # Also test owner's receipt stays readable when their open-created investigation is hidden!
    manifest = load_corpus(CITIZEN_FIXTURE_FAMILY)
    created = client.post(
        "/investigations",
        headers=_headers("bob"),
        json={
            "collection_id": CITIZEN_FIXTURE.name,
            "submitted_url": manifest.seed_urls[0],
            "title": "Hidden receipt verification",
            "idempotency_key": "hidden_receipt_001",
        },
    )
    assert created.status_code == 202
    new_inv_id = UUID(created.json()["investigation_id"])
    new_receipt_id = created.json()["receipt_id"]
    published_open.investigation_id = new_inv_id
    moderate(published_open, admin_id, "investigation", new_inv_id, "hide")
    r_detail = client.get(f"/receipts/{new_receipt_id}", headers=_headers("bob"))
    assert r_detail.status_code == 200
    assert r_detail.json()["incorporation"]["reader"] is None


@pytest.mark.integration
def test_follows_and_activity_isolation_between_two_citizens(open_platform, firebase):
    register(open_platform.settings, "alice")
    register(open_platform.settings, "bob")
    client = TestClient(create_app(open_platform.settings))

    # Alice creates an investigation and follows it.
    manifest = load_corpus(CITIZEN_FIXTURE_FAMILY)
    created = client.post(
        "/investigations",
        headers=_headers("alice"),
        json={
            "collection_id": CITIZEN_FIXTURE.name,
            "submitted_url": manifest.seed_urls[1],
            "title": "Isolation verification case",
            "note": "SECRET-ALICE-NOTE-1234",
            "idempotency_key": "iso_create_001",
        },
    )
    assert created.status_code == 202
    case_id = created.json()["investigation_id"]
    assert client.put(f"/me/follows/{case_id}", headers=_headers("alice")).status_code == 204

    # Bob has zero follows, zero receipts, zero activity.
    assert client.get("/me/follows", headers=_headers("bob")).json()["items"] == []
    assert client.get("/me/receipts", headers=_headers("bob")).json()["items"] == []
    assert client.get("/me/activity", headers=_headers("bob")).json()["items"] == []

    # Alice sees her investigation in /me/activity and /me/follows, and can unfollow.
    alice_act = client.get("/me/activity", headers=_headers("alice")).json()["items"]
    assert len(alice_act) == 1
    assert alice_act[0]["kind"] == "investigation"
    assert alice_act[0]["investigation_id"] == case_id
    assert alice_act[0]["title"] == "Isolation verification case"
    assert alice_act[0]["receipt_id"] == created.json()["receipt_id"]
    assert "SECRET-ALICE-NOTE-1234" not in str(alice_act)

    # Filter GET /investigations?following=true works per caller.
    assert (
        len(client.get("/investigations?following=true", headers=_headers("alice")).json()["items"])
        == 1
    )
    assert (
        len(client.get("/investigations?following=true", headers=_headers("bob")).json()["items"])
        == 0
    )

    assert client.delete(f"/me/follows/{case_id}", headers=_headers("alice")).status_code == 204
    assert client.get("/me/follows", headers=_headers("alice")).json()["items"] == []


def test_citizen_fixture_corpus_is_diverse_synthetic_training_only_and_excludes_ville_a():
    from civiscope_api.checkpoint_corpus import CORPUS_DIR

    assert "citizen-fixture" in PROFILES
    assert PROFILES["citizen-fixture"] is CITIZEN_FIXTURE
    assert work_of("citizen-fixture") == "synthetic"
    # Citizen fixture lives outside CORPUS_DIR so the checkpoint corpus stays untouched.
    assert CITIZEN_FIXTURE_FAMILY.directory.name == "citizen_corpus"
    assert CITIZEN_FIXTURE_FAMILY.directory.parent == CORPUS_DIR.parent
    assert CORPUS_DIR not in CITIZEN_FIXTURE_FAMILY.directory.parents

    manifest = load_corpus(CITIZEN_FIXTURE_FAMILY)
    assert manifest.synthetic is True
    assert manifest.split == "train"
    # Every file in citizen_corpus is declared in its manifest.
    declared = {doc.file for doc in manifest.documents} | {"synthetic-manifest.json"}
    assert declared == {path.name for path in CITIZEN_FIXTURE_FAMILY.directory.iterdir()}
    # At least 5 diverse training families.
    assert len(manifest.seed_urls) >= 5
    # ville_a (held-out) must never appear anywhere in the citizen fixture.
    for doc in manifest.documents:
        assert "ville_a" not in doc.id
        assert "ville-a" not in doc.id
        assert "ville_a" not in doc.url
        assert "ville-a" not in doc.url
        assert "ville_a" not in doc.file
        assert "ville-a" not in doc.file
    for seed in manifest.seed_urls:
        assert CITIZEN_FIXTURE.accepts_seed(seed)
        assert CITIZEN_FIXTURE.accepts_page(seed)
    for feed in manifest.feed_urls:
        assert not CITIZEN_FIXTURE.accepts_page(feed)
        assert not contributable(CITIZEN_FIXTURE_FAMILY, feed)
    assert not CITIZEN_FIXTURE.accepts_page("https://www.gov.uk/government/news/live")


def test_citizen_fixture_collects_over_loopback():
    from civiscope_api.settings import Settings

    manifest = load_corpus(CITIZEN_FIXTURE_FAMILY)
    seed = manifest.seed_urls[0]
    req = CITIZEN_FIXTURE.seed_request(str(uuid4()), str(uuid4()), seed)
    settings = Settings(
        _env_file=None,
        database_url="postgresql://civiscope@127.0.0.1:5432/civiscope",
        checkpoint_enabled=False,
        development_identity_enabled=False,
        checkpoint_environment="hosted",
        hosted_api_enabled=True,
        hosted_access_mode="read_write",
        hosted_release_stage="rehearsal",
        hosted_fixture_collection=True,
        hosted_source_profiles=("citizen-fixture",),
        hosted_identity_project_id=PROJECT,
        hosted_workload_audience=AUDIENCE,
        hosted_workload_subject=WORKLOAD_SUBJECT,
        receipt_signing_key="synthetic-hosted-key-not-a-secret-000",
    )
    result = asyncio.run(collect_hosted(req, settings))
    assert len(result.artifacts) >= 1
    assert any(a.source_url == seed for a in result.artifacts)
