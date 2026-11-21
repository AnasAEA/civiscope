"""Install local principal, invitation and correction tables after investigation reassembly."""

from alembic import op

from civiscope_api.review.schema import create_correction_tables, create_principals

revision = "0007_investigation_access"
down_revision = "0006_investigation_reassembly"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind().connection.driver_connection
    create_principals(conn)
    op.execute("""
        CREATE TABLE invitation_capabilities (
            id uuid PRIMARY KEY,
            investigation_id uuid NOT NULL REFERENCES investigations(id),
            issued_by_principal_id uuid NOT NULL REFERENCES principals(id),
            recipient_principal_id uuid REFERENCES principals(id),
            token_digest text NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            CHECK (expires_at > created_at),
            UNIQUE (investigation_id, id, issued_by_principal_id)
        );

        ALTER TABLE contributions
            ADD COLUMN idempotency_key text,
            ADD COLUMN payload_fingerprint text,
            ADD COLUMN accepted_revision bigint,
            ADD CONSTRAINT contributions_invitation_scope
                FOREIGN KEY (investigation_id, invitation_id, attributed_by_principal_id)
                REFERENCES invitation_capabilities (investigation_id, id, issued_by_principal_id),
            ADD CONSTRAINT contributions_contributor_fk
                FOREIGN KEY (contributor_principal_id) REFERENCES principals(id),
            ADD CONSTRAINT contributions_attributor_fk
                FOREIGN KEY (attributed_by_principal_id) REFERENCES principals(id),
            ADD CONSTRAINT contributions_invitation_key
                UNIQUE (investigation_id, invitation_id, idempotency_key),
            DROP CONSTRAINT contributions_attribution,
            ADD CONSTRAINT contributions_attribution CHECK (
                (attribution_kind = 'anonymous' AND contributor_principal_id IS NULL
                    AND attributed_by_principal_id IS NULL AND attributed_at IS NULL
                    AND invitation_id IS NULL)
                OR (attribution_kind = 'development_bootstrap'
                    AND contributor_principal_id IS NOT NULL
                    AND attributed_by_principal_id IS NOT NULL AND attributed_at IS NOT NULL
                    AND invitation_id IS NULL)
                OR (attribution_kind = 'invitation' AND attributed_by_principal_id IS NOT NULL
                    AND attributed_at IS NOT NULL AND invitation_id IS NOT NULL)
            ),
            ADD CONSTRAINT contributions_invitation_replay CHECK (
                (invitation_id IS NULL AND idempotency_key IS NULL
                    AND payload_fingerprint IS NULL AND accepted_revision IS NULL)
                OR (invitation_id IS NOT NULL AND idempotency_key IS NOT NULL
                    AND payload_fingerprint IS NOT NULL AND accepted_revision IS NOT NULL
                    AND accepted_revision > 0)
            );
    """)
    create_correction_tables(conn)
    op.execute("""
        CREATE FUNCTION freeze_finished_job_output() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status NOT IN ('queued', 'running') AND (
                (NEW.status, NEW.request, NEW.result, NEW.investigation, NEW.machine_version_id)
                IS DISTINCT FROM
                (OLD.status, OLD.request, OLD.result, OLD.investigation, OLD.machine_version_id)
            ) THEN
                RAISE EXCEPTION 'the output of finished job % is frozen', OLD.id;
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER investigation_jobs_frozen_output BEFORE UPDATE ON investigation_jobs
            FOR EACH ROW EXECUTE FUNCTION freeze_finished_job_output();
    """)


def downgrade() -> None:
    # Principal attributions and correction history only exist from this revision onward.
    op.execute("""
        DROP TRIGGER investigation_jobs_frozen_output ON investigation_jobs;
        DROP FUNCTION freeze_finished_job_output();
        DROP TABLE corrections;
        DROP FUNCTION forbid_correction_rewrite();
        DROP TABLE principal_permissions;
        ALTER TABLE contributions DROP CONSTRAINT contributions_attribution;
        ALTER TABLE contributions DISABLE TRIGGER contributions_immutable;
        UPDATE contributions SET attribution_kind = 'anonymous', invitation_id = NULL,
            contributor_principal_id = NULL, attributed_by_principal_id = NULL,
            attributed_at = NULL,
            idempotency_key = NULL, payload_fingerprint = NULL, accepted_revision = NULL
        WHERE attribution_kind <> 'anonymous';
        ALTER TABLE contributions ENABLE TRIGGER contributions_immutable;
        ALTER TABLE contributions
            DROP CONSTRAINT contributions_invitation_scope,
            DROP CONSTRAINT contributions_contributor_fk,
            DROP CONSTRAINT contributions_attributor_fk,
            DROP CONSTRAINT contributions_invitation_key,
            DROP CONSTRAINT contributions_invitation_replay,
            DROP COLUMN idempotency_key,
            DROP COLUMN payload_fingerprint,
            DROP COLUMN accepted_revision,
            ADD CONSTRAINT contributions_attribution CHECK (
                (attribution_kind = 'anonymous' AND contributor_principal_id IS NULL
                    AND attributed_by_principal_id IS NULL AND attributed_at IS NULL)
                OR (attribution_kind <> 'anonymous' AND contributor_principal_id IS NOT NULL
                    AND attributed_by_principal_id IS NOT NULL AND attributed_at IS NOT NULL)
            );
        DROP TABLE invitation_capabilities;
        DROP TABLE principals;
    """)
