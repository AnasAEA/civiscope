"""Issue #18 DDL hooks for the pending #38 migration, never executed by the API.

Create principals before #38 invitation FKs; create the remaining tables after its investigation
and version keys. Alembic ordering and runtime database grants remain integration work with #38.
"""

import psycopg


def create_principals(conn: psycopg.Connection) -> None:
    conn.execute("""
        CREATE TABLE principals (
            id uuid PRIMARY KEY,
            kind text NOT NULL CHECK (kind IN ('human', 'service')),
            credential_digest text NOT NULL UNIQUE,
            enabled boolean NOT NULL DEFAULT true,
            identity_verified boolean NOT NULL DEFAULT false
        )
    """)


def create_correction_tables(conn: psycopg.Connection) -> None:
    conn.execute("""
        CREATE TABLE principal_permissions (
            id uuid PRIMARY KEY,
            principal_id uuid NOT NULL REFERENCES principals(id),
            permission text NOT NULL CHECK (permission IN (
                'investigation:read', 'invitation:manage', 'correction:write', 'endorsement:write'
            )),
            investigation_id uuid REFERENCES investigations(id),
            collection_id text,
            CHECK ((investigation_id IS NULL) <> (collection_id IS NULL)),
            UNIQUE (principal_id, permission, investigation_id),
            UNIQUE (principal_id, permission, collection_id)
        );
        CREATE TABLE corrections (
            id uuid PRIMARY KEY,
            investigation_id uuid NOT NULL REFERENCES investigations(id),
            relationship_id text NOT NULL,
            target_version_record_id uuid NOT NULL,
            action text NOT NULL CHECK (action IN ('reject', 'withdraw', 'supersede')),
            prior_correction_id uuid UNIQUE,
            reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 1 AND 2000),
            author_id uuid NOT NULL REFERENCES principals(id),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            accepted_revision bigint NOT NULL CHECK (accepted_revision > 0),
            idempotency_key text NOT NULL,
            payload_fingerprint text NOT NULL,
            UNIQUE (investigation_id, id),
            UNIQUE (investigation_id, author_id, idempotency_key),
            CHECK ((action = 'reject') = (prior_correction_id IS NULL)),
            FOREIGN KEY (investigation_id, target_version_record_id)
                REFERENCES machine_versions(investigation_id, version_record_id),
            FOREIGN KEY (investigation_id, prior_correction_id)
                REFERENCES corrections(investigation_id, id)
        );
        CREATE INDEX corrections_scope ON corrections (investigation_id, relationship_id);
        CREATE FUNCTION forbid_correction_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Correction events are append-only';
        END;
        $$;
        CREATE TRIGGER correction_history_immutable BEFORE UPDATE OR DELETE ON corrections
            FOR EACH ROW EXECUTE FUNCTION forbid_correction_rewrite();
        CREATE TRIGGER correction_history_no_truncate BEFORE TRUNCATE ON corrections
            FOR EACH STATEMENT EXECUTE FUNCTION forbid_correction_rewrite();
    """)
