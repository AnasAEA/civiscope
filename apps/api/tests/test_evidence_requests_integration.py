"""Real API, PostgreSQL, and worker integration tests for evidence requests (#41).

Exercises the exact PR #69 engine (civiscope_api.gaps) without injected request fixtures:
- V1: open conflicting_publication_date and insufficient_independent_corroboration requests.
- V2: contributed English article explicitly addresses corroboration via evidence_request_id;
      candidate received (basis=addressed, collection=stored), gap stays open.
- V3: failed paywalled-source retrieval opens inaccessible_document; V1/V2 remain stable.
- Authorization (401/403/404/409/422), receipt-token isolation, invitation limits (#67),
  version-bound artifact references, cross-investigation refusal, and legacy/corrupt provenance.
"""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from test_checkpoint import submission
from test_citizen_update_loop_integration import (
    ENGLISH,
    as_actor,
    auth,
    contribution,
    correction_for,
    get,
    invite,
    path_of,
    work,
)
from test_citizen_update_loop_integration import (
    demo as _demo_fixture,
)

from civiscope_api import checkpoint_corpus, checkpoint_store, worker
from civiscope_api.gaps import store as gaps_store
from civiscope_api.review.access import MAX_CONTRIBUTIONS_PER_INVITATION

pytestmark = pytest.mark.integration
demo = _demo_fixture

LOGIN_WALL = "http://premium.eco-lanceur.example/source_cassee.html"
ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def test_evidence_requests_authorization_status_codes_and_scope(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    manager = as_actor(bundle, "manager")
    contributor = as_actor(bundle, "contributor")
    reporter = as_actor(bundle, "reporter")
    receipt_auth = auth(bundle["receipt"]["private_token"])

    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]
    req_path = f"{path}/versions/{v1_id}/evidence-requests"

    # 1. Scoped investigators with investigation:read can read requests.
    for headers in (reviewer, manager):
        res = get(client, req_path, headers)
        assert res["contract"] == "evidence-request-1"
        assert res["state"] == "available"
        assert res["version_record_id"] == v1_id
        assert res["machine_version_id"] == v1["machine_version_id"]

    # 2. Missing or unknown bearer -> 401 with WWW-Authenticate: Bearer and no-store.
    for bad_headers in ({}, auth("prn_" + "x" * 43), auth("not-a-valid-token")):
        resp = client.get(req_path, headers=bad_headers)
        assert resp.status_code == 401
        assert resp.headers["WWW-Authenticate"] == "Bearer"
        assert resp.headers["Cache-Control"] == "no-store"

    # 3. Receipt and invitation credentials cannot access private investigation requests -> 403.
    invitation = invite(client, bundle)
    for forbidden_headers, expected_detail in (
        (receipt_auth, "Receipt credentials are read-only"),
        (auth(invitation["token"]), "Invitation credentials only allow contributions"),
    ):
        resp = client.get(req_path, headers=forbidden_headers)
        assert resp.status_code == 403
        assert resp.json() == {"detail": expected_detail}
        assert resp.headers["Cache-Control"] == "no-store"

    # 4. Authenticated principals without investigation:read -> uniform 404.
    for unscoped in (contributor, reporter, as_actor(bundle, "independent_reviewer")):
        resp = client.get(req_path, headers=unscoped)
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Resource not found"}
        assert resp.headers["Cache-Control"] == "no-store"

    # 5. Another investigation or another investigation's version record -> uniform 404.
    other_accepted = client.post("/reports", json=submission()).json()
    assert asyncio.run(worker.run_once(settings))
    assert asyncio.run(worker.run_once(settings))
    with checkpoint_store.connection(settings) as conn:
        other_inv_id = conn.execute(
            "SELECT report_id FROM receipts WHERE id = %s", (other_accepted["receipt_id"],)
        ).fetchone()["report_id"]
        other_ver_id = conn.execute(
            "SELECT current_version_record_id FROM investigations WHERE id = %s", (other_inv_id,)
        ).fetchone()["current_version_record_id"]

    for foreign_path in (
        f"/investigations/{other_inv_id}/versions/{other_ver_id}/evidence-requests",
        f"/investigations/{other_inv_id}/versions/{v1_id}/evidence-requests",
        f"{path}/versions/{other_ver_id}/evidence-requests",
        f"{path}/versions/{uuid4()}/evidence-requests",
    ):
        resp = client.get(foreign_path, headers=reviewer)
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Resource not found"}
        assert resp.headers["Cache-Control"] == "no-store"

    # 6. Malformed UUID path parameter -> sanitized 422 with no-store.
    bad_path = client.get(f"{path}/versions/not-a-uuid/evidence-requests", headers=reviewer)
    assert bad_path.status_code == 422
    assert bad_path.json() == {"detail": "Invalid checkpoint request"}
    assert bad_path.headers["Cache-Control"] == "no-store"


