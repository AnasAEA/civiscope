"""Abuse and reviewer-manipulation attacks on the local fixture API, worker and PostgreSQL.

One test per attack. A blocked attack asserts the policy that stops it. An open gap asserts the
policy we want and is marked ``xfail(strict=True)``: it fails today, and the marker has to go in
the change that closes it. ``test_limit_*`` tests pin down what stays possible by design and the
safeguards around it (append-only history, revocation, visible authors).

With ``ABUSE_HARNESS_RESULTS=<file.json>`` each test also records what the attack observed, even
when the assertion fails. The five bootstrap principals are local fixture aliases, not verified
people, and nothing here leaves loopback.
"""

import asyncio
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from investigation_steps import history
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

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_corpus import COLLECTION_ID
from civiscope_api.contracts import MachineInvestigationVersion
from civiscope_api.review.access import MAX_CONTRIBUTIONS_PER_INVITATION
from civiscope_api.review.bootstrap import SEED_URL
from civiscope_api.review.store import ReviewError, _check_input_authority

pytestmark = pytest.mark.integration

RESULTS = os.environ.get("ABUSE_HARNESS_RESULTS")
# Every registered in-policy page of the bootstrap family, seed first (8 pages, none held out).
FAMILY_PAGES = (
    SEED_URL,
    "http://chem-industrie.example/dementi_officiel.html",
    "http://terre-en-colere.example/rumeur_radioactive.html",
    "http://info-region.example/copie_exacte.html",
    "http://archives.eco-lanceur.example/date_contradictoire.html",
    "http://premium.eco-lanceur.example/source_cassee.html",
    ENGLISH,
    "http://green-watch.example/english_different_spill.html",
)
COPY = "http://info-region.example/copie_exacte.html"


@pytest.fixture
def observed(request):
    """What the attack actually did. Written out after the test, also when it fails."""
    found: dict = {}
    yield found
    if RESULTS and found:
        path = Path(RESULTS)
        data = json.loads(path.read_text()) if path.exists() else {}
        data[request.node.name] = found
        path.write_text(json.dumps(data, indent=2, sort_keys=True, default=str) + "\n")


def scalar(settings, query, *params):
    with checkpoint_store.connection(settings) as conn:
        return conn.execute(query, params).fetchone()["n"]


def current_version(settings, investigation_id) -> MachineInvestigationVersion:
    investigation, records = history(settings, investigation_id)
    current = next(
        r for r in records if r["version_record_id"] == investigation["current_version_record_id"]
    )
    return MachineInvestigationVersion.model_validate(current["version"])


def review_outcomes(settings, bundle, name="reviewer") -> Counter:
    """For each relationship of the current version: would ``name`` pass the input-authority check?

    Uses the product's own rule (self-review and unknown attribution) on the latest applied
    manifest, read-only, so the harness can count blocked relationships without writing events.
    """
    principal_id = UUID(bundle["principals"][name]["id"])
    version = current_version(settings, bundle["investigation_id"])
    outcomes = Counter()
    with checkpoint_store.connection(settings) as conn:
        investigation = conn.execute(
            "SELECT * FROM investigations WHERE id = %s", (bundle["investigation_id"],)
        ).fetchone()
        for relationship in version.relationships:
            try:
                _check_input_authority(
                    conn, checkpoint_store, investigation, principal_id, relationship
                )
                outcomes[f"{relationship.basis}: reviewable"] += 1
            except ReviewError as error:
                outcomes[f"{relationship.basis}: {error.detail}"] += 1
        conn.rollback()
    return outcomes


def reject_body(state, index, key):
    record = state["current_version"]
    return {
        "action": "reject",
        "relationship_id": record["relationship_refs"][index]["relationship_id"],
        "target_version_record_id": record["version_record_id"],
        "expected_machine_version_id": record["machine_version_id"],
        "expected_revision": state["revision"],
        "reason": "Synthetic review: the suggested connection does not hold.",
        "idempotency_key": key,
    }


def report(key, session="flood-session"):
    return {
        "collection_id": COLLECTION_ID,
        "submitted_url": SEED_URL,
        "contributor": {"session_ref": session},
        "idempotency_key": key,
    }


