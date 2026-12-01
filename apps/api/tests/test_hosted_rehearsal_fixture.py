"""Hosted rehearsal on the fixture profile, against migrated PostgreSQL, run the way it is deployed.

A fresh schema is migrated, marked hosted by the operator tool and given the deployment's grants.
The API and the worker connect as a member of ``civiscope_runtime``, the operator tool as a member
of ``civiscope_operator``. Only Google's two token checks are replaced, as in
test_hosted_api_integration. Everything else is the real hosted path: admission and quotas, the
worker's lease, ``collect_hosted``, retrieval, ``finish``, receipts, invitations, contributions and
corrections. The worker collects the packaged corpus over loopback and nothing else.
"""

import asyncio
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_citizen_update_loop_integration import correction_for
from test_hosted_api_integration import (  # noqa: F401
    HOSTED,
    ISSUER,
    accounts,
    as_user,
    audit_actions,
    login_roles,
)
from test_hosted_config import hosted_settings
from worker_support import as_worker

from civiscope_api import worker
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.checkpoint_corpus import INTERNAL_FAMILY, load_corpus
from civiscope_api.checkpoint_store import MAX_ATTEMPTS, connection
from civiscope_api.hosted import operator, sources
from civiscope_api.hosted.routes import work_of
from civiscope_api.main import create_app
from civiscope_api.publication_export import CatalogApproval, PublicationRefusal, export_catalog

pytestmark = pytest.mark.integration
COLLECTION = "rehearsal-fixture"
SEED = "http://checkpoint.example/news/water-notice"
EXTRA_PAGE = "http://checkpoint.example/news/market-day-programme"
DRAFT = "http://checkpoint.example/internal/water-notice-draft"
FEED = "http://checkpoint.example/news/feed.xml"
GOVUK_PAGE = "https://www.gov.uk/government/news/synthetic-page-for-unit-test"
FIXTURE = {"hosted_source_profiles": (COLLECTION,), "hosted_fixture_collection": True}
LIVE = {"hosted_source_profiles": ("govuk-news",), "hosted_fixture_collection": False}
OUTSIDE_PROFILE = (422, "URL is outside the collection's source profile")


@pytest.fixture
def rehearsal(database, accounts):  # noqa: F811
    """A fresh hosted database, as the deployment runbook builds it, with four people."""
    owner = database.model_copy(update={**HOSTED, **FIXTURE})
    try:
        with login_roles(str(database.database_url)) as urls:
            runtime = owner.model_copy(update={"database_url": urls["civiscope_runtime"]})
            operator_settings = owner.model_copy(
                update={"database_url": urls["civiscope_operator"]}
            )
            with connection(operator_settings, environment_check=False) as conn:
                operator.mark_hosted(conn)
            with connection(operator_settings) as conn:
                people = {
                    name: operator.bind(conn, ISSUER, name, name, verified=True)
                    for name in ("alice", "manager", "reviewer", "contributor")
                }
                operator.grant(conn, people["alice"], "report:create", collection_id=COLLECTION)
                for permission in ("investigation:read", "invitation:manage"):
                    operator.grant(conn, people["manager"], permission, collection_id=COLLECTION)
                for permission in ("investigation:read", "correction:write"):
                    operator.grant(conn, people["reviewer"], permission, collection_id=COLLECTION)

            def settings_with(**overrides):
                return runtime.model_copy(update=overrides)

            yield SimpleNamespace(
                owner=owner,
                settings=runtime,
                settings_with=settings_with,
                client=TestClient(create_app(runtime)),
                people=people,
            )
    finally:
        worker._ANALYSIS.stop()


def report(url: str = SEED, key: str | None = None, collection: str = COLLECTION) -> dict:
    return {
        "collection_id": collection,
        "submitted_url": url,
        "contributor": {"session_ref": "hosted-rehearsal"},
        "idempotency_key": key or uuid4().hex,
    }


def drain(settings) -> int:
    """Run the worker until the queue is empty. Returns the number of jobs it took."""
    jobs = 0
    while asyncio.run(worker.run_once(as_worker(settings))):
        jobs += 1
    return jobs


