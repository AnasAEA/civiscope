"""Real API, PostgreSQL, and worker integration tests for evidence requests (#41).

Exercises the exact PR #69 engine (civiscope_api.gaps) without injected request fixtures:
- V1: open conflicting_publication_date and insufficient_independent_corroboration requests.
- V2: contributed English article addresses corroboration via invitation-bound
      evidence_request_id; candidate received (basis=addressed, collection=stored), gap stays open.
- V3: failed paywalled-source retrieval opens inaccessible_document; V1/V2 remain stable.
- P1 adversarial tests: invitation tokens cannot probe open/closed/unknown request IDs
  on in-policy or out-of-policy URLs or across publication state changes.
- P2 regression tests: re-submitting an already-stored source addressing a different open request
  becomes durably visible on GET /investigations/{id}/evidence-requests once processed, without
  mutating machine_version_id or historical publication reads.
- Authorization (401/403/404/409/422), receipt-token isolation, invitation limits (#67),
  version-bound artifact references, cross-investigation refusal, non-invitation retry conflicts,
  and migration 0008 upgrade/downgrade.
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
from civiscope_api.contracts import ReportSubmission, sha256_digest
from civiscope_api.gaps import store as gaps_store
from civiscope_api.review.access import MAX_CONTRIBUTIONS_PER_INVITATION

pytestmark = pytest.mark.integration
demo = _demo_fixture

LOGIN_WALL = "http://premium.eco-lanceur.example/source_cassee.html"
ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def invite_for(client, bundle, *, request_id=None, recipient="contributor"):
    body = {"invitation_id": str(uuid4())}
    if recipient is not None:
        body["recipient_principal_id"] = bundle["principals"][recipient]["id"]
    if request_id is not None:
        body["evidence_request_id"] = request_id
    return client.post(
        path_of(bundle) + "/invitations", json=body, headers=as_actor(bundle, "manager")
    )


def test_evidence_requests_authorization_status_codes_and_scope(demo):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    manager = as_actor(bundle, "manager")
    contributor = as_actor(bundle, "contributor")
    reporter = as_actor(bundle, "reporter")
    receipt_auth = auth(bundle["receipt"]["private_token"])

    # Before V1 is published, current evidence-requests returns unavailable(provenance_missing).
    before = get(client, f"{path}/evidence-requests", reviewer)
    assert before["state"] == "unavailable"
    assert before["unavailable_reason"] == "provenance_missing"

    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]
    req_path = f"{path}/versions/{v1_id}/evidence-requests"
    current_path = f"{path}/evidence-requests"

    # 1. Scoped investigators with investigation:read can read both endpoints.
    for target_path in (req_path, current_path):
        for headers in (reviewer, manager):
            res = get(client, target_path, headers)
            assert res["contract"] == "evidence-request-1"
            assert res["state"] == "available"
            assert res["version_record_id"] == v1_id
            assert res["machine_version_id"] == v1["machine_version_id"]

    # 2. Missing or unknown bearer -> 401 with WWW-Authenticate: Bearer and no-store.
    for target_path in (req_path, current_path):
        for bad_headers in ({}, auth("prn_" + "x" * 43), auth("not-a-valid-token")):
            resp = client.get(target_path, headers=bad_headers)
            assert resp.status_code == 401
            assert resp.headers["WWW-Authenticate"] == "Bearer"
            assert resp.headers["Cache-Control"] == "no-store"

    # 3. Receipt and invitation credentials cannot access private investigation requests -> 403.
    invitation = invite(client, bundle)
    for target_path in (req_path, current_path):
        for forbidden_headers, expected_detail in (
            (receipt_auth, "Receipt credentials are read-only"),
            (auth(invitation["token"]), "Invitation credentials only allow contributions"),
        ):
            resp = client.get(target_path, headers=forbidden_headers)
            assert resp.status_code == 403
            assert resp.json() == {"detail": expected_detail}
            assert resp.headers["Cache-Control"] == "no-store"

    # 4. Authenticated principals without investigation:read -> uniform 404.
    for target_path in (req_path, current_path):
        for unscoped in (contributor, reporter, as_actor(bundle, "independent_reviewer")):
            resp = client.get(target_path, headers=unscoped)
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
        f"/investigations/{other_inv_id}/evidence-requests",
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


def test_p1_invitation_token_cannot_probe_open_or_closed_request_ids(demo):
    """P1 adversarial regression: an invitation holder cannot discover whether any request ID
    is open, closed, or unknown via POST /contributions validation errors — on either in-policy
    or out-of-policy URLs, and across publication state transitions."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)

    v1 = get(client, path, reviewer)["current_version"]
    v1_requests = get(
        client, f"{path}/versions/{v1['version_record_id']}/evidence-requests", reviewer
    )
    open_date_id = next(
        r["request_id"]
        for r in v1_requests["requests"]
        if r["kind"] == "conflicting_publication_date"
    )
    open_corr_id = next(
        r["request_id"]
        for r in v1_requests["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )
    unknown_id = "erq_" + "f" * 32

    # 1. Manager issuing an invitation validates request eligibility (has investigation:read).
    assert invite_for(client, bundle, request_id=unknown_id).status_code == 422
    assert invite_for(client, bundle, request_id="not-an-erq-id").status_code == 422

    # 2. Unbound invitation: probing open_date_id, open_corr_id, and unknown_id returns the exact
    #    same 422 status and body for both in-policy and out-of-policy URLs.
    unbound = invite(client, bundle)
    out_of_policy_url = "https://example.org/not-in-policy"
    for url in (ENGLISH, out_of_policy_url):
        responses = [
            contribution(
                client,
                bundle,
                unbound,
                url,
                idempotency_key=f"probe-unbound-{uuid4().hex[:8]}",
                evidence_request_id=probe_id,
            )
            for probe_id in (open_date_id, open_corr_id, unknown_id)
        ]
        assert [(r.status_code, r.json()) for r in responses] == [
            (422, {"detail": "Contribution request does not match invitation"})
        ] * 3

    # 3. Bound invitation (bound to open_corr_id): probing open_date_id vs unknown_id gives the
    #    exact same 422 on both in-policy and out-of-policy URLs, leaking nothing about other IDs.
    bound_resp = invite_for(client, bundle, request_id=open_corr_id)
    assert bound_resp.status_code == 201
    bound = bound_resp.json()
    assert bound["evidence_request_id"] == open_corr_id
    for url in (ENGLISH, out_of_policy_url):
        responses = [
            contribution(
                client,
                bundle,
                bound,
                url,
                idempotency_key=f"probe-bound-{uuid4().hex[:8]}",
                evidence_request_id=probe_id,
            )
            for probe_id in (open_date_id, unknown_id)
        ]
        assert [(r.status_code, r.json()) for r in responses] == [
            (422, {"detail": "Contribution request does not match invitation"})
        ] * 2

    # 4. State change across publications (request resolves in V3): an invitation bound before
    #    resolution does NOT turn into a state-change oracle; meanwhile a manager cannot issue a
    #    NEW invitation bound to a resolved request (422).
    assert (
        contribution(
            client, bundle, unbound, LOGIN_WALL, idempotency_key="p1-open-login-wall"
        ).status_code
        == 202
    )
    work(settings)
    v2_reqs = get(client, f"{path}/evidence-requests", reviewer)
    inacc = next(r for r in v2_reqs["requests"] if r["kind"] == "inaccessible_document")
    inacc_invite = invite_for(client, bundle, request_id=inacc["request_id"]).json()

    # Unlock LOGIN_WALL and resolve the inaccessible_document request in V3. Unlocked, the URL
    # serves a readable article: the wall's own markup is a password form, which the collector
    # reports as a sign-in page even when it comes with HTTP 200.
    family = checkpoint_corpus.FIXTURE_FAMILIES[1]
    manifest = checkpoint_corpus.load_corpus(family)
    readable = "dementi_officiel.html"
    unlocked = manifest.model_copy(
        update={
            "documents": tuple(
                doc.model_copy(
                    update={
                        "fixture_http_status": None,
                        "file": readable,
                        "sha256": sha256_digest((family.directory / readable).read_bytes()),
                    }
                )
                if doc.url == LOGIN_WALL
                else doc
                for doc in manifest.documents
            )
        }
    )
    original_load = checkpoint_corpus.load_corpus
    checkpoint_corpus.load_corpus = lambda fam=checkpoint_corpus.INTERNAL_FAMILY: (
        unlocked if fam == family else original_load(fam)
    )
    try:
        assert (
            contribution(
                client,
                bundle,
                inacc_invite,
                LOGIN_WALL,
                idempotency_key="p1-resolve-login-wall",
                evidence_request_id=inacc["request_id"],
            ).status_code
            == 202
        )
        work(settings)
    finally:
        checkpoint_corpus.load_corpus = original_load

    v3_reqs = get(client, f"{path}/evidence-requests", reviewer)
    resolved = next(r for r in v3_reqs["requests"] if r["request_id"] == inacc["request_id"])
    assert resolved["gap"]["state"] == "resolved"

    # Manager cannot issue a new invitation for the resolved request.
    assert invite_for(client, bundle, request_id=inacc["request_id"]).status_code == 422

    # Unbound invitation probing the now-resolved ID vs unknown ID still gets identical 422.
    res_closed = contribution(
        client,
        bundle,
        unbound,
        ENGLISH,
        idempotency_key="p1-probe-closed",
        evidence_request_id=inacc["request_id"],
    )
    res_unknown = contribution(
        client,
        bundle,
        unbound,
        ENGLISH,
        idempotency_key="p1-probe-unknown",
        evidence_request_id=unknown_id,
    )
    assert res_closed.status_code == res_unknown.status_code == 422
    assert res_closed.json() == res_unknown.json()


def test_p2_addressed_contribution_of_already_stored_source_becomes_visible_without_hash_change(
    demo,
):
    """P2 regression: submitting an already-stored source under a new idempotency key addressing
    a different open request produces a durable, observable state transition on
    GET /investigations/{id}/evidence-requests once processed, without artificially mutating
    machine_version_id or altering historical publication reads."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)

    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]
    v1_reqs = get(client, f"{path}/versions/{v1_id}/evidence-requests", reviewer)
    date_id = next(
        r["request_id"] for r in v1_reqs["requests"] if r["kind"] == "conflicting_publication_date"
    )
    corr_id = next(
        r["request_id"]
        for r in v1_reqs["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )

    # V2: contribute ENGLISH addressing corroboration -> publishes V2.
    corr_invite = invite_for(client, bundle, request_id=corr_id).json()
    assert (
        contribution(
            client,
            bundle,
            corr_invite,
            ENGLISH,
            idempotency_key="p2-corr-v2",
            evidence_request_id=corr_id,
        ).status_code
        == 202
    )
    work(settings)
    v2 = get(client, path, reviewer)["current_version"]
    v2_id = v2["version_record_id"]
    v2_hash = v2["machine_version_id"]
    v2_pub_reqs = get(client, f"{path}/versions/{v2_id}/evidence-requests", reviewer)
    assert (
        next(r for r in v2_pub_reqs["requests"] if r["request_id"] == date_id)["candidate"]["state"]
        == "none"
    )

    # Now re-submit the ALREADY-STORED ENGLISH URL under a new idempotency key addressing
    # the OTHER open request (conflicting_publication_date).
    date_invite = invite_for(client, bundle, request_id=date_id).json()
    res = contribution(
        client,
        bundle,
        date_invite,
        ENGLISH,
        idempotency_key="p2-date-already-stored",
        evidence_request_id=date_id,
    )
    assert res.status_code == 202
    accepted = res.json()

    # Exact replay of the same key succeeds; changing payload conflicts with 409.
    replay = contribution(
        client,
        bundle,
        date_invite,
        ENGLISH,
        idempotency_key="p2-date-already-stored",
        evidence_request_id=date_id,
    )
    assert replay.status_code == 202 and replay.json() == accepted
    conflict = contribution(
        client,
        bundle,
        date_invite,
        ENGLISH,
        note="different note",
        idempotency_key="p2-date-already-stored",
        evidence_request_id=date_id,
    )
    assert conflict.status_code == 409

    # Before the worker processes it, update_pending is True and current requests haven't moved.
    assert get(client, path, reviewer)["update_pending"] is True

    # Process the contribution and reassembly.
    work(settings)

    # Machine version identity is preserved (no artificial V3 created).
    state_after = get(client, path, reviewer)
    assert state_after["update_pending"] is False
    assert state_after["current_version"]["version_record_id"] == v2_id
    assert state_after["current_version"]["machine_version_id"] == v2_hash

    # Current reader (GET /investigations/{id}/evidence-requests) immediately reflects the new
    # addressed candidate on conflicting_publication_date and reports candidate_received transition!
    current_after = get(client, f"{path}/evidence-requests", reviewer)
    assert current_after["state"] == "available"
    assert current_after["version_record_id"] == v2_id
    assert current_after["applied_revision"] == state_after["applied_revision"]
    date_after = next(r for r in current_after["requests"] if r["request_id"] == date_id)
    assert date_after["candidate"]["state"] == "received"
    assert date_after["gap"]["state"] == "open"
    [cand] = date_after["candidate"]["items"]
    assert (cand["basis"], cand["collection"], cand["label"]) == (
        "addressed",
        "stored",
        "global-eco.example",
    )
    transitions = {t["request_id"]: t for t in current_after["comparison"]["transitions"]}
    # Comparison baseline is consistently the current publication's parent (V1), so BOTH the
    # V2 corroboration candidate AND the unchanged-rerun date candidate report candidate_received!
    assert current_after["comparison"]["previous_machine_version_id"] == v1["machine_version_id"]
    assert transitions[date_id]["change"] == "candidate_received"
    assert transitions[corr_id]["change"] == "candidate_received"

    # Historical publication reads remain strictly immutable and unchanged.
    assert get(client, f"{path}/versions/{v1_id}/evidence-requests", reviewer) == v1_reqs
    assert get(client, f"{path}/versions/{v2_id}/evidence-requests", reviewer) == v2_pub_reqs

    # Failure recovery: if a subsequent re-submission fails collection, prior addressed candidates
    # remain intact and the failed attempt is recorded without losing state.
    failed_res = contribution(
        client,
        bundle,
        date_invite,
        LOGIN_WALL,
        idempotency_key="p2-date-failed-attempt",
        evidence_request_id=date_id,
    )
    assert failed_res.status_code == 202
    work(settings)
    after_fail = get(client, f"{path}/evidence-requests", reviewer)
    date_after_fail = next(r for r in after_fail["requests"] if r["request_id"] == date_id)
    assert {c["collection"] for c in date_after_fail["candidate"]["items"]} == {
        "stored",
        "not_collected",
    }
    assert date_after_fail["gap"]["state"] == "open"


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

    # Before V1 is published, issuing a request-bound invitation is rejected with 422.
    assert invite_for(client, bundle, request_id="erq_" + "0" * 32).status_code == 422

    # --- V1 ---
    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]
    v1_req_path = f"{path}/versions/{v1_id}/evidence-requests"
    v1_requests = get(client, v1_req_path, reviewer)

    assert v1_requests["state"] == "available"
    assert v1_requests["rules"] == {"name": "civiscope-evidence-rules", "version": "2"}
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

    # --- V2: explicitly address corroboration via manager-bound invitation ---
    inv_resp = invite_for(client, bundle, request_id=corroboration_id)
    assert inv_resp.status_code == 201
    invitation = inv_resp.json()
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
    assert v2_requests["rules"] == v1_requests["rules"]
    assert [r["kind"] for r in v2_requests["requests"]] == [
        "conflicting_publication_date",
        "insufficient_independent_corroboration",
    ]
    date_v2, corr_v2 = v2_requests["requests"]
    assert date_v2["request_id"] == date_id
    assert corr_v2["request_id"] == corroboration_id
    assert date_v2 == date_v1
    assert corr_v2["gap"]["state"] == "open"
    assert corr_v2["candidate"]["state"] == "received"
    [cand] = corr_v2["candidate"]["items"]
    assert cand["basis"] == "addressed"
    assert cand["collection"] == "stored"
    assert cand["label"] == "global-eco.example"
    assert cand["artifact_version_id"] in {a["version_id"] for a in v2["version"]["artifacts"]}

    transitions_v2 = {t["request_id"]: t for t in v2_requests["comparison"]["transitions"]}
    assert transitions_v2[corroboration_id]["change"] == "candidate_received"
    assert transitions_v2[corroboration_id]["previous_gap"] == "open"
    assert transitions_v2[corroboration_id]["current_gap"] == "open"
    assert transitions_v2[date_id]["change"] == "unchanged"
    assert get(client, v1_req_path, reviewer) == v1_requests

    # --- V3: failed paywalled-source retrieval opens inaccessible_document ---
    plain_invitation = invite(client, bundle)
    failed = contribution(
        client,
        bundle,
        plain_invitation,
        LOGIN_WALL,
        idempotency_key="v3-login-wall-01",
    )
    assert failed.status_code == 202
    v3_contrib = failed.json()
    work(settings)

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
    assert v3_requests["rules"] == v1_requests["rules"]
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
        plain_invitation["token"],
        plain_invitation["invitation_id"],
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


def test_invitation_cap_is_preserved_with_request_bound_invitations(demo):
    """#67 per-invitation contribution bound still holds for request-bound invitations."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    reqs = get(client, f"{path}/evidence-requests", reviewer)
    corr_id = next(
        r["request_id"]
        for r in reqs["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )
    invitation = invite_for(client, bundle, request_id=corr_id).json()

    for i in range(MAX_CONTRIBUTIONS_PER_INVITATION):
        resp = contribution(
            client,
            bundle,
            invitation,
            ENGLISH,
            idempotency_key=f"cap-fill-{i:04d}",
            evidence_request_id=corr_id,
        )
        assert resp.status_code == 202
    over_cap = contribution(
        client,
        bundle,
        invitation,
        ENGLISH,
        idempotency_key="cap-overflow-01",
        evidence_request_id=corr_id,
    )
    assert over_cap.status_code == 401
    assert over_cap.headers["WWW-Authenticate"] == "Bearer"


def test_non_invitation_contribute_retry_checks_evidence_request_id_fingerprint(demo):
    """Secondary finding fix: non-invitation contribute() retries compare the same fingerprint
    that includes evidence_request_id."""
    settings, client, bundle = demo
    work(settings)
    inv_id = bundle["investigation_id"]
    reqs = get(client, f"{path_of(bundle)}/evidence-requests", as_actor(bundle, "reviewer"))
    corr_id = next(
        r["request_id"]
        for r in reqs["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )
    date_id = next(
        r["request_id"] for r in reqs["requests"] if r["kind"] == "conflicting_publication_date"
    )
    report = ReportSubmission.model_validate(
        submission(submitted_url=ENGLISH, idempotency_key="direct-contrib-key-01")
    )
    signing_key = settings.receipt_signing_key.get_secret_value()
    with checkpoint_store.connection(settings) as conn:
        first = checkpoint_store.contribute(
            conn, inv_id, report, signing_key, evidence_request_id=corr_id
        )
        replay = checkpoint_store.contribute(
            conn, inv_id, report, signing_key, evidence_request_id=corr_id
        )
        assert replay == first
        with pytest.raises(checkpoint_store.IdempotencyConflict):
            checkpoint_store.contribute(
                conn, inv_id, report, signing_key, evidence_request_id=date_id
            )
        with pytest.raises(checkpoint_store.IdempotencyConflict):
            checkpoint_store.contribute(conn, inv_id, report, signing_key, evidence_request_id=None)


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

    def inject_foreign_artifact(conn, inv_id, rec_id, **options):
        derived = real_read(conn, inv_id, rec_id, **options)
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
    def inject_bad_span(conn, inv_id, rec_id, **options):
        derived = real_read(conn, inv_id, rec_id, **options)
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


def test_corrupt_parent_baseline_marks_both_historical_and_current_comparisons_not_comparable(
    demo, monkeypatch
):
    """Provenance validation applies to the comparison baseline (parent) for both
    GET /versions/{record_id}/evidence-requests and GET /evidence-requests."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    v1 = get(client, path, reviewer)["current_version"]
    v1_id = v1["version_record_id"]

    # Publish V2 so V1 is V2's parent baseline.
    invitation = invite(client, bundle)
    assert (
        contribution(
            client, bundle, invitation, ENGLISH, idempotency_key="parent-val-01"
        ).status_code
        == 202
    )
    work(settings)
    v2 = get(client, path, reviewer)["current_version"]
    v2_id = v2["version_record_id"]

    real_read = gaps_store.read_requests

    def corrupt_v1_only(conn, inv_id, rec_id, **options):
        derived = real_read(conn, inv_id, rec_id, **options)
        if str(rec_id) == v1_id:
            payload = derived.model_dump(mode="json")
            payload["requests"][0]["references"][0]["artifact_version_id"] = "av_" + "0" * 32
            return type(derived).model_validate(payload)
        return derived

    monkeypatch.setattr("civiscope_api.review.requests.read_requests", corrupt_v1_only)

    hist = get(client, f"{path}/versions/{v2_id}/evidence-requests", reviewer)
    assert hist["state"] == "available"
    assert hist["comparison"]["comparable"] is False
    assert {t["change"] for t in hist["comparison"]["transitions"]} == {"not_comparable"}

    curr = get(client, f"{path}/evidence-requests", reviewer)
    assert curr["state"] == "available"
    assert curr["comparison"]["comparable"] is False
    assert {t["change"] for t in curr["comparison"]["transitions"]} == {"not_comparable"}


def test_migration_0008_downgrade_guard_and_explicit_override(demo, monkeypatch):
    """Migration 0008 downgrades cleanly when empty, refuses silent data loss when populated,
    and succeeds only when CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0008_evidence_request_id is
    explicitly set."""
    settings, client, bundle = demo
    monkeypatch.delenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", raising=False)

    # 1. Empty columns: downgrade and re-upgrade succeed without override.
    command.downgrade(ALEMBIC, "0007_investigation_access")
    with checkpoint_store.connection(settings) as conn:
        for table in ("contributions", "invitation_capabilities"):
            cols = {
                row["column_name"]
                for row in conn.execute(
                    """SELECT column_name FROM information_schema.columns
                       WHERE table_schema = current_schema() AND table_name = %s""",
                    (table,),
                )
            }
            assert "evidence_request_id" not in cols
    command.upgrade(ALEMBIC, "head")

    # 2. Populate evidence_request_id on an invitation and contribution.
    work(settings)
    reqs = get(client, f"{path_of(bundle)}/evidence-requests", as_actor(bundle, "reviewer"))
    corr_id = next(
        r["request_id"]
        for r in reqs["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )
    bound_inv = invite_for(client, bundle, request_id=corr_id).json()
    assert (
        contribution(
            client,
            bundle,
            bound_inv,
            ENGLISH,
            idempotency_key="mig-guard-01",
            evidence_request_id=corr_id,
        ).status_code
        == 202
    )

    # 3. Without explicit revision-scoped override, downgrade refuses to drop populated request
    # associations (including generic =1).
    with pytest.raises(
        RuntimeError, match="CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0008_evidence_request_id"
    ):
        command.downgrade(ALEMBIC, "0007_investigation_access")

    monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "1")
    with pytest.raises(
        RuntimeError, match="CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0008_evidence_request_id"
    ):
        command.downgrade(ALEMBIC, "0007_investigation_access")

    # 4. With explicit revision-scoped override, downgrade proceeds and re-upgrade restores.
    monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "0008_evidence_request_id")
    command.downgrade(ALEMBIC, "0007_investigation_access")
    command.upgrade(ALEMBIC, "head")