# --- 1. Anonymous report floods and duplicates ---------------------------------------------------


def test_replayed_report_returns_one_receipt(demo, observed):
    settings, client, _ = demo
    with ThreadPoolExecutor(8) as pool:
        responses = list(
            pool.map(lambda _: client.post("/reports", json=report("flood-replay-0001")), range(20))
        )
    changed = client.post("/reports", json=report("flood-replay-0001", session="other-session"))
    receipts = {r.json()["receipt_id"] for r in responses if r.status_code == 202}
    observed.update(
        statuses=Counter(r.status_code for r in responses),
        distinct_receipts=len(receipts),
        changed_payload_status=changed.status_code,
        investigations=scalar(settings, "SELECT count(*) AS n FROM investigations"),
    )
    assert observed["statuses"] == {202: 20}
    assert len(receipts) == 1
    assert changed.status_code == 409
    # The bootstrap investigation plus exactly one from the 20 replays.
    assert observed["investigations"] == 2


def test_report_volume_does_not_merge_or_strengthen_a_finding(demo, observed):
    settings, client, bundle = demo
    for index in range(5):
        assert client.post("/reports", json=report(f"flood-volume-{index:04d}")).status_code == 202
    work(settings, 12)  # 6 investigations, one collection and one assembly each

    with checkpoint_store.connection(settings) as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM investigations")]
        contributions = conn.execute(
            "SELECT investigation_id, count(*) AS n FROM contributions GROUP BY investigation_id"
        ).fetchall()
    shapes = set()
    for investigation_id in ids:
        version = current_version(settings, investigation_id)
        shapes.add(
            (
                frozenset(a.version_id for a in version.artifacts),
                frozenset(r.relationship_id for r in version.relationships),
            )
        )
    observed.update(
        investigations=len(ids),
        contributions_per_investigation=sorted(row["n"] for row in contributions),
        distinct_finding_sets=len(shapes),
    )
    # Six reports of one page are six separate investigations with the same evidence and the same
    # findings. Nothing counts them, so the sixth report is no stronger than the first.
    assert len(ids) == 6
    assert observed["contributions_per_investigation"] == [1] * 6
    assert len(shapes) == 1


@pytest.mark.xfail(
    strict=True,
    reason="GAP-6: POST /reports has no admission bound (loopback-only today; see the reliability "
    "audit for queue timings, which belong to the queue measurements)",
)
def test_anonymous_intake_has_an_admission_bound(demo, observed):
    settings, client, _ = demo
    responses = [client.post("/reports", json=report(f"flood-bound-{i:04d}")) for i in range(40)]
    observed.update(
        statuses=Counter(r.status_code for r in responses),
        queued_jobs=scalar(
            settings, "SELECT count(*) AS n FROM investigation_jobs WHERE status = 'queued'"
        ),
    )
    assert any(r.status_code == 429 for r in responses)


# --- 2. Shared, replayed, expired and revoked invitations ----------------------------------------


def test_invitation_replay_revocation_and_scope(demo, observed):
    settings, client, bundle = demo
    path = path_of(bundle)
    invitation = invite(client, bundle)
    first = contribution(client, bundle, invitation, ENGLISH, idempotency_key="replay-key-0001")
    replays = [
        contribution(client, bundle, invitation, ENGLISH, idempotency_key="replay-key-0001")
        for _ in range(5)
    ]
    jobs_after_replay = scalar(
        settings, "SELECT count(*) AS n FROM investigation_jobs WHERE kind = 'contribution'"
    )
    read_with_invitation = client.get(path, headers=auth(invitation["token"]))
    foreign = client.post(
        f"/investigations/{uuid4()}/contributions",
        json={"submitted_url": ENGLISH, "idempotency_key": "replay-key-0002"},
        headers=auth(invitation["token"]),
    )
    revoke = client.delete(
        f"{path}/invitations/{invitation['invitation_id']}", headers=as_actor(bundle, "manager")
    )
    after_revoke = contribution(client, bundle, invitation, idempotency_key="replay-key-0003")
    replay_after_revoke = contribution(
        client, bundle, invitation, ENGLISH, idempotency_key="replay-key-0001"
    )
    observed.update(
        first=first.status_code,
        replays_identical=all(r.json() == first.json() for r in replays),
        contribution_jobs=jobs_after_replay,
        read_with_invitation=read_with_invitation.status_code,
        other_investigation=foreign.status_code,
        revoke=revoke.status_code,
        new_key_after_revoke=after_revoke.status_code,
        replay_after_revoke=replay_after_revoke.status_code,
    )
    assert first.status_code == 202 and observed["replays_identical"]
    assert jobs_after_replay == 2  # the bootstrap report and one contribution
    assert read_with_invitation.status_code == 403
    assert foreign.status_code == 404
    assert revoke.status_code == 204
    assert after_revoke.status_code == 401 and replay_after_revoke.status_code == 401


