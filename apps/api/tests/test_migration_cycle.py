"""Downgrading to base and upgrading again, checked once here instead of in every test's teardown.

The `database` fixture still downgrades every test's populated schema to base and checks that
no table, and no other object a migration made, is left. From that state an upgrade is the same
for every test, so it is run here once, on a schema that held real rows."""

import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from schema_catalog import BASE_SCHEMA, schema_objects
from test_checkpoint import submission

from civiscope_api import checkpoint_store, worker
from civiscope_api.main import create_app

pytestmark = pytest.mark.integration

ALEMBIC = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def downgrade_to_base(monkeypatch):
    """One revision at a time, each with its own name as the override, so a destructive
    revision added later is covered without editing this test."""
    for script in ScriptDirectory.from_config(ALEMBIC).walk_revisions("base", "heads"):
        monkeypatch.setenv("CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE", script.revision)
        command.downgrade(ALEMBIC, script.down_revision or "base")


def test_a_downgraded_schema_upgrades_again_to_the_same_objects(database, monkeypatch):
    client = TestClient(create_app(database))
    assert client.post("/reports", json=submission()).status_code == 202
    assert asyncio.run(worker.run_once(database)) is True
    worker._ANALYSIS.stop()
    at_head = schema_objects(str(database.database_url))

    downgrade_to_base(monkeypatch)
    assert schema_objects(str(database.database_url)) == BASE_SCHEMA
    command.upgrade(ALEMBIC, "head")

    assert schema_objects(str(database.database_url)) == at_head
    with checkpoint_store.connection(database) as conn:
        assert conn.execute("SELECT count(*) AS n FROM reports").fetchone()["n"] == 0
