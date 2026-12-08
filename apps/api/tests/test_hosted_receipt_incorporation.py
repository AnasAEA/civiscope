"""What an owned hosted receipt says happened after collection, from stored jobs and versions.

Each state is reached through the real intake, worker, store and API, as the runtime role. Only
the hosted collector is replaced, by the pilot's offline sample run.
"""

import asyncio
from uuid import UUID

import pytest
from test_citizen_update_loop_integration import demo  # noqa: F401
from test_hosted_api_integration import (  # noqa: F401
    ISSUER,
    SECOND_PAGE,
    accounts,
    as_user,
    hosted,
    hosted_run_for,
    invite,
    report,
)
from worker_support import as_worker

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_store import MAX_ATTEMPTS, connection
from civiscope_api.hosted import operator

pytestmark = pytest.mark.integration


@pytest.fixture
def collector(monkeypatch):
    """The hosted collector stores the sample run's pages for any request (so a contribution
    brings pages the investigation already has); ``fail`` makes it raise instead."""
    state = {"fail": False}

    async def fake_collect_hosted(request, settings, **_):
        if state["fail"]:
            raise RuntimeError("source unavailable")
        return hosted_run_for(request)

    monkeypatch.setattr(worker, "collect_hosted", fake_collect_hosted)
    return state


def run_once(env) -> bool:
    return asyncio.run(worker.run_once(as_worker(env.settings)))


def drain(env) -> None:
    while run_once(env):
        pass


def outcome(env, receipt: str, user: str, client=None) -> dict:
    response = (client or env.client).get(f"/receipts/{receipt}", headers=as_user(user))
    assert response.status_code == 200, response.text
    return response.json()


def states(env, receipt: str, user: str) -> tuple[str, str | None]:
    """What every owner sees, and the detail only a reader of the case gets (None otherwise)."""
    incorporation = outcome(env, receipt, user)["incorporation"]
    reader = incorporation["reader"]
    return incorporation["state"], reader["state"] if reader else None


def release(env, job: dict) -> None:
    """Give a claimed job back, as a crashed worker would once its lease is gone."""
    with connection(env.owner) as conn:
        conn.execute(
            """UPDATE investigation_jobs SET status = 'queued', attempts = 0,
               lease_until = NULL, lease_token = NULL WHERE id = %s""",
            (job["id"],),
        )


def retry_now(env) -> None:
    """Skip the retry back-off, so a test doesn't sleep."""
    with connection(env.owner) as conn:
        conn.execute("UPDATE investigation_jobs SET available_at = now() WHERE status = 'queued'")


def grant_read(env, name: str) -> None:
    with connection(env.operator_settings) as conn:
        principal = conn.execute(
            "SELECT principal_id FROM principal_identities WHERE issuer = %s AND subject = %s",
            (ISSUER, name),
        ).fetchone()["principal_id"]
        operator.grant(conn, principal, "investigation:read", collection_id="govuk-news")


def setup_invitations(env) -> str:
    """The manager can invite; the demo's contributor is enrolled for the collection."""
    contributor = env.bundle["principals"]["contributor"]["id"]
    with connection(env.operator_settings) as conn:
        manager = UUID(env.bundle["principals"]["manager"]["id"])
        for permission in ("investigation:read", "invitation:manage"):
            operator.grant(conn, manager, permission, collection_id="govuk-news")
        operator.grant(conn, UUID(contributor), "report:create", collection_id="govuk-news")
    return contributor


def contribute(env, investigation: str, contributor: str, key: str) -> str:
    invitation = invite(env.client, investigation, contributor)
    response = env.client.post(
        f"/investigations/{investigation}/contributions",
        json={"submitted_url": SECOND_PAGE, "idempotency_key": key},
        headers={**as_user("contributor"), "Civiscope-Invitation": invitation["token"]},
    )
    assert response.status_code == 202, response.text
    return response.json()["receipt_id"]


