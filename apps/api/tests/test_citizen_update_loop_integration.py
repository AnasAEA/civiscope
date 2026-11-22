"""Private API, migrated PostgreSQL and the checkpoint worker on the synthetic family."""

import asyncio
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
import pytest
from aiohttp import web
from fastapi.testclient import TestClient
from investigation_steps import assemble, claim, history

from civiscope_api import checkpoint_corpus, checkpoint_store, worker
from civiscope_api.contracts import MachineInvestigationVersion
from civiscope_api.contracts.common import content_fingerprint
from civiscope_api.main import create_app
from civiscope_api.review.bootstrap import provision

pytestmark = pytest.mark.integration
ENGLISH = "http://global-eco.example/english_paraphrase.html"
ARCHIVE = "http://archives.eco-lanceur.example/date_contradictoire.html"


@pytest.fixture
def demo(database, tmp_path):
    settings = database.model_copy(update={"development_identity_enabled": True})
    tmp_path.chmod(0o700)
    bundle_path = tmp_path / "fixture.json"
    provision(settings, bundle_path)
    bundle = json.loads(bundle_path.read_text())
    bundle_path.unlink()
    client = TestClient(create_app(settings), client=("127.0.0.1", 50100))
    try:
        yield settings, client, bundle
    finally:
        worker._ANALYSIS.stop()


def auth(secret):
    return {"Authorization": f"Bearer {secret}"}


def as_actor(bundle, name):
    return auth(bundle["principals"][name]["credential"])


def path_of(bundle):
    return f"/investigations/{bundle['investigation_id']}"


def get(client, path, headers):
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def invite(client, bundle, recipient="contributor"):
    body = {"invitation_id": str(uuid4())}
    if recipient is not None:
        body["recipient_principal_id"] = bundle["principals"][recipient]["id"]
    response = client.post(
        path_of(bundle) + "/invitations", json=body, headers=as_actor(bundle, "manager")
    )
    assert response.status_code == 201, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def contribution(client, bundle, invitation, url=ENGLISH, **fields):
    return client.post(
        path_of(bundle) + "/contributions",
        json={"submitted_url": url, "idempotency_key": "same-update-key", **fields},
        headers=auth(invitation["token"]),
    )


def work(settings, count=2):
    for _ in range(count):
        assert asyncio.run(worker.run_once(settings))
    assert not asyncio.run(worker.run_once(settings))


def correction_for(state, target_index=None):
    record = state["current_version"]
    if target_index is None:
        target_index = next(
            index
            for index, relationship in enumerate(record["version"]["relationships"])
            if relationship["basis"] == "machine_inferred"
        )
    return {
        "action": "reject",
        "relationship_id": record["relationship_refs"][target_index]["relationship_id"],
        "target_version_record_id": record["version_record_id"],
        "expected_machine_version_id": record["machine_version_id"],
        "expected_revision": state["revision"],
        "reason": "The passages overlap but the suggested connection is incorrect.",
        "idempotency_key": "review-reject-01",
    }


def verify_citations(client, path, version, headers):
    texts = {
        artifact["version_id"]: get(client, path + "/artifacts/" + artifact["version_id"], headers)[
            "text"
        ]
        for artifact in version["artifacts"]
    }
    for relationship in version["relationships"]:
        for span in relationship["supporting_spans"]:
            assert texts[span["artifact_version_id"]][span["start"] : span["end"]] == span["quote"]


