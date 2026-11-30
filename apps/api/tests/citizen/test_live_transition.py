"""Switching an open platform from the citizen fixture to live govuk-news, and back, on the
database: the real API, worker, queue and storage. Only the collector at the bottom of
collect_hosted is replaced, by the pilot's offline sample run, so nothing touches the network;
the profile, trust and boundary checks above it are the real ones."""

import asyncio
from pathlib import Path

import pytest
from citizen_platform import register
from fastapi.testclient import TestClient
from pydantic import SecretStr
from test_hosted_api_integration import as_user, hosted_run_for
from test_open_live_profile import LIVE, approved_govuk  # noqa: F401 (fixture)

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import network
from civiscope_api.acquisition.govuk import GOVUK_PILOT_SEED
from civiscope_api.checkpoint_corpus import load_corpus
from civiscope_api.checkpoint_store import MAX_ATTEMPTS, connection
from civiscope_api.contracts import InvestigationRunResult
from civiscope_api.hosted import sources
from civiscope_api.hosted.sources import CITIZEN_FIXTURE, CITIZEN_FIXTURE_FAMILY, GOVUK_NEWS
from civiscope_api.main import create_app

FIXTURE_SEEDS = load_corpus(CITIZEN_FIXTURE_FAMILY).seed_urls
MONITORING = Path(__file__).resolve().parents[4] / "deploy/google-cloud/live-egress/live-jobs.sql"
# The query B1's release check runs on the VM (deployment-bf45a36/vm-release.sh): rows only
# format 2 can hold. The rollback image refuses to read them.
FORMAT_2_ROWS = """
SELECT count(*) AS rows FROM investigation_jobs
WHERE result ? 'document_metadata'
   OR jsonb_path_exists(result, '$.acquisitions[*] ? (@.fetch_status == "access_check"
                                       || @.extraction_status == "partial")')"""
# govuk-news carries the test-only approval in every test here (test_open_live_profile.py).
pytestmark = pytest.mark.usefixtures("approved_govuk")
# The worker's own receipt key: it signs nothing, so it never needs the API's.
WORKER_ONLY_KEY = "synthetic-worker-only-key-not-a-secret-0001"
REFUSED_SEEDS = (
    "https://www.gov.uk/guidance/flood-alerts",
    "http://www.gov.uk/government/news/plain-http",
    "https://example.org/government/news/elsewhere",
)


def create(client, subject: str, collection: str, url: str, key: str):
    return client.post(
        "/investigations",
        headers=as_user(subject),
        json={
            "collection_id": collection,
            "submitted_url": url,
            "title": f"Transition check {key}",
            "idempotency_key": key,
        },
    )


def contribute(client, subject: str, case_id, url: str, key: str):
    return client.post(
        f"/investigations/{case_id}/contributions",
        headers=as_user(subject),
        json={"submitted_url": url, "idempotency_key": key},
    )


def work_off(settings, *case_ids) -> int:
    """Run the worker until these cases have nothing queued, skipping retry delays. The demo's
    own job stays queued: no hosted profile claims it. Returns the jobs taken."""
    taken = 0
    for _ in range(10 * MAX_ATTEMPTS):
        if asyncio.run(worker.run_once(settings)):
            taken += 1
            continue
        with connection(settings) as conn:
            waiting = conn.execute(
                """SELECT count(*) AS n FROM investigation_jobs
                   WHERE status = 'queued' AND investigation_id = ANY(%s::uuid[])""",
                (list(case_ids),),
            ).fetchone()["n"]
            if not waiting:
                return taken
            conn.execute("UPDATE investigation_jobs SET available_at = now()")
    raise AssertionError("the queue never emptied")


def jobs_of(settings, case_id) -> list[dict]:
    with connection(settings) as conn:
        return [
            dict(row)
            for row in conn.execute(
                """SELECT kind, status, attempts, result->>'connector' AS connector,
                          result->'acquisitions' AS acquisitions
                   FROM investigation_jobs WHERE investigation_id = %s
                   ORDER BY created_at, kind""",
                (case_id,),
            ).fetchall()
        ]


def format_2_rows(settings) -> int:
    with connection(settings) as conn:
        return conn.execute(FORMAT_2_ROWS).fetchone()["rows"]