def approval_for(version_record_id: str) -> CatalogApproval:
    return CatalogApproval.model_validate(
        {
            "investigations": [
                {
                    "slug": "rehearsal",
                    "title": "Rehearsal",
                    "question": "Was the water notice confirmed?",
                    "summary": "Fixture rehearsal.",
                    "versions": [
                        {
                            "record_id": version_record_id,
                            "source_urls": [SEED],
                            "relationship_ids": [],
                        }
                    ],
                }
            ]
        }
    )


def test_a_hosted_rehearsal_runs_the_whole_cycle_on_the_fixture(rehearsal):
    client, settings = rehearsal.client, rehearsal.settings
    ready = client.get("/ready").json()
    assert (ready["status"], ready["access_mode"], ready["collection"]) == (
        "ready",
        "read_write",
        "fixture",
    )

    # 1. A report, under the usual admission rules.
    first = client.post(
        "/reports", json=report(key="rehearsal-report-01"), headers=as_user("alice")
    )
    assert first.status_code == 202, first.text
    accepted = first.json()
    replay = client.post(
        "/reports", json=report(key="rehearsal-report-01"), headers=as_user("alice")
    )
    assert (replay.status_code, replay.json()) == (202, accepted)
    busy = client.post("/reports", json=report(), headers=as_user("alice"))
    assert (busy.status_code, busy.json()) == (429, {"detail": "Admission limit reached"})
    report_receipt = f"/receipts/{accepted['receipt_id']}"
    assert client.get(report_receipt, headers=as_user("alice")).json()["status"] == "queued"

    # 2. The worker collects the corpus, then reassembles V1.
    assert drain(settings) == 2
    receipt = client.get(report_receipt, headers=as_user("alice")).json()
    assert receipt["status"] == "succeeded", receipt["failure_reason"]
    machine = receipt["machine_version"]
    assert machine["fixture"] is True
    assert {urlsplit(page["source_url"]).hostname for page in machine["pages"]} == {
        "checkpoint.example"
    }
    path = f"/investigations/{accepted['investigation_id']}"
    me = client.get("/me", headers=as_user("manager")).json()
    assert [(c["collection_id"], c["work"]) for c in me["collections"]] == [
        (COLLECTION, "synthetic")
    ]
    assert [item["work"] for item in me["investigations"]] == ["synthetic"]
    v1 = client.get(path, headers=as_user("manager")).json()["current_version"]
    requests = client.get(path + "/evidence-requests", headers=as_user("manager")).json()
    assert requests["state"] == "available"
    target = next(
        item
        for item in requests["requests"]
        if item["kind"] == "insufficient_independent_corroboration"
    )
    assert target["gap"]["state"] == "open"

    # 3. An invitation bound to that request, and the contribution it allows.
    invitation = client.post(
        path + "/invitations",
        json={
            "invitation_id": str(uuid4()),
            "recipient_principal_id": str(rehearsal.people["contributor"]),
            "evidence_request_id": target["request_id"],
        },
        headers=as_user("manager"),
    )
    assert invitation.status_code == 201, invitation.text
    contributor = {**as_user("contributor"), "Civiscope-Invitation": invitation.json()["token"]}
    body = {
        "submitted_url": EXTRA_PAGE,
        "idempotency_key": "rehearsal-contribution-01",
        "evidence_request_id": target["request_id"],
    }
    # Only a page of the fixture corpus: not GOV.UK, not the out-of-policy draft, not the feed.
    for url in (GOVUK_PAGE, DRAFT, FEED):
        refused = client.post(
            path + "/contributions",
            json={**body, "submitted_url": url, "idempotency_key": uuid4().hex},
            headers=contributor,
        )
        assert refused.status_code == 422, (url, refused.text)
    contribution = client.post(path + "/contributions", json=body, headers=contributor)
    assert contribution.status_code == 202, contribution.text
    again = client.post(path + "/contributions", json=body, headers=contributor)
    assert again.json() == contribution.json()
    contribution_receipt = f"/receipts/{contribution.json()['receipt_id']}"
    waiting = client.get(contribution_receipt, headers=as_user("contributor")).json()
    assert (waiting["status"], waiting["incorporation"]["state"]) == ("queued", "collecting")
    assert waiting["incorporation"]["addresses_request"] is True

    # 4. The contribution's page arrives in V2, and its receipt says so.
    assert drain(settings) == 2
    done = client.get(contribution_receipt, headers=as_user("contributor")).json()
    assert (done["status"], done["incorporation"]["state"]) == ("succeeded", "included")
    assert [item["source_url"] for item in done["investigation"]["artifacts"]] == [EXTRA_PAGE]
    v2_state = client.get(path, headers=as_user("reviewer")).json()
    v2 = v2_state["current_version"]
    assert EXTRA_PAGE in {item["source_url"] for item in v2["version"]["artifacts"]}

    # 5. A reviewer correction, applied by the worker as V3.
    correction = client.post(
        path + "/corrections", json=correction_for(v2_state), headers=as_user("reviewer")
    )
    assert correction.status_code == 202, correction.text
    assert drain(settings) == 1
    v3_state = client.get(path, headers=as_user("reviewer")).json()
    assert v3_state["active_correction_ids"] == [correction.json()["correction"]["correction_id"]]
    assert v3_state["revision"] == v3_state["applied_revision"]
    assert not v3_state["update_pending"]

    # 6. Versions are kept as they were, and each receipt still points at its own run.
    versions = client.get(path + "/versions", headers=as_user("manager")).json()["items"]
    assert [item["sequence"] for item in versions] == [1, 2, 3]
    assert [item["version_record_id"] for item in versions] == [
        v1["version_record_id"],
        v2["version_record_id"],
        v3_state["current_version"]["version_record_id"],
    ]
    assert versions[0]["version"] == v1["version"]
    assert client.get(report_receipt, headers=as_user("alice")).json() == receipt
    with pytest.raises(psycopg.Error), connection(settings) as conn:
        conn.execute("UPDATE machine_versions SET version = version")

    # 7. Every job ran on the fixture connector and none failed.
    with connection(rehearsal.owner) as conn:
        jobs = conn.execute(
            "SELECT status, result->>'connector' AS connector FROM investigation_jobs"
        ).fetchall()
    assert [(job["status"], job["connector"]) for job in jobs] == [("succeeded", "fixture")] * 5
    actions = audit_actions(settings)
    for action in (
        "report.accepted",
        "invitation.issued",
        "contribution.accepted",
        "correction.accepted",
    ):
        assert actions.count(action) == 1, action

    # 8. The exporter refuses every version, as a GOV.UK record and as the fictional showcase.
    with connection(rehearsal.owner) as conn:
        for item in versions:
            for fictional in (False, True):
                with pytest.raises(PublicationRefusal):
                    export_catalog(
                        conn, approval_for(item["version_record_id"]), {}, fictional=fictional
                    )


