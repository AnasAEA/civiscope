"""Frozen checkpoint: reports, jobs/runs, artifact versions and private receipts only."""

from alembic import op

revision = "0001_checkpoint"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE reports (
            id uuid PRIMARY KEY,
            collection_id text NOT NULL,
            idempotency_key text NOT NULL,
            payload_fingerprint text NOT NULL,
            submission jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (collection_id, idempotency_key)
        );
        CREATE TABLE investigation_jobs (
            id uuid PRIMARY KEY,
            report_id uuid NOT NULL UNIQUE REFERENCES reports(id),
            status text NOT NULL DEFAULT 'queued'
                CHECK (status IN (
                    'queued', 'running', 'succeeded', 'partial', 'blocked', 'failed'
                )),
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
            available_at timestamptz NOT NULL DEFAULT now(),
            lease_until timestamptz,
            lease_token uuid,
            request jsonb NOT NULL,
            result jsonb,
            failure_reason text,
            created_at timestamptz NOT NULL DEFAULT now(),
            finished_at timestamptz,
            CHECK ((status = 'running') = (lease_until IS NOT NULL AND lease_token IS NOT NULL))
        );
        CREATE INDEX investigation_jobs_queue ON investigation_jobs (available_at, created_at)
            WHERE status IN ('queued', 'running');
        CREATE TABLE artifact_versions (
            version_id text PRIMARY KEY,
            artifact_id text NOT NULL,
            content_digest text NOT NULL,
            artifact jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE receipts (
            id uuid PRIMARY KEY,
            report_id uuid NOT NULL UNIQUE REFERENCES reports(id),
            job_id uuid NOT NULL UNIQUE REFERENCES investigation_jobs(id),
            token_digest text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE receipts;
        DROP TABLE artifact_versions;
        DROP TABLE investigation_jobs;
        DROP TABLE reports;
    """)
