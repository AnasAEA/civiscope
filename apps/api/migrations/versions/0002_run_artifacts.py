"""Per-run provenance of every stored page, linking a run to the versions it collected."""

from alembic import op

revision = "0002_run_artifacts"
down_revision = "0001_checkpoint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE run_artifacts (
            job_id uuid NOT NULL REFERENCES investigation_jobs(id),
            version_id text NOT NULL REFERENCES artifact_versions(version_id),
            requested_url text NOT NULL,
            source_url text NOT NULL,
            discovered_from_url text,
            discovery_method text NOT NULL
                CHECK (discovery_method IN ('seed', 'feed', 'hyperlink', 'search_index')),
            depth integer NOT NULL CHECK (depth >= 0),
            fetched_at timestamptz NOT NULL,
            content_digest text NOT NULL,
            PRIMARY KEY (job_id, requested_url),
            CHECK ((discovery_method = 'seed') = (discovered_from_url IS NULL))
        );
        CREATE INDEX run_artifacts_version ON run_artifacts (version_id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE run_artifacts;")
