"""Hosted identity: provider subjects bound to principals, report grants and an audit trail.

- ``principal_identities`` maps a verified provider account (issuer, subject) to one principal.
  Only the operator tool writes it. ``tokens_valid_after`` and ``revoked_at`` are the revocation
  switches the API checks on every request.
- A hosted principal has no ``prn_`` credential, so ``principals.credential_digest`` may be null.
- ``report:create`` is a new permission, granted per collection only.
- ``hosted_identity`` is a new attribution kind: a report whose submitter was verified, so
  contributor and attributor are the same principal.
- ``audit_events`` is append-only, like ``corrections``.
- ``database_environment`` marks a hosted database (hosted/environment.py).
- The keys of principals, grants and identities can't change, so the runtime role's lock-only
  column grant (deploy/hosted-api/hosted-runtime-grants.sql) changes nothing.

DOWNGRADE GUARD: downgrading drops the identities, the audit trail and hosted attributions.
``downgrade()`` refuses while any of them exists unless
``CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0009_hosted_identity`` names this revision, so the switch
for another migration never covers this one (#74). With it, hosted reports become anonymous and
hosted principals are disabled with an unusable credential digest.
"""

import os

from alembic import op
from sqlalchemy import text

revision = "0009_hosted_identity"
down_revision = "0008_evidence_request_id"
branch_labels = None
depends_on = None

DESTRUCTIVE_OVERRIDE_ENV = "CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE"

PERMISSIONS_0007 = (
    "'investigation:read', 'invitation:manage', 'correction:write', 'endorsement:write'"
)
ATTRIBUTION_0007 = """
    (attribution_kind = 'anonymous' AND contributor_principal_id IS NULL
        AND attributed_by_principal_id IS NULL AND attributed_at IS NULL
        AND invitation_id IS NULL)
    OR (attribution_kind = 'development_bootstrap'
        AND contributor_principal_id IS NOT NULL
        AND attributed_by_principal_id IS NOT NULL AND attributed_at IS NOT NULL
        AND invitation_id IS NULL)
    OR (attribution_kind = 'invitation' AND attributed_by_principal_id IS NOT NULL
        AND attributed_at IS NOT NULL AND invitation_id IS NOT NULL)
"""


