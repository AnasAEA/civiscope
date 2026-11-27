"""Having a conftest here puts tests/ on sys.path, so shared helpers such as retrieval_doubles
import the same way in every test directory and in the worker's spawned analysis process."""

import json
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


# CI splits the suite over several jobs, each on its own runner with its own PostgreSQL, so no
# schema, role or grant is shared between them. CIVISCOPE_TEST_SHARD=2/3 keeps every third test
# starting at the second. CIVISCOPE_TEST_SHARD_MANIFEST names a JSON file that records the full
# collection, the tests kept and their outcomes, so the summary job can check that every test
# ran exactly once. Locally neither is set and nothing changes.
SHARD = os.environ.get("CIVISCOPE_TEST_SHARD")
SHARD_MANIFEST = os.environ.get("CIVISCOPE_TEST_SHARD_MANIFEST")
shard_key = pytest.StashKey[dict]()


def shard_position(value):
    try:
        index, total = (int(part) for part in value.split("/"))
    except ValueError:
        index = total = 0
    if not 1 <= index <= total:
        raise pytest.UsageError(f"CIVISCOPE_TEST_SHARD={value!r}, expected i/n with 1 <= i <= n")
    return index, total


@pytest.hookimpl(trylast=True)  # after -k and -m, so a shard only splits what would run
def pytest_collection_modifyitems(config, items):
    if not SHARD:
        return
    index, total = shard_position(SHARD)
    collected = [item.nodeid for item in items]
    kept = [item for position, item in enumerate(items) if position % total == index - 1]
    dropped = [item for position, item in enumerate(items) if position % total != index - 1]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept
    config.stash[shard_key] = {
        "shard": SHARD,
        "collected": collected,
        "selected": [item.nodeid for item in kept],
    }


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    if not SHARD_MANIFEST:
        return
    manifest = config.stash.get(shard_key, {"shard": SHARD, "collected": [], "selected": []})
    stats = terminalreporter.stats
    manifest["outcomes"] = {
        outcome: len(stats.get(outcome, []))
        for outcome in ("passed", "failed", "error", "skipped", "xfailed", "xpassed")
    }
    Path(SHARD_MANIFEST).write_text(json.dumps(manifest, indent=1))
