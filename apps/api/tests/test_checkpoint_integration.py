"""Opt-in real Postgres tests, also required by make smoke and the smoke CI job."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from test_checkpoint import submission

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_fixture import collect_fixture
from civiscope_api.contracts import AcquisitionRequest, ArtifactVersion, InvestigationRunResult
from civiscope_api.main import create_app
from civiscope_api.settings import Settings, get_settings

pytestmark = pytest.mark.integration
DATABASE_URL = os.environ.get("CIVISCOPE_TEST_DATABASE_URL")


@pytest.fixture
def database(monkeypatch):
    if not DATABASE_URL:
        pytest.skip("Set CIVISCOPE_TEST_DATABASE_URL; make smoke runs against Compose Postgres")
    schema = f"checkpoint_test_{uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    parts = urlsplit(DATABASE_URL)
    query = dict(parse_qsl(parts.query))
    query["options"] = f"-csearch_path={schema}"
    url = urlunsplit(parts._replace(query=urlencode(query)))
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        command.upgrade(config, "head")
        command.upgrade(config, "head")  # Re-running startup migrations is safe.
        settings = Settings(
            _env_file=None,
            database_url=url,
            checkpoint_enabled=True,
            checkpoint_environment="test",
            receipt_signing_key="synthetic-integration-key-not-a-secret",
        )
        yield settings
        # A downgrade removes only these four product tables, and can be reapplied.
        command.downgrade(config, "base")
        with checkpoint_store.connection(settings) as conn:
            tables = conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
            ).fetchall()
            assert [row["tablename"] for row in tables] == ["alembic_version"]
        command.upgrade(config, "head")
    finally:
        get_settings.cache_clear()
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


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
    assert len(receipt["machine_version"]["artifact_version_ids"]) == 1
    assert receipt["machine_version"]["coverage_limitations"]
    assert "synthetic-session" not in response.text
    assert "Synthetic observation" not in response.text
    assert accepted["private_token"] not in response.text

    # Different reports keep separate receipts but reuse the immutable artifact version.
    second = client.post("/reports", json=submission()).json()
    assert second["receipt_id"] != accepted["receipt_id"]
    assert asyncio.run(worker.run_once(database)) is True
    assert asyncio.run(worker.run_once(database)) is False
    with checkpoint_store.connection(database) as conn:
        assert conn.execute("SELECT count(*) AS n FROM reports").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) AS n FROM investigation_jobs").fetchone()["n"] == 2
        assert conn.execute("SELECT count(*) AS n FROM receipts").fetchone()["n"] == 2
        artifacts = conn.execute("SELECT artifact FROM artifact_versions").fetchall()
        assert len(artifacts) == 1
        artifact = ArtifactVersion.model_validate(artifacts[0]["artifact"])
        assert artifact.version_id == receipt["machine_version"]["artifact_version_ids"][0]
        for row in conn.execute("SELECT result FROM investigation_jobs"):
            result = InvestigationRunResult.model_validate(row["result"])
            assert result.artifacts[0].version_id == artifact.version_id
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM pg_tables WHERE schemaname = current_schema()"
            ).fetchone()["n"]
            == 5
        )


def test_leases_fence_stale_workers_and_recover_crashes(database):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    stale = checkpoint_store.claim(database)
    assert stale["attempts"] == 1
    assert checkpoint_store.claim(database) is None
    request = AcquisitionRequest.model_validate(stale["request"])
    result = asyncio.run(collect_fixture(request, "test"))
    with checkpoint_store.connection(database) as conn:
        conn.execute("UPDATE investigation_jobs SET lease_until = now() - interval '1 second'")
    recovered = checkpoint_store.claim(database)
    assert recovered["attempts"] == 2
    assert recovered["lease_token"] != stale["lease_token"]
    assert checkpoint_store.finish(database, stale, result) is False
    checkpoint_store.retry_or_fail(database, stale)
    assert checkpoint_store.finish(database, recovered, result) is True
    assert checkpoint_store.finish(database, recovered, result) is False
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

    monkeypatch.setattr(worker, "collect_fixture", broken)
    for _ in range(3):
        assert asyncio.run(worker.run_once(database)) is True
        with checkpoint_store.connection(database) as conn:
            conn.execute("UPDATE investigation_jobs SET available_at = now()")
    assert asyncio.run(worker.run_once(database)) is False
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    receipt = client.get(f"/receipts/{accepted['receipt_id']}", headers=auth).json()
    assert receipt["status"] == "failed"
    assert receipt["failure_reason"] == "collector_execution_error"
    assert receipt["machine_version"] is None


def test_final_expired_lease_becomes_failed(database):
    client = TestClient(create_app(database))
    accepted = client.post("/reports", json=submission()).json()
    for attempt in range(1, 4):
        assert checkpoint_store.claim(database)["attempts"] == attempt
        with checkpoint_store.connection(database) as conn:
            conn.execute("UPDATE investigation_jobs SET lease_until = now() - interval '1 second'")
    assert checkpoint_store.claim(database) is None
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}
    receipt = client.get(f"/receipts/{accepted['receipt_id']}", headers=auth).json()
    assert receipt["status"] == "failed"
    assert receipt["failure_reason"] == "worker_lease_expired"
