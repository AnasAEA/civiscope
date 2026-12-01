"""What the live worker's database login can actually do, measured on a migrated schema with the
deployment's grant scripts applied: hosted-runtime-grants.sql, then worker-grants.sql. The doc's
description of the shared-CDN residual (live-source-activation.md) is this list."""

from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from citizen_platform import role_logins
from psycopg import sql

WORKER_GRANTS = (
    Path(__file__).resolve().parents[4] / "deploy/google-cloud/citizen/worker-grants.sql"
)
TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

# Table-wide privileges, then column-only ones. Nothing else in the schema.
EXPECTED_TABLES = {
    "artifact_versions": ["INSERT", "SELECT"],
    "contributions": ["SELECT"],
    "corrections": ["SELECT"],
    "database_environment": ["SELECT"],
    "identity_issuers": ["SELECT"],
    "investigation_jobs": ["SELECT"],
    "investigations": ["SELECT"],
    "machine_versions": ["INSERT", "SELECT"],
    "platform_mode": ["SELECT"],
    "run_artifacts": ["INSERT", "SELECT"],
}
EXPECTED_COLUMNS = {
    ("investigation_jobs", "INSERT"): ["id", "investigation_id", "kind", "request"],
    ("investigation_jobs", "UPDATE"): [
        "assembly_manifest", "attempts", "available_at", "failure_reason", "finished_at",
        "investigation", "lease_token", "lease_until", "machine_version_id",
        "parent_version_record_id", "result", "snapshot_applied_job_id", "snapshot_revision",
        "status",
    ],
    ("investigations", "UPDATE"): [
        "applied_job_id", "applied_revision", "current_version_record_id", "revision",
    ],
}  # fmt: skip
# Trigger functions, executable through PUBLIC as PostgreSQL grants by default. None runs as its
# owner, and PostgreSQL only calls a trigger function from its trigger.
EXPECTED_FUNCTIONS = [
    "audit_operator_actor()", "forbid_audit_rewrite()", "forbid_correction_rewrite()",
    "forbid_environment_change()", "forbid_key_change()", "forbid_unrevoke()",
    "freeze_finished_job_inputs()", "freeze_finished_job_output()",
    "public_request_ref_fixed()", "refuse_history_change()",
]  # fmt: skip


def inventory(conn, login: str) -> dict:
    schema = conn.execute("SELECT current_schema()").fetchone()[0]
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename", (schema,)
        )
    ]
    found = {"tables": {}, "columns": {}}
    for table in tables:
        qualified = f"{schema}.{table}"
        granted = [
            privilege
            for privilege in TABLE_PRIVILEGES
            if conn.execute(
                "SELECT has_table_privilege(%s, %s, %s)", (login, qualified, privilege)
            ).fetchone()[0]
        ]
        if granted:
            found["tables"][table] = sorted(granted)
        for privilege in ("INSERT", "UPDATE"):
            if privilege in granted:
                continue
            columns = [
                row[0]
                for row in conn.execute(
                    """SELECT attname FROM pg_attribute
                       WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped
                         AND has_column_privilege(%s, attrelid, attnum, %s)
                       ORDER BY attname""",
                    (qualified, login, privilege),
                )
            ]
            if columns:
                found["columns"][(table, privilege)] = columns
    found["functions"] = [
        row[0]
        for row in conn.execute(
            """SELECT p.oid::regprocedure::text
                      || CASE WHEN p.prosecdef THEN ' (definer)' ELSE '' END
               FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
               WHERE n.nspname = %s AND has_function_privilege(%s, p.oid, 'EXECUTE')
               ORDER BY 1""",
            (schema, login),
        )
    ]
    found["sequences"] = [
        row[0]
        for row in conn.execute(
            """SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname = %s AND c.relkind = 'S'
                 AND (has_sequence_privilege(%s, c.oid, 'USAGE')
                      OR has_sequence_privilege(%s, c.oid, 'UPDATE'))
               ORDER BY 1""",
            (schema, login, login),
        )
    ]
    found["schema"] = [
        privilege
        for privilege in ("USAGE", "CREATE")
        if conn.execute(
            "SELECT has_schema_privilege(%s, %s, %s)", (login, schema, privilege)
        ).fetchone()[0]
    ]
    found["roles"] = [
        row[0]
        for row in conn.execute(
            """SELECT rolname FROM pg_roles
               WHERE rolname LIKE 'civiscope%%' AND rolname <> %s
                 AND pg_has_role(%s, oid, 'MEMBER') ORDER BY 1""",
            (login, login),
        )
    ]
    return found


@pytest.fixture
def worker_login(database):
    owner_url = str(database.database_url)
    login = f"citizen_worker_{uuid4().hex[:8]}"
    with role_logins(owner_url), psycopg.connect(owner_url, autocommit=True) as conn:
        schema = conn.execute("SELECT current_schema()").fetchone()[0]
        conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(login)))
        grants = (
            WORKER_GRANTS.read_text()
            .replace("citizen_worker", login)
            .replace("SCHEMA public", f'SCHEMA "{schema}"')
        )
        conn.execute(grants)
        try:
            yield conn, login
        finally:
            conn.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(login)))
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(login)))


def test_the_worker_login_has_exactly_these_privileges(worker_login):
    conn, login = worker_login
    found = inventory(conn, login)
    assert found["tables"] == EXPECTED_TABLES
    assert found["columns"] == EXPECTED_COLUMNS
    assert found["functions"] == EXPECTED_FUNCTIONS
    assert found["sequences"] == []
    assert found["schema"] == ["USAGE"]
    assert found["roles"] == ["civiscope_worker"]
    # So no receipts, moderation, accounts or sessions, and no SECURITY DEFINER function.
    for table in ("receipts", "moderation_actions", "citizen_accounts", "citizen_sessions"):
        assert table not in found["tables"]