def monitoring_blocks(settings) -> dict[str, list[tuple]]:
    """live-jobs.sql as B1 runs it: read-only, one block per query."""
    blocks: dict[str, list[tuple]] = {}
    with connection(settings) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        for statement in MONITORING.read_text().split(";\n"):
            if (
                not statement.strip()
                or statement.strip().startswith("--")
                and "SELECT" not in statement
            ):
                continue
            for row in conn.execute(statement).fetchall():
                values = tuple(row.values())
                blocks.setdefault(values[0], []).append(values[1:])
    return blocks


async def no_lookup(host: str, _port: int) -> list[str]:
    raise AssertionError(f"{host} was resolved during an offline test")


def offline(monkeypatch) -> dict[str, list]:
    """From here on, what reaches the bottom of collect_hosted is recorded. A live collection
    gets the sample run, with one page cut short (a state only format 2 stores as such)."""
    reached: dict[str, list] = {"collect": [], "public_boundary": [], "corpus_server": []}

    async def offline_collect(request, *, sources, boundary):
        assert boundary.kind.value == "public"
        reached["collect"].append(request.source_policy.policy_id)
        sample = hosted_run_for(request).model_dump(mode="json")
        sample["acquisitions"][-1].update(
            extraction_status="partial",
            failure={"stage": "extraction", "message": "synthetic: page cut short"},
        )
        return InvestigationRunResult.model_validate(sample)

    def recorded_boundary():
        reached["public_boundary"].append(True)
        return network.public_boundary(no_lookup)

    def recorded_corpus(*_args, **_kwargs):
        reached["corpus_server"].append(True)
        raise AssertionError("a fixture corpus was served")

    monkeypatch.setattr(sources, "collect", offline_collect)
    monkeypatch.setattr(sources, "public_boundary", recorded_boundary)
    monkeypatch.setattr(sources, "corpus_server", recorded_corpus)
    return reached


@pytest.mark.integration
def test_switching_to_live_keeps_fixture_work_readable_and_closed(
    open_platform, firebase, monkeypatch
):
    # A new account starts one investigation a day, so each case has its own citizen.
    for subject in ("alice", "bob", "carol", "dan"):
        register(open_platform.settings, subject)
    fixture = TestClient(create_app(open_platform.settings))

    # Before the switch: one fixture case collected for real over loopback, one left queued.
    done = create(fixture, "alice", CITIZEN_FIXTURE.name, FIXTURE_SEEDS[0], "fixture_done")
    assert done.status_code == 202, done.text
    done_id = done.json()["investigation_id"]
    assert work_off(open_platform.settings, done_id) >= 1
    before = fixture.get(f"/investigations/{done_id}", headers=as_user("bob"))
    assert before.status_code == 200
    queued = create(fixture, "bob", CITIZEN_FIXTURE.name, FIXTURE_SEEDS[1], "fixture_queued")
    assert queued.status_code == 202, queued.text
    queued_id = queued.json()["investigation_id"]

    # The switch: a new API and worker with the live settings, on the same database.
    reached = offline(monkeypatch)
    live = open_platform.settings.model_copy(update=LIVE)
    client = TestClient(create_app(live))
    me = client.get("/me", headers=as_user("alice")).json()
    assert [c["collection_id"] for c in me["collections"]] == [GOVUK_NEWS.name]
    assert me["stage"] == "release"

    # Fixture work stays readable, and takes nothing new.
    after = client.get(f"/investigations/{done_id}", headers=as_user("bob"))
    assert after.status_code == 200
    assert after.json()["investigation_id"] == before.json()["investigation_id"]
    assert create(client, "dan", CITIZEN_FIXTURE.name, FIXTURE_SEEDS[2], "f2").status_code == 422
    assert contribute(client, "dan", done_id, FIXTURE_SEEDS[0], "c1").status_code == 422

    # Live work takes the profile's own pages only.
    for url in REFUSED_SEEDS:
        assert create(client, "dan", GOVUK_NEWS.name, url, "refused").status_code == 422
    started = create(client, "carol", GOVUK_NEWS.name, GOVUK_PILOT_SEED, "live_case")
    assert started.status_code == 202, started.text
    live_id = started.json()["investigation_id"]

    # The live worker drains both: the queued fixture job fails without anything served or
    # fetched, the live one is collected and stored in format 1. It runs with its own receipt
    # key, and signing anything would fail its job.
    def no_signing(*_args):
        raise AssertionError("the worker signed a receipt")

    worker_settings = live.model_copy(update={"receipt_signing_key": SecretStr(WORKER_ONLY_KEY)})
    with monkeypatch.context() as patched:
        patched.setattr(checkpoint_store, "receipt_token", no_signing)
        work_off(worker_settings, queued_id, live_id)
    assert reached == {
        "collect": [GOVUK_NEWS.policy.policy_id],
        "public_boundary": [True],
        "corpus_server": [],
    }
    fixture_jobs = jobs_of(live, queued_id)
    assert [(j["kind"], j["status"], j["attempts"]) for j in fixture_jobs][0] == (
        "contribution",
        "failed",
        MAX_ATTEMPTS,
    )
    live_jobs = jobs_of(live, live_id)
    assert [(j["kind"], j["status"]) for j in live_jobs] == [
        ("contribution", "succeeded"),
        ("reassemble", "succeeded"),
    ]
    collected = next(j for j in live_jobs if j["kind"] == "contribution")
    assert [a["extraction_status"] for a in collected["acquisitions"]] == ["extracted"] * 2
    assert format_2_rows(live) == 0
    assert client.get(f"/investigations/{live_id}", headers=as_user("dan")).status_code == 200
    # What B1's monitoring sees: two pages, both from www.gov.uk, nothing in format 2.
    blocks = monitoring_blocks(live)
    assert blocks["hosts"] == [("www.gov.uk", 2)]
    assert blocks["format_2_rows"] == [(0,)]
    assert ("govuk-news-hosted", "contribution", "succeeded") in [
        row[:3] for row in blocks["last_hour"]
    ]
    # Receipts issued by the API under its key read as before.
    receipt = client.get(f"/receipts/{started.json()['receipt_id']}", headers=as_user("carol"))
    assert receipt.status_code == 200, receipt.text


