"""Investigations, contributions and version records (issue #38, part 1) against PostgreSQL.

Migration 0005, its backfill, intake, history protection, lock order and bootstrap attribution.
Publication of versions by reassembly (part 2) is in test_investigation_reassembly_integration.py.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from investigation_steps import first_version, job_row
from test_checkpoint import submission
from test_checkpoint_integration import receipt_of

from civiscope_api import checkpoint_store, worker
from civiscope_api.contracts import ReportSubmission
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
    # Two concurrent retries of one report: one investigation and one contribution.
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post("/reports", json=payload), range(2)))
    assert [response.status_code for response in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()

    with checkpoint_store.connection(database) as conn:
        [investigation] = conn.execute("SELECT * FROM investigations").fetchall()
        [contribution] = conn.execute("SELECT * FROM contributions").fetchall()
        [job] = conn.execute(
            "SELECT * FROM investigation_jobs WHERE kind = 'contribution'"
        ).fetchall()
        [assembly] = conn.execute(
            "SELECT * FROM investigation_jobs WHERE kind = 'reassemble'"
        ).fetchall()
        assert assembly["investigation_id"] == investigation["id"]
        assert assembly["status"] == "queued"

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


# --- History protection ----------------------------------------------------------------------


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
    mine, _ = first_version(database)
    other, _ = first_version(database)
    with checkpoint_store.connection(database) as conn:
        foreign = conn.execute(
            "SELECT version_record_id FROM machine_versions WHERE investigation_id = %s",
            (other,),
        ).fetchone()["version_record_id"]
    with (
        pytest.raises(psycopg.errors.ForeignKeyViolation, match="parent_version"),
        checkpoint_store.connection(database) as conn,
    ):
        conn.execute(
            """INSERT INTO investigation_jobs (id, request, investigation_id, kind,
                   parent_version_record_id)
               SELECT gen_random_uuid(), request, investigation_id, 'reassemble', %s
               FROM investigation_jobs WHERE investigation_id = %s LIMIT 1""",
            (foreign, mine),
        )


# --- Lock order (38a audit fixes) -------------------------------------------------------------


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
    # Recovered: failed for good, which wakes the investigation's reassembly (claimed next).
    assert claim_without_waiting(database)["kind"] == "reassemble"
    row = job_row(database, job)
    assert (row["status"], row["failure_reason"]) == ("failed", "worker_lease_expired")


# --- Bootstrap attribution (38a audit fix) -----------------------------------------------------


def test_the_bootstrap_attribution_is_written_at_intake(database):
    report = ReportSubmission.model_validate(submission())
    key = database.receipt_signing_key.get_secret_value()
    reporter, operator = uuid4(), uuid4()
    trusted = checkpoint_store.BootstrapAttribution(reporter, operator)
    with checkpoint_store.connection(database) as conn:
        conn.cursor().executemany(
            "INSERT INTO principals (id, kind, credential_digest) VALUES (%s, 'human', %s)",
            [(principal, str(principal)) for principal in (reporter, operator)],
        )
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
