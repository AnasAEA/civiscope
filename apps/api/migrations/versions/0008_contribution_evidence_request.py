"""Add nullable evidence_request_id to invitations and contributions (#41).

A manager can optionally bind an invitation to an open evidence request when issuing it
(``invitation_capabilities.evidence_request_id``), so the contributor does not probe open
request IDs through validation errors on ``POST /contributions``. A contribution records
its durable ``evidence_request_id`` on the append-only ``contributions`` table.

DOWNGRADE LOSES DATA: any stored ``evidence_request_id`` associations on invitations and
contributions are dropped. Existing invitations, contributions, versions and receipts survive.
"""

from alembic import op

revision = "0008_evidence_request_id"
down_revision = "0007_investigation_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE invitation_capabilities
            ADD COLUMN evidence_request_id text
                CHECK (
                    evidence_request_id IS NULL
                    OR evidence_request_id ~ '^erq_[0-9a-f]{32}$'
                );

        ALTER TABLE contributions
            ADD COLUMN evidence_request_id text
                CHECK (
                    evidence_request_id IS NULL
                    OR evidence_request_id ~ '^erq_[0-9a-f]{32}$'
                );
    """)


def downgrade() -> None:
    # LOSES DATA: drops stored evidence_request_id associations on contributions and invitations.
    op.execute("""
        ALTER TABLE contributions
            DROP COLUMN evidence_request_id;
        ALTER TABLE invitation_capabilities
            DROP COLUMN evidence_request_id;
    """)
