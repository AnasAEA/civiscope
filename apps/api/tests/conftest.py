"""Having a conftest here puts tests/ on sys.path, so shared helpers such as retrieval_doubles
import the same way in every test directory and in the worker's spawned analysis process."""

import os
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from schema_catalog import BASE_SCHEMA, schema_objects

from civiscope_api import checkpoint_store
from civiscope_api.settings import Settings, get_settings

# CI splits the suite over isolated jobs and checks what each one ran, see shard_report.py.
pytest_plugins = ["shard_report"]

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
        migrated = schema_objects(url)
        yield settings
        made_by_test = schema_objects(url) - migrated
        # A downgrade removes only the checkpoint's product tables, and can be reapplied. Each
        # destructive revision only accepts its own name as the override.
        monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "0011_citizen_platform")
        command.downgrade(config, "0010_public_request_refs")
        monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "0010_public_request_refs")
        command.downgrade(config, "0009_hosted_identity")
        monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "0009_hosted_identity")
        command.downgrade(config, "0008_evidence_request_id")
        monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", "0008_evidence_request_id")
        command.downgrade(config, "base")
        with checkpoint_store.connection(settings) as conn:
            tables = conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
            ).fetchall()
            assert [row["tablename"] for row in tables] == ["alembic_version"]
            assert conn.execute("SELECT count(*) AS n FROM alembic_version").fetchone()["n"] == 0
        # Not only tables: nothing a migration or a downgrade made is left either. Upgrading
        # again from here is the same for every test, so test_migration_cycle.py does it once.
        left = schema_objects(url) - BASE_SCHEMA - made_by_test
        assert not left, f"downgrade to base left {sorted(left)}"
    finally:
        get_settings.cache_clear()
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def pytest_sessionfinish(session, exitstatus):
    """CI sets CIVISCOPE_REQUIRE_FULL_SUITE=1. A skip there means the database or the hosted
    extra went missing, so the run fails instead of passing with fewer tests."""
    if os.environ.get("CIVISCOPE_REQUIRE_FULL_SUITE") != "1":
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(reporter.stats.get("skipped", [])) if reporter else 0
    if skipped:
        reporter.write_line(
            f"CIVISCOPE_REQUIRE_FULL_SUITE: {skipped} skipped, every test must run here", red=True
        )
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