def test_real_v1_v2_v3_api_sequence_without_fixtures(demo):
    """Exact real API-backed sequence:
    V1: open date and corroboration requests.
    V2: contributed English article explicitly addresses corroboration; candidate received,
        gap remains open (never inferred from BM25).
    V3: failed paywalled-source retrieval opens inaccessible_document; V1/V2 stay stable.
    """
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    invitation = invite(client, bundle)

    # Before V1 is published, addressing any evidence_request_id is rejected with 422.
    premature = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        idempotency_key="premature-req-01",
        evidence_request_id="erq_" + "0" * 32,
    )
    assert premature.status_code == 422
    assert premature.headers["Cache-Control"] == "no-store"

    # --- V1 ---
    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]
    v1_req_path = f"{path}/versions/{v1_id}/evidence-requests"
    v1_requests = get(client, v1_req_path, reviewer)

    assert v1_requests["state"] == "available"
    assert v1_requests["version_record_id"] == v1_id
    assert v1_requests["machine_version_id"] == v1["machine_version_id"]
    assert [r["kind"] for r in v1_requests["requests"]] == [
        "conflicting_publication_date",
        "insufficient_independent_corroboration",
    ]
    date_v1, corr_v1 = v1_requests["requests"]
    assert date_v1["gap"]["state"] == "open"
    assert corr_v1["gap"]["state"] == "open"
    assert corr_v1["candidate"]["state"] == "none"
    corroboration_id = corr_v1["request_id"]
    date_id = date_v1["request_id"]

    # Every artifact reference and span in V1 resolves in V1's artifact reader.
    v1_manifest_ids = {a["version_id"] for a in v1["version"]["artifacts"]}
    for req in v1_requests["requests"]:
        for ref in req["references"]:
            assert ref["artifact_version_id"] in v1_manifest_ids
            artifact = get(
                client,
                f"{path}/versions/{v1_id}/artifacts/{ref['artifact_version_id']}",
                reviewer,
            )
            if ref["span"] is not None:
                start, end = ref["span"]["start"], ref["span"]["end"]
                assert 0 <= start < end <= len(artifact["text"])

    # Invalid / unknown / foreign evidence_request_id on contribution -> 422.
    for bad_req_id in ("not-an-erq-id", "erq_" + "a" * 32):
        rejected = contribution(
            client,
            bundle,
            invitation,
            ENGLISH,
            idempotency_key=f"bad-req-{uuid4().hex[:8]}",
            evidence_request_id=bad_req_id,
        )
        assert rejected.status_code == 422
        assert rejected.headers["Cache-Control"] == "no-store"

    # --- V2: explicitly address corroboration via durable evidence_request_id ---
    secret_note = "PRIVATE_CONTRIBUTOR_NOTE_DO_NOT_LEAK_41"
    accepted = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        note=secret_note,
        idempotency_key="v2-addressed-01",
        evidence_request_id=corroboration_id,
    )
    assert accepted.status_code == 202, accepted.text
    v2_contrib = accepted.json()

    # Exact idempotent replay succeeds with 202; changing evidence_request_id on same key -> 409.
    replay = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        note=secret_note,
        idempotency_key="v2-addressed-01",
        evidence_request_id=corroboration_id,
    )
    assert replay.status_code == 202 and replay.json() == v2_contrib
    conflict = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        note=secret_note,
        idempotency_key="v2-addressed-01",
        evidence_request_id=date_id,
    )
    assert conflict.status_code == 409
    assert conflict.headers["Cache-Control"] == "no-store"

    # Verify durable persistence on append-only contributions table (not free-text note).
    with checkpoint_store.connection(settings) as conn:
        stored_row = conn.execute(
            "SELECT evidence_request_id FROM contributions WHERE id = %s",
            (v2_contrib["contribution_id"],),
        ).fetchone()
        assert stored_row["evidence_request_id"] == corroboration_id
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute(
                "UPDATE contributions SET evidence_request_id = NULL WHERE id = %s",
                (v2_contrib["contribution_id"],),
            )

    work(settings)
    v2 = get(client, path, reviewer)["current_version"]
    v2_id = v2["version_record_id"]
    assert v2["sequence"] == 2
    v2_req_path = f"{path}/versions/{v2_id}/evidence-requests"
    v2_requests = get(client, v2_req_path, reviewer)

    assert v2_requests["state"] == "available"
    assert [r["kind"] for r in v2_requests["requests"]] == [
        "conflicting_publication_date",
        "insufficient_independent_corroboration",
    ]
    date_v2, corr_v2 = v2_requests["requests"]
    assert date_v2["request_id"] == date_id
    assert corr_v2["request_id"] == corroboration_id
    assert date_v2 == date_v1  # unrelated request unchanged
    assert corr_v2["gap"]["state"] == "open"
    assert corr_v2["candidate"]["state"] == "received"
    [cand] = corr_v2["candidate"]["items"]
    assert cand["basis"] == "addressed"
    assert cand["collection"] == "stored"
    assert cand["label"] == "global-eco.example"
    assert cand["artifact_version_id"] in {a["version_id"] for a in v2["version"]["artifacts"]}

    # Transition from V1 -> V2
    transitions_v2 = {t["request_id"]: t for t in v2_requests["comparison"]["transitions"]}
    assert transitions_v2[corroboration_id]["change"] == "candidate_received"
    assert transitions_v2[corroboration_id]["previous_gap"] == "open"
    assert transitions_v2[corroboration_id]["current_gap"] == "open"
    assert transitions_v2[date_id]["change"] == "unchanged"

    # Historical V1 read stays strictly bound to V1 (no candidate leaked back into V1).
    assert get(client, v1_req_path, reviewer) == v1_requests

    # Duplicate source contribution does not close the gap or publish a new version.
    dup = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        idempotency_key="v2-duplicate-01",
        evidence_request_id=corroboration_id,
    )
    assert dup.status_code == 202
    work(settings)
    assert get(client, path, reviewer)["current_version"]["version_record_id"] == v2_id
    assert get(client, v2_req_path, reviewer) == v2_requests

    # --- V3: failed paywalled-source retrieval opens inaccessible_document ---
    failed = contribution(
        client,
        bundle,
        invitation,
        LOGIN_WALL,
        idempotency_key="v3-login-wall-01",
    )
    assert failed.status_code == 202
    v3_contrib = failed.json()
    work(settings)

    # Contributor's private receipt stays isolated to its own failed run.
    v3_receipt = get(
        client, f"/receipts/{v3_contrib['receipt_id']}", auth(v3_contrib["private_token"])
    )
    assert v3_receipt["status"] == "failed"
    assert client.get(v2_req_path, headers=auth(v3_contrib["private_token"])).status_code == 403

    v3 = get(client, path, reviewer)["current_version"]
    v3_id = v3["version_record_id"]
    assert v3["sequence"] == 3
    v3_req_path = f"{path}/versions/{v3_id}/evidence-requests"
    v3_requests = get(client, v3_req_path, reviewer)
    assert [r["kind"] for r in v3_requests["requests"]] == [
        "inaccessible_document",
        "conflicting_publication_date",
        "insufficient_independent_corroboration",
    ]
    inacc_v3, date_v3, corr_v3 = v3_requests["requests"]
    assert inacc_v3["gap"]["state"] == "open"
    assert inacc_v3["gap"]["rule"] == "document_not_stored"
    assert inacc_v3["target"]["url"] == LOGIN_WALL
    assert inacc_v3["attempts"][0]["outcome"] == "login_required"
    assert inacc_v3["attempts"][0]["http_status"] == 401
    assert inacc_v3["attempts"][0]["by_contribution"] is True
    assert date_v3 == date_v2
    assert corr_v3 == corr_v2

    transitions_v3 = {t["request_id"]: t for t in v3_requests["comparison"]["transitions"]}
    assert transitions_v3[inacc_v3["request_id"]]["change"] == "opened"
    assert transitions_v3[date_id]["change"] == "unchanged"
    assert transitions_v3[corroboration_id]["change"] == "unchanged"

    # Historical V1 and V2 reads remain byte-identical after V3 is published.
    assert get(client, v1_req_path, reviewer) == v1_requests
    assert get(client, v2_req_path, reviewer) == v2_requests

    # Existing V3 -> V4 reviewer correction workflow is preserved.
    state_v3 = get(client, path, reviewer)
    corr_resp = client.post(path + "/corrections", json=correction_for(state_v3), headers=reviewer)
    assert corr_resp.status_code == 202
    work(settings, 1)
    v4 = get(client, path, reviewer)["current_version"]
    assert v4["sequence"] == 4
    v4_requests = get(
        client, f"{path}/versions/{v4['version_record_id']}/evidence-requests", reviewer
    )
    assert v4_requests["state"] == "available"

    # Leak check across all responses: no notes, tokens, principal IDs or private receipts.
    forbidden = [
        secret_note,
        bundle["receipt"]["private_token"],
        bundle["receipt"]["receipt_id"],
        v2_contrib["private_token"],
        v2_contrib["receipt_id"],
        v2_contrib["contribution_id"],
        v3_contrib["private_token"],
        v3_contrib["receipt_id"],
        v3_contrib["contribution_id"],
        invitation["token"],
        invitation["invitation_id"],
        *[p["id"] for p in bundle["principals"].values()],
        *[p["credential"] for p in bundle["principals"].values()],
    ]
    serialized = json.dumps([v1_requests, v2_requests, v3_requests, v4_requests])
    for secret in forbidden:
        assert str(secret) not in serialized


