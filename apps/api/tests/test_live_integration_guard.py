import os
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

DB_URL = "postgresql://civiscope:int-placeholder@127.0.0.1:55119/civiscope_int"
OTHER_DB = "postgresql://civiscope:int-placeholder@127.0.0.1:55119/postgres"
HARNESS_DIR = Path(__file__).resolve().parents[2] / "web/hosted/tests/live-integration"


@pytest.fixture
def guard(monkeypatch):
    monkeypatch.syspath_prepend(str(HARNESS_DIR))
    return import_module("database_guard")


@pytest.fixture
def live_harness(guard, monkeypatch, tmp_path):
    monkeypatch.setenv("CIVISCOPE_ALLOW_DISPOSABLE_DB", "1")
    monkeypatch.setenv("CIVISCOPE_INT_DB_URL", DB_URL)
    monkeypatch.setenv("CIVISCOPE_INT_AUTH_URL", "http://127.0.0.1:19199")
    monkeypatch.setenv("CIVISCOPE_INT_META_FILE", str(tmp_path / "meta.json"))
    monkeypatch.setenv("CIVISCOPE_INT_ADMIN_UID", "local-admin")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    spec = spec_from_file_location("citizen_live_run_api", HARNESS_DIR / "run_api.py")
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def harness(live_harness, monkeypatch):

    def no_connection(*args, **kwargs):
        pytest.fail("Unexpected database connection")

    monkeypatch.setattr(live_harness.psycopg, "connect", no_connection)
    return live_harness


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
        "options=-csearch_path%3Dexisting_app",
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
    ("reported_db", "schemas", "populated", "error"),
    [
        ("postgres", ["public"], [], "server reported a different database"),
        ("civiscope_int", [], [], "must resolve only the public schema"),
        ("civiscope_int", ["public", "other"], [], "must resolve only the public schema"),
        ("civiscope_int", ["public"], ["public"], "Populated application schemas"),
    ],
)
def test_read_only_guard_refuses_unexpected_server_state(
    harness, monkeypatch, reported_db, schemas, populated, error
):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.info = SimpleNamespace(hostaddr="127.0.0.1", port=55119, dbname="civiscope_int")
    connection.execute.return_value.fetchone.return_value = (reported_db, schemas, populated, False)
    monkeypatch.setattr(harness.psycopg, "connect", lambda *args, **kwargs: connection)

    with pytest.raises(RuntimeError, match=error):
        harness.disposable_database_url(DB_URL)
    assert connection.execute.call_count == 1
    assert connection.execute.call_args.args[0].startswith("SELECT ")


def test_alembic_uses_validated_settings(harness, monkeypatch):
    candidate = DB_URL.replace("127.0.0.1", "localhost").replace("int-placeholder", "encoded%40%23")
    validated = candidate.replace("localhost", "127.0.0.1") + "?options=-csearch_path%3Dpublic"
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.info = SimpleNamespace(hostaddr="127.0.0.1", port=55119, dbname="civiscope_int")
    connection.execute.return_value.fetchone.return_value = ("civiscope_int", ["public"], [], False)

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


@pytest.fixture
def disposable_target(guard):
    base = os.environ.get("CIVISCOPE_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set CIVISCOPE_TEST_DATABASE_URL to the local backend test service")
    admin_url = guard.local_postgres_url(base)
    endpoint = urlsplit(admin_url)
    parent_db = unquote(endpoint.path[1:])
    name = f"civiscope_int_{uuid4().hex}"
    password = uuid4().hex
    target = f"postgresql://{name}:{password}@{endpoint.netloc.rsplit('@', 1)[1]}/{name}"
    identifier = sql.Identifier(name)
    with psycopg.connect(admin_url, autocommit=True, connect_timeout=2) as admin:
        assert (admin.info.hostaddr, admin.info.port, admin.info.dbname) == (
            endpoint.hostname,
            endpoint.port,
            parent_db,
        ), "PostgreSQL connected to a different test service"
        assert admin.execute("SELECT pg_catalog.current_database()").fetchone() == (parent_db,)
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(identifier, sql.Literal(password))
        )
        try:
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0").format(
                    identifier, identifier
                )
            )
            try:
                yield admin, identifier, target
            finally:
                admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))
        finally:
            admin.execute(sql.SQL("DROP ROLE {}").format(identifier))