def test_a_report_goes_from_collecting_to_included(hosted, collector):  # noqa: F811
    accepted = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()
    receipt, investigation = accepted["receipt_id"], accepted["investigation_id"]

    first = outcome(hosted, receipt, "alice")
    assert first["status"] == "queued"
    assert first["incorporation"] == {
        "investigation_id": investigation,
        "state": "collecting",
        "addresses_request": False,
        "ref": None,
        "reader": None,
    }

    assert run_once(hosted)  # collection
    collected = outcome(hosted, receipt, "alice")
    # A successful collection alone is never shown as included.
    assert collected["status"] == "succeeded"
    assert collected["incorporation"]["state"] == "pending"
    # Running or queued is the shared queue's business: Alice can't read the case.
    claimed = checkpoint_store.claim(hosted.settings)
    assert states(hosted, receipt, "alice") == ("pending", None)
    release(hosted, claimed)

    drain(hosted)
    # She learns it is in the case, not which version.
    assert states(hosted, receipt, "alice") == ("included", None)

    grant_read(hosted, "alice")
    with connection(hosted.owner) as conn:
        current = conn.execute(
            "SELECT current_version_record_id FROM investigations WHERE id = %s",
            (investigation,),
        ).fetchone()["current_version_record_id"]
    assert outcome(hosted, receipt, "alice")["incorporation"]["reader"] == {
        "state": "included",
        "version": {"version_record_id": str(current), "sequence": 1},
        "evidence_request_id": None,
    }


def test_a_reader_sees_the_update_itself(hosted, collector):  # noqa: F811
    grant_read(hosted, "alice")
    receipt = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "receipt_id"
    ]
    assert states(hosted, receipt, "alice") == ("collecting", "collecting")
    assert run_once(hosted)
    assert states(hosted, receipt, "alice") == ("pending", "update_queued")
    claimed = checkpoint_store.claim(hosted.settings)
    assert claimed["kind"] == "reassemble"
    assert states(hosted, receipt, "alice") == ("pending", "update_running")
    release(hosted, claimed)
    assert states(hosted, receipt, "alice") == ("pending", "update_queued")
    drain(hosted)
    assert states(hosted, receipt, "alice") == ("included", "included")


def test_pages_the_case_already_had_look_the_same_to_the_owner(hosted, collector):  # noqa: F811
    contributor = setup_invitations(hosted)
    accepted = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()
    investigation = accepted["investigation_id"]
    drain(hosted)
    receipt = contribute(hosted, investigation, contributor, "same-pages-0001")
    assert states(hosted, receipt, "contributor") == ("collecting", None)
    assert run_once(hosted)
    assert states(hosted, receipt, "contributor") == ("pending", None)
    drain(hosted)

    with connection(hosted.owner) as conn:
        records = conn.execute(
            "SELECT version_record_id, sequence FROM machine_versions WHERE investigation_id = %s",
            (investigation,),
        ).fetchall()
    assert [r["sequence"] for r in records] == [1]  # the case already had every page
    # Without read access, the contribution that added nothing and the report that created
    # the version give the same answer: the receipt doesn't tell what a private case held.
    duplicate = outcome(hosted, receipt, "contributor")
    first = outcome(hosted, accepted["receipt_id"], "alice")
    assert duplicate["status"] == first["status"] == "succeeded"
    assert (
        duplicate["incorporation"]
        == first["incorporation"]
        == {
            "investigation_id": investigation,
            "state": "included",
            "addresses_request": False,
            "ref": None,
            "reader": None,
        }
    )
    # With read access it is the version the reader can open anyway.
    grant_read(hosted, "contributor")
    reader = outcome(hosted, receipt, "contributor")["incorporation"]["reader"]
    assert reader["version"] == {
        "version_record_id": str(records[0]["version_record_id"]),
        "sequence": 1,
    }


def test_a_failed_collection_has_nothing_to_add(hosted, collector):  # noqa: F811
    receipt = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "receipt_id"
    ]
    collector["fail"] = True
    for _ in range(MAX_ATTEMPTS):
        retry_now(hosted)
        assert run_once(hosted)
    found = outcome(hosted, receipt, "alice")
    assert found["status"] == "failed"
    assert found["incorporation"]["state"] == "nothing_to_add"