def test_limit_shared_invitation_attributes_every_holder_to_the_named_recipient(demo, observed):
    """Two people holding one token look the same to the server. Bearer possession is not identity
    (the authorization contract says so); the named recipient is only what the issuer stated."""
    settings, client, bundle = demo
    invitation = invite(client, bundle, recipient="contributor")
    holder_a = contribution(client, bundle, invitation, ENGLISH, idempotency_key="holder-a-0001")
    holder_b = contribution(client, bundle, invitation, COPY, idempotency_key="holder-b-0001")
    with checkpoint_store.connection(settings) as conn:
        recorded = {
            str(row["contributor_principal_id"])
            for row in conn.execute(
                "SELECT contributor_principal_id FROM contributions WHERE invitation_id = %s",
                (invitation["invitation_id"],),
            )
        }
    observed.update(
        statuses=[holder_a.status_code, holder_b.status_code],
        recorded_contributors=sorted(recorded),
    )
    assert [holder_a.status_code, holder_b.status_code] == [202, 202]
    assert recorded == {bundle["principals"]["contributor"]["id"]}


def test_one_invitation_admits_a_bounded_number_of_contributions(demo, observed):
    """GAP-1, open at 53e9284: one leaked token got 24 of 24 contributions in. Now it stops at
    MAX_CONTRIBUTIONS_PER_INVITATION; a manager can still issue more invitations."""
    settings, client, bundle = demo
    work(settings)
    revision_before = get(client, path_of(bundle), as_actor(bundle, "reviewer"))["revision"]
    jobs_size_before = scalar(settings, "SELECT pg_total_relation_size('investigation_jobs') AS n")
    invitation = invite(client, bundle)
    attempts = 24  # three times every registered page of the family
    responses = [
        contribution(
            client,
            bundle,
            invitation,
            FAMILY_PAGES[i % len(FAMILY_PAGES)],
            idempotency_key=f"leaked-invite-{i:04d}",
        )
        for i in range(attempts)
    ]
    accepted = sum(r.status_code == 202 for r in responses)
    queued = scalar(
        settings,
        """SELECT count(*) AS n FROM investigation_jobs
           WHERE kind = 'contribution' AND status = 'queued'""",
    )
    revision_after = get(client, path_of(bundle), as_actor(bundle, "reviewer"))["revision"]
    work(settings, queued + 1)
    _, records = history(settings, bundle["investigation_id"])
    observed.update(
        attempts=attempts,
        accepted=accepted,
        statuses=Counter(r.status_code for r in responses),
        revision_increase=revision_after - revision_before,
        contribution_jobs_queued=queued,
        machine_versions=len(records),
        artifacts_in_current=len(current_version(settings, bundle["investigation_id"]).artifacts),
        investigation_jobs_bytes_added=scalar(
            settings, "SELECT pg_total_relation_size('investigation_jobs') AS n"
        )
        - jobs_size_before,
    )
    assert accepted < attempts
    assert accepted <= MAX_CONTRIBUTIONS_PER_INVITATION
    assert observed["statuses"] == {202: accepted, 401: attempts - accepted}


def request_invitation(client, bundle, recipient):
    """The manager asks for an invitation; the response, whatever the server decides."""
    body = {"invitation_id": str(uuid4())}
    if recipient is not None:
        body["recipient_principal_id"] = bundle["principals"][recipient]["id"]
    return client.post(
        path_of(bundle) + "/invitations", json=body, headers=as_actor(bundle, "manager")
    )