def upgrade() -> None:
    op.execute(f"""
        ALTER TABLE principals ALTER COLUMN credential_digest DROP NOT NULL;

        CREATE TABLE principal_identities (
            issuer text NOT NULL CHECK (length(issuer) BETWEEN 1 AND 200),
            subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 128),
            principal_id uuid NOT NULL UNIQUE REFERENCES principals(id),
            -- The operator's alias for invitation pickers. Never an address or a real name.
            label text CHECK (label IS NULL OR length(label) BETWEEN 1 AND 80),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            tokens_valid_after timestamptz,
            revoked_at timestamptz,
            PRIMARY KEY (issuer, subject)
        );

        ALTER TABLE principal_permissions
            DROP CONSTRAINT principal_permissions_permission_check,
            ADD CONSTRAINT principal_permissions_permission_check
                CHECK (permission IN ({PERMISSIONS_0007}, 'report:create')),
            ADD CONSTRAINT principal_permissions_report_scope
                CHECK (permission <> 'report:create' OR collection_id IS NOT NULL);

        ALTER TABLE contributions
            DROP CONSTRAINT contributions_attribution_kind_check,
            ADD CONSTRAINT contributions_attribution_kind_check CHECK (attribution_kind IN
                ('anonymous', 'development_bootstrap', 'invitation', 'hosted_identity')),
            DROP CONSTRAINT contributions_attribution,
            ADD CONSTRAINT contributions_attribution CHECK (
                {ATTRIBUTION_0007}
                OR (attribution_kind = 'hosted_identity'
                    AND contributor_principal_id IS NOT NULL
                    AND attributed_by_principal_id = contributor_principal_id
                    AND attributed_at IS NOT NULL AND invitation_id IS NULL)
            );
        CREATE INDEX contributions_by_contributor
            ON contributions (contributor_principal_id, created_at);

        CREATE TABLE audit_events (
            id uuid PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            actor_kind text NOT NULL CHECK (actor_kind IN ('principal', 'operator')),
            actor_principal_id uuid REFERENCES principals(id),
            actor_role text,
            action text NOT NULL CHECK (action ~ '^[a-z]+\\.[a-z]+$'),
            investigation_id uuid REFERENCES investigations(id),
            object_id uuid,
            detail jsonb NOT NULL DEFAULT '{{}}' CHECK (jsonb_typeof(detail) = 'object'),
            CHECK ((actor_kind = 'principal') = (actor_principal_id IS NOT NULL)),
            CHECK ((actor_kind = 'operator') = (actor_role IS NOT NULL))
        );
        CREATE INDEX audit_events_investigation ON audit_events (investigation_id, occurred_at);
        CREATE INDEX audit_events_object ON audit_events (object_id);
        CREATE FUNCTION forbid_audit_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Audit events are append-only';
        END;
        $$;
        CREATE TRIGGER audit_events_immutable BEFORE UPDATE OR DELETE ON audit_events
            FOR EACH ROW EXECUTE FUNCTION forbid_audit_rewrite();
        CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events
            FOR EACH STATEMENT EXECUTE FUNCTION forbid_audit_rewrite();

        -- One row at most, 'hosted', written once by the operator and never changed.
        CREATE TABLE database_environment (
            environment text PRIMARY KEY CHECK (environment = 'hosted'),
            marked_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE FUNCTION forbid_environment_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'The database environment marker never changes';
        END;
        $$;
        CREATE TRIGGER database_environment_immutable BEFORE UPDATE OR DELETE
            ON database_environment FOR EACH ROW EXECUTE FUNCTION forbid_environment_change();
        CREATE TRIGGER database_environment_no_truncate BEFORE TRUNCATE ON database_environment
            FOR EACH STATEMENT EXECUTE FUNCTION forbid_environment_change();

        -- Row locks (FOR SHARE) need UPDATE on one column. The runtime and read-only roles
        -- get it on these key columns only, and the keys can never actually change.
        CREATE FUNCTION forbid_key_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Keys of locked rows never change';
        END;
        $$;
        CREATE TRIGGER investigations_fixed_key BEFORE UPDATE OF id ON investigations
            FOR EACH ROW WHEN (OLD.id IS DISTINCT FROM NEW.id)
            EXECUTE FUNCTION forbid_key_change();
        CREATE TRIGGER principals_fixed_key BEFORE UPDATE OF id ON principals
            FOR EACH ROW WHEN (OLD.id IS DISTINCT FROM NEW.id)
            EXECUTE FUNCTION forbid_key_change();
        CREATE TRIGGER principal_permissions_fixed_key BEFORE UPDATE OF id
            ON principal_permissions FOR EACH ROW WHEN (OLD.id IS DISTINCT FROM NEW.id)
            EXECUTE FUNCTION forbid_key_change();
        CREATE TRIGGER principal_identities_fixed_key
            BEFORE UPDATE OF issuer, subject, principal_id ON principal_identities
            FOR EACH ROW WHEN (OLD.issuer IS DISTINCT FROM NEW.issuer
                OR OLD.subject IS DISTINCT FROM NEW.subject
                OR OLD.principal_id IS DISTINCT FROM NEW.principal_id)
            EXECUTE FUNCTION forbid_key_change();

        -- The runtime may revoke an invitation (UPDATE revoked_at). A revocation is final:
        -- the same grant must not let it clear or move one.
        CREATE FUNCTION forbid_unrevoke() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Invitation revocation is final';
        END;
        $$;
        CREATE TRIGGER invitation_revocation_final BEFORE UPDATE OF revoked_at
            ON invitation_capabilities FOR EACH ROW
            WHEN (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at)
            EXECUTE FUNCTION forbid_unrevoke();

        -- The runtime appends 'principal' rows. An 'operator' row only comes from a member of
        -- civiscope_operator (or the table owner, who could drop this trigger anyway), and it
        -- names the login that wrote it, whatever the insert said. Its own search_path: the
        -- session's temp schema comes first otherwise, and a temp pg_roles or pg_class would
        -- let any login pass for the operator.
        CREATE FUNCTION audit_operator_actor() RETURNS trigger LANGUAGE plpgsql
            SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.actor_kind = 'operator' THEN
                IF NOT (
                    pg_has_role(session_user,
                        (SELECT relowner FROM pg_class WHERE oid = TG_RELID), 'MEMBER')
                    OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_operator'
                               AND pg_has_role(session_user, oid, 'MEMBER'))
                ) THEN
                    RAISE EXCEPTION 'Operator audit events come from the operator role only';
                END IF;
                NEW.actor_role := session_user;
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER audit_events_operator_actor BEFORE INSERT ON audit_events
            FOR EACH ROW EXECUTE FUNCTION audit_operator_actor();
    """)