def test_reports_start_only_from_the_corpus_seed(rehearsal):
    client = rehearsal.client
    for body in (
        report(EXTRA_PAGE),
        report(DRAFT),
        report("https://checkpoint.example/news/water-notice"),
        report(GOVUK_PAGE, collection="govuk-news"),
    ):
        refused = client.post("/reports", json=body, headers=as_user("alice"))
        assert (refused.status_code, refused.json()["detail"]) == OUTSIDE_PROFILE, body
    # A live deployment over the same database doesn't know the fixture collection.
    live = TestClient(create_app(rehearsal.settings_with(**LIVE)))
    refused = live.post("/reports", json=report(), headers=as_user("alice"))
    assert (refused.status_code, refused.json()["detail"]) == OUTSIDE_PROFILE
    with connection(rehearsal.owner) as conn:
        assert conn.execute("SELECT count(*) AS n FROM reports").fetchone()["n"] == 0


def test_a_live_worker_fails_a_fixture_job_without_fetching(rehearsal, monkeypatch):
    """A database that ran a fixture rehearsal and is later switched to a live profile: the
    fixture jobs left in the queue fail with the usual retries, and nothing is fetched."""
    accepted = rehearsal.client.post("/reports", json=report(), headers=as_user("alice")).json()

    def nothing_may_be_fetched(*args, **kwargs):
        raise AssertionError("a fixture job reached a connector")

    monkeypatch.setattr(sources, "public_boundary", nothing_may_be_fetched)
    monkeypatch.setattr(sources, "corpus_server", nothing_may_be_fetched)
    live = rehearsal.settings_with(**LIVE)
    for _ in range(MAX_ATTEMPTS):
        assert asyncio.run(worker.run_once(as_worker(live))) is True
        with connection(rehearsal.owner) as conn:
            # Skip the retry delay instead of sleeping through it.
            conn.execute("UPDATE investigation_jobs SET available_at = now()")
    # The failed collection still wakes the case's reassembly, which collects nothing itself.
    assert drain(live) == 1
    receipt = rehearsal.client.get(
        f"/receipts/{accepted['receipt_id']}", headers=as_user("alice")
    ).json()
    assert (receipt["status"], receipt["failure_reason"]) == ("failed", "collector_execution_error")
    with connection(rehearsal.owner) as conn:
        jobs = conn.execute(
            """SELECT kind, status, attempts, result->>'connector' AS connector,
                      jsonb_array_length(result->'artifacts') AS pages
               FROM investigation_jobs ORDER BY created_at"""
        ).fetchall()
    # An empty union is labelled fixture whatever the profile (reassembly.py), with no page.
    assert [dict(job) for job in jobs] == [
        {
            "kind": "contribution",
            "status": "failed",
            "attempts": MAX_ATTEMPTS,
            "connector": None,
            "pages": None,
        },
        {
            "kind": "reassemble",
            "status": "failed",
            "attempts": 1,
            "connector": "fixture",
            "pages": 0,
        },
    ]