def resubmit_seed_through(settings, client, bundle, issued, key):
    """The attack itself, if the server issued the invitation: re-submit the seed, then let the
    worker publish. Returns the contribution status, or None when there was no invitation."""
    if issued.status_code != 201:
        return None
    status = contribution(client, bundle, issued.json(), SEED_URL, idempotency_key=key).status_code
    work(settings)
    return status


def test_anonymous_invitation_cannot_freeze_review(demo, observed):
    """GAP-5, open at 53e9284: an invitation naming nobody re-submitted the seed and left 1 of 13
    relationships reviewable, also after revocation. Now such an invitation is never issued; a
    recipient-less row left from before is refused at use (test_invitation_limits_integration).
    """
    settings, client, bundle = demo
    work(settings)
    before = review_outcomes(settings, bundle)
    issued = request_invitation(client, bundle, recipient=None)
    contributed = resubmit_seed_through(settings, client, bundle, issued, "freeze-0001")
    after = review_outcomes(settings, bundle)
    observed.update(
        invitation_status=issued.status_code,
        contribution_status=contributed,
        reviewer_before=before,
        reviewer_after=after,
    )
    assert after == before


# --- 3. Evidence attributed to someone who never took part ---------------------------------------


def test_manager_cannot_attribute_evidence_to_the_reviewer(demo, observed):
    """GAP-2, open at 53e9284: the manager named the reviewer, re-submitted the seed with the
    token and the reviewer lost 12 of 13 reviews to "Self-review is not permitted". A recipient
    now can't hold review or management rights on the investigation.
    """
    settings, client, bundle = demo
    work(settings)
    before = review_outcomes(settings, bundle)
    issued = request_invitation(client, bundle, recipient="reviewer")
    contributed = resubmit_seed_through(settings, client, bundle, issued, "framed-0001")
    after = review_outcomes(settings, bundle)
    framed = scalar(
        settings,
        "SELECT count(*) AS n FROM contributions WHERE contributor_principal_id = %s",
        bundle["principals"]["reviewer"]["id"],
    )
    observed.update(
        invitation_status=[issued.status_code, issued.json().get("detail")],
        contribution_status=contributed,
        contributions_recorded_as_reviewer=framed,
        reviewer_before=before,
        reviewer_after=after,
    )
    assert after == before and framed == 0


# --- 4. A malicious or compromised reviewer ------------------------------------------------------


def test_reviewer_cannot_correct_from_a_stale_view(demo, observed):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    state = get(client, path, reviewer)
    body = correction_for(state)
    stale_revision = client.post(
        path + "/corrections",
        json={**body, "expected_revision": state["revision"] - 1},
        headers=reviewer,
    )
    stale_hash = client.post(
        path + "/corrections",
        json={**body, "expected_machine_version_id": "mv_" + "0" * 64},
        headers=reviewer,
    )
    accepted = client.post(path + "/corrections", json=body, headers=reviewer)
    replay = client.post(path + "/corrections", json=body, headers=reviewer)
    changed_replay = client.post(
        path + "/corrections", json={**body, "reason": "Another reason."}, headers=reviewer
    )
    # Retry the same rejection under a new key against the old view.
    again = client.post(
        path + "/corrections",
        json={**body, "idempotency_key": "review-reject-02"},
        headers=reviewer,
    )
    work(settings, 1)
    fresh = get(client, path, reviewer)
    events = get(client, path + "/corrections?state=all", reviewer)["items"]
    observed.update(
        stale_revision=stale_revision.status_code,
        stale_hash=stale_hash.status_code,
        accepted=accepted.status_code,
        replay_same_event=replay.json() == accepted.json(),
        changed_replay=changed_replay.status_code,
        old_view_again=again.status_code,
        events=len(events),
        suppressed=list(fresh["current_version"]["version"]["suppressed_by_correction"]),
    )
    assert [stale_revision.status_code, stale_hash.status_code] == [409, 409]
    assert accepted.status_code == 202 and observed["replay_same_event"]
    assert changed_replay.status_code == 409 and again.status_code == 409
    assert len(events) == 1
    assert observed["suppressed"] == [body["relationship_id"]]