def test_unaddressed_contribution_is_not_inferred_from_bm25_and_free_text_note_is_ignored(demo):
    """BM25 similarity or an erq_ ID in a note never creates an addressed candidate."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_requests = get(
        client, f"{path}/versions/{v1['version_record_id']}/evidence-requests", reviewer
    )
    corroboration_id = next(
        r["request_id"]
        for r in v1_requests["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )

    invitation = invite(client, bundle)
    accepted = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        note=f"Mentions {corroboration_id} only in free-text note, not evidence_request_id",
        idempotency_key="unaddressed-bm25-01",
    )
    assert accepted.status_code == 202
    work(settings)

    v2 = get(client, path, reviewer)["current_version"]
    v2_requests = get(
        client, f"{path}/versions/{v2['version_record_id']}/evidence-requests", reviewer
    )
    corr_v2 = next(r for r in v2_requests["requests"] if r["request_id"] == corroboration_id)
    assert corr_v2["candidate"]["state"] == "none"
    assert corr_v2["gap"]["state"] == "open"


def test_resolved_request_cannot_be_addressed_and_invitation_cap_is_preserved(demo):
    """Addressing a resolved request is refused with 422, and #67's per-invitation cap holds."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    invitation = invite(client, bundle)

    # First contribute LOGIN_WALL (401) -> opens inaccessible_document in V2.
    assert (
        contribution(
            client, bundle, invitation, LOGIN_WALL, idempotency_key="cap-try-1"
        ).status_code
        == 202
    )
    work(settings)
    v2 = get(client, path, reviewer)["current_version"]
    v2_reqs = get(client, f"{path}/versions/{v2['version_record_id']}/evidence-requests", reviewer)
    inacc = next(r for r in v2_reqs["requests"] if r["kind"] == "inaccessible_document")
    assert inacc["gap"]["state"] == "open"

    # Unlock LOGIN_WALL and contribute it -> resolves the request in V3.
    family = checkpoint_corpus.FIXTURE_FAMILIES[1]
    manifest = checkpoint_corpus.load_corpus(family)
    unlocked = manifest.model_copy(
        update={
            "documents": tuple(
                doc.model_copy(update={"fixture_http_status": None})
                if doc.url == LOGIN_WALL
                else doc
                for doc in manifest.documents
            )
        }
    )
    original_load = checkpoint_corpus.load_corpus

    def load_unlocked(fam=checkpoint_corpus.INTERNAL_FAMILY):
        return unlocked if fam == family else original_load(fam)

    checkpoint_corpus.load_corpus = load_unlocked
    try:
        assert (
            contribution(
                client,
                bundle,
                invitation,
                LOGIN_WALL,
                idempotency_key="cap-try-2",
                evidence_request_id=inacc["request_id"],
            ).status_code
            == 202
        )
        work(settings)
    finally:
        checkpoint_corpus.load_corpus = original_load

    v3 = get(client, path, reviewer)["current_version"]
    v3_reqs = get(client, f"{path}/versions/{v3['version_record_id']}/evidence-requests", reviewer)
    resolved = next(r for r in v3_reqs["requests"] if r["request_id"] == inacc["request_id"])
    assert resolved["gap"]["state"] == "resolved"
    assert resolved["gap"]["rule"] == "document_stored"
    assert any(ref["role"] == "resolving_page" for ref in resolved["references"])

    # Addressing the now-resolved request is refused with 422.
    after_resolved = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        idempotency_key="cap-try-after-resolved",
        evidence_request_id=inacc["request_id"],
    )
    assert after_resolved.status_code == 422

    # #67 per-invitation contribution bound still holds (2 already used above).
    corroboration_id = next(
        r["request_id"]
        for r in v3_reqs["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )
    for i in range(MAX_CONTRIBUTIONS_PER_INVITATION - 2):
        resp = contribution(
            client,
            bundle,
            invitation,
            ENGLISH,
            idempotency_key=f"cap-fill-{i:04d}",
            evidence_request_id=corroboration_id,
        )
        assert resp.status_code == 202
    over_cap = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        idempotency_key="cap-overflow-01",
        evidence_request_id=corroboration_id,
    )
    assert over_cap.status_code == 401
    assert over_cap.headers["WWW-Authenticate"] == "Bearer"


def test_cross_investigation_artifact_refusal_and_unavailable_states(demo, monkeypatch):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]
    req_path = f"{path}/versions/{v1_id}/evidence-requests"

    # 1. Cross-investigation artifact reference is refused as unavailable(provenance_mismatch).
    real_read = gaps_store.read_requests

    def inject_foreign_artifact(conn, inv_id, rec_id):
        derived = real_read(conn, inv_id, rec_id)
        payload = derived.model_dump(mode="json")
        payload["requests"][0]["references"][0]["artifact_version_id"] = "av_" + "0" * 32
        return type(derived).model_validate(payload)

    monkeypatch.setattr("civiscope_api.review.requests.read_requests", inject_foreign_artifact)
    mismatch = get(client, req_path, reviewer)
    assert mismatch["state"] == "unavailable"
    assert mismatch["unavailable_reason"] == "provenance_mismatch"
    assert mismatch["requests"] == []
    assert mismatch["comparison"]["comparable"] is False

    # 2. Out-of-bounds span reference is refused as unavailable(provenance_mismatch).
    def inject_bad_span(conn, inv_id, rec_id):
        derived = real_read(conn, inv_id, rec_id)
        payload = derived.model_dump(mode="json")
        payload["requests"][0]["references"][0]["span"] = {"start": 0, "end": 999999}
        return type(derived).model_validate(payload)

    monkeypatch.setattr("civiscope_api.review.requests.read_requests", inject_bad_span)
    bad_span = get(client, req_path, reviewer)
    assert bad_span["state"] == "unavailable"
    assert bad_span["unavailable_reason"] == "provenance_mismatch"
    monkeypatch.setattr("civiscope_api.review.requests.read_requests", real_read)

    # 3. Missing publishing job run -> unavailable(provenance_missing).
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            "ALTER TABLE investigation_jobs DISABLE TRIGGER investigation_jobs_frozen_output"
        )
        conn.execute(
            """UPDATE investigation_jobs SET result = NULL
               WHERE id = (SELECT job_id FROM machine_versions WHERE version_record_id = %s)""",
            (v1_id,),
        )
        conn.execute(
            "ALTER TABLE investigation_jobs ENABLE TRIGGER investigation_jobs_frozen_output"
        )
    missing = get(client, req_path, reviewer)
    assert missing["state"] == "unavailable"
    assert missing["unavailable_reason"] == "provenance_missing"
    assert missing["requests"] == []

    # 4. Legacy id_scheme -> unavailable(legacy_publication).
    with checkpoint_store.connection(settings) as conn:
        conn.execute("ALTER TABLE machine_versions DISABLE TRIGGER machine_versions_append_only")
        conn.execute(
            "UPDATE machine_versions SET id_scheme = 'mv-legacy-0' WHERE version_record_id = %s",
            (v1_id,),
        )
        conn.execute("ALTER TABLE machine_versions ENABLE TRIGGER machine_versions_append_only")
    legacy = get(client, req_path, reviewer)
    assert legacy["state"] == "unavailable"
    assert legacy["unavailable_reason"] == "legacy_publication"
    assert legacy["requests"] == []


def test_migration_0008_upgrade_and_downgrade(database):
    """Migration 0008 adds nullable evidence_request_id with CHECK and downgrades cleanly."""
    command.downgrade(ALEMBIC, "0007_investigation_access")
    with checkpoint_store.connection(database) as conn:
        cols = {
            row["column_name"]
            for row in conn.execute(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_schema = current_schema() AND table_name = 'contributions'"""
            )
        }
        assert "evidence_request_id" not in cols
    command.upgrade(ALEMBIC, "head")
    with checkpoint_store.connection(database) as conn:
        cols = {
            row["column_name"]
            for row in conn.execute(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_schema = current_schema() AND table_name = 'contributions'"""
            )
        }
        assert "evidence_request_id" in cols