def test_a_failed_update_lasts_until_a_later_change(hosted, collector, monkeypatch):  # noqa: F811
    contributor = setup_invitations(hosted)
    accepted = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()
    receipt, investigation = accepted["receipt_id"], accepted["investigation_id"]
    assert run_once(hosted)  # collection

    def broken(settings, job):
        raise RuntimeError("assembly failed")

    union_for = checkpoint_store.union_for
    monkeypatch.setattr(checkpoint_store, "union_for", broken)
    for _ in range(MAX_ATTEMPTS):
        retry_now(hosted)
        assert run_once(hosted)
        # The shared update failing is not Alice's failure: still pending for her.
        assert states(hosted, receipt, "alice") == ("pending", None)
    assert outcome(hosted, receipt, "alice")["status"] == "succeeded"
    assert run_once(hosted) is False  # nothing scheduled: the failure is terminal for now
    grant_read(hosted, "alice")
    assert states(hosted, receipt, "alice") == ("pending", "update_failed")

    # A later contribution schedules an update that includes Alice's report again.
    monkeypatch.setattr(checkpoint_store, "union_for", union_for)
    later = contribute(hosted, investigation, contributor, "after-failure-0001")
    assert run_once(hosted)  # the contribution's collection
    assert states(hosted, receipt, "alice") == ("pending", "update_queued")
    drain(hosted)
    assert states(hosted, receipt, "alice") == ("included", "included")
    assert states(hosted, later, "contributor") == ("included", None)


def test_an_exhausted_lease_is_a_failed_update_before_it_is_marked(hosted, collector):  # noqa: F811
    receipt = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "receipt_id"
    ]
    assert run_once(hosted)
    claimed = checkpoint_store.claim(hosted.settings)
    with connection(hosted.owner) as conn:  # a worker that crashed on its last attempt
        conn.execute(
            """UPDATE investigation_jobs SET attempts = %s,
               lease_until = clock_timestamp() - interval '1 second' WHERE id = %s""",
            (MAX_ATTEMPTS, claimed["id"]),
        )
    assert states(hosted, receipt, "alice") == ("pending", None)
    grant_read(hosted, "alice")
    assert states(hosted, receipt, "alice") == ("pending", "update_failed")


def test_the_read_only_api_serves_the_same_answer(hosted, collector):  # noqa: F811
    receipt = hosted.client.post("/reports", json=report(), headers=as_user("alice")).json()[
        "receipt_id"
    ]
    drain(hosted)
    read_only = hosted.read_only_client_with()
    assert outcome(hosted, receipt, "alice", read_only) == outcome(hosted, receipt, "alice")
    assert read_only.get(f"/receipts/{receipt}", headers=as_user("bob")).status_code == 404


def row(**fields) -> dict:
    """A stored state with the receipt's own job collected and no update yet."""
    return {
        "status": "succeeded",
        "stored": True,
        "assembled": False,
        "published_record_id": None,
        "parent_record_id": None,
        "pending_status": None,
        "pending_exhausted": None,
        "pending_leased": None,
        "pending_covers": None,
        "failed": False,
        **fields,
    }


@pytest.mark.parametrize(
    ("fields", "state"),
    [
        # A running update claimed before this contribution was added is stale and requeued.
        (
            {"pending_status": "running", "pending_leased": True, "pending_covers": False},
            "update_queued",
        ),
        # An expired lease with attempts left is claimed again.
        (
            {"pending_status": "running", "pending_leased": False, "pending_covers": True},
            "update_queued",
        ),
        # Exhausted without this contribution: marking it failed schedules one that has it.
        (
            {"pending_status": "running", "pending_exhausted": True, "pending_covers": False},
            "update_queued",
        ),
        # An update after a failed one includes it again.
        ({"failed": True, "pending_status": "queued"}, "update_queued"),
        # A finished update that left no version would be inconsistent: never included.
        ({"assembled": True}, "unknown"),
        ({"assembled": True, "parent_record_id": "a-record"}, "included"),
        ({}, "unknown"),
    ],
)
def test_states_from_stored_rows(fields, state):
    assert checkpoint_store._incorporation_state(row(**fields)) == state