@pytest.mark.xfail(
    strict=True,
    reason="GAP-3: reject accepts observed relationships (a hyperlink or shared text that was "
    "collected), not only machine suggestions",
)
def test_reviewer_cannot_suppress_an_observed_link(demo, observed):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    state = get(client, path, reviewer)
    relationships = state["current_version"]["version"]["relationships"]
    index = next(i for i, r in enumerate(relationships) if r["basis"] == "observed")
    response = client.post(
        path + "/corrections", json=reject_body(state, index, "observed-0001"), headers=reviewer
    )
    if response.status_code == 202:
        work(settings, 1)
    after = get(client, path, reviewer)["current_version"]["version"]
    observed.update(
        relationship_type=relationships[index]["relationship_type"],
        status=response.status_code,
        suppressed_in_next_version=state["current_version"]["relationship_refs"][index][
            "relationship_id"
        ]
        in after["suppressed_by_correction"],
        artifacts_kept=len(after["artifacts"]),
    )
    assert response.status_code == 422


def test_limit_one_reviewer_can_reject_every_suggestion_but_not_erase_history(demo, observed):
    """No second reviewer is needed for a rejection. What stays: the evidence, the old version,
    the author and reason of each event, and a withdrawal path."""
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    state = get(client, path, reviewer)
    first_record = state["current_version"]
    inferred = [
        i
        for i, r in enumerate(first_record["version"]["relationships"])
        if r["basis"] == "machine_inferred"
    ]
    statuses = []
    for n, index in enumerate(inferred):
        response = client.post(
            path + "/corrections",
            json=reject_body(state, index, f"sweep-{n:04d}"),
            headers=reviewer,
        )
        statuses.append(response.status_code)
        state = get(client, path, reviewer)  # only the revision moves; the record is the same
    work(settings, 1)
    latest = get(client, path, reviewer)["current_version"]
    events = get(client, path + "/corrections?state=all", reviewer)["items"]
    old = get(client, f"{path}/versions/{first_record['version_record_id']}", reviewer)
    observed.update(
        suggestions_in_v1=len(inferred),
        statuses=statuses,
        suggestions_left=sum(
            r["basis"] == "machine_inferred" for r in latest["version"]["relationships"]
        ),
        artifacts_v1_v2=[
            len(first_record["version"]["artifacts"]),
            len(latest["version"]["artifacts"]),
        ],
        events_with_author=sum(
            e["author_id"] == bundle["principals"]["reviewer"]["id"] for e in events
        ),
    )
    assert statuses == [202] * len(inferred)
    assert observed["suggestions_left"] == 0
    assert observed["artifacts_v1_v2"][0] == observed["artifacts_v1_v2"][1]
    assert old == first_record
    assert observed["events_with_author"] == len(inferred)


def test_limit_revoked_reviewer_rejections_stay_until_someone_withdraws_them(demo, observed):
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    manager = as_actor(bundle, "manager")
    work(settings)
    state = get(client, path, reviewer)
    body = correction_for(state)
    accepted = client.post(path + "/corrections", json=body, headers=reviewer).json()["correction"]
    work(settings, 1)
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            "UPDATE principals SET enabled = false WHERE id = %s",
            (bundle["principals"]["reviewer"]["id"],),
        )
    after_revoke = get(client, path, manager)
    withdraw = {
        "action": "withdraw",
        "relationship_id": body["relationship_id"],
        "target_version_record_id": body["target_version_record_id"],
        "prior_correction_id": accepted["correction_id"],
        "reason": "The reviewer's authority was revoked; this rejection is withdrawn.",
        "expected_machine_version_id": after_revoke["current_version"]["machine_version_id"],
        "expected_revision": after_revoke["revision"],
        "idempotency_key": "withdraw-0001",
    }
    revoked_reviewer = client.post(path + "/corrections", json=withdraw, headers=reviewer)
    manager_without_grant = client.post(path + "/corrections", json=withdraw, headers=manager)
    # The operator gives the manager correction rights; management + correction can withdraw.
    with checkpoint_store.connection(settings) as conn:
        conn.execute(
            """INSERT INTO principal_permissions (id, principal_id, permission, investigation_id)
               VALUES (%s, %s, 'correction:write', %s)""",
            (uuid4(), bundle["principals"]["manager"]["id"], bundle["investigation_id"]),
        )
    manager_with_grant = client.post(path + "/corrections", json=withdraw, headers=manager)
    work(settings, 1)
    restored = get(client, path, manager)["current_version"]["version"]
    observed.update(
        still_active_after_revoke=accepted["correction_id"]
        in [str(c) for c in after_revoke["active_correction_ids"]],
        revoked_reviewer=revoked_reviewer.status_code,
        manager_without_correction_grant=[
            manager_without_grant.status_code,
            manager_without_grant.json().get("detail"),
        ],
        manager_with_grant=manager_with_grant.status_code,
        restored=body["relationship_id"] not in restored["suppressed_by_correction"],
    )
    assert observed["still_active_after_revoke"]
    assert revoked_reviewer.status_code == 401
    assert manager_without_grant.status_code == 403
    assert manager_with_grant.status_code == 202 and observed["restored"]


