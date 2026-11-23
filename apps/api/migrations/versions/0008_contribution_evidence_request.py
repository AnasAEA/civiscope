"""Add nullable evidence_request_id to contributions for durable request addressing (#41).

A contribution may optionally name the evidence request it intends to address. Storing it on the
append-only contributions row keeps the association immutable and separate from free-text notes.
The column is nullable so existing contributions and plain URL contributions stay unchanged.

DOWNGRADE LOSES DATA: any stored evidence_request_id associations on contributions are dropped.
"""

from alembic import op

revision = "0008_evidence_request_id"
down_revision = "0007_investigation_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE contributions
            ADD COLUMN evidence_request_id text
                CHECK (
                    evidence_request_id IS NULL
                    OR evidence_request_id ~ '^erq_[0-9a-f]{32}$'
                );
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE contributions
            DROP COLUMN evidence_request_id;
    """)
