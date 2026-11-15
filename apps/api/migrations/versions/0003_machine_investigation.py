"""The machine investigation version assembled from a run, stored on that run."""

from alembic import op

revision = "0003_machine_investigation"
down_revision = "0002_run_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE investigation_jobs
            ADD COLUMN machine_version_id text,
            ADD COLUMN investigation jsonb,
            ADD CONSTRAINT investigation_jobs_machine_version
                CHECK ((machine_version_id IS NULL) = (investigation IS NULL));
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE investigation_jobs
            DROP CONSTRAINT investigation_jobs_machine_version,
            DROP COLUMN investigation,
            DROP COLUMN machine_version_id;
    """)
