"""Public request references: the operator's mapping from a published ``prq_`` reference to a
case and its evidence request (#76, agreed with Security, the web app and the portal).

- ``ref`` is ``prq_`` + 128 random bits as 26 lowercase base32 characters, made by the operator
  tool. It is never derived from the investigation ID, the ``erq_`` ID or a URL, so publishing
  it lets nobody confirm a guess about a private ID. It is an identifier, not a credential.
- One reference per (case, request), so it stays the same across versions. A reference is never
  reused: withdrawing sets ``withdrawn_at`` once, and the row stays.
- Only ``withdrawn_at`` can change, from empty to a time. Every other column is fixed, and rows
  can't be deleted or truncated.

Grants are in deploy/hosted-api/hosted-runtime-grants.sql: the operator inserts and withdraws,
the runtime and read-only roles only read.

DOWNGRADE GUARD: downgrading drops every reference, and a catalog already published would point
at nothing. ``downgrade()`` refuses while any reference exists unless
``CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0010_public_request_refs`` names this revision.
"""

import os

from alembic import op
from sqlalchemy import text

revision = "0010_public_request_refs"
down_revision = "0009_hosted_identity"
branch_labels = None
depends_on = None

DESTRUCTIVE_OVERRIDE_ENV = "CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public_request_refs (
            ref text PRIMARY KEY CHECK (ref ~ '^prq_[a-z2-7]{26}$'),
            investigation_id uuid NOT NULL REFERENCES investigations (id),
            evidence_request_id text NOT NULL
                CHECK (evidence_request_id ~ '^erq_[0-9a-f]{32}$'),
            created_at timestamptz NOT NULL DEFAULT now(),
            withdrawn_at timestamptz,
            UNIQUE (investigation_id, evidence_request_id)
        );

        -- Withdrawal is the only change, and it is final.
        CREATE FUNCTION public_request_ref_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.withdrawn_at IS NOT NULL
                OR NEW.withdrawn_at IS NULL
                OR (NEW.ref, NEW.investigation_id, NEW.evidence_request_id, NEW.created_at)
                    IS DISTINCT FROM
                   (OLD.ref, OLD.investigation_id, OLD.evidence_request_id, OLD.created_at)
            THEN
                RAISE EXCEPTION 'A public request reference is only ever withdrawn, once';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER public_request_refs_fixed BEFORE UPDATE ON public_request_refs
            FOR EACH ROW EXECUTE FUNCTION public_request_ref_fixed();
        -- Never removed (refuse_history_change comes from 0005).
        CREATE TRIGGER public_request_refs_kept BEFORE DELETE ON public_request_refs
            FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
        CREATE TRIGGER public_request_refs_no_truncate BEFORE TRUNCATE ON public_request_refs
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    """)


def downgrade() -> None:
    populated = op.get_bind().execute(text("SELECT EXISTS (SELECT 1 FROM public_request_refs)"))
    if populated.scalar() and os.environ.get(DESTRUCTIVE_OVERRIDE_ENV) != revision:
        raise RuntimeError(
            f"Refusing destructive downgrade of {revision}: public request references exist "
            "and a published catalog may point at them. Back up the database and set "
            f"{DESTRUCTIVE_OVERRIDE_ENV}={revision} to proceed."
        )
    op.execute("""
        DROP TABLE public_request_refs;
        DROP FUNCTION public_request_ref_fixed();
    """)