def test_fixture_collection_refuses_tampered_requests_and_any_given_boundary():
    settings = hosted_settings(**FIXTURE)
    request = sources.REHEARSAL_FIXTURE.seed_request(str(uuid4()), str(uuid4()), SEED)
    larger = request.budget.model_copy(update={"max_page_fetches": 50})
    for tampered in (
        request.model_copy(update={"max_depth": 5}),
        request.model_copy(update={"budget": larger}),
        request.model_copy(update={"seed_url": EXTRA_PAGE}),
    ):
        with pytest.raises(ValueError, match="differs from its source profile"):
            asyncio.run(sources.collect_hosted(tampered, settings))
    with pytest.raises(ValueError, match="builds its own boundary"):
        asyncio.run(sources.collect_hosted(request, settings, boundary=public_boundary()))
    for overrides in (
        {"hosted_fixture_collection": False},
        {"hosted_release_stage": "release"},
        LIVE,
    ):
        with pytest.raises(ValueError, match="not enabled"):
            asyncio.run(sources.collect_hosted(request, settings.model_copy(update=overrides)))


@pytest.mark.parametrize(
    ("url", "seed", "page"),
    [
        (SEED, True, True),
        (EXTRA_PAGE, False, True),
        ("http://checkpoint.example/news/water-lab-method", False, True),
        (DRAFT, False, False),
        (FEED, False, False),
        ("https://checkpoint.example/news/water-notice", False, False),
        ("http://checkpoint.example/news/water-notice?page=2", False, False),
        ("http://rumour-board.example/threads/town-a-water", False, False),
        (GOVUK_PAGE, False, False),
    ],
)
def test_the_fixture_profile_accepts_only_its_own_corpus(url, seed, page):
    assert sources.REHEARSAL_FIXTURE.accepts_seed(url) is seed
    assert sources.REHEARSAL_FIXTURE.accepts_page(url) is page
    # The live profile never takes a fixture page either.
    assert sources.GOVUK_NEWS.accepts_page(url) is (url == GOVUK_PAGE)


def test_fixture_runs_are_kept_apart_from_local_and_real_work():
    profile = sources.REHEARSAL_FIXTURE
    local = load_corpus(INTERNAL_FAMILY).policy
    # Its own policy: a local checkpoint run is never taken for a hosted one, and back.
    assert profile.policy.ref != local.ref
    assert sources.profile_for_policy(local.ref) is None
    assert sources.profile_for_policy(profile.policy.ref) is profile
    assert profile.policy.allowed_origins == local.allowed_origins
    assert profile.approval is None
    assert (work_of(COLLECTION), work_of("govuk-news")) == ("synthetic", "real")
