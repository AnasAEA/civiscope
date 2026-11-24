"""Add nullable evidence_request_id to invitations and contributions (#41).

A manager can optionally bind an invitation to an open evidence request when issuing it
(``invitation_capabilities.evidence_request_id``), so the contributor does not probe open
request IDs through validation errors on ``POST /contributions``. A contribution records
its durable ``evidence_request_id`` on the append-only ``contributions`` table.

DOWNGRADE GUARD: downgrading drops both columns and would permanently delete any stored
``evidence_request_id`` associations. To prevent silent data loss, ``downgrade()`` refuses to
run while any non-null ``evidence_request_id`` exists in ``contributions`` or
``invitation_capabilities`` unless
``CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0008_evidence_request_id`` is explicitly set.
"""

import os

from alembic import op
from sqlalchemy import text

revision = "0008_evidence_request_id"
down_revision = "0007_investigation_access"
branch_labels = None
depends_on = None

DESTRUCTIVE_OVERRIDE_ENV = "CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE"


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
    # Refuse silent data loss when evidence_request_id associations are populated, unless the
    # operator explicitly opts in with
    # CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0008_evidence_request_id.
    bind = op.get_bind()
    populated = bind.execute(
        text(
            """SELECT EXISTS (SELECT 1 FROM contributions WHERE evidence_request_id IS NOT NULL)
                   OR EXISTS (
                       SELECT 1 FROM invitation_capabilities WHERE evidence_request_id IS NOT NULL
                   )"""
        )
    ).scalar()
    if populated and os.environ.get(DESTRUCTIVE_OVERRIDE_ENV) != revision:
        raise RuntimeError(
            "Refusing destructive downgrade of 0008_evidence_request_id: populated "
            "evidence_request_id rows exist in contributions or invitation_capabilities. "
            f"Back up the database and set {DESTRUCTIVE_OVERRIDE_ENV}={revision} to proceed."
        )
    op.execute("""
        ALTER TABLE contributions
            DROP COLUMN evidence_request_id;
        ALTER TABLE invitation_capabilities
            DROP COLUMN evidence_request_id;
    """)
