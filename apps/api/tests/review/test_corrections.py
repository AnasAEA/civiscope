"""Reviewer API/store/assembler acceptance; #38 queue/publication is a labelled fixture."""

import asyncio
import secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from civiscope_api import checkpoint_store
from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus
from civiscope_api.contracts import ReportSubmission
from civiscope_api.investigation import analyze_evidence, assemble_investigation
from civiscope_api.investigation.retrieval import SeedAnchoredBM25
from civiscope_api.main import create_app
from civiscope_api.receipts import token_digest
from civiscope_api.review.store import active_rejected_relationship_ids

pytestmark = pytest.mark.integration


def payload(case, **changes):
    return {
        "action": "reject",
        "target_version_record_id": str(case.record_id),
        "relationship_id": case.target.relationship_id,
        "reason": "Synthetic lexical suggestion is misleading.",
        "expected_machine_version_id": case.version.machine_version_id,
        "expected_revision": 1,
        "idempotency_key": "correction-0001",
        **changes,
    }


def headers(case, name="reviewer"):
    return {"Authorization": "Bearer " + case.tokens[name]}


def counts(case):
    with checkpoint_store.connection(case.settings) as conn:
        return conn.execute(
            """SELECT revision, (SELECT count(*) FROM corrections) AS events,
            (SELECT count(*) FROM fixture_update_requests) AS work
            FROM investigations WHERE id = %s""",
            (case.id,),
        ).fetchone()


def test_reject_persists_and_suppresses_on_a_fresh_assembler_rerun(case):
    response = case.client.post(case.path, json=payload(case), headers=headers(case))
    assert response.status_code == 202
    event = response.json()["correction"]
    assert event["author_id"] == str(case.actors["reviewer"])
    assert event["active"] and event["accepted_revision"] == 2
    assert counts(case) == {"revision": 2, "events": 1, "work": 1}
    restarted = TestClient(
        create_app(case.settings, correction_integration=case.integration),
        client=("127.0.0.1", 50001),
    )
    assert (
        restarted.get(case.path, headers=headers(case)).json()["items"][0]["correction_id"]
        == event["correction_id"]
    )
    previous = case.version
    for _ in range(2):
        with checkpoint_store.connection(case.settings) as conn:
            rejected = active_rejected_relationship_ids(conn, case.id)
        request = acquisition_request(str(uuid4()), str(case.id), case.acquisition.request.seed_url)
        acquisition = asyncio.run(collect_corpus(request, "test"))
        analysis = analyze_evidence(acquisition.artifacts, SeedAnchoredBM25())
        # A changed score for the rejected logical relationship must not restore it.
        analysis = analysis.model_copy(
            update={
                "relationships": tuple(
                    r.model_copy(update={"score": r.score / 2})
                    if r.relationship_id == case.target.relationship_id
                    else r
                    for r in analysis.relationships
                )
            }
        )
        corrected = assemble_investigation(
            acquisition, analysis, previous=previous, rejected_relationship_ids=rejected
        )
        assert case.target.relationship_id in corrected.suppressed_by_correction
        assert case.target.relationship_id not in {
            r.relationship_id for r in corrected.relationships
        }
        previous = corrected
    assert corrected.changes.is_empty
    with checkpoint_store.connection(case.settings) as conn:
        stored = conn.execute(
            "SELECT version FROM machine_versions WHERE version_record_id = %s", (case.record_id,)
        ).fetchone()["version"]
    assert stored == case.version.model_dump(mode="json")


@pytest.mark.parametrize("name", ["reporter", "manager", "reader", "service"])
def test_self_review_or_missing_human_authority_is_denied(case, name):
    response = case.client.post(case.path, json=payload(case), headers=headers(case, name))
    assert response.status_code == 403
    assert counts(case) == {"revision": 1, "events": 0, "work": 0}