def test_private_v1_v2_v3_and_return_to_previous_content(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    receipt = bundle["receipt"]
    receipt_path = f"/receipts/{receipt['receipt_id']}"
    receipt_auth = auth(receipt["private_token"])
    assert get(client, path, reviewer)["current_version"] is None
    work(settings)

    first = get(client, path, reviewer)["current_version"]
    original_receipt = get(client, receipt_path, receipt_auth)
    assert first["sequence"] == 1 and first["version"]["changes"] is None
    assert len(first["version"]["artifacts"]) == 6
    verify_citations(client, receipt_path, original_receipt["investigation"], receipt_auth)
    verify_citations(
        client, f"{path}/versions/{first['version_record_id']}", first["version"], reviewer
    )

    invitation = invite(client, bundle)
    accepted = contribution(client, bundle, invitation)
    assert accepted.status_code == 202, accepted.text
    assert contribution(client, bundle, invitation).json() == accepted.json()
    assert contribution(client, bundle, invitation, note="Other body").status_code == 409
    pending = get(client, path, reviewer)
    assert pending["update_pending"] and pending["current_version"] == first
    with checkpoint_store.connection(settings) as conn:
        row = conn.execute(
            """SELECT c.*, j.status, j.kind FROM contributions c
               JOIN investigation_jobs j ON j.contribution_id = c.id WHERE c.id = %s""",
            (accepted.json()["contribution_id"],),
        ).fetchone()
        assert row["status"] == "queued" and row["kind"] == "contribution"
        assert str(row["contributor_principal_id"]) == bundle["principals"]["contributor"]["id"]
        assert row["accepted_revision"] == accepted.json()["accepted_revision"]
        assert (
            conn.execute(
                """SELECT count(*) AS queued FROM investigation_jobs
               WHERE kind = 'reassemble' AND status = 'queued'"""
            ).fetchone()["queued"]
            == 1
        )
    assert (
        client.post(
            path + "/corrections", json=correction_for(pending), headers=reviewer
        ).status_code
        == 409
    )
    work(settings)
    state = get(client, path, reviewer)
    second = state["current_version"]
    assert (
        second["sequence"] == 2
        and second["previous_version_record_id"] == first["version_record_id"]
    )
    changes = second["version"]["changes"]
    assert changes["previous_version_id"] == first["machine_version_id"]
    first_artifacts = {a["version_id"] for a in first["version"]["artifacts"]}
    second_artifacts = {a["version_id"] for a in second["version"]["artifacts"]}
    assert set(changes["added_artifact_versions"]) == second_artifacts - first_artifacts
    assert len(changes["added_artifact_versions"]) == 1
    assert changes["added_relationships"] and changes["changed_relationships"]
    assert not changes["removed_artifact_versions"]
    first_refs = {
        r["relationship_id"]: r["content_fingerprint"] for r in first["relationship_refs"]
    }
    second_refs = {
        r["relationship_id"]: r["content_fingerprint"] for r in second["relationship_refs"]
    }
    assert set(changes["added_relationships"]) == second_refs.keys() - first_refs.keys()
    assert set(changes["removed_relationships"]) == first_refs.keys() - second_refs.keys()
    assert set(changes["changed_relationships"]) == {
        key for key in second_refs.keys() & first_refs.keys() if second_refs[key] != first_refs[key]
    }
    assert get(client, receipt_path, receipt_auth) == original_receipt
    foreign_artifact = changes["added_artifact_versions"][0]
    assert (
        client.get(
            receipt_path + "/artifacts/" + foreign_artifact, headers=receipt_auth
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{path}/versions/{first['version_record_id']}/artifacts/{foreign_artifact}",
            headers=reviewer,
        ).status_code
        == 404
    )
    added = get(
        client,
        f"{path}/versions/{second['version_record_id']}/artifacts/{foreign_artifact}",
        reviewer,
    )
    assert added["source_url"] == ENGLISH
    verify_citations(
        client, f"{path}/versions/{second['version_record_id']}", second["version"], reviewer
    )

    target_index = next(
        index
        for index, relationship in enumerate(second["version"]["relationships"])
        if relationship["basis"] == "machine_inferred"
        and foreign_artifact
        in (relationship["source_version_id"], relationship["target_version_id"])
    )
    correction = correction_for(state, target_index)
    corrections_path = path + "/corrections"
    assert client.post(corrections_path, json=correction, headers=receipt_auth).status_code == 403
    assert (
        client.post(
            corrections_path, json=correction, headers=auth(invitation["token"])
        ).status_code
        == 403
    )
    assert (
        client.post(
            corrections_path, json=correction, headers=as_actor(bundle, "manager")
        ).status_code
        == 403
    )
    assert (
        client.post(
            corrections_path, json={**correction, "reviewer_id": "forged"}, headers=reviewer
        ).status_code
        == 422
    )
    stale = {**correction, "expected_revision": state["revision"] - 1}
    assert client.post(corrections_path, json=stale, headers=reviewer).status_code == 409
    response = client.post(corrections_path, json=correction, headers=reviewer)
    assert response.status_code == 202, response.text
    event = response.json()["correction"]
    assert (
        client.post(corrections_path, json=correction, headers=reviewer).json() == response.json()
    )
    assert (
        client.post(
            corrections_path, json={**correction, "reason": "Changed reason"}, headers=reviewer
        ).status_code
        == 409
    )
    assert get(client, path, reviewer)["active_correction_ids"] == [event["correction_id"]]
    with (
        pytest.raises(psycopg.Error, match="append-only"),
        checkpoint_store.connection(settings) as conn,
    ):
        conn.execute(
            "UPDATE corrections SET reason = 'changed' WHERE id = %s", (event["correction_id"],)
        )

    worker._ANALYSIS.stop()
    work(settings, 1)
    state = get(client, path, reviewer)
    third = state["current_version"]
    assert (
        third["sequence"] == 3
        and third["previous_version_record_id"] == second["version_record_id"]
    )
    assert third["version"]["changes"]["removed_relationships"] == [correction["relationship_id"]]
    assert third["version"]["suppressed_by_correction"] == [correction["relationship_id"]]
    assert correction["relationship_id"] not in {
        r["relationship_id"] for r in third["relationship_refs"]
    }
    assert get(client, corrections_path + "?state=all", reviewer)["items"] == [event]
    with checkpoint_store.connection(settings) as conn:
        manifest = conn.execute(
            """SELECT j.assembly_manifest FROM machine_versions m
               JOIN investigation_jobs j ON j.id = m.job_id WHERE m.version_record_id = %s""",
            (third["version_record_id"],),
        ).fetchone()["assembly_manifest"]
        assert manifest["active_correction_ids"] == [event["correction_id"]]
    with checkpoint_store.connection(settings) as conn:
        checkpoint_store.request_reassembly(conn, bundle["investigation_id"], state["revision"])
    work(settings, 1)
    state = get(client, path, reviewer)
    assert state["current_version"] == third and not state["update_pending"]
    assert (
        client.post(corrections_path, json=correction, headers=reviewer).json()["correction"]
        == event
    )

    withdrawal = {
        **correction,
        "action": "withdraw",
        "prior_correction_id": event["correction_id"],
        "expected_machine_version_id": third["machine_version_id"],
        "expected_revision": state["revision"],
        "idempotency_key": "review-withdraw-01",
    }
    assert client.post(corrections_path, json=withdrawal, headers=reviewer).status_code == 202
    work(settings, 1)
    fourth = get(client, path, reviewer)["current_version"]
    assert fourth["machine_version_id"] == second["machine_version_id"]
    assert fourth["version_record_id"] != second["version_record_id"]
    assert fourth["previous_version_record_id"] == third["version_record_id"]
    page = get(client, path + "/versions?limit=3", reviewer)
    assert page == {"items": [first, second, third], "next_after_sequence": 3}
    assert get(client, path + "/versions?after_sequence=3", reviewer) == {
        "items": [fourth],
        "next_after_sequence": None,
    }
    audit = get(client, corrections_path + "?state=all", reviewer)["items"]
    assert len(audit) == 2 and not audit[0]["active"]
    assert audit[0]["successor_id"] == audit[1]["correction_id"]
    print(
        json.dumps(
            {
                "versions": [
                    {
                        key: record[key]
                        for key in (
                            "sequence",
                            "version_record_id",
                            "machine_version_id",
                            "input_revision",
                        )
                    }
                    for record in (first, second, third, fourth)
                ],
                "v2_diff": changes,
                "v3_diff": third["version"]["changes"],
                "correction_id": event["correction_id"],
                "applied_revision": get(client, path, reviewer)["applied_revision"],
            }
        )
    )


def test_concurrent_invitations_preserve_all_suppliers_and_reviewer_scope(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    first = get(client, path, reviewer)
    correction = correction_for(first)
    target = first["current_version"]["version"]["relationships"][
        next(
            r["relationship_index"]
            for r in first["current_version"]["relationship_refs"]
            if r["relationship_id"] == correction["relationship_id"]
        )
    ]
    target_version_id = target["target_version_id"]
    duplicate_url = next(
        ref["source_url"]
        for ref in first["current_version"]["version"]["artifacts"]
        if ref["version_id"] == target_version_id
    )
    with checkpoint_store.connection(settings) as conn:
        conn.cursor().executemany(
            """INSERT INTO principal_permissions (id, principal_id, permission, investigation_id)
               VALUES (%s, %s, %s, %s)""",
            [
                (
                    uuid4(),
                    bundle["principals"]["reporter"]["id"],
                    permission,
                    bundle["investigation_id"],
                )
                for permission in ("investigation:read", "correction:write")
            ],
        )
    assert (
        client.post(
            path + "/corrections", json=correction, headers=as_actor(bundle, "reporter")
        ).json()["detail"]
        == "Self-review is not permitted"
    )

    named = invite(client, bundle)
    second = invite(client, bundle)
    with ThreadPoolExecutor(3) as pool:
        new = pool.submit(contribution, client, bundle, named, ENGLISH)
        replay = pool.submit(contribution, client, bundle, named, ENGLISH)
        repeated_page = pool.submit(contribution, client, bundle, second, duplicate_url)
        responses = [job.result() for job in (new, replay, repeated_page)]
    assert [r.status_code for r in responses] == [202, 202, 202]
    assert responses[0].json() == responses[1].json()
    assert {responses[0].json()["accepted_revision"], responses[2].json()["accepted_revision"]} == {
        3,
        4,
    }
    pending = get(client, path, reviewer)
    assert (
        client.post(
            path + "/corrections",
            json={**correction, "expected_revision": pending["revision"]},
            headers=reviewer,
        ).status_code
        == 409
    )
    work(settings, 3)
    state = get(client, path, reviewer)
    assert not state["update_pending"]
    assert len(state["current_version"]["version"]["artifacts"]) == 7
    investigation, versions = history(settings, bundle["investigation_id"])
    assert len(versions) == 2
    with checkpoint_store.connection(settings) as conn:
        applied = checkpoint_store.load_attributions(
            conn, investigation["id"], investigation["applied_job_id"]
        )
        manifest = conn.execute(
            "SELECT assembly_manifest FROM investigation_jobs WHERE id = %s",
            (investigation["applied_job_id"],),
        ).fetchone()["assembly_manifest"]
        assert len(applied.contribution_ids) == len(manifest["contributions"]) == 3
        target_entry = manifest["artifacts"][target_version_id]
        assert len(target_entry["contribution_ids"]) == 2
        assert set(target_entry["contributor_principal_ids"]) == {
            bundle["principals"]["reporter"]["id"],
            bundle["principals"]["contributor"]["id"],
        }
    target_index = next(
        r["relationship_index"]
        for r in state["current_version"]["relationship_refs"]
        if r["relationship_id"] == correction["relationship_id"]
    )
    body = correction_for(state, target_index)
    # Both suppliers of the repeated page are still known, so the reporter stays excluded and
    # a reviewer who supplied nothing can review it.
    response = client.post(path + "/corrections", json=body, headers=as_actor(bundle, "reporter"))
    assert response.json() == {"detail": "Self-review is not permitted"}
    response = client.post(path + "/corrections", json=body, headers=reviewer)
    assert response.status_code == 202, response.text


def test_invitation_authority_and_expiry(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    manager = as_actor(bundle, "manager")
    invitation = invite(client, bundle)
    invitation_path = f"{path}/invitations/{invitation['invitation_id']}"
    create = {
        "invitation_id": invitation["invitation_id"],
        "recipient_principal_id": bundle["principals"]["contributor"]["id"],
    }
    receipt = auth(bundle["receipt"]["private_token"])
    valid = {"submitted_url": ENGLISH, "idempotency_key": "scope-test-001"}
    assert client.post(path + "/invitations", json=create, headers=manager).status_code == 409
    assert client.post(path + "/invitations", json=create, headers=receipt).status_code == 403
    assert client.post(path + "/contributions", json=valid, headers=receipt).status_code == 403
    assert client.post(path + "/contributions", json=valid, headers=manager).status_code == 403
    assert (
        client.post(
            path + "/contributions",
            json={**valid, "contributor_principal_id": bundle["principals"]["reviewer"]["id"]},
            headers=auth(invitation["token"]),
        ).status_code
        == 422
    )
    assert client.get(path, headers=auth(invitation["token"])).status_code == 403
    assert client.get(path, headers=as_actor(bundle, "contributor")).status_code == 404
    foreign = f"/investigations/{uuid4()}"
    assert (
        client.post(
            foreign + "/contributions", json=valid, headers=auth(invitation["token"])
        ).status_code
        == 404
    )
    assert contribution(client, bundle, invitation, "https://example.org/public").status_code == 422
    assert contribution(client, bundle, invitation, ENGLISH, excerpt="forgery").status_code == 422

    response = client.delete(invitation_path, headers=manager)
    assert response.status_code == 204 and response.headers["Cache-Control"] == "no-store"
    assert client.delete(invitation_path, headers=manager).status_code == 204
    assert contribution(client, bundle, invitation).status_code == 401
    expired = invite(client, bundle)
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            """UPDATE invitation_capabilities SET created_at = now() - interval '2 hours',
               expires_at = now() - interval '1 hour' WHERE id = %s""",
            (expired["invitation_id"],),
        )
    response = contribution(client, bundle, expired)
    assert response.status_code == 401 and response.headers["WWW-Authenticate"] == "Bearer"
    with checkpoint_store.connection(settings) as conn:
        assert conn.execute("SELECT count(*) AS n FROM contributions").fetchone()["n"] == 1


@pytest.mark.parametrize(
    "lose_authority",
    [
        "UPDATE principals SET enabled = false WHERE id = %(issuer)s",
        "UPDATE principals SET identity_verified = false WHERE id = %(issuer)s",
        """DELETE FROM principal_permissions
           WHERE principal_id = %(issuer)s AND permission = 'invitation:manage'""",
        """DELETE FROM principal_permissions
           WHERE principal_id = %(issuer)s AND permission = 'investigation:read'""",
    ],
    ids=["disabled", "unverified", "management_revoked", "read_revoked"],
)
def test_invitation_stops_when_its_issuer_loses_authority(demo, lose_authority):
    settings, client, bundle = demo
    work(settings)
    invitation = invite(client, bundle)
    accepted = contribution(client, bundle, invitation, ENGLISH, idempotency_key="issuer-key-001")
    assert accepted.status_code == 202, accepted.text
    contribution_id = accepted.json()["contribution_id"]
    with checkpoint_store.connection(settings) as conn:
        before = conn.execute(
            "SELECT * FROM contributions WHERE id = %s", (contribution_id,)
        ).fetchone()
        conn.execute(lose_authority, {"issuer": bundle["principals"]["manager"]["id"]})

    refused = contribution(client, bundle, invitation, ARCHIVE, idempotency_key="issuer-key-002")
    assert refused.status_code == 401 and refused.headers["WWW-Authenticate"] == "Bearer"
    assert refused.json() == {"detail": "Valid invitation required"}

    # The contribution accepted before keeps its attribution and still becomes V2.
    work(settings)
    with checkpoint_store.connection(settings) as conn:
        after = conn.execute(
            "SELECT * FROM contributions WHERE id = %s", (contribution_id,)
        ).fetchone()
        assert conn.execute("SELECT count(*) AS n FROM contributions").fetchone()["n"] == 2
    assert after == before
    state = get(client, path_of(bundle), as_actor(bundle, "reviewer"))
    assert state["current_version"]["sequence"] == 2
    assert len(state["current_version"]["version"]["changes"]["added_artifact_versions"]) == 1


def reject_relationship_touching(state, artifact_version_id):
    record = state["current_version"]
    index = next(
        index
        for index, relationship in enumerate(record["version"]["relationships"])
        if artifact_version_id
        in (relationship["source_version_id"], relationship["target_version_id"])
    )
    return {
        "action": "reject",
        "relationship_id": record["relationship_refs"][index]["relationship_id"],
        "target_version_record_id": record["version_record_id"],
        "expected_machine_version_id": record["machine_version_id"],
        "expected_revision": state["revision"],
        "reason": "The passages overlap but the suggested connection is incorrect.",
        "idempotency_key": "issuer-review-01",
    }


def grant(settings, bundle, *grants):
    with checkpoint_store.connection(settings) as conn:
        for name, permission in grants:
            conn.execute(
                """INSERT INTO principal_permissions
                   (id, principal_id, permission, investigation_id) VALUES (%s, %s, %s, %s)""",
                (uuid4(), bundle["principals"][name]["id"], permission, bundle["investigation_id"]),
            )


def test_issuer_cannot_review_evidence_from_its_own_invitation(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    # The fixture keeps managing and reviewing apart; let the issuer and the named recipient
    # review too, so only the self-review rule can refuse them. A recipient can't hold review
    # rights when it is named, so it only gets them once its page is in.
    grant(settings, bundle, ("manager", "correction:write"))
    work(settings)
    invitation = invite(client, bundle, recipient="independent_reviewer")
    assert contribution(client, bundle, invitation, ENGLISH).status_code == 202
    grant(
        settings,
        bundle,
        ("independent_reviewer", "investigation:read"),
        ("independent_reviewer", "correction:write"),
    )
    work(settings)
    state = get(client, path, as_actor(bundle, "reviewer"))
    added = state["current_version"]["version"]["changes"]["added_artifact_versions"]
    body = reject_relationship_touching(state, added[0])

    # The issuer held the token, so it may have supplied the page whoever it named.
    for name in ("manager", "independent_reviewer"):
        response = client.post(path + "/corrections", json=body, headers=as_actor(bundle, name))
        assert response.status_code == 403
        assert response.json() == {"detail": "Self-review is not permitted"}
    # Someone who neither issued nor received the invitation can still review it.
    response = client.post(path + "/corrections", json=body, headers=as_actor(bundle, "reviewer"))
    assert response.status_code == 202, response.text


def test_worker_process_crash_and_restart_preserve_the_pointer(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    first = get(client, path, reviewer)
    invitation = invite(client, bundle)
    assert contribution(client, bundle, invitation).status_code == 202
    assert asyncio.run(worker.run_once(settings))
    worker._ANALYSIS.stop()
    env = {
        **os.environ,
        "DATABASE_URL": str(settings.database_url),
        "CHECKPOINT_ENABLED": "true",
        "CHECKPOINT_ENVIRONMENT": "test",
        "RETRIEVAL_MODE": "bm25",
    }
    worker_cmd = [sys.executable, "-m", "civiscope_api.worker", "--once"]
    with checkpoint_store.connection(settings) as barrier:
        barrier.execute("LOCK TABLE artifact_versions IN ACCESS EXCLUSIVE MODE")
        with subprocess.Popen(
            worker_cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as process:
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with checkpoint_store.connection(settings) as conn:
                        running = conn.execute(
                            """SELECT id, lease_token FROM investigation_jobs
                               WHERE kind = 'reassemble' AND status = 'running'"""
                        ).fetchone()
                    if running is not None:
                        break
                    assert process.poll() is None
                    time.sleep(0.03)
                assert running is not None
                process.kill()
                assert process.wait(timeout=10) < 0
            finally:
                if process.poll() is None:
                    process.kill()
    pending = get(client, path, reviewer)
    assert pending["update_pending"] and pending["current_version"] == first["current_version"]
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            "UPDATE investigation_jobs SET lease_until = clock_timestamp() WHERE id = %s",
            (running["id"],),
        )
    subprocess.run(worker_cmd, env=env, check=True, timeout=20, capture_output=True)
    second = get(client, path, reviewer)
    assert not second["update_pending"] and second["current_version"]["sequence"] == 2
    with checkpoint_store.connection(settings) as conn:
        row = conn.execute(
            "SELECT attempts, status, lease_token FROM investigation_jobs WHERE id = %s",
            (running["id"],),
        ).fetchone()
        assert row == {"attempts": 2, "status": "succeeded", "lease_token": None}


def test_lease_expiring_inside_publication_rolls_back_record_and_pointer(demo):
    settings, client, bundle = demo
    assert asyncio.run(worker.run_once(settings))
    job = claim(settings, "reassemble")
    union, candidate = assemble(settings, job)
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            """CREATE FUNCTION expire_publication_lease() RETURNS trigger LANGUAGE plpgsql AS $$
               BEGIN
                   UPDATE investigation_jobs
                   SET lease_until = clock_timestamp() - interval '1 second'
                   WHERE id = NEW.job_id;
                   RETURN NEW;
               END $$;
               CREATE TRIGGER expire_publication BEFORE INSERT ON machine_versions
               FOR EACH ROW EXECUTE FUNCTION expire_publication_lease();"""
        )
    assert checkpoint_store.finish(settings, job, union, candidate) is False
    investigation, versions = history(settings, bundle["investigation_id"])
    assert not versions and investigation["current_version_record_id"] is None
    assert investigation["applied_revision"] == 0
    with checkpoint_store.connection(settings) as conn:
        assert conn.execute(
            "SELECT status, result FROM investigation_jobs WHERE id = %s", (job["id"],)
        ).fetchone() == {"status": "running", "result": None}
        conn.execute("DROP TRIGGER expire_publication ON machine_versions")
        conn.execute("DROP FUNCTION expire_publication_lease()")
        conn.execute(
            "UPDATE investigation_jobs SET lease_until = clock_timestamp() WHERE id = %s",
            (job["id"],),
        )
    work(settings, 1)
    assert (
        get(client, path_of(bundle), as_actor(bundle, "reviewer"))["current_version"]["sequence"]
        == 1
    )


def test_wrong_quote_with_valid_hash_cannot_be_published(demo, monkeypatch):
    settings, client, bundle = demo
    assert asyncio.run(worker.run_once(settings))
    original = worker._reassembled

    async def wrong_quote(*args):
        version, fallback = await original(*args)
        relationship_index = next(
            i
            for i, relationship in enumerate(version.relationships)
            if relationship.basis == "machine_inferred"
        )
        relationship = version.relationships[relationship_index]
        span = relationship.supporting_spans[0]
        wrong = ("X" if span.quote[0] != "X" else "Y") + span.quote[1:]
        bad_span = span.model_copy(update={"quote": wrong})
        bad_relationship = relationship.model_copy(
            update={"supporting_spans": (bad_span, *relationship.supporting_spans[1:])}
        )
        relationships = list(version.relationships)
        relationships[relationship_index] = bad_relationship
        tampered = version.model_copy(update={"relationships": tuple(relationships)})
        tampered = tampered.model_copy(
            update={"machine_version_id": content_fingerprint("mv", tampered.own_id_material())}
        )
        validated = MachineInvestigationVersion.model_validate(tampered.model_dump(mode="json"))
        return validated, fallback

    job = claim(settings, "reassemble")
    union = checkpoint_store.union_for(settings, job)
    candidate, _ = asyncio.run(
        wrong_quote(
            union,
            worker.provider_for_mode(settings.retrieval_mode),
            checkpoint_store.LEASE_SECONDS,
            job,
            settings,
        )
    )
    with pytest.raises(ValueError, match="supporting span does not match stored evidence"):
        checkpoint_store.finish(settings, job, union, candidate)
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            "UPDATE investigation_jobs SET lease_until = clock_timestamp() WHERE id = %s",
            (job["id"],),
        )
    monkeypatch.setattr(worker, "_reassembled", wrong_quote)
    assert asyncio.run(worker.run_once(settings))
    scoped_state = get(client, path_of(bundle), as_actor(bundle, "reviewer"))
    assert scoped_state["current_version"] is None and scoped_state["update_pending"]
    with checkpoint_store.connection(settings) as conn:
        assert conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"] == 0
        assert conn.execute(
            "SELECT status, attempts, result FROM investigation_jobs WHERE kind = 'reassemble'"
        ).fetchone() == {"status": "queued", "attempts": 2, "result": None}
        conn.execute("UPDATE investigation_jobs SET available_at = now() WHERE kind = 'reassemble'")
    monkeypatch.setattr(worker, "_reassembled", original)
    work(settings, 1)
    record = get(client, path_of(bundle), as_actor(bundle, "reviewer"))["current_version"]
    assert record["sequence"] == 1


def test_unavailable_contributed_page_keeps_prior_evidence_and_marks_partial(demo, monkeypatch):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    first = get(client, path, reviewer)["current_version"]
    invitation = invite(client, bundle)
    accepted = contribution(client, bundle, invitation).json()
    failed_paths = []

    @asynccontextmanager
    async def unavailable_server(_requested, family):
        async def serve(request):
            if request.path == "/robots.txt":
                return web.Response(text=checkpoint_corpus.load_corpus(family).robots_txt)
            failed_paths.append(request.path)
            raise web.HTTPServiceUnavailable

        app = web.Application()
        app.router.add_get("/{path:.*}", serve)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            yield runner.addresses[0][1]
        finally:
            await runner.cleanup()

    monkeypatch.setattr(checkpoint_corpus, "corpus_server", unavailable_server)
    work(settings)
    assert set(failed_paths) == {"/english_paraphrase.html"}
    receipt = get(client, f"/receipts/{accepted['receipt_id']}", auth(accepted["private_token"]))
    assert receipt["status"] == "failed"
    assert receipt["investigation"] is None
    state = get(client, path, reviewer)
    assert not state["update_pending"]
    second = state["current_version"]
    assert second["sequence"] == 2
    assert second["version"]["run_status"] == "partial"
    assert second["version"]["artifacts"] == first["version"]["artifacts"]
    assert any(
        "1 contribution(s) could not be collected" in item["detail"]
        for item in second["version"]["coverage_limitations"]
    )


@pytest.mark.parametrize("expired", [True, False])
def test_exhausted_assembly_does_not_drop_newer_input(demo, expired):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    state = get(client, path, reviewer)
    correction = correction_for(state)
    assert client.post(path + "/corrections", json=correction, headers=reviewer).status_code == 202
    old = claim(settings, "reassemble")
    assert contribution(client, bundle, invite(client, bundle)).status_code == 202
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            """UPDATE investigation_jobs SET attempts = 3,
               lease_until = CASE WHEN %s THEN clock_timestamp() ELSE lease_until END
               WHERE id = %s""",
            (expired, old["id"]),
        )
    if not expired:
        checkpoint_store.retry_or_fail(settings, old)
    work(settings)
    final = get(client, path, reviewer)
    assert not final["update_pending"]
    assert final["current_version"]["sequence"] == 2
    assert len(final["current_version"]["version"]["artifacts"]) == 7
    assert (
        correction["relationship_id"]
        in final["current_version"]["version"]["suppressed_by_correction"]
    )
    with checkpoint_store.connection(settings) as conn:
        assert (
            conn.execute(
                "SELECT status FROM investigation_jobs WHERE id = %s", (old["id"],)
            ).fetchone()["status"]
            == "failed"
        )


def test_bootstrap_is_atomic_and_refuses_rebinding(database, tmp_path, monkeypatch):
    settings = database.model_copy(update={"development_identity_enabled": True})
    tmp_path.chmod(0o700)
    bundle_path = tmp_path / "fixture.json"
    intake = checkpoint_store.intake

    def fail_after_intake(*args, **kwargs):
        intake(*args, **kwargs)
        raise RuntimeError("fixture fault after intake")

    monkeypatch.setattr(checkpoint_store, "intake", fail_after_intake)
    with pytest.raises(RuntimeError, match="fixture fault"):
        provision(settings, bundle_path)
    assert not bundle_path.exists()
    with checkpoint_store.connection(settings) as conn:
        assert conn.execute("SELECT count(*) AS n FROM principals").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM reports").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM investigation_jobs").fetchone()["n"] == 0
    monkeypatch.setattr(checkpoint_store, "intake", intake)
    provision(settings, bundle_path)
    assert bundle_path.stat().st_mode & 0o777 == 0o600
    bundle_path.unlink()
    with pytest.raises(ValueError, match="empty fixture schema"):
        provision(settings, bundle_path)
    assert not bundle_path.exists()