@pytest.mark.integration
def test_child_of_populated_test_service(database, disposable_target, guard, monkeypatch):
    admin, _, target = disposable_target
    with monkeypatch.context() as env:
        env.delenv("DATABASE_URL", raising=False)
        env.setenv("CIVISCOPE_ALLOW_DISPOSABLE_DB", "1")
        validated = guard.disposable_database_url(target)
    with psycopg.connect(validated) as conn:
        assert conn.info.dbname != admin.info.dbname
        assert conn.execute("SELECT to_regclass('public.alembic_version')").fetchone() == (None,)
    with psycopg.connect(str(database.database_url)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0011_citizen_platform",
        )


@pytest.mark.integration
@pytest.mark.parametrize("scope", ["ROLE", "DATABASE"])
@pytest.mark.parametrize("populated", [True, False], ids=["populated", "ambiguous"])
def test_search_path_overrides_are_refused(
    live_harness, disposable_target, monkeypatch, scope, populated
):
    admin, identifier, target = disposable_target
    with psycopg.connect(target, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA existing_app")
        if populated:
            conn.execute("CREATE TABLE existing_app.sentinel (id integer)")
            conn.execute("INSERT INTO existing_app.sentinel VALUES (1)")

    # A populated non-public default reproduces the original review. The other case
    # puts public first and still has an ambiguous default, even with no tables.
    schemas = sql.SQL("existing_app" if populated else "public, existing_app")
    admin.execute(
        sql.SQL("ALTER {} {} SET search_path TO {}").format(sql.SQL(scope), identifier, schemas)
    )
    with psycopg.connect(target) as conn:
        actual = conn.execute("SELECT current_schemas(false)").fetchone()[0]
        assert actual == (["existing_app"] if populated else ["public", "existing_app"])

    monkeypatch.setenv("CIVISCOPE_INT_DB_URL", target)
    migrations = MagicMock(side_effect=AssertionError("Migrations must not start"))
    monkeypatch.setattr(live_harness, "run_migrations", migrations)
    message = "Populated application schemas" if populated else "search_path settings"
    with pytest.raises(RuntimeError, match=message):
        live_harness.main()
    migrations.assert_not_called()

    with psycopg.connect(target) as conn:
        assert conn.execute(
            "SELECT to_regclass('public.alembic_version'), "
            "to_regclass('existing_app.alembic_version')"
        ).fetchone() == (None, None)
        if populated:
            assert conn.execute("SELECT id FROM existing_app.sentinel").fetchone() == (1,)


@pytest.mark.integration
def test_populated_schema_outside_search_path_is_refused(live_harness, disposable_target):
    _, _, target = disposable_target
    with psycopg.connect(target, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA existing_app")
        conn.execute(
            "CREATE FUNCTION existing_app.sentinel() RETURNS integer LANGUAGE sql AS $$SELECT 1$$"
        )
        assert conn.execute("SELECT current_schemas(false)").fetchone() == (["public"],)

    with pytest.raises(RuntimeError, match=r"Populated application schemas \(existing_app\)"):
        live_harness.disposable_database_url(target)


@pytest.mark.integration
def test_migrations_use_public_on_fresh_target(live_harness, disposable_target):
    admin, identifier, target = disposable_target
    admin.execute(sql.SQL("ALTER DATABASE {} SET search_path TO public").format(identifier))
    admin.execute(sql.SQL("ALTER ROLE {} SET search_path TO public").format(identifier))
    with psycopg.connect(target, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA unused_app")

    validated = live_harness.disposable_database_url(target)
    assert parse_qs(urlsplit(validated).query) == {"options": ["-csearch_path=public"]}
    live_harness.run_migrations(live_harness.Settings(database_url=validated))

    with psycopg.connect(validated) as conn:
        assert conn.execute("SELECT current_schemas(false)").fetchone() == (["public"],)
        assert conn.execute("SELECT version_num FROM public.alembic_version").fetchone() == (
            "0011_citizen_platform",
        )
        assert conn.execute("SELECT to_regclass('unused_app.alembic_version')").fetchone() == (
            None,
        )
    with pytest.raises(RuntimeError, match=r"Populated application schemas \(public\)"):
        live_harness.disposable_database_url(target)