def test_duplicate_contribution_with_no_new_version_still_prevents_self_review(case):
    with checkpoint_store.connection(case.settings) as conn:
        source = conn.execute("SELECT submission FROM reports WHERE id = %s", (case.id,)).fetchone()
    report = {**source["submission"], "idempotency_key": "duplicate-source-0001"}
    accepted = checkpoint_store.submit(case.settings, ReportSubmission.model_validate(report))
    contribution_id = uuid4()
    case.manifest["contribution_ids"].append(str(contribution_id))
    case.manifest["artifact_contributors"][case.target.target_version_id].append(
        str(case.actors["contributor"])
    )
    with checkpoint_store.connection(case.settings) as conn:
        report_id = conn.execute(
            "SELECT report_id FROM receipts WHERE id = %s", (accepted.receipt_id,)
        ).fetchone()["report_id"]
        conn.execute(
            "INSERT INTO contributions VALUES (%s, %s, %s, %s)",
            (contribution_id, case.id, report_id, case.actors["contributor"]),
        )
        conn.execute("UPDATE fixture_applied_inputs SET manifest = %s", (Jsonb(case.manifest),))
        conn.execute(
            "UPDATE investigations SET revision = 2, applied_revision = 2 WHERE id = %s", (case.id,)
        )
    response = case.client.post(
        case.path, json=payload(case, expected_revision=2), headers=headers(case, "contributor")
    )
    assert (
        response.status_code == 403 and response.json()["detail"] == "Self-review is not permitted"
    )
    with checkpoint_store.connection(case.settings) as conn:
        assert conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"] == 1


@pytest.mark.parametrize("authors", [[], [None]])
def test_unknown_affected_input_cannot_be_reviewed(case, authors):
    case.manifest["artifact_contributors"][case.target.source_version_id] = authors
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute("UPDATE fixture_applied_inputs SET manifest = %s", (Jsonb(case.manifest),))
    response = case.client.post(case.path, json=payload(case), headers=headers(case))
    assert response.status_code == 403
    assert counts(case)["events"] == 0


@pytest.mark.parametrize(
    "changes", [{"expected_revision": 0}, {"expected_machine_version_id": "mv_stale"}]
)
def test_stale_review_returns_conflict(case, changes):
    response = case.client.post(case.path, json=payload(case, **changes), headers=headers(case))
    assert response.status_code == 409
    assert counts(case)["events"] == 0


def test_same_hash_at_later_revision_does_not_satisfy_old_precondition(case):
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute("UPDATE investigations SET revision = 3 WHERE id = %s", (case.id,))
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 409


def test_concurrent_retries_are_one_event_and_one_update(case):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda _: case.client.post(case.path, json=payload(case), headers=headers(case)),
                range(2),
            )
        )
    assert [r.status_code for r in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()
    assert counts(case) == {"revision": 2, "events": 1, "work": 1}
    assert (
        case.client.post(
            case.path, json=payload(case, reason="Changed reason"), headers=headers(case)
        ).status_code
        == 409
    )


def test_competing_rejections_cannot_both_commit(case):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda key: case.client.post(
                    case.path, json=payload(case, idempotency_key=key), headers=headers(case)
                ),
                ["review-0001", "review-0002"],
            )
        )
    assert sorted(r.status_code for r in responses) == [202, 409]
    assert counts(case) == {"revision": 2, "events": 1, "work": 1}


def test_hook_failure_rolls_back_event_revision_and_work(case):
    class Broken:
        load_attributions = case.integration.load_attributions

        def request_reassembly(self, conn, investigation_id, revision):
            case.integration.request_reassembly(conn, investigation_id, revision)
            raise psycopg.OperationalError("private connection details")

    client = TestClient(
        create_app(case.settings, correction_integration=Broken()), client=("127.0.0.1", 50000)
    )
    response = client.post(case.path, json=payload(case), headers=headers(case))
    assert response.status_code == 503 and "private" not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert counts(case) == {"revision": 1, "events": 0, "work": 0}


def test_withdrawal_is_a_new_event_and_restores_candidate(case):
    first = case.client.post(case.path, json=payload(case), headers=headers(case)).json()[
        "correction"
    ]
    withdrawn = case.client.post(
        case.path,
        headers=headers(case),
        json=payload(
            case,
            action="withdraw",
            prior_correction_id=first["correction_id"],
            reason="Fresh synthetic review restores this candidate.",
            expected_revision=2,
            idempotency_key="withdraw-0001",
        ),
    )
    assert withdrawn.status_code == 202 and not withdrawn.json()["correction"]["active"]
    assert case.client.get(case.path, headers=headers(case)).json() == {"items": []}
    all_events = case.client.get(case.path + "?state=all", headers=headers(case)).json()["items"]
    assert len(all_events) == 2 and all_events[0]["reason"] == first["reason"]
    with checkpoint_store.connection(case.settings) as conn:
        rejected = active_rejected_relationship_ids(conn, case.id)
    restored = assemble_investigation(
        case.acquisition, case.analysis, rejected_relationship_ids=rejected
    )
    assert case.target.relationship_id in {r.relationship_id for r in restored.relationships}