def downgrade() -> None:
    populated = (
        op.get_bind()
        .execute(
            text(
                """SELECT EXISTS (SELECT 1 FROM principal_identities)
                       OR EXISTS (SELECT 1 FROM database_environment)
                       OR EXISTS (SELECT 1 FROM audit_events)
                       OR EXISTS (SELECT 1 FROM principals WHERE credential_digest IS NULL)
                       OR EXISTS (SELECT 1 FROM principal_permissions
                                  WHERE permission = 'report:create')
                       OR EXISTS (SELECT 1 FROM contributions
                                  WHERE attribution_kind = 'hosted_identity')"""
            )
        )
        .scalar()
    )
    if populated and os.environ.get(DESTRUCTIVE_OVERRIDE_ENV) != revision:
        raise RuntimeError(
            f"Refusing destructive downgrade of {revision}: hosted identities, grants, "
            "attributions or audit events exist. Back up the database and set "
            f"{DESTRUCTIVE_OVERRIDE_ENV}={revision} to proceed."
        )
    op.execute(f"""
        DROP TRIGGER audit_events_operator_actor ON audit_events;
        DROP FUNCTION audit_operator_actor();
        DROP TRIGGER invitation_revocation_final ON invitation_capabilities;
        DROP FUNCTION forbid_unrevoke();
        DROP TRIGGER principal_identities_fixed_key ON principal_identities;
        DROP TRIGGER principal_permissions_fixed_key ON principal_permissions;
        DROP TRIGGER principals_fixed_key ON principals;
        DROP TRIGGER investigations_fixed_key ON investigations;
        DROP FUNCTION forbid_key_change();
        DROP TABLE database_environment;
        DROP FUNCTION forbid_environment_change();
        DROP TRIGGER audit_events_no_truncate ON audit_events;
        DROP TRIGGER audit_events_immutable ON audit_events;
        DROP FUNCTION forbid_audit_rewrite();
        DROP TABLE audit_events;
        DROP INDEX contributions_by_contributor;

        ALTER TABLE contributions DISABLE TRIGGER contributions_immutable;
        UPDATE contributions SET attribution_kind = 'anonymous', contributor_principal_id = NULL,
            attributed_by_principal_id = NULL, attributed_at = NULL
        WHERE attribution_kind = 'hosted_identity';
        ALTER TABLE contributions ENABLE TRIGGER contributions_immutable;
        ALTER TABLE contributions
            DROP CONSTRAINT contributions_attribution,
            ADD CONSTRAINT contributions_attribution CHECK ({ATTRIBUTION_0007}),
            DROP CONSTRAINT contributions_attribution_kind_check,
            ADD CONSTRAINT contributions_attribution_kind_check CHECK (attribution_kind IN
                ('anonymous', 'development_bootstrap', 'invitation'));

        DELETE FROM principal_permissions WHERE permission = 'report:create';
        ALTER TABLE principal_permissions
            DROP CONSTRAINT principal_permissions_report_scope,
            DROP CONSTRAINT principal_permissions_permission_check,
            ADD CONSTRAINT principal_permissions_permission_check
                CHECK (permission IN ({PERMISSIONS_0007}));

        DROP TABLE principal_identities;
        UPDATE principals SET enabled = false, credential_digest = 'hosted-disabled:' || id
        WHERE credential_digest IS NULL;
        ALTER TABLE principals ALTER COLUMN credential_digest SET NOT NULL;
    """)