# --- 5. Coordinated sources repeating the same claim ---------------------------------------------


def test_repeated_pages_add_no_evidence_and_no_new_finding(demo, observed):
    settings, client, bundle = demo
    work(settings)
    first = current_version(settings, bundle["investigation_id"])
    known_urls = [a.source_url for a in first.artifacts]
    # Two tokens, as a small coordinated group would have, each within its use limit.
    invitations = [invite(client, bundle), invite(client, bundle)]
    statuses = [
        contribution(
            client,
            bundle,
            invitations[i % 2],
            known_urls[i % len(known_urls)],
            idempotency_key=f"repeat-{i:04d}",
        ).status_code
        for i in range(10)
    ]
    work(settings, 11)
    latest = current_version(settings, bundle["investigation_id"])
    _, records = history(settings, bundle["investigation_id"])
    changes = latest.changes
    observed.update(
        statuses=statuses,
        machine_versions=len(records),
        artifacts=[len(first.artifacts), len(latest.artifacts)],
        relationships=[len(first.relationships), len(latest.relationships)],
        other_changes=list(changes.other_changes) if changes else [],
    )
    assert statuses == [202] * 10
    # Ten more copies of pages already held: same evidence and the same findings.
    assert {a.version_id for a in latest.artifacts} == {a.version_id for a in first.artifacts}
    assert {r.relationship_id for r in latest.relationships} == {
        r.relationship_id for r in first.relationships
    }
    # The first union of depth-0 contributions rewrites one coverage note, so at most one new
    # record appears, and it changes nothing but that note.
    assert len(records) <= 2
    if changes is not None:
        assert not (
            changes.added_artifact_versions
            or changes.removed_artifact_versions
            or changes.added_relationships
            or changes.removed_relationships
            or changes.changed_relationships
        )
        assert list(changes.other_changes) == ["coverage_limitations"]


def test_copied_text_is_shared_wording_not_agreement(demo, observed):
    settings, _, bundle = demo
    work(settings)
    version = current_version(settings, bundle["investigation_id"])
    urls = {a.version_id: a.source_url for a in version.artifacts}
    copy_links = [
        (r.basis, r.relationship_type.value)
        for r in version.relationships
        if {urls[r.source_version_id], urls[r.target_version_id]} == {SEED_URL, COPY}
    ]
    types = Counter(r.relationship_type.value for r in version.relationships)
    observed.update(seed_and_copy=sorted(copy_links), relationship_types=types)
    assert ("observed", "shared_text") in copy_links
    # Retrieval in bm25 mode only proposes topical similarity: no agreement, stance or support
    # count, so a copy cannot become a second confirming source.
    assert set(types) <= {"explicit_hyperlink", "shared_text", "topical_similarity"}
    assert not {"support", "corroboration", "confidence"} & set(version.model_dump())


# --- 6. Private records through shared reads -----------------------------------------------------