@pytest.mark.parametrize(
    "operation",
    [
        "UPDATE corrections SET reason = 'rewritten'",
        "DELETE FROM corrections",
        "TRUNCATE corrections",
    ],
)
def test_database_forbids_rewriting_event_history(case, operation):
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 202
    with (
        pytest.raises(psycopg.errors.RaiseException, match="append-only"),
        checkpoint_store.connection(case.settings) as conn,
    ):
        conn.execute(operation)
    assert counts(case)["events"] == 1


def test_receipt_and_invitation_credentials_cannot_correct(case):
    receipt = {"Authorization": "Bearer " + case.accepted.private_token}
    assert case.client.post(case.path, json=payload(case), headers=receipt).status_code == 403
    invitation = "inv_" + secrets.token_urlsafe(32)
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            """INSERT INTO invitation_capabilities
               VALUES (%s, %s, %s, NULL, now() + interval '1 hour')""",
            (uuid4(), case.id, token_digest(invitation)),
        )
    bearer = {"Authorization": "Bearer " + invitation}
    assert case.client.post(case.path, json=payload(case), headers=bearer).status_code == 403
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute("UPDATE invitation_capabilities SET revoked_at = now()")
    assert case.client.post(case.path, json=payload(case), headers=bearer).status_code == 401


def test_missing_invalid_disabled_or_out_of_scope_credentials_fail(case):
    assert case.client.post(case.path, json=payload(case)).status_code == 401
    invalid = {"Authorization": "Bearer invalid"}
    assert case.client.post(case.path, json=payload(case), headers=invalid).status_code == 401
    foreign = f"/investigations/{uuid4()}/corrections"
    assert case.client.post(foreign, json=payload(case), headers=headers(case)).status_code == 404
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            "UPDATE principals SET enabled = false WHERE id = %s", (case.actors["reviewer"],)
        )
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 401


def test_pending_inputs_and_unwired_integration_fail_closed(case):
    client = TestClient(create_app(case.settings), client=("127.0.0.1", 50000))
    assert client.post(case.path, json=payload(case), headers=headers(case)).status_code == 503
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            "UPDATE fixture_applied_inputs SET manifest = %s",
            (Jsonb({**case.manifest, "contribution_ids": []}),),
        )
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 409
    assert counts(case)["events"] == 0


def test_validation_and_errors_never_echo_private_payload(case):
    for changes in (
        {"reviewer_id": "private-identity"},
        {"reason": " "},
        {"action": "private-action"},
        {"expected_revision": True},
    ):
        response = case.client.post(case.path, json=payload(case, **changes), headers=headers(case))
        assert response.status_code == 422
        assert "private" not in response.text and "Synthetic" not in response.text
        assert response.headers["cache-control"] == "no-store"


def test_loopback_and_opt_in_guards(case):
    client = TestClient(create_app(case.settings), client=("192.0.2.1", 50000))
    spoofed = {**headers(case), "X-Forwarded-For": "127.0.0.1"}
    assert client.post(case.path, json=payload(case), headers=spoofed).status_code == 403
    disabled = case.settings.model_copy(update={"development_identity_enabled": False})
    client = TestClient(create_app(disabled), client=("127.0.0.1", 50000))
    assert client.post(case.path, json=payload(case), headers=headers(case)).status_code == 503
    with pytest.raises(ValueError, match="development/test"):
        create_app(case.settings.model_copy(update={"checkpoint_environment": "hosted"}))


@pytest.mark.parametrize("field", ["version", "machine_version_id"])
def test_tampered_stored_version_fails_closed_without_echo(case, field):
    with checkpoint_store.connection(case.settings) as conn:
        if field == "version":
            tampered = case.version.model_dump(mode="json")
            tampered["analysis_limitations"].append("private-tampered-evidence")
            conn.execute("UPDATE machine_versions SET version = %s", (Jsonb(tampered),))
        else:
            conn.execute("UPDATE machine_versions SET machine_version_id = 'mv_tampered'")
    response = case.client.post(case.path, json=payload(case), headers=headers(case))
    assert response.status_code in (409, 503)
    assert "private-tampered" not in response.text
    assert counts(case) == {"revision": 1, "events": 0, "work": 0}


def test_foreign_target_and_event_do_not_disclose_data(case):
    foreign = uuid4()
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            "INSERT INTO investigations(id, collection_id) VALUES (%s, 'another-collection')",
            (foreign,),
        )
    response = case.client.post(
        f"/investigations/{foreign}/corrections", json=payload(case), headers=headers(case)
    )
    assert response.status_code == 404
    assert (
        case.client.post(
            case.path,
            json=payload(case, target_version_record_id=str(uuid4())),
            headers=headers(case),
        ).status_code
        == 404
    )
    first = case.client.post(case.path, json=payload(case), headers=headers(case)).json()[
        "correction"
    ]
    path = f"/investigations/{foreign}/corrections/{first['correction_id']}"
    response = case.client.get(path, headers=headers(case))
    assert response.status_code == 404 and first["reason"] not in response.text


