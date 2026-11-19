"""Investigations, contributions and version records (issue #38) against a real PostgreSQL."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from retrieval_doubles import FirstPassages, NeverReturns
from test_checkpoint import submission
from test_checkpoint_integration import receipt_of

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus
from civiscope_api.contracts import AcquisitionRequest, ReportSubmission
from civiscope_api.investigation import NoRetrieval, assemble_investigation
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration

ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def test_the_migration_backfills_existing_reports(database):
    client = TestClient(create_app(database))
    done, pending = (client.post("/reports", json=submission()).json() for _ in range(2))
    try:
        assert asyncio.run(worker.run_once(database)) is True  # oldest job first: "done"
    finally:
        worker._ANALYSIS.stop()
    version = receipt_of(client, done)["investigation"]

    # Drop the new tables, then recreate them over existing data: the backfill runs.
    command.downgrade(ALEMBIC, "0004_content_version_ids")
    command.upgrade(ALEMBIC, "head")

    with checkpoint_store.connection(database) as conn:
        rows = {
            str(row["receipt_id"]): row
            for row in conn.execute("""
                SELECT r.id AS receipt_id, i.*, j.id AS job_id, j.request,
                       j.investigation_id AS job_investigation, j.contribution_id, j.kind,
                       c.id AS contribution, c.attribution_kind
                FROM receipts r
                JOIN investigation_jobs j ON j.id = r.job_id
                JOIN investigations i ON i.id = r.report_id
                JOIN contributions c ON c.report_id = r.report_id
            """).fetchall()
        }
        records = conn.execute("SELECT * FROM machine_versions").fetchall()

    assert len(rows) == 2
    for row in rows.values():
        # Bound to what the server built for the job, linked both ways.
        assert row["seed_url"] == row["request"]["seed_url"]
        assert row["source_policy_id"] == row["request"]["source_policy"]["policy_id"]
        assert row["source_policy_version"] == row["request"]["source_policy"]["version"]
        assert row["job_investigation"] == row["id"]
        assert row["contribution_id"] == row["contribution"]
        assert (row["kind"], row["attribution_kind"]) == ("contribution", "anonymous")

    finished = rows[done["receipt_id"]]
    assert (finished["revision"], finished["applied_revision"]) == (2, 2)
    assert finished["applied_job_id"] == finished["job_id"]
    [record] = records
    assert finished["current_version_record_id"] == record["version_record_id"]
    assert (record["sequence"], record["job_id"], record["input_revision"]) == (
        1,
        finished["job_id"],
        1,
    )
    assert record["previous_version_record_id"] is None
    assert record["id_scheme"] == "mv-content-1"
    assert record["machine_version_id"] == version["machine_version_id"]
    assert record["version"] == version

    queued = rows[pending["receipt_id"]]
    assert (queued["revision"], queued["applied_revision"]) == (1, 0)
    assert queued["current_version_record_id"] is None
    assert queued["applied_job_id"] is None

    # Receipts are untouched, and the pending job still runs normally.
    assert receipt_of(client, done)["investigation"] == version
    try:
        assert asyncio.run(worker.run_once(database)) is True
    finally:
        worker._ANALYSIS.stop()
    assert receipt_of(client, pending)["investigation"] is not None


def test_a_report_creates_one_bound_investigation(database):
    client = TestClient(create_app(database))
    payload = submission()
    # Two concurrent retries of one report: one investigation, one contribution, one job.
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post("/reports", json=payload), range(2)))
    assert [response.status_code for response in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()

    with checkpoint_store.connection(database) as conn:
        [investigation] = conn.execute("SELECT * FROM investigations").fetchall()
        [contribution] = conn.execute("SELECT * FROM contributions").fetchall()
        [job] = conn.execute("SELECT * FROM investigation_jobs").fetchall()

    # Same ID as the report, bound to what the server built for the job.
    assert investigation["id"] == job["report_id"] == contribution["report_id"]
    assert investigation["collection_id"] == payload["collection_id"]
    assert investigation["seed_url"] == job["request"]["seed_url"]
    assert investigation["source_policy_id"] == job["request"]["source_policy"]["policy_id"]
    assert investigation["source_policy_version"] == job["request"]["source_policy"]["version"]
    # Accepted, nothing published or applied yet.
    assert (investigation["revision"], investigation["applied_revision"]) == (1, 0)
    assert investigation["current_version_record_id"] is None
    assert investigation["applied_job_id"] is None
    assert contribution["investigation_id"] == investigation["id"]
    assert contribution["attribution_kind"] == "anonymous"
    assert (job["investigation_id"], job["contribution_id"], job["kind"]) == (
        investigation["id"],
        contribution["id"],
        "contribution",
    )


def test_intake_writes_nothing_until_its_caller_commits(database):
    # A caller (such as a bootstrap) can run intake inside its own transaction.
    report = ReportSubmission.model_validate(submission())
    key = database.receipt_signing_key.get_secret_value()
    with checkpoint_store.connection(database) as conn:
        checkpoint_store.intake(conn, report, key)
        assert conn.execute("SELECT count(*) AS n FROM investigations").fetchone()["n"] == 1
        conn.rollback()
    with checkpoint_store.connection(database) as conn:
        for table in ("reports", "investigations", "contributions", "investigation_jobs"):
            assert conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"] == 0


# --- Publishing version records (A4) ---------------------------------------------------------
# FirstPassages and NoRetrieval give different relationships, so different content (hashes).


def add_contribution(database, investigation_id) -> None:
    """TEST-ONLY stand-in for 38b/38c: one more report, contribution and job on an investigation.

    Accepting a contribution increments the investigation's revision, as the contract requires.
    """
    report = ReportSubmission.model_validate(submission())
    report_id, contribution_id, job_id = uuid4(), uuid4(), uuid4()
    with checkpoint_store.connection(database) as conn:
        seed = conn.execute(
            "SELECT seed_url FROM investigations WHERE id = %s FOR UPDATE", (investigation_id,)
        ).fetchone()["seed_url"]
        conn.execute(
            """INSERT INTO reports
               (id, collection_id, idempotency_key, payload_fingerprint, submission)
               VALUES (%s, %s, %s, %s, %s)""",
            (
                report_id,
                report.collection_id,
                report.idempotency_key,
                report.payload_fingerprint(),
                Jsonb(report.model_dump(mode="json")),
            ),
        )
        conn.execute(
            "INSERT INTO contributions (id, investigation_id, report_id) VALUES (%s, %s, %s)",
            (contribution_id, investigation_id, report_id),
        )
        request = acquisition_request(str(job_id), str(investigation_id), seed)
        conn.execute(
            """INSERT INTO investigation_jobs
               (id, report_id, request, investigation_id, contribution_id, kind)
               VALUES (%s, %s, %s, %s, %s, 'contribution')""",
            (
                job_id,
                report_id,
                Jsonb(request.model_dump(mode="json")),
                investigation_id,
                contribution_id,
            ),
        )
        conn.execute(
            "UPDATE investigations SET revision = revision + 1 WHERE id = %s", (investigation_id,)
        )


def build(database, job, retrieval, *, compare=True):
    """Collect and analyse a claimed job in this process, as the worker would."""
    request = AcquisitionRequest.model_validate(job["request"])
    result = asyncio.run(collect_corpus(request, "test"))
    previous = checkpoint_store.previous_version(database, job) if compare else None
    return result, assemble_investigation(result, analyze(result, retrieval), previous=previous)


def history(database, investigation_id):
    with checkpoint_store.connection(database) as conn:
        investigation = conn.execute(
            "SELECT * FROM investigations WHERE id = %s", (investigation_id,)
        ).fetchone()
        records = conn.execute(
            "SELECT * FROM machine_versions WHERE investigation_id = %s ORDER BY sequence",
            (investigation_id,),
        ).fetchall()
    return investigation, records


def job_row(database, job):
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            "SELECT * FROM investigation_jobs WHERE id = %s", (job["id"],)
        ).fetchone()


def first_version(database):
    """Post a report and publish its first version."""
    TestClient(create_app(database)).post("/reports", json=submission())
    job = checkpoint_store.claim(database)
    assert checkpoint_store.previous_version(database, job) is None
    result, version = build(database, job, FirstPassages())
    assert checkpoint_store.finish(database, job, result, version) is True
    return job, version


def test_the_first_version_becomes_record_one(database):
    job, version = first_version(database)
    investigation, [record] = history(database, job["investigation_id"])
    assert (record["sequence"], record["job_id"], record["input_revision"]) == (1, job["id"], 1)
    assert record["previous_version_record_id"] is None
    assert record["machine_version_id"] == version.machine_version_id
    assert record["id_scheme"] == "mv-content-1"
    assert investigation["current_version_record_id"] == record["version_record_id"]
    # Revision 1 (report accepted) + 1 (version published), all applied.
    assert (investigation["revision"], investigation["applied_revision"]) == (2, 2)
    assert investigation["applied_job_id"] == job["id"]


def test_an_unchanged_rerun_adds_no_record(database):
    first, v1 = first_version(database)
    add_contribution(database, first["investigation_id"])  # revision 3
    job = checkpoint_store.claim(database)
    assert checkpoint_store.previous_version(database, job) == v1
    result, version = build(database, job, FirstPassages())
    assert version.changes.is_empty
    assert checkpoint_store.finish(database, job, result, version) is True

    investigation, records = history(database, job["investigation_id"])
    assert len(records) == 1
    assert (investigation["revision"], investigation["applied_revision"]) == (3, 3)
    assert investigation["applied_job_id"] == job["id"]  # applied, even without a new record


def test_changed_content_adds_record_two_with_its_diff(database):
    first, v1 = first_version(database)
    add_contribution(database, first["investigation_id"])  # revision 3
    job = checkpoint_store.claim(database)
    result, version = build(database, job, NoRetrieval())
    assert not version.changes.is_empty
    assert checkpoint_store.finish(database, job, result, version) is True

    investigation, [one, two] = history(database, job["investigation_id"])
    assert (two["sequence"], two["job_id"], two["input_revision"]) == (2, job["id"], 3)
    assert two["previous_version_record_id"] == one["version_record_id"]
    assert two["previous_machine_version_id"] == v1.machine_version_id
    assert two["version"]["changes"]["previous_version_id"] == v1.machine_version_id
    assert investigation["current_version_record_id"] == two["version_record_id"]
    assert (investigation["revision"], investigation["applied_revision"]) == (4, 4)


def test_a_worker_that_saw_an_older_version_is_requeued_and_retries(database):
    first, v1 = first_version(database)
    add_contribution(database, first["investigation_id"])
    add_contribution(database, first["investigation_id"])  # revision 4
    slow, fast = checkpoint_store.claim(database), checkpoint_store.claim(database)
    slow_result, slow_version = build(database, slow, FirstPassages())
    result, version = build(database, fast, NoRetrieval())
    assert checkpoint_store.finish(database, fast, result, version) is True  # record 2

    # slow was built against record 1: nothing saved, queued again, attempt given back.
    assert checkpoint_store.finish(database, slow, slow_result, slow_version) is False
    row = job_row(database, slow)
    assert (row["status"], row["attempts"], row["lease_token"]) == ("queued", 0, None)
    assert row["result"] is None and row["investigation"] is None
    assert len(history(database, slow["investigation_id"])[1]) == 2

    # The retry starts from record 2. Its content equals record 1's: A -> B -> A, 3 records.
    retry = checkpoint_store.claim(database)
    assert (retry["id"], retry["attempts"]) == (slow["id"], 1)
    result, version = build(database, retry, FirstPassages())
    assert checkpoint_store.finish(database, retry, result, version) is True
    _, [one, two, three] = history(database, slow["investigation_id"])
    assert three["machine_version_id"] == one["machine_version_id"] == v1.machine_version_id
    assert three["previous_version_record_id"] == two["version_record_id"]


def test_a_contribution_accepted_after_the_claim_requeues_the_job(database):
    first, _ = first_version(database)
    add_contribution(database, first["investigation_id"])
    job = checkpoint_store.claim(database)
    add_contribution(database, first["investigation_id"])  # revision 4, after the claim
    result, version = build(database, job, NoRetrieval())
    assert checkpoint_store.finish(database, job, result, version) is False
    assert job_row(database, job)["status"] == "queued"
    investigation, records = history(database, job["investigation_id"])
    assert len(records) == 1
    assert (investigation["revision"], investigation["applied_revision"]) == (4, 2)


def test_a_version_not_compared_with_the_current_one_is_refused(database):
    first, _ = first_version(database)
    add_contribution(database, first["investigation_id"])
    job = checkpoint_store.claim(database)
    result, version = build(database, job, NoRetrieval(), compare=False)
    with pytest.raises(ValueError, match="not compared"):
        checkpoint_store.finish(database, job, result, version)
    assert job_row(database, job)["result"] is None
    assert len(history(database, job["investigation_id"])[1]) == 1


def test_publication_is_all_or_nothing(database, monkeypatch):
    TestClient(create_app(database)).post("/reports", json=submission())
    job = checkpoint_store.claim(database)
    result, version = build(database, job, FirstPassages())
    publish = checkpoint_store._publish

    def fail_after_the_last_write(*args):
        publish(*args)
        raise RuntimeError("failure after the pointer moved")

    monkeypatch.setattr(checkpoint_store, "_publish", fail_after_the_last_write)
    with pytest.raises(RuntimeError):
        checkpoint_store.finish(database, job, result, version)
    investigation, records = history(database, job["investigation_id"])
    assert records == []
    assert investigation["current_version_record_id"] is None
    assert (investigation["revision"], investigation["applied_revision"]) == (1, 0)
    row = job_row(database, job)
    assert (row["status"], row["result"]) == ("running", None)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE machine_versions SET input_revision = 9",
        "DELETE FROM machine_versions",
        # A plain TRUNCATE already fails on the foreign keys; CASCADE reaches the triggers.
        "TRUNCATE machine_versions CASCADE",
        "UPDATE contributions SET created_at = now()",
        "DELETE FROM contributions",
        "TRUNCATE contributions CASCADE",
        "TRUNCATE investigations CASCADE",
    ],
)
def test_history_cannot_be_rewritten(database, statement):
    first_version(database)
    with (
        pytest.raises(psycopg.errors.RaiseException, match="append-only"),
        checkpoint_store.connection(database) as conn,
    ):
        conn.execute(statement)


def test_a_job_cannot_be_claimed_against_another_investigations_version(database):
    first_version(database)
    other, _ = first_version(database)
    with checkpoint_store.connection(database) as conn:
        foreign = conn.execute(
            "SELECT version_record_id FROM machine_versions WHERE investigation_id = %s",
            (other["investigation_id"],),
        ).fetchone()["version_record_id"]
    with (
        pytest.raises(psycopg.errors.ForeignKeyViolation, match="parent_version"),
        checkpoint_store.connection(database) as conn,
    ):
        conn.execute(
            "UPDATE investigation_jobs SET parent_version_record_id = %s WHERE id <> %s",
            (foreign, other["id"]),
        )


# --- Lock order and the applied fence (38a review fixes) ---------------------------------------


def test_a_stale_job_cannot_replace_the_applied_job_after_an_unchanged_finish(database):
    first, _ = first_version(database)
    add_contribution(database, first["investigation_id"])
    add_contribution(database, first["investigation_id"])  # revision 4
    unchanged, stale = checkpoint_store.claim(database), checkpoint_store.claim(database)
    result, version = build(database, unchanged, FirstPassages())  # same content as V1
    assert checkpoint_store.finish(database, unchanged, result, version) is True
    investigation, _ = history(database, first["investigation_id"])
    assert investigation["applied_job_id"] == unchanged["id"]

    # Revision and pointer did not move, but the applied job did: the stale job is re-queued.
    result, version = build(database, stale, NoRetrieval())
    assert checkpoint_store.finish(database, stale, result, version) is False
    assert (job_row(database, stale)["status"], job_row(database, stale)["attempts"]) == (
        "queued",
        0,
    )
    investigation, records = history(database, first["investigation_id"])
    assert len(records) == 1
    assert investigation["applied_job_id"] == unchanged["id"]

    # Its retry is computed against the new state and may then publish.
    retry = checkpoint_store.claim(database)
    assert retry["snapshot_applied_job_id"] == unchanged["id"]
    result, version = build(database, retry, NoRetrieval())
    assert checkpoint_store.finish(database, retry, result, version) is True
    investigation, [_, two] = history(database, first["investigation_id"])
    assert investigation["applied_job_id"] == two["job_id"] == stale["id"]


def claim_without_waiting(database):
    """claim() in another thread, so a claim that waited on a lock fails the test, not hangs."""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(checkpoint_store.claim, database).result(timeout=10)
    finally:
        pool.shutdown(wait=False)  # don't join a blocked claim while the test holds the lock


def test_claim_locks_the_investigation_first_and_skips_a_busy_one(database):
    client = TestClient(create_app(database))
    busy, free = (client.post("/reports", json=submission()).json() for _ in range(2))
    with checkpoint_store.connection(database) as conn:
        jobs = {
            str(row["receipt_id"]): row
            for row in conn.execute(
                """SELECT r.id AS receipt_id, j.id, j.investigation_id
                   FROM receipts r JOIN investigation_jobs j ON j.id = r.job_id"""
            )
        }
    busy_job, free_job = jobs[busy["receipt_id"]], jobs[free["receipt_id"]]
    with checkpoint_store.connection(database) as holder:  # e.g. an intake or finish in progress
        holder.execute(
            "SELECT 1 FROM investigations WHERE id = %s FOR UPDATE",
            (busy_job["investigation_id"],),
        )
        assert claim_without_waiting(database)["id"] == free_job["id"]
        assert claim_without_waiting(database) is None  # skipped, not waited for
    assert claim_without_waiting(database)["id"] == busy_job["id"]


def test_expired_lease_recovery_also_locks_the_investigation_first(database):
    TestClient(create_app(database)).post("/reports", json=submission())
    job = checkpoint_store.claim(database)
    with checkpoint_store.connection(database) as conn:
        conn.execute(
            """UPDATE investigation_jobs SET attempts = 3,
               lease_until = now() - interval '1 second' WHERE id = %s""",
            (job["id"],),
        )
    with checkpoint_store.connection(database) as holder:
        holder.execute(
            "SELECT 1 FROM investigations WHERE id = %s FOR UPDATE", (job["investigation_id"],)
        )
        assert claim_without_waiting(database) is None
        assert job_row(database, job)["status"] == "running"  # left for a later claim
    assert claim_without_waiting(database) is None
    row = job_row(database, job)
    assert (row["status"], row["failure_reason"]) == ("failed", "worker_lease_expired")


def test_the_bootstrap_attribution_is_written_at_intake(database):
    report = ReportSubmission.model_validate(submission())
    key = database.receipt_signing_key.get_secret_value()
    reporter, operator = uuid4(), uuid4()
    trusted = checkpoint_store.BootstrapAttribution(reporter, operator)
    with checkpoint_store.connection(database) as conn:
        accepted = checkpoint_store.intake(conn, report, key, attribution=trusted)
    with checkpoint_store.connection(database) as conn:
        [contribution] = conn.execute("SELECT * FROM contributions").fetchall()
    assert contribution["attribution_kind"] == "development_bootstrap"
    assert contribution["contributor_principal_id"] == reporter
    assert contribution["attributed_by_principal_id"] == operator
    assert contribution["attributed_at"] is not None

    # A retry returns the same receipt; it can't change who the report is attributed to.
    with checkpoint_store.connection(database) as conn:
        assert checkpoint_store.intake(conn, report, key, attribution=trusted) == accepted
        assert checkpoint_store.intake(conn, report, key) == accepted  # an HTTP retry
        other = checkpoint_store.BootstrapAttribution(uuid4(), operator)
        with pytest.raises(checkpoint_store.IdempotencyConflict):
            checkpoint_store.intake(conn, report, key, attribution=other)


# --- The worker compares with the current version (A5) ----------------------------------------


def run_worker(database, retrieval) -> None:
    try:
        assert asyncio.run(worker.run_once(database, retrieval)) is True
    finally:
        worker._ANALYSIS.stop()


def test_the_worker_publishes_v1_then_v2_with_its_diff_and_no_v3(database):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    run_worker(database, FirstPassages())
    investigation_id = receipt_of(client, accepted)["investigation"]["investigation_id"]

    add_contribution(database, investigation_id)
    run_worker(database, NoRetrieval())  # different suggestions: V2
    add_contribution(database, investigation_id)
    run_worker(database, NoRetrieval())  # same content again: no V3

    investigation, [v1, v2] = history(database, investigation_id)
    changes = v2["version"]["changes"]
    assert changes["previous_version_id"] == v1["machine_version_id"]
    assert changes["removed_relationships"]  # the suggestions NoRetrieval does not make
    assert investigation["current_version_record_id"] == v2["version_record_id"]
    assert investigation["revision"] == investigation["applied_revision"] == 5
    # The first receipt still shows its own run's version, not the investigation's latest.
    assert receipt_of(client, accepted)["investigation"] == v1["version"]


def test_a_fallback_version_also_lists_what_changed(database, monkeypatch):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    run_worker(database, FirstPassages())
    investigation_id = receipt_of(client, accepted)["investigation"]["investigation_id"]
    add_contribution(database, investigation_id)
    monkeypatch.setattr(worker, "ANALYSIS_TIMEOUT_SECONDS", 0.5)
    run_worker(database, NeverReturns())  # retrieval times out: observed-only fallback

    _, [v1, v2] = history(database, investigation_id)
    assert v2["version"]["changes"]["previous_version_id"] == v1["machine_version_id"]
    assert worker.RETRIEVAL_TIMEOUT_LIMITATION in v2["version"]["analysis_limitations"]
