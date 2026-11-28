from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

DB_URL = "postgresql://civiscope:int-placeholder@127.0.0.1:55119/civiscope_int"
OTHER_DB = "postgresql://civiscope:int-placeholder@127.0.0.1:55119/postgres"


@pytest.fixture
def harness(monkeypatch, tmp_path):
    monkeypatch.setenv("CIVISCOPE_ALLOW_DISPOSABLE_DB", "1")
    monkeypatch.setenv("CIVISCOPE_INT_DB_URL", DB_URL)
    monkeypatch.setenv("CIVISCOPE_INT_AUTH_URL", "http://127.0.0.1:19199")
    monkeypatch.setenv("CIVISCOPE_INT_META_FILE", str(tmp_path / "meta.json"))
    monkeypatch.setenv("CIVISCOPE_INT_ADMIN_UID", "local-admin")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    module = import_module("run_api")

    def no_connection(*args, **kwargs):
        pytest.fail("Unexpected database connection")

    monkeypatch.setattr(module.psycopg, "connect", no_connection)
    return module


def test_no_opt_in(harness, monkeypatch):
    monkeypatch.delenv("CIVISCOPE_ALLOW_DISPOSABLE_DB")
    with pytest.raises(RuntimeError, match="CIVISCOPE_ALLOW_DISPOSABLE_DB=1"):
        harness.main()


def test_database_url_conflict(harness, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", OTHER_DB)
    with pytest.raises(RuntimeError, match="DATABASE_URL conflicts"):
        harness.main()


@pytest.mark.parametrize(
    "query",
    [
        "dbname=postgres",
        "%64bname=postgres",
        "host=example.invalid",
        "hostaddr=192.0.2.1",
        "host=127.0.0.1&host=example.invalid",
        "port=5432",
        "service=external",
    ],
)
def test_query_overrides(harness, query):
    with pytest.raises(RuntimeError, match="without query parameters"):
        harness.disposable_database_url(f"{DB_URL}?{query}")


@pytest.mark.parametrize("key", ["PGHOSTADDR", "PGDATABASE", "PGPORT", "PGSERVICE", "PGOPTIONS"])
def test_libpq_environment_override(harness, monkeypatch, key):
    monkeypatch.setenv(key, "override")
    with pytest.raises(RuntimeError, match=key):
        harness.disposable_database_url(DB_URL)


@pytest.mark.parametrize("host", ["example.invalid", "127.0.0.1,example.invalid", "%2Ftmp"])
def test_non_loopback_or_ambiguous_host(harness, host):
    with pytest.raises(RuntimeError, match="exactly one loopback"):
        harness.disposable_database_url(DB_URL.replace("127.0.0.1", host))


def test_database_name_outside_allowlist(harness):
    with pytest.raises(RuntimeError, match="non-disposable database name"):
        harness.disposable_database_url(OTHER_DB)


@pytest.mark.parametrize(
    ("reported_db", "has_relations", "error"),
    [
        ("postgres", False, "server reported a different database"),
        ("civiscope_int", True, "public schema is populated"),
    ],
)
def test_read_only_guard_refuses_unexpected_server_state(
    harness, monkeypatch, reported_db, has_relations, error
):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.info = SimpleNamespace(hostaddr="127.0.0.1", port=55119, dbname="civiscope_int")
    connection.execute.return_value.fetchone.return_value = (reported_db, has_relations)
    monkeypatch.setattr(harness.psycopg, "connect", lambda *args, **kwargs: connection)

    with pytest.raises(RuntimeError, match=error):
        harness.disposable_database_url(DB_URL)
    assert connection.execute.call_count == 1
    assert connection.execute.call_args.args[0].startswith("SELECT ")


def test_alembic_uses_validated_settings(harness, monkeypatch):
    candidate = DB_URL.replace("127.0.0.1", "localhost").replace("int-placeholder", "encoded%40%23")
    validated = candidate.replace("localhost", "127.0.0.1")
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.info = SimpleNamespace(hostaddr="127.0.0.1", port=55119, dbname="civiscope_int")
    connection.execute.return_value.fetchone.return_value = ("civiscope_int", False)

    class StopBeforeMigration(Exception):
        pass

    def connect(url, **kwargs):
        assert url == validated
        if kwargs.get("autocommit"):
            return connection
        raise StopBeforeMigration

    monkeypatch.setattr(harness.psycopg, "connect", connect)
    monkeypatch.setenv("DATABASE_URL", candidate)
    url = harness.disposable_database_url(candidate)
    assert url == validated
    settings = harness.Settings(database_url=url)

    # Reaching the actual Alembic env.py must still use the checked URL.
    monkeypatch.setenv("DATABASE_URL", OTHER_DB)
    with pytest.raises(StopBeforeMigration):
        harness.run_migrations(settings)