def test_replay_checks_current_authority_before_returning_event(case):
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 202
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            """DELETE FROM principal_permissions
               WHERE principal_id = %s AND permission = 'correction:write'""",
            (case.actors["reviewer"],),
        )
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 403
    assert counts(case) == {"revision": 2, "events": 1, "work": 1}


def test_unverified_human_cannot_correct(case):
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            "UPDATE principals SET identity_verified = false WHERE id = %s",
            (case.actors["reviewer"],),
        )
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 403


def test_collection_grant_is_checked_against_server_collection(case):
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            """UPDATE principal_permissions SET investigation_id = NULL,
               collection_id = 'checkpoint-fixture' WHERE principal_id = %s""",
            (case.actors["reviewer"],),
        )
    assert case.client.post(case.path, json=payload(case), headers=headers(case)).status_code == 202


def test_supersession_preserves_reason_and_active_rejection(case):
    first = case.client.post(case.path, json=payload(case), headers=headers(case)).json()[
        "correction"
    ]
    response = case.client.post(
        case.path,
        json=payload(
            case,
            action="supersede",
            prior_correction_id=first["correction_id"],
            reason="More precise synthetic correction reason.",
            expected_revision=2,
            idempotency_key="supersede-0001",
        ),
        headers=headers(case),
    )
    assert response.status_code == 202
    latest = response.json()["correction"]
    assert latest["active"] and latest["prior_correction_id"] == first["correction_id"]
    old = case.client.get(case.path + "/" + first["correction_id"], headers=headers(case)).json()
    assert old["reason"] == first["reason"] and old["successor_id"] == latest["correction_id"]
    with checkpoint_store.connection(case.settings) as conn:
        assert active_rejected_relationship_ids(conn, case.id) == {case.target.relationship_id}


def test_other_reviewer_cannot_withdraw_without_management_authority(case):
    first = case.client.post(case.path, json=payload(case), headers=headers(case)).json()[
        "correction"
    ]
    with checkpoint_store.connection(case.settings) as conn:
        conn.execute(
            "INSERT INTO principal_permissions VALUES (%s, %s, 'correction:write', %s, NULL)",
            (uuid4(), case.actors["reader"], case.id),
        )
    request = payload(
        case,
        action="withdraw",
        prior_correction_id=first["correction_id"],
        expected_revision=2,
        idempotency_key="other-withdraw-0001",
    )
    assert (
        case.client.post(case.path, json=request, headers=headers(case, "reader")).status_code
        == 403
    )
    assert counts(case)["events"] == 1


def test_all_review_statuses_are_no_store(case):
    responses = [
        case.client.post(case.path, json=payload(case)),
        case.client.post(case.path, json=payload(case), headers=headers(case, "reporter")),
        case.client.get(case.path + "/" + str(uuid4()), headers=headers(case)),
        case.client.post(case.path, json=payload(case, expected_revision=0), headers=headers(case)),
        case.client.post(
            case.path, json=payload(case, reviewer_id="private-identity"), headers=headers(case)
        ),
        case.client.post(case.path, json=payload(case), headers=headers(case)),
        case.client.get(case.path, headers=headers(case)),
    ]
    assert [r.status_code for r in responses] == [401, 403, 404, 409, 422, 202, 200]
    for response in responses:
        assert response.headers["cache-control"] == "no-store"
        assert case.tokens["reviewer"] not in response.text


@pytest.mark.parametrize("proxy_header", ["X-Forwarded-For", "Forwarded", "X-Real-IP"])
def test_proxy_headers_are_rejected_even_with_a_loopback_peer(case, proxy_header):
    spoofed = {**headers(case), proxy_header: "127.0.0.1"}
    assert case.client.post(case.path, json=payload(case), headers=spoofed).status_code == 403


def test_invalid_integration_revision_rolls_back(case):
    class WrongRevision:
        load_attributions = case.integration.load_attributions

        def request_reassembly(self, _conn, _investigation_id, expected_revision):
            return expected_revision + 1

    client = TestClient(
        create_app(case.settings, correction_integration=WrongRevision()),
        client=("127.0.0.1", 50000),
    )
    assert client.post(case.path, json=payload(case), headers=headers(case)).status_code == 503
    assert counts(case) == {"revision": 1, "events": 0, "work": 0}
