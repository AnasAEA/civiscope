"""Opt-in real Postgres tests, also required by make smoke and the smoke CI job."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from retrieval_doubles import FirstPassages, NeverReturns
from test_checkpoint import submission

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_corpus import collect_corpus
from civiscope_api.contracts import (
    AcquisitionRequest,
    ArtifactVersion,
    InferredRelationship,
    InvestigationRunResult,
    MachineInvestigationVersion,
)
from civiscope_api.investigation import (
    NoRetrieval,
    analyze_evidence,
    assemble_investigation,
    investigate,
)
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration


def test_post_worker_receipt_real_stack(database):
    client = TestClient(create_app(database))
    payload = submission()
    # Concurrent retries must produce exactly one report/job/receipt and the same credential.
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post("/reports", json=payload), range(2)))
    assert [response.status_code for response in responses] == [202, 202]
    assert responses[0].json() == responses[1].json()
    accepted = responses[0].json()
    url = f"/receipts/{accepted['receipt_id']}"
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer wrong"}).status_code == 404
    assert client.get(url, headers=auth).json()["status"] == "queued"
    assert (
        client.post("/reports", json={**payload, "excerpt": "Changed payload"}).status_code == 409
    )

    # A fresh process configuration can recover the credential after a restart.
    restarted = TestClient(create_app(database.model_copy()))
    assert restarted.post("/reports", json=payload).json() == accepted
    assert asyncio.run(worker.run_once(database)) is True
    response = restarted.get(url, headers=auth)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    receipt = response.json()
    assert receipt["status"] == "succeeded"
    assert receipt["machine_version"]["kind"] == "machine"
    assert receipt["machine_version"]["fixture"] is True
    machine = receipt["machine_version"]
    assert len(machine["artifact_version_ids"]) == 4
    pages = {page["requested_url"]: page for page in machine["pages"]}
    assert len(pages) == 4
    # At least one stored page was never submitted: the run found it by itself.
    assert set(pages) - {payload["submitted_url"]}
    assert pages[payload["submitted_url"]]["discovered_from_url"] is None
    assert {page["discovery_method"] for page in pages.values()} == {"seed", "hyperlink", "feed"}
    assert receipt["machine_version"]["coverage_limitations"]
    # The machine investigation version assembled after acquisition is stored on the run.
    investigation = MachineInvestigationVersion.model_validate(receipt["investigation"])
    assert investigation.generated_by == "machine"
    assert investigation.run_id == machine["version_id"]
    assert [ref.version_id for ref in investigation.artifacts] == machine["artifact_version_ids"]
    # Observed links are always there; with the default BM25 mode, suggestions come on top.
    assert "observed" in {r.basis for r in investigation.relationships}
    inferred = [r for r in investigation.relationships if r.basis == "machine_inferred"]
    assert {r.method.name for r in inferred} <= {"bm25s-lucene"}
    assert investigation.methods and investigation.analysis_limitations
    assert not {"verdict", "assessment", "endorsement"} & set(receipt["investigation"])
    assert "synthetic-session" not in response.text
    assert "Synthetic observation" not in response.text
    assert accepted["private_token"] not in response.text

    # Different reports keep separate receipts but reuse the immutable artifact version.
    second = client.post("/reports", json=submission()).json()
    assert second["receipt_id"] != accepted["receipt_id"]
    # The first investigation's reassembly, then the second report's collection and reassembly.
    assert drain(database) == 3
    with checkpoint_store.connection(database) as conn:
        assert conn.execute("SELECT count(*) AS n FROM reports").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) AS n FROM receipts").fetchone()["n"] == 2
        kinds = conn.execute(
            "SELECT kind, count(*) AS n FROM investigation_jobs GROUP BY kind ORDER BY kind"
        ).fetchall()
        assert [(row["kind"], row["n"]) for row in kinds] == [
            ("contribution", 2),
            ("reassemble", 2),
        ]
        # Each investigation published its first version record.
        assert conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"] == 2
        versions = conn.execute(
            """SELECT report_id, machine_version_id, investigation FROM investigation_jobs
               WHERE kind = 'contribution'"""
        ).fetchall()
        # Each report is its own investigation, so the same evidence gives two version IDs.
        assert len({row["machine_version_id"] for row in versions}) == 2
        assert investigation.machine_version_id in {row["machine_version_id"] for row in versions}
        for row in versions:
            stored = MachineInvestigationVersion.model_validate(row["investigation"])
            assert stored.machine_version_id == row["machine_version_id"]
            assert stored.investigation_id == str(row["report_id"])
        # A rerun over unchanged pages adds no artifact version, only its own provenance rows.
        artifacts = conn.execute("SELECT artifact FROM artifact_versions").fetchall()
        assert len(artifacts) == 4
        stored = {ArtifactVersion.model_validate(row["artifact"]).version_id for row in artifacts}
        assert stored == set(machine["artifact_version_ids"])
        for row in conn.execute(
            "SELECT result FROM investigation_jobs WHERE kind = 'contribution'"
        ):
            result = InvestigationRunResult.model_validate(row["result"])
            assert {artifact.version_id for artifact in result.artifacts} == stored
        links = conn.execute(
            """SELECT a.*, v.content_digest AS stored_digest FROM run_artifacts a
               JOIN artifact_versions v USING (version_id) ORDER BY job_id, depth"""
        ).fetchall()
        assert len(links) == 8
        assert len({link["job_id"] for link in links}) == 2
        for link in links:
            page = pages[link["requested_url"]]
            assert link["version_id"] == page["version_id"]
            assert link["source_url"] == page["source_url"]
            assert link["discovered_from_url"] == page["discovered_from_url"]
            assert link["content_digest"] == link["stored_digest"] == page["content_digest"]
            assert link["fetched_at"] is not None
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM pg_tables WHERE schemaname = current_schema()"
            ).fetchone()["n"]
            # 16 up to 0009, Abdel's two portal tables (0010) and public_request_refs (0011).
            == 19
        )


def test_leases_fence_stale_workers_and_recover_crashes(database):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    stale = checkpoint_store.claim(database)
    assert stale["attempts"] == 1
    assert checkpoint_store.claim(database) is None
    request = AcquisitionRequest.model_validate(stale["request"])
    result = asyncio.run(collect_corpus(request, "test"))
    version = investigate(result, NoRetrieval())
    with checkpoint_store.connection(database) as conn:
        conn.execute("UPDATE investigation_jobs SET lease_until = now() - interval '1 second'")
    recovered = checkpoint_store.claim(database)
    assert recovered["attempts"] == 2
    assert recovered["lease_token"] != stale["lease_token"]
    assert checkpoint_store.finish(database, stale, result, version) is False
    checkpoint_store.retry_or_fail(database, stale)
    with checkpoint_store.connection(database) as conn:
        row = conn.execute("SELECT machine_version_id, investigation FROM investigation_jobs")
        assert row.fetchone() == {"machine_version_id": None, "investigation": None}
        assert conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"] == 0
    assert checkpoint_store.finish(database, recovered, result, version) is True
    assert checkpoint_store.finish(database, recovered, result, version) is False
    # The fenced stale worker stored nothing; the recovered run stored each page exactly once.
    # A contribution job never publishes: it woke the investigation's reassemble job.
    with checkpoint_store.connection(database) as conn:
        assert conn.execute("SELECT count(*) AS n FROM artifact_versions").fetchone()["n"] == 4
        assert conn.execute("SELECT count(*) AS n FROM run_artifacts").fetchone()["n"] == 4
        assert conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"] == 0
        assert conn.execute(
            "SELECT status FROM investigation_jobs WHERE kind = 'reassemble'"
        ).fetchall() == [{"status": "queued"}]
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    assert (
        client.get(f"/receipts/{accepted['receipt_id']}", headers=auth).json()["status"]
        == "succeeded"
    )


def test_execution_failures_are_bounded_and_private(database, monkeypatch):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()

    async def broken(*_):
        raise RuntimeError("sensitive source details")

    monkeypatch.setattr(worker, "collect_corpus", broken)
    for _ in range(3):
        assert asyncio.run(worker.run_once(database)) is True
        with checkpoint_store.connection(database) as conn:
            conn.execute("UPDATE investigation_jobs SET available_at = now()")
    # The failure is terminal, so the investigation's reassembly runs and records it (nothing
    # was collected, so no version) instead of waiting forever.
    assert asyncio.run(worker.run_once(database)) is True
    assert asyncio.run(worker.run_once(database)) is False
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    receipt = client.get(f"/receipts/{accepted['receipt_id']}", headers=auth).json()
    assert receipt["status"] == "failed"
    assert receipt["failure_reason"] == "collector_execution_error"
    assert receipt["machine_version"] is None
    assert receipt["investigation"] is None


def test_final_expired_lease_becomes_failed(database):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    for attempt in range(1, 4):
        assert checkpoint_store.claim(database)["attempts"] == attempt
        with checkpoint_store.connection(database) as conn:
            conn.execute("UPDATE investigation_jobs SET lease_until = now() - interval '1 second'")
    # The terminal failure woke the investigation's reassembly, which is claimed next.
    assert checkpoint_store.claim(database)["kind"] == "reassemble"
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    receipt = client.get(f"/receipts/{accepted['receipt_id']}", headers=auth).json()
    assert receipt["status"] == "failed"
    assert receipt["failure_reason"] == "worker_lease_expired"


def drain(database, retrieval=None) -> int:
    """Run the worker until the queue is empty; how many jobs it processed."""
    processed = 0
    try:
        while asyncio.run(worker.run_once(database, retrieval)):
            processed += 1
    finally:
        worker._ANALYSIS.stop()
    return processed


def receipt_of(client, accepted):
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    return client.get(f"/receipts/{accepted['receipt_id']}", headers=auth).json()


def test_a_hung_provider_does_not_block_the_next_job(database, monkeypatch):
    client = TestClient(create_app(database))
    hung, healthy = (client.post("/reports", json=submission()).json() for _ in range(2))
    monkeypatch.setattr(worker, "ANALYSIS_TIMEOUT_SECONDS", 1.0)
    try:
        assert asyncio.run(worker.run_once(database, NeverReturns())) is True
        assert drain(database, FirstPassages()) == 3
    finally:
        worker._ANALYSIS.stop()

    first = receipt_of(client, hung)
    assert first["status"] == "succeeded"
    assert {r["basis"] for r in first["investigation"]["relationships"]} == {"observed"}
    assert worker.RETRIEVAL_TIMEOUT_LIMITATION in first["investigation"]["analysis_limitations"]
    second = receipt_of(client, healthy)
    assert second["status"] == "succeeded"
    assert "machine_inferred" in {r["basis"] for r in second["investigation"]["relationships"]}


def test_a_lease_that_expires_before_finish_stores_nothing_and_is_recovered(database, monkeypatch):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    real_finish = checkpoint_store.finish

    def expire_then_finish(settings, job, result, investigation=None):
        # As if analysis ran past the lease: another worker may already own the job.
        with checkpoint_store.connection(settings) as conn:
            conn.execute(
                "UPDATE investigation_jobs SET lease_until = now() - interval '1 second' "
                "WHERE id = %s",
                (job["id"],),
            )
        return real_finish(settings, job, result, investigation)

    monkeypatch.setattr(checkpoint_store, "finish", expire_then_finish)
    try:
        assert asyncio.run(worker.run_once(database, FirstPassages())) is True
        with checkpoint_store.connection(database) as conn:
            job = conn.execute(
                "SELECT status, attempts, result, investigation FROM investigation_jobs "
                "WHERE kind = 'contribution'"
            ).fetchone()
            assert job == {
                "status": "running",
                "attempts": 1,
                "result": None,
                "investigation": None,
            }
            assert conn.execute("SELECT count(*) AS n FROM artifact_versions").fetchone()["n"] == 0
            assert conn.execute("SELECT count(*) AS n FROM run_artifacts").fetchone()["n"] == 0

        monkeypatch.setattr(checkpoint_store, "finish", real_finish)
        assert asyncio.run(worker.run_once(database, FirstPassages())) is True
    finally:
        worker._ANALYSIS.stop()
    receipt = receipt_of(client, accepted)
    assert receipt["status"] == "succeeded"
    with checkpoint_store.connection(database) as conn:
        attempts = conn.execute(
            "SELECT attempts FROM investigation_jobs WHERE kind = 'contribution'"
        ).fetchone()["attempts"]
        assert attempts == 2
        assert conn.execute("SELECT count(*) AS n FROM run_artifacts").fetchone()["n"] == 4


def test_stored_versions_are_rederived_by_the_migration_in_both_directions(database):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    assert asyncio.run(worker.run_once(database)) is True
    worker._ANALYSIS.stop()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))

    def stored():
        with checkpoint_store.connection(database) as conn:
            return conn.execute(  # the report's own job (a reassemble job has no report)
                """SELECT machine_version_id, investigation FROM investigation_jobs
                   WHERE report_id IS NOT NULL"""
            ).fetchone()

    current = stored()
    command.downgrade(config, "0003_machine_investigation")
    legacy = stored()
    assert legacy["machine_version_id"] != current["machine_version_id"]
    assert legacy["investigation"]["machine_version_id"] == legacy["machine_version_id"]
    with pytest.raises(ValueError, match="does not match"):  # what reads would hit without 0004
        MachineInvestigationVersion.model_validate(legacy["investigation"])
    command.upgrade(config, "head")
    assert stored() == current
    assert (
        receipt_of(client, accepted)["investigation"]["machine_version_id"]
        == (current["machine_version_id"])
    )


@pytest.mark.parametrize("score", [-0.0, 1e16, 0.1 + 0.2])
def test_a_version_with_an_awkward_score_can_be_read_back(database, score):
    # JSONB stores -0.0 as 0 and 1e16 as an integer. The ID must survive that.
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    job = checkpoint_store.claim(database)
    run = asyncio.run(collect_corpus(AcquisitionRequest.model_validate(job["request"]), "test"))
    analysis = analyze_evidence(run.artifacts, FirstPassages())
    relationship = InferredRelationship.model_validate(
        {
            **analysis.relationships[0].model_dump(),
            "score": score,
            "score_semantics": "lexical_bm25",
        }
    )
    version = assemble_investigation(
        run, analysis.model_copy(update={"relationships": (relationship,)})
    )
    assert checkpoint_store.finish(database, job, run, version) is True
    stored = receipt_of(client, accepted)["investigation"]
    assert stored["machine_version_id"] == version.machine_version_id
    assert MachineInvestigationVersion.model_validate(stored).machine_version_id == (
        version.machine_version_id
    )
