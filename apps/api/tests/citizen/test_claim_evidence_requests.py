from uuid import UUID

import pytest
from citizen_platform import platform_database, register
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import ENGLISH, get, work
from test_hosted_api_integration import as_user

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted.operator import publish_request_ref
from civiscope_api.hosted.sources import CITIZEN_FIXTURE
from civiscope_api.main import create_app

SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
CLAIM_KIND = "claim_primary_evidence"


@pytest.mark.integration
def test_open_citizen_claim_request_stays_open_after_evidence_arrives(demo, firebase):
    work(demo[0])
    with platform_database(demo, open_marker=True) as platform:
        settings = platform.settings.model_copy(update={"claim_evidence_requests": True})
        register(settings, "alice")
        register(settings, "bob")
        alice, bob = as_user("alice"), as_user("bob")
        client = TestClient(create_app(settings))
        created = client.post(
            "/investigations",
            headers=alice,
            json={
                "collection_id": CITIZEN_FIXTURE.name,
                "submitted_url": SEED,
                "title": "River measurements (fictional)",
                "idempotency_key": "claim_fixture_seed_01",
            },
        )
        assert created.status_code == 202, created.text
        investigation_id = created.json()["investigation_id"]
        path = f"/investigations/{investigation_id}"
        work(settings)

        v1 = get(client, f"{path}/evidence-requests", bob)
        assert v1["rules"]["version"] == "4"
        claim = next(req for req in v1["requests"] if req["kind"] == CLAIM_KIND)
        request_id = claim["request_id"]
        assert claim["candidate"]["state"] == "none"
        assert claim["gap"]["state"] == "open"
        with connection(platform.operator_settings) as conn:
            ref = publish_request_ref(conn, UUID(investigation_id), request_id)
        published = get(client, f"/public-requests/{ref}", bob)
        assert published["gap"] == "open"
        assert published["actions"] == ["read", "contribute"]
        source = next(ref for ref in claim["references"] if ref["role"] == "claim_passage")
        v1_path = f"{path}/versions/{v1['version_record_id']}"
        artifact = get(client, f"{v1_path}/artifacts/{source['artifact_version_id']}", bob)
        span = source["span"]
        assert source["quote"] == artifact["text"][span["start"] : span["end"]]
        historical_v1 = get(client, f"{v1_path}/evidence-requests", bob)

        disabled = TestClient(create_app(platform.settings))
        default = get(disabled, f"{path}/evidence-requests", bob)
        assert default["rules"]["version"] == "2"
        assert all(req["kind"] != CLAIM_KIND for req in default["requests"])
        disabled_ref = get(disabled, f"/public-requests/{ref}", bob)
        assert disabled_ref["gap"] == "withdrawn"
        assert disabled_ref["actions"] == ["read"]

        listing = get(client, "/investigations", bob)
        entry = next(i for i in listing["items"] if i["investigation_id"] == investigation_id)
        assert entry["open_requests"] == sum(r["gap"]["state"] == "open" for r in v1["requests"])

        contribution = client.post(
            f"{path}/contributions",
            headers=bob,
            json={
                "submitted_url": ENGLISH,
                "evidence_request_id": request_id,
                "idempotency_key": "claim_fixture_contribution_01",
            },
        )
        assert contribution.status_code == 202, contribution.text
        work(settings)

        v2 = get(client, f"{path}/evidence-requests", bob)
        assert v2["version_record_id"] != v1["version_record_id"]
        updated = next(req for req in v2["requests"] if req["request_id"] == request_id)
        assert updated["gap"]["state"] == "open"
        assert updated["candidate"]["state"] == "received"
        (candidate,) = updated["candidate"]["items"]
        assert candidate["basis"] == "addressed" and candidate["collection"] == "stored"
        v2_path = f"{path}/versions/{v2['version_record_id']}"
        target = f"{v2_path}/artifacts/{candidate['artifact_version_id']}"
        assert get(client, target, bob)["source_url"] == ENGLISH
        changes = {item["request_id"]: item for item in v2["comparison"]["transitions"]}
        assert changes[request_id]["change"] == "candidate_received"
        assert get(client, f"{v1_path}/evidence-requests", bob) == historical_v1
        assert get(client, f"/public-requests/{ref}", bob) == published