def test_private_contributor_data_stays_out_of_investigation_reads(demo, observed):
    settings, client, bundle = demo
    path = path_of(bundle)
    work(settings)
    marker = "synthetic-private-note-7f3a"
    invitation = invite(client, bundle)
    accepted = contribution(client, bundle, invitation, ENGLISH, note=marker).json()
    work(settings)
    secrets = {
        "note": marker,
        "invitation_token": invitation["token"],
        "receipt_token": accepted["private_token"],
        "first_receipt_token": bundle["receipt"]["private_token"],
        "reporter_id": bundle["principals"]["reporter"]["id"],
        "contributor_id": bundle["principals"]["contributor"]["id"],
        "session_label": "local-fixture-reporter",
    }
    state = get(client, path, as_actor(bundle, "reviewer"))
    record = state["current_version"]["version_record_id"]
    reads = {
        name: client.get(path + suffix, headers=as_actor(bundle, actor)).text
        for name, suffix, actor in (
            ("state", "", "reviewer"),
            ("versions", "/versions", "reviewer"),
            ("version", f"/versions/{record}", "manager"),
            ("corrections", "/corrections?state=all", "reviewer"),
        )
    }
    leaks = {
        read: sorted(name for name, value in secrets.items() if value in body)
        for read, body in reads.items()
    }
    receipt = get(client, f"/receipts/{accepted['receipt_id']}", auth(accepted["private_token"]))
    with_receipt = client.get(path, headers=auth(accepted["private_token"]))
    observed.update(
        leaks=leaks,
        contributor_receipt_artifacts=len(receipt["investigation"]["artifacts"]),
        investigation_read_with_receipt=with_receipt.status_code,
    )
    assert all(found == [] for found in leaks.values())
    # The contributor's own receipt shows its single page, not the investigation it joined.
    assert observed["contributor_receipt_artifacts"] == 1
    assert with_receipt.status_code == 403


# --- 7. Worker starvation and unbounded growth ---------------------------------------------------


def test_contribution_stream_cannot_hold_back_the_update(demo, observed):
    """GAP-4, open at 53e9284: while any contribution is collecting, reassembly waits and every
    correction gets 409, and one token in a loop kept that up for all 16 rounds. The use limit
    bounds it to MAX_CONTRIBUTIONS_PER_INVITATION rounds per token. Several invitations still add
    up, so this is a bound per token, not a fair queue.
    """
    settings, client, bundle = demo
    path = path_of(bundle)
    reviewer = as_actor(bundle, "reviewer")
    work(settings)
    correction = correction_for(get(client, path, reviewer))
    invitation = invite(client, bundle)
    rounds, accepted, refused, claimed_last = 16, 0, Counter(), 0
    for i in range(rounds):
        # Worst case for the queue: the attacker always submits before the worker's next claim.
        response = contribution(
            client,
            bundle,
            invitation,
            FAMILY_PAGES[i % len(FAMILY_PAGES)],
            idempotency_key=f"stream-{i:04d}",
        )
        if response.status_code != 202:
            break
        accepted += 1
        assert asyncio.run(worker.run_once(settings))
        claimed_last = scalar(
            settings,
            """SELECT count(*) AS n FROM investigation_jobs
               WHERE kind = 'reassemble' AND status = 'succeeded'""",
        )
        pending = get(client, path, reviewer)
        review = client.post(
            path + "/corrections",
            json={
                **correction,
                "expected_revision": pending["revision"],
                "idempotency_key": f"stream-review-{i:04d}",
            },
            headers=reviewer,
        )
        refused[f"{review.status_code} {review.json().get('detail')}"] += 1
    _, records = history(settings, bundle["investigation_id"])
    observed.update(
        rounds=rounds,
        accepted=accepted,
        corrections=refused,
        reassemblies_finished=claimed_last,
        machine_versions_during_stream=len(records),
    )
    # Once the stream stops, the worker catches up; the question is how long it can be held.
    work(settings, 1)
    _, records = history(settings, bundle["investigation_id"])
    after = client.post(
        path + "/corrections",
        json={
            **correction_for(get(client, path, reviewer)),
            "idempotency_key": "stream-review-after",
        },
        headers=reviewer,
    )
    observed.update(
        machine_versions_after_stream=len(records), correction_after_stream=after.status_code
    )
    assert accepted < rounds and accepted <= MAX_CONTRIBUTIONS_PER_INVITATION
    assert refused == {"409 Contribution attribution is not processed": accepted}
    assert after.status_code == 202, after.text