@pytest.mark.integration
def test_rolling_back_to_the_fixture_keeps_live_work_readable_and_closed(
    open_platform, firebase, monkeypatch
):
    for subject in ("alice", "bob", "carol"):
        register(open_platform.settings, subject)
    reached = offline(monkeypatch)
    live = open_platform.settings.model_copy(update=LIVE)
    client = TestClient(create_app(live))
    collected = create(client, "alice", GOVUK_NEWS.name, GOVUK_PILOT_SEED, "live_done")
    assert collected.status_code == 202, collected.text
    collected_id = collected.json()["investigation_id"]
    work_off(live, collected_id)
    before = client.get(f"/investigations/{collected_id}", headers=as_user("bob"))
    assert before.status_code == 200
    second_seed = GOVUK_PILOT_SEED.replace("/speeches/", "/news/")
    queued = create(client, "bob", GOVUK_NEWS.name, second_seed, "live_queued")
    assert queued.status_code == 202, queued.text
    queued_id = queued.json()["investigation_id"]
    reached["collect"].clear()
    reached["public_boundary"].clear()

    # Roll back: the API and worker on the fixture settings again, same database.
    rolled_back = TestClient(create_app(open_platform.settings))
    after = rolled_back.get(f"/investigations/{collected_id}", headers=as_user("carol"))
    assert after.status_code == 200
    assert after.json()["investigation_id"] == before.json()["investigation_id"]
    assert contribute(rolled_back, "carol", collected_id, second_seed, "c1").status_code == 422
    assert create(rolled_back, "carol", GOVUK_NEWS.name, second_seed, "again").status_code == 422

    # The queued live job fails on the fixture worker without a boundary being built.
    work_off(open_platform.settings, queued_id)
    assert reached == {"collect": [], "public_boundary": [], "corpus_server": []}
    assert [(j["kind"], j["status"], j["attempts"]) for j in jobs_of(live, queued_id)][0] == (
        "contribution",
        "failed",
        MAX_ATTEMPTS,
    )
    assert format_2_rows(live) == 0
