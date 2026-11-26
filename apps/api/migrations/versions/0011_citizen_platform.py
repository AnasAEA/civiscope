"""Citizen platform (docs/architecture/citizen-platform-implementation.md): the whole P0 schema.

Additive. An invited (rehearsal) database gets the new tables, empty, and keeps working as
before: every new check that could refuse an existing write only applies once the database
carries the ``platform_mode`` marker, which only an open platform database has.

- ``identity_issuers``: the Firebase projects an open database trusts. Starts empty. In an open
  database an identity can only be added for a listed, current issuer (trigger, not a foreign
  key: invited databases bind identities without listing issuers, and must keep doing so).
- ``principals`` gains ``enrollment``, ``created_at`` and ``closed_at``. Closing is final and a
  closed principal is disabled.
- ``platform_mode``: one row, ``open``, written once by the operator, never changed.
- ``principal_handles`` (kept forever) and ``citizen_profiles`` (deleted when the account
  closes).
- Participation: ``investigation_topics``, the ``citizen`` attribution kind, follows, comments
  and their retractions.
- Moderation: requests, resolutions, actions, current content states, account restrictions,
  admin grants, platform controls (five pause switches, seeded here).
- ``citizen_admin_grants``: a security-invoker view of the admin grants that count right now.
  The triggers below and the API read the same definition.
- Four ``SECURITY DEFINER`` functions for the changes the runtime can't make itself:
  ``register_citizen``, ``revoke_own_sessions``, ``close_citizen_account``,
  ``admin_cut_sessions``. EXECUTE is revoked from PUBLIC here, function by function. The
  grants file gives it to the runtime and hands ownership to ``civiscope_registrar``. Every new
  function has a fixed ``search_path`` and schema-qualified names (the 0009 lesson), so the
  schema name is written into them at upgrade time.

Errors the API maps (SQLSTATE class CV, see citizen/policy.py): CV001 account closed, CV002 not
an open database, CV003 issuer not trusted, CV004 no free handle, CV005 identity retired, CV006
not registered, CV007 unknown account, CV010 closure needs the operator, CV011 suspended, CV020
not an administrator for this, CV021 target holds an admin grant.

DOWNGRADE GUARD: the migration seeds five ``platform_controls`` rows (all enabled, never
changed). Those alone don't block a downgrade. ``downgrade()`` refuses while anything real
exists: the open marker, an issuer, a self-service or closed principal, a citizen contribution,
any row in the other new tables, or a control an administrator changed. Override with
``CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0011_citizen_platform``: citizen contributions become
anonymous and self-service principals are disabled.
"""

import os
import re

from alembic import op
from sqlalchemy import text

revision = "0011_citizen_platform"
down_revision = "0010_public_request_refs"
branch_labels = None
depends_on = None

DESTRUCTIVE_OVERRIDE_ENV = "CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE"
# Two-key advisory lock class for "one registration per identity at a time". Nothing else in the
# code uses two-key advisory locks; admission uses the one-key form (hosted/admission.py).
REGISTRATION_LOCK_CLASS = 41_020_411

# The contributions constraints as 0007 and 0009 left them, restored by the downgrade.
ATTRIBUTION_0009 = """
    (attribution_kind = 'anonymous' AND contributor_principal_id IS NULL
        AND attributed_by_principal_id IS NULL AND attributed_at IS NULL
        AND invitation_id IS NULL)
    OR (attribution_kind = 'development_bootstrap'
        AND contributor_principal_id IS NOT NULL
        AND attributed_by_principal_id IS NOT NULL AND attributed_at IS NOT NULL
        AND invitation_id IS NULL)
    OR (attribution_kind = 'invitation' AND attributed_by_principal_id IS NOT NULL
        AND attributed_at IS NOT NULL AND invitation_id IS NOT NULL)
    OR (attribution_kind = 'hosted_identity'
        AND contributor_principal_id IS NOT NULL
        AND attributed_by_principal_id = contributor_principal_id
        AND attributed_at IS NOT NULL AND invitation_id IS NULL)
"""
KINDS_0009 = "'anonymous', 'development_bootstrap', 'invitation', 'hosted_identity'"
REPLAY_0007 = """
    (invitation_id IS NULL AND idempotency_key IS NULL
        AND payload_fingerprint IS NULL AND accepted_revision IS NULL)
    OR (invitation_id IS NOT NULL AND idempotency_key IS NOT NULL
        AND payload_fingerprint IS NOT NULL AND accepted_revision IS NOT NULL
        AND accepted_revision > 0)
"""
CITIZEN_ATTRIBUTION = """
    (attribution_kind = 'citizen'
        AND contributor_principal_id IS NOT NULL
        AND attributed_by_principal_id = contributor_principal_id
        AND attributed_at IS NOT NULL AND invitation_id IS NULL)
"""
CITIZEN_REPLAY = """
    (attribution_kind = 'citizen' AND invitation_id IS NULL AND idempotency_key IS NOT NULL
        AND payload_fingerprint IS NOT NULL AND accepted_revision IS NOT NULL
        AND accepted_revision > 0)
"""

# Every function this migration creates, with its argument types: the grants file names the
# same list. Trigger functions can't be called directly, but they get the same REVOKE.
DEFINER_FUNCTIONS = (
    "register_citizen(text, text, text, text)",
    "revoke_own_sessions(text, text)",
    "close_citizen_account(text, text)",
    "admin_cut_sessions(uuid, uuid)",
)
TRIGGER_FUNCTIONS = (
    "citizen_issuer_change()",
    "citizen_identity_issuer()",
    "citizen_principal_change()",
    "citizen_admin_grant_insert()",
    "citizen_admin_grant_change()",
    "citizen_restriction_insert()",
    "citizen_restriction_change()",
    "citizen_moderation_action_insert()",
    "citizen_resolution_insert()",
    "citizen_content_state()",
    "citizen_control_change()",
    "citizen_retraction_insert()",
)
NEW_TABLES = (
    "identity_issuers",
    "platform_mode",
    "principal_handles",
    "citizen_profiles",
    "investigation_topics",
    "investigation_follows",
    "comment_retractions",
    "comments",
    "content_states",
    "moderation_actions",
    "moderation_resolutions",
    "moderation_requests",
    "account_restrictions",
    "admin_grants",
    "platform_controls",
)

TABLES = """
    CREATE TABLE identity_issuers (
        issuer text PRIMARY KEY
            CHECK (issuer ~ '^https://securetoken\\.google\\.com/[a-z][a-z0-9-]{4,28}[a-z0-9]$'),
        label text NOT NULL CHECK (length(label) BETWEEN 1 AND 80),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        retired_at timestamptz
    );

    ALTER TABLE principals
        ADD COLUMN enrollment text NOT NULL DEFAULT 'operator'
            CHECK (enrollment IN ('operator', 'self_service')),
        ADD COLUMN created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        ADD COLUMN closed_at timestamptz,
        ADD CONSTRAINT principals_closed_disabled CHECK (closed_at IS NULL OR NOT enabled);

    CREATE TABLE platform_mode (
        mode text PRIMARY KEY CHECK (mode = 'open'),
        marked_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );

    CREATE TABLE principal_handles (
        principal_id uuid PRIMARY KEY REFERENCES principals(id),
        handle text NOT NULL UNIQUE CHECK (handle ~ '^citizen-[a-z0-9]{8}$')
    );

    CREATE TABLE citizen_profiles (
        principal_id uuid PRIMARY KEY REFERENCES principals(id),
        locale text NOT NULL CHECK (locale IN ('fr', 'en')),
        terms_version text NOT NULL CHECK (terms_version ~ '^[A-Za-z0-9._-]{1,40}$'),
        terms_accepted_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );

    CREATE TABLE investigation_topics (
        investigation_id uuid PRIMARY KEY REFERENCES investigations(id),
        title text NOT NULL CHECK (length(title) BETWEEN 8 AND 160 AND title = btrim(title)),
        created_by uuid NOT NULL REFERENCES principals(id),
        founding_contribution_id uuid NOT NULL UNIQUE REFERENCES contributions(id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    CREATE INDEX investigation_topics_by_creator ON investigation_topics (created_by, created_at);

    ALTER TABLE contributions
        DROP CONSTRAINT contributions_attribution_kind_check,
        ADD CONSTRAINT contributions_attribution_kind_check
            CHECK (attribution_kind IN (@KINDS_0009@, 'citizen')),
        DROP CONSTRAINT contributions_attribution,
        ADD CONSTRAINT contributions_attribution
            CHECK (@ATTRIBUTION_0009@ OR @CITIZEN_ATTRIBUTION@),
        DROP CONSTRAINT contributions_invitation_replay,
        ADD CONSTRAINT contributions_invitation_replay
            CHECK (@REPLAY_0007@ OR @CITIZEN_REPLAY@);
    CREATE UNIQUE INDEX contributions_citizen_key
        ON contributions (investigation_id, contributor_principal_id, idempotency_key)
        WHERE attribution_kind = 'citizen';

    CREATE TABLE investigation_follows (
        principal_id uuid NOT NULL REFERENCES principals(id),
        investigation_id uuid NOT NULL REFERENCES investigations(id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (principal_id, investigation_id)
    );

    CREATE TABLE comments (
        id uuid PRIMARY KEY,
        investigation_id uuid NOT NULL REFERENCES investigations(id),
        author_id uuid NOT NULL REFERENCES principals(id),
        target_kind text NOT NULL
            CHECK (target_kind IN ('version', 'relationship', 'evidence_request', 'correction')),
        version_record_id uuid,
        target_id text CHECK (target_id IS NULL OR length(target_id) BETWEEN 1 AND 200),
        reply_to uuid,
        stance text NOT NULL CHECK (stance IN ('supports', 'disputes', 'context', 'question')),
        body text NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
        idempotency_key text NOT NULL CHECK (idempotency_key ~ '^[A-Za-z0-9_-]{8,128}$'),
        payload_fingerprint text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE (author_id, idempotency_key),
        UNIQUE (investigation_id, id),
        CHECK ((target_kind = 'version') = (target_id IS NULL)),
        CHECK (target_kind = 'correction' OR version_record_id IS NOT NULL),
        FOREIGN KEY (investigation_id, reply_to) REFERENCES comments(investigation_id, id),
        FOREIGN KEY (investigation_id, version_record_id)
            REFERENCES machine_versions(investigation_id, version_record_id)
    );
    CREATE INDEX comments_by_author ON comments (author_id, created_at);
    CREATE INDEX comments_by_investigation ON comments (investigation_id, created_at);

    CREATE TABLE comment_retractions (
        comment_id uuid PRIMARY KEY REFERENCES comments(id),
        retracted_by uuid NOT NULL REFERENCES principals(id),
        retracted_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );

    CREATE TABLE moderation_requests (
        id uuid PRIMARY KEY,
        kind text NOT NULL CHECK (kind IN ('flag', 'dispute')),
        requester_id uuid NOT NULL REFERENCES principals(id),
        target_kind text NOT NULL CHECK (target_kind IN
            ('investigation', 'contribution', 'correction', 'comment', 'moderation_action')),
        target_id uuid NOT NULL,
        investigation_id uuid REFERENCES investigations(id),
        reason_code text NOT NULL CHECK (reason_code IN
            ('spam', 'abuse', 'personal_data', 'misleading', 'wrong_correction', 'other')),
        note text CHECK (note IS NULL OR length(note) BETWEEN 1 AND 1000),
        idempotency_key text NOT NULL CHECK (idempotency_key ~ '^[A-Za-z0-9_-]{8,128}$'),
        payload_fingerprint text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE (requester_id, idempotency_key),
        CHECK (kind = 'flag' OR target_kind IN ('correction', 'moderation_action'))
    );
    CREATE INDEX moderation_requests_by_requester
        ON moderation_requests (requester_id, created_at);
    CREATE INDEX moderation_requests_by_target ON moderation_requests (target_kind, target_id);

    CREATE TABLE moderation_resolutions (
        request_id uuid PRIMARY KEY REFERENCES moderation_requests(id),
        outcome text NOT NULL
            CHECK (outcome IN ('actioned', 'dismissed', 'upheld', 'overturned')),
        note text NOT NULL CHECK (length(note) BETWEEN 1 AND 1000),
        resolved_by uuid NOT NULL REFERENCES principals(id),
        resolved_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );

    CREATE TABLE moderation_actions (
        id uuid PRIMARY KEY,
        target_kind text NOT NULL CHECK (target_kind IN ('investigation', 'correction', 'comment')),
        target_id uuid NOT NULL,
        investigation_id uuid NOT NULL REFERENCES investigations(id),
        action text NOT NULL CHECK (action IN ('hide', 'restore', 'lock', 'unlock')),
        reason_code text NOT NULL CHECK (length(reason_code) BETWEEN 1 AND 40),
        note text NOT NULL CHECK (length(note) BETWEEN 1 AND 1000),
        actor_id uuid NOT NULL REFERENCES principals(id),
        request_id uuid REFERENCES moderation_requests(id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        CHECK (action NOT IN ('lock', 'unlock') OR target_kind = 'investigation')
    );
    CREATE INDEX moderation_actions_by_target
        ON moderation_actions (target_kind, target_id, created_at);

    CREATE TABLE content_states (
        target_kind text NOT NULL CHECK (target_kind IN ('investigation', 'correction', 'comment')),
        target_id uuid NOT NULL,
        hidden boolean NOT NULL DEFAULT false,
        locked boolean NOT NULL DEFAULT false,
        last_action_id uuid NOT NULL REFERENCES moderation_actions(id),
        PRIMARY KEY (target_kind, target_id)
    );

    CREATE TABLE account_restrictions (
        id uuid PRIMARY KEY,
        principal_id uuid NOT NULL REFERENCES principals(id),
        kind text NOT NULL CHECK (kind IN ('suspended', 'restricted')),
        reason_code text NOT NULL CHECK (length(reason_code) BETWEEN 1 AND 40),
        note text NOT NULL CHECK (length(note) BETWEEN 1 AND 1000),
        ends_at timestamptz,
        actor_id uuid NOT NULL REFERENCES principals(id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        lifted_at timestamptz,
        lifted_by uuid REFERENCES principals(id),
        CHECK ((lifted_at IS NULL) = (lifted_by IS NULL))
    );
    CREATE INDEX account_restrictions_by_principal ON account_restrictions (principal_id);

    CREATE TABLE admin_grants (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        principal_id uuid NOT NULL REFERENCES principals(id),
        permission text NOT NULL CHECK (permission IN ('admin:accounts', 'admin:moderation',
            'admin:investigations', 'admin:audit', 'admin:config')),
        granted_by_role text NOT NULL DEFAULT session_user,
        granted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        revoked_at timestamptz
    );
    CREATE UNIQUE INDEX admin_grants_current
        ON admin_grants (principal_id, permission) WHERE revoked_at IS NULL;

    CREATE TABLE platform_controls (
        key text PRIMARY KEY CHECK (key IN
            ('registration', 'investigations', 'contributions', 'corrections', 'comments')),
        enabled boolean NOT NULL DEFAULT true,
        updated_by uuid REFERENCES principals(id),
        updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    -- Seeded configuration: enabled, never touched (updated_by NULL). The downgrade guard treats
    -- exactly this state as "nothing to lose".
    INSERT INTO platform_controls (key) VALUES
        ('registration'), ('investigations'), ('contributions'), ('corrections'), ('comments');

    -- Admin grants that count right now: the grant is current and its holder is an enabled,
    -- verified, open person with a current sign-in identity and no suspension in force. In an
    -- open database the identity's issuer must be listed and not retired too (CitizenCaller.load
    -- refuses that sign-in, so the database must not accept the grant either). An invited
    -- database lists no issuers and keeps counting its identities as before.
    -- Security invoker, so each caller reads it with their own table privileges.
    CREATE VIEW citizen_admin_grants WITH (security_invoker = true) AS
        SELECT g.principal_id, g.permission
        FROM admin_grants g JOIN principals p ON p.id = g.principal_id
        WHERE g.revoked_at IS NULL
          AND p.kind = 'human' AND p.enabled AND p.identity_verified AND p.closed_at IS NULL
          AND EXISTS (SELECT 1 FROM principal_identities i
                      WHERE i.principal_id = p.id AND i.revoked_at IS NULL
                        AND (NOT EXISTS (SELECT 1 FROM platform_mode)
                             OR EXISTS (SELECT 1 FROM identity_issuers s
                                        WHERE s.issuer = i.issuer AND s.retired_at IS NULL)))
          AND NOT EXISTS (SELECT 1 FROM account_restrictions r
                          WHERE r.principal_id = p.id AND r.kind = 'suspended'
                            AND r.lifted_at IS NULL AND (r.ends_at IS NULL OR r.ends_at > now()));
"""

# Every function below has search_path pg_catalog, pg_temp and names our tables as @S@.table,
# @S@ being the quoted schema of this database.
TRIGGERS = """
    CREATE FUNCTION @S@.citizen_issuer_change() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF OLD.retired_at IS NOT NULL OR NEW.retired_at IS NULL
            OR (NEW.issuer, NEW.label, NEW.created_at)
                IS DISTINCT FROM (OLD.issuer, OLD.label, OLD.created_at) THEN
            RAISE EXCEPTION 'An issuer is only ever retired, once';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER identity_issuers_retire_only BEFORE UPDATE ON identity_issuers
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_issuer_change();
    CREATE TRIGGER identity_issuers_kept BEFORE DELETE ON identity_issuers
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER identity_issuers_no_truncate BEFORE TRUNCATE ON identity_issuers
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();

    -- Only in an open database: invited databases bind identities without listing issuers.
    CREATE FUNCTION @S@.citizen_identity_issuer() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF EXISTS (SELECT 1 FROM @S@.platform_mode)
            AND NOT EXISTS (SELECT 1 FROM @S@.identity_issuers s
                            WHERE s.issuer = NEW.issuer AND s.retired_at IS NULL) THEN
            RAISE EXCEPTION 'An open platform only binds identities of a listed, current issuer';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER principal_identities_listed_issuer BEFORE INSERT ON principal_identities
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_identity_issuer();

    CREATE FUNCTION @S@.citizen_principal_change() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NEW.enrollment IS DISTINCT FROM OLD.enrollment
            OR NEW.created_at IS DISTINCT FROM OLD.created_at
            OR (OLD.closed_at IS NOT NULL AND NEW.closed_at IS DISTINCT FROM OLD.closed_at) THEN
            RAISE EXCEPTION 'Enrollment and creation time never change, and closing is final';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER principals_citizen_fixed
        BEFORE UPDATE OF enrollment, created_at, closed_at ON principals
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_principal_change();

    CREATE TRIGGER platform_mode_immutable BEFORE UPDATE OR DELETE ON platform_mode
        FOR EACH ROW EXECUTE FUNCTION forbid_environment_change();
    CREATE TRIGGER platform_mode_no_truncate BEFORE TRUNCATE ON platform_mode
        FOR EACH STATEMENT EXECUTE FUNCTION forbid_environment_change();

    -- Append-only tables, and the parts of the others that never change.
    CREATE TRIGGER principal_handles_fixed BEFORE UPDATE OR DELETE ON principal_handles
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER principal_handles_no_truncate BEFORE TRUNCATE ON principal_handles
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER citizen_profiles_no_update BEFORE UPDATE ON citizen_profiles
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER citizen_profiles_no_truncate BEFORE TRUNCATE ON citizen_profiles
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER investigation_follows_no_update BEFORE UPDATE ON investigation_follows
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER investigation_topics_append_only BEFORE UPDATE OR DELETE
        ON investigation_topics FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER investigation_topics_no_truncate BEFORE TRUNCATE ON investigation_topics
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER comments_append_only BEFORE UPDATE OR DELETE ON comments
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER comments_no_truncate BEFORE TRUNCATE ON comments
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER comment_retractions_append_only BEFORE UPDATE OR DELETE
        ON comment_retractions FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER comment_retractions_no_truncate BEFORE TRUNCATE ON comment_retractions
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER moderation_requests_append_only BEFORE UPDATE OR DELETE
        ON moderation_requests FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER moderation_requests_no_truncate BEFORE TRUNCATE ON moderation_requests
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER moderation_resolutions_append_only BEFORE UPDATE OR DELETE
        ON moderation_resolutions FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER moderation_resolutions_no_truncate BEFORE TRUNCATE ON moderation_resolutions
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER moderation_actions_append_only BEFORE UPDATE OR DELETE
        ON moderation_actions FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER moderation_actions_no_truncate BEFORE TRUNCATE ON moderation_actions
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER content_states_kept BEFORE DELETE ON content_states
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER content_states_no_truncate BEFORE TRUNCATE ON content_states
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER account_restrictions_kept BEFORE DELETE ON account_restrictions
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER account_restrictions_no_truncate BEFORE TRUNCATE ON account_restrictions
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER admin_grants_kept BEFORE DELETE ON admin_grants
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER admin_grants_no_truncate BEFORE TRUNCATE ON admin_grants
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER platform_controls_kept BEFORE INSERT OR DELETE ON platform_controls
        FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
    CREATE TRIGGER platform_controls_no_truncate BEFORE TRUNCATE ON platform_controls
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();

    -- Admin grants come from the operator role (or the table owner), only for an enabled,
    -- verified, open person, and name the login that wrote them whatever the insert said.
    CREATE FUNCTION @S@.citizen_admin_grant_insert() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NOT (
            pg_has_role(session_user,
                (SELECT relowner FROM pg_class WHERE oid = TG_RELID), 'MEMBER')
            OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_operator'
                       AND pg_has_role(session_user, oid, 'MEMBER'))
        ) THEN
            RAISE EXCEPTION 'Admin grants come from the operator role only';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM @S@.principals p WHERE p.id = NEW.principal_id
                       AND p.kind = 'human' AND p.enabled AND p.identity_verified
                       AND p.closed_at IS NULL) THEN
            RAISE EXCEPTION 'An admin grant needs an enabled, verified, open person';
        END IF;
        IF NEW.revoked_at IS NOT NULL THEN
            RAISE EXCEPTION 'An admin grant is never inserted revoked';
        END IF;
        NEW.granted_by_role := session_user;
        NEW.granted_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER admin_grants_operator_only BEFORE INSERT ON admin_grants
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_admin_grant_insert();

    CREATE FUNCTION @S@.citizen_admin_grant_change() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL
            OR (NEW.id, NEW.principal_id, NEW.permission, NEW.granted_by_role, NEW.granted_at)
                IS DISTINCT FROM
               (OLD.id, OLD.principal_id, OLD.permission, OLD.granted_by_role, OLD.granted_at)
        THEN
            RAISE EXCEPTION 'An admin grant is only ever revoked, once';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER admin_grants_revocation_final BEFORE UPDATE ON admin_grants
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_admin_grant_change();

    -- Restrictions: by an active holder of admin:accounts, never on someone holding an admin
    -- grant (removing an administrator is the operator's job), lifted once.
    CREATE FUNCTION @S@.citizen_restriction_insert() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM @S@.citizen_admin_grants g
                       WHERE g.principal_id = NEW.actor_id
                         AND g.permission = 'admin:accounts') THEN
            RAISE EXCEPTION 'Restrictions need an active admin:accounts grant';
        END IF;
        IF EXISTS (SELECT 1 FROM @S@.admin_grants g
                   WHERE g.principal_id = NEW.principal_id AND g.revoked_at IS NULL) THEN
            RAISE EXCEPTION 'Administrator accounts are managed by the operator';
        END IF;
        IF NEW.lifted_at IS NOT NULL OR NEW.lifted_by IS NOT NULL THEN
            RAISE EXCEPTION 'A restriction is never inserted lifted';
        END IF;
        NEW.created_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER account_restrictions_by_admin BEFORE INSERT ON account_restrictions
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_restriction_insert();

    CREATE FUNCTION @S@.citizen_restriction_change() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF OLD.lifted_at IS NOT NULL OR NEW.lifted_at IS NULL OR NEW.lifted_by IS NULL
            OR (NEW.id, NEW.principal_id, NEW.kind, NEW.reason_code, NEW.note, NEW.ends_at,
                NEW.actor_id, NEW.created_at)
                IS DISTINCT FROM
               (OLD.id, OLD.principal_id, OLD.kind, OLD.reason_code, OLD.note, OLD.ends_at,
                OLD.actor_id, OLD.created_at)
        THEN
            RAISE EXCEPTION 'A restriction is only ever lifted, once';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM @S@.citizen_admin_grants g
                       WHERE g.principal_id = NEW.lifted_by
                         AND g.permission = 'admin:accounts') THEN
            RAISE EXCEPTION 'Lifting needs an active admin:accounts grant';
        END IF;
        NEW.lifted_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER account_restrictions_lift_once BEFORE UPDATE ON account_restrictions
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_restriction_change();

    CREATE FUNCTION @S@.citizen_moderation_action_insert() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    DECLARE
        needed text;
    BEGIN
        needed := CASE WHEN NEW.action IN ('lock', 'unlock') THEN 'admin:investigations'
                       ELSE 'admin:moderation' END;
        IF NOT EXISTS (SELECT 1 FROM @S@.citizen_admin_grants g
                       WHERE g.principal_id = NEW.actor_id AND g.permission = needed) THEN
            RAISE EXCEPTION 'This moderation action needs an active % grant', needed;
        END IF;
        IF (NEW.target_kind = 'investigation' AND NEW.target_id <> NEW.investigation_id)
            OR (NEW.target_kind = 'correction' AND NOT EXISTS (
                SELECT 1 FROM @S@.corrections c
                WHERE c.id = NEW.target_id AND c.investigation_id = NEW.investigation_id))
            OR (NEW.target_kind = 'comment' AND NOT EXISTS (
                SELECT 1 FROM @S@.comments c
                WHERE c.id = NEW.target_id AND c.investigation_id = NEW.investigation_id))
        THEN
            RAISE EXCEPTION 'The moderation target is not in this investigation';
        END IF;
        NEW.created_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER moderation_actions_by_admin BEFORE INSERT ON moderation_actions
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_moderation_action_insert();

    CREATE FUNCTION @S@.citizen_resolution_insert() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    DECLARE
        request_kind text;
    BEGIN
        SELECT r.kind INTO request_kind FROM @S@.moderation_requests r WHERE r.id = NEW.request_id;
        IF NOT EXISTS (SELECT 1 FROM @S@.citizen_admin_grants g
                       WHERE g.principal_id = NEW.resolved_by
                         AND g.permission = 'admin:moderation') THEN
            RAISE EXCEPTION 'Resolving needs an active admin:moderation grant';
        END IF;
        IF (request_kind = 'flag' AND NEW.outcome NOT IN ('actioned', 'dismissed'))
            OR (request_kind = 'dispute'
                AND NEW.outcome NOT IN ('upheld', 'overturned', 'dismissed')) THEN
            RAISE EXCEPTION 'Outcome % does not apply to a %', NEW.outcome, request_kind;
        END IF;
        NEW.resolved_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER moderation_resolutions_by_admin BEFORE INSERT ON moderation_resolutions
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_resolution_insert();

    -- The current state only ever follows the newest action on that target.
    CREATE FUNCTION @S@.citizen_content_state() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    DECLARE
        latest record;
        want_hidden boolean := false;
        want_locked boolean := false;
    BEGIN
        SELECT a.* INTO latest FROM @S@.moderation_actions a WHERE a.id = NEW.last_action_id;
        IF latest.target_kind IS DISTINCT FROM NEW.target_kind
            OR latest.target_id IS DISTINCT FROM NEW.target_id THEN
            RAISE EXCEPTION 'The action is about another target';
        END IF;
        IF EXISTS (SELECT 1 FROM @S@.moderation_actions a
                   WHERE a.target_kind = latest.target_kind AND a.target_id = latest.target_id
                     AND (a.created_at, a.id) > (latest.created_at, latest.id)) THEN
            RAISE EXCEPTION 'Only the newest action sets the state';
        END IF;
        IF TG_OP = 'UPDATE' THEN
            IF NEW.last_action_id = OLD.last_action_id
                OR (NEW.target_kind, NEW.target_id) IS DISTINCT FROM
                   (OLD.target_kind, OLD.target_id) THEN
                RAISE EXCEPTION 'A state changes with a new action on the same target';
            END IF;
            want_hidden := OLD.hidden;
            want_locked := OLD.locked;
        END IF;
        CASE latest.action
            WHEN 'hide' THEN want_hidden := true;
            WHEN 'restore' THEN want_hidden := false;
            WHEN 'lock' THEN want_locked := true;
            WHEN 'unlock' THEN want_locked := false;
        END CASE;
        IF NEW.hidden IS DISTINCT FROM want_hidden OR NEW.locked IS DISTINCT FROM want_locked THEN
            RAISE EXCEPTION 'The state must follow its action';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER content_states_follow_actions BEFORE INSERT OR UPDATE ON content_states
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_content_state();

    CREATE FUNCTION @S@.citizen_control_change() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NEW.key IS DISTINCT FROM OLD.key THEN
            RAISE EXCEPTION 'Platform control keys never change';
        END IF;
        IF NEW.updated_by IS NULL OR NOT EXISTS (
            SELECT 1 FROM @S@.citizen_admin_grants g
            WHERE g.principal_id = NEW.updated_by AND g.permission = 'admin:config') THEN
            RAISE EXCEPTION 'Platform controls need an active admin:config grant';
        END IF;
        NEW.updated_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER platform_controls_by_admin BEFORE UPDATE ON platform_controls
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_control_change();

    CREATE FUNCTION @S@.citizen_retraction_insert() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM @S@.comments c
                       WHERE c.id = NEW.comment_id AND c.author_id = NEW.retracted_by) THEN
            RAISE EXCEPTION 'Only the author retracts a comment';
        END IF;
        NEW.retracted_at := clock_timestamp();
        RETURN NEW;
    END $$;
    CREATE TRIGGER comment_retractions_by_author BEFORE INSERT ON comment_retractions
        FOR EACH ROW EXECUTE FUNCTION @S@.citizen_retraction_insert();
"""

# The runtime can't write principals, identities, handles or profiles. These four functions do
# exactly the changes it needs, nothing else, and only in an open database. They trust the
# issuer, subject and actor the API passes (see citizen-platform.md, "Two honest limits").
#
# LOCK ORDER: identities before the principal, everywhere. A request in progress holds its own
# identity FOR SHARE and then its principal FOR SHARE (CitizenCaller.load, and
# hosted/enrollment.py for invited callers). A change that locked the principal first and then
# updated the identity would wait for such a request while it waits for the change: AB-BA.
# So each function reads the account's principal_id unlocked (0009 makes it immutable), locks
# all of that account's identities in (issuer, subject) order, then the principal, and only
# then reads what it decides on. An administrator is never a target, and that is refused
# before any lock: two administrators acting on each other would otherwise each hold their own
# rows and wait for the other's. The API calls revoke_own_sessions and close_citizen_account
# without locking the caller first (load(conn, False)): two requests of one person that both
# hold their identity FOR SHARE and then both ask for FOR UPDATE would deadlock.
FUNCTIONS = """
    CREATE FUNCTION @S@.register_citizen(
        p_issuer text, p_subject text, p_terms_version text, p_locale text
    ) RETURNS TABLE (registered_principal_id uuid, registered_handle text, created boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE
        found_principal uuid;
        found_revoked timestamptz;
        found_closed timestamptz;
        new_principal uuid;
        new_handle text;
        attempt integer := 0;
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM @S@.platform_mode) THEN
            RAISE EXCEPTION 'Citizen accounts need an open platform database'
                USING ERRCODE = 'CV002';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM @S@.identity_issuers s
                       WHERE s.issuer = p_issuer AND s.retired_at IS NULL) THEN
            RAISE EXCEPTION 'Issuer is not trusted' USING ERRCODE = 'CV003';
        END IF;
        -- One registration per identity at a time: a parallel first registration waits here
        -- and then finds the first one, as a replay.
        PERFORM pg_advisory_xact_lock(@LOCK_CLASS@, hashtext(p_issuer || ' ' || p_subject));
        SELECT i.principal_id, i.revoked_at, p.closed_at
            INTO found_principal, found_revoked, found_closed
        FROM @S@.principal_identities i JOIN @S@.principals p ON p.id = i.principal_id
        WHERE i.issuer = p_issuer AND i.subject = p_subject;
        IF FOUND THEN
            IF found_closed IS NOT NULL THEN
                RAISE EXCEPTION 'Account closed' USING ERRCODE = 'CV001';
            END IF;
            IF found_revoked IS NOT NULL THEN
                RAISE EXCEPTION 'Identity retired' USING ERRCODE = 'CV005';
            END IF;
            SELECT h.handle INTO new_handle FROM @S@.principal_handles h
            WHERE h.principal_id = found_principal;
            IF new_handle IS NULL THEN
                RAISE EXCEPTION 'Account has no handle' USING ERRCODE = 'CV004';
            END IF;
            RETURN QUERY SELECT found_principal, new_handle, false;
            RETURN;
        END IF;

        new_principal := gen_random_uuid();
        INSERT INTO @S@.principals (id, kind, credential_digest, enabled, identity_verified,
                                    enrollment)
        VALUES (new_principal, 'human', NULL, true, false, 'self_service');
        INSERT INTO @S@.principal_identities (issuer, subject, principal_id)
        VALUES (p_issuer, p_subject, new_principal);
        LOOP
            attempt := attempt + 1;
            new_handle := 'citizen-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 8);
            BEGIN
                INSERT INTO @S@.principal_handles (principal_id, handle)
                VALUES (new_principal, new_handle);
                EXIT;
            EXCEPTION WHEN unique_violation THEN
                IF attempt >= 5 THEN
                    RAISE EXCEPTION 'No free handle after 5 tries' USING ERRCODE = 'CV004';
                END IF;
            END;
        END LOOP;
        INSERT INTO @S@.citizen_profiles (principal_id, locale, terms_version)
        VALUES (new_principal, p_locale, p_terms_version);
        INSERT INTO @S@.audit_events (id, actor_kind, actor_principal_id, action, object_id)
        VALUES (gen_random_uuid(), 'principal', new_principal, 'identity.registered',
                new_principal);
        RETURN QUERY SELECT new_principal, new_handle, true;
    END $$;

    CREATE FUNCTION @S@.revoke_own_sessions(p_issuer text, p_subject text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE
        account_id uuid;
        account_closed timestamptz;
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM @S@.platform_mode) THEN
            RAISE EXCEPTION 'Citizen accounts need an open platform database'
                USING ERRCODE = 'CV002';
        END IF;
        SELECT i.principal_id INTO account_id FROM @S@.principal_identities i
        WHERE i.issuer = p_issuer AND i.subject = p_subject;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Registration required' USING ERRCODE = 'CV006';
        END IF;
        -- After the writes in progress for this account (see LOCK ORDER).
        PERFORM 1 FROM @S@.principal_identities i WHERE i.principal_id = account_id
        ORDER BY i.issuer, i.subject FOR UPDATE;
        SELECT p.closed_at INTO account_closed FROM @S@.principals p
        WHERE p.id = account_id FOR UPDATE;
        IF account_closed IS NOT NULL THEN
            RAISE EXCEPTION 'Account closed' USING ERRCODE = 'CV001';
        END IF;
        -- Suspended accounts may cut their own sessions too: a stolen session must stop.
        UPDATE @S@.principal_identities
        SET tokens_valid_after = greatest(coalesce(tokens_valid_after, '-infinity'),
                                          clock_timestamp())
        WHERE issuer = p_issuer AND subject = p_subject AND revoked_at IS NULL;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Identity retired' USING ERRCODE = 'CV005';
        END IF;
        INSERT INTO @S@.audit_events (id, actor_kind, actor_principal_id, action, object_id)
        VALUES (gen_random_uuid(), 'principal', account_id, 'sessions.revoked', account_id);
    END $$;

    CREATE FUNCTION @S@.close_citizen_account(p_issuer text, p_subject text) RETURNS uuid
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE
        account_id uuid;
        account_revoked timestamptz;
        account_enrollment text;
        account_closed timestamptz;
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM @S@.platform_mode) THEN
            RAISE EXCEPTION 'Citizen accounts need an open platform database'
                USING ERRCODE = 'CV002';
        END IF;
        SELECT i.principal_id INTO account_id
        FROM @S@.principal_identities i WHERE i.issuer = p_issuer AND i.subject = p_subject;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Registration required' USING ERRCODE = 'CV006';
        END IF;
        -- See LOCK ORDER. revoked_at is read only once the identity is locked: an operator's
        -- unbind committed meanwhile is seen, and one still running waits for this.
        PERFORM 1 FROM @S@.principal_identities i WHERE i.principal_id = account_id
        ORDER BY i.issuer, i.subject FOR UPDATE;
        SELECT i.revoked_at INTO account_revoked
        FROM @S@.principal_identities i WHERE i.issuer = p_issuer AND i.subject = p_subject;
        SELECT p.enrollment, p.closed_at INTO account_enrollment, account_closed
        FROM @S@.principals p WHERE p.id = account_id FOR UPDATE;
        IF account_closed IS NOT NULL THEN
            RAISE EXCEPTION 'Account closed' USING ERRCODE = 'CV001';
        END IF;
        IF account_revoked IS NOT NULL THEN
            RAISE EXCEPTION 'Identity retired' USING ERRCODE = 'CV005';
        END IF;
        IF account_enrollment <> 'self_service' OR EXISTS (
            SELECT 1 FROM @S@.admin_grants g
            WHERE g.principal_id = account_id AND g.revoked_at IS NULL
        ) THEN
            RAISE EXCEPTION 'Account closure needs the operator' USING ERRCODE = 'CV010';
        END IF;
        IF EXISTS (SELECT 1 FROM @S@.account_restrictions r
                   WHERE r.principal_id = account_id AND r.kind = 'suspended'
                     AND r.lifted_at IS NULL
                     AND (r.ends_at IS NULL OR r.ends_at > now())) THEN
            RAISE EXCEPTION 'Account suspended' USING ERRCODE = 'CV011';
        END IF;
        -- Every identity of the account, and never a revocation that is already there.
        UPDATE @S@.principal_identities SET revoked_at = clock_timestamp()
        WHERE principal_id = account_id AND revoked_at IS NULL;
        UPDATE @S@.principals SET enabled = false, closed_at = clock_timestamp()
        WHERE id = account_id;
        DELETE FROM @S@.citizen_profiles WHERE principal_id = account_id;
        DELETE FROM @S@.investigation_follows WHERE principal_id = account_id;
        INSERT INTO @S@.audit_events (id, actor_kind, actor_principal_id, action, object_id)
        VALUES (gen_random_uuid(), 'principal', account_id, 'account.closed', account_id);
        RETURN account_id;
    END $$;

    CREATE FUNCTION @S@.admin_cut_sessions(p_actor uuid, p_target uuid) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM @S@.platform_mode) THEN
            RAISE EXCEPTION 'Citizen accounts need an open platform database'
                USING ERRCODE = 'CV002';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM @S@.citizen_admin_grants g
                       WHERE g.principal_id = p_actor AND g.permission = 'admin:accounts') THEN
            RAISE EXCEPTION 'Administrator access required' USING ERRCODE = 'CV020';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM @S@.principals p WHERE p.id = p_target) THEN
            RAISE EXCEPTION 'Resource not found' USING ERRCODE = 'CV007';
        END IF;
        -- Before any lock, then again under the locks for a grant added meanwhile.
        IF EXISTS (SELECT 1 FROM @S@.admin_grants g
                   WHERE g.principal_id = p_target AND g.revoked_at IS NULL) THEN
            RAISE EXCEPTION 'Administrator accounts are managed by the operator'
                USING ERRCODE = 'CV021';
        END IF;
        PERFORM 1 FROM @S@.principal_identities i WHERE i.principal_id = p_target
        ORDER BY i.issuer, i.subject FOR UPDATE;
        PERFORM 1 FROM @S@.principals p WHERE p.id = p_target FOR UPDATE;
        IF EXISTS (SELECT 1 FROM @S@.admin_grants g
                   WHERE g.principal_id = p_target AND g.revoked_at IS NULL) THEN
            RAISE EXCEPTION 'Administrator accounts are managed by the operator'
                USING ERRCODE = 'CV021';
        END IF;
        UPDATE @S@.principal_identities
        SET tokens_valid_after = greatest(coalesce(tokens_valid_after, '-infinity'),
                                          clock_timestamp())
        WHERE principal_id = p_target AND revoked_at IS NULL;
        INSERT INTO @S@.audit_events (id, actor_kind, actor_principal_id, action, object_id)
        VALUES (gen_random_uuid(), 'principal', p_actor, 'sessions.cut', p_target);
    END $$;
"""


def _quoted_schema() -> str:
    schema = op.get_bind().execute(text("SELECT current_schema()")).scalar()
    # Written into function bodies, so only a plain identifier is accepted.
    if not schema or not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
        raise RuntimeError(f"0011 needs a plain lowercase schema name, got {schema!r}")
    return f'"{schema}"'


def _fill(ddl: str, schema: str) -> str:
    replacements = {
        "@S@": schema,
        "@LOCK_CLASS@": str(REGISTRATION_LOCK_CLASS),
        "@KINDS_0009@": KINDS_0009,
        "@ATTRIBUTION_0009@": f"({ATTRIBUTION_0009})",
        "@CITIZEN_ATTRIBUTION@": CITIZEN_ATTRIBUTION,
        "@REPLAY_0007@": f"({REPLAY_0007})",
        "@CITIZEN_REPLAY@": CITIZEN_REPLAY,
    }
    for marker, value in replacements.items():
        ddl = ddl.replace(marker, value)
    if re.search(r"@[A-Z_0-9]+@", ddl):
        raise RuntimeError("0011 left a placeholder unfilled")
    return ddl


def upgrade() -> None:
    schema = _quoted_schema()
    # The raw driver connection: no bind-parameter parsing of colons or percent signs.
    conn = op.get_bind().connection.driver_connection
    conn.execute(_fill(TABLES, schema))
    conn.execute(_fill(TRIGGERS, schema))
    conn.execute(_fill(FUNCTIONS, schema))
    # PostgreSQL gives EXECUTE to PUBLIC on every new function. Taken back here one function
    # at a time: a blanket REVOKE would also change functions that earlier migrations created.
    for signature in DEFINER_FUNCTIONS + TRIGGER_FUNCTIONS:
        conn.execute(f"REVOKE EXECUTE ON FUNCTION {schema}.{signature} FROM PUBLIC")


REAL_DATA = """
    SELECT EXISTS (SELECT 1 FROM platform_mode)
        OR EXISTS (SELECT 1 FROM identity_issuers)
        OR EXISTS (SELECT 1 FROM principals
                   WHERE enrollment <> 'operator' OR closed_at IS NOT NULL)
        OR EXISTS (SELECT 1 FROM contributions WHERE attribution_kind = 'citizen')
        OR EXISTS (SELECT 1 FROM platform_controls WHERE NOT enabled OR updated_by IS NOT NULL)
        @OTHER_TABLES@
"""


def downgrade() -> None:
    others = "\n".join(
        f"OR EXISTS (SELECT 1 FROM {table})"
        for table in NEW_TABLES
        if table not in ("platform_mode", "identity_issuers", "platform_controls")
    )
    populated = op.get_bind().execute(text(REAL_DATA.replace("@OTHER_TABLES@", others))).scalar()
    if populated and os.environ.get(DESTRUCTIVE_OVERRIDE_ENV) != revision:
        raise RuntimeError(
            f"Refusing destructive downgrade of {revision}: citizen accounts, participation, "
            "moderation, admin grants, issuers, the open marker or changed controls exist. "
            f"Back up the database and set {DESTRUCTIVE_OVERRIDE_ENV}={revision} to proceed."
        )
    schema = _quoted_schema()
    conn = op.get_bind().connection.driver_connection
    functions = "\n".join(f"DROP FUNCTION {schema}.{signature};" for signature in DEFINER_FUNCTIONS)
    trigger_functions = "\n".join(
        f"DROP FUNCTION {schema}.{signature};" for signature in TRIGGER_FUNCTIONS
    )
    tables = "\n".join(f"DROP TABLE {table};" for table in NEW_TABLES)
    conn.execute(
        _fill(
            f"""
        {functions}
        DROP TRIGGER principals_citizen_fixed ON principals;
        DROP TRIGGER principal_identities_listed_issuer ON principal_identities;
        DROP VIEW citizen_admin_grants;
        {tables}
        {trigger_functions}

        -- Only reached with the override: citizen contributions lose their attribution like
        -- hosted ones do in 0009, and self-registered accounts can't act any more.
        DROP INDEX contributions_citizen_key;
        ALTER TABLE contributions DISABLE TRIGGER contributions_immutable;
        UPDATE contributions SET attribution_kind = 'anonymous', contributor_principal_id = NULL,
            attributed_by_principal_id = NULL, attributed_at = NULL, idempotency_key = NULL,
            payload_fingerprint = NULL, accepted_revision = NULL
        WHERE attribution_kind = 'citizen';
        ALTER TABLE contributions ENABLE TRIGGER contributions_immutable;
        ALTER TABLE contributions
            DROP CONSTRAINT contributions_invitation_replay,
            ADD CONSTRAINT contributions_invitation_replay CHECK (@REPLAY_0007@),
            DROP CONSTRAINT contributions_attribution,
            ADD CONSTRAINT contributions_attribution CHECK (@ATTRIBUTION_0009@),
            DROP CONSTRAINT contributions_attribution_kind_check,
            ADD CONSTRAINT contributions_attribution_kind_check
                CHECK (attribution_kind IN (@KINDS_0009@));

        UPDATE principals SET enabled = false WHERE enrollment = 'self_service';
        ALTER TABLE principals
            DROP CONSTRAINT principals_closed_disabled,
            DROP COLUMN closed_at,
            DROP COLUMN created_at,
            DROP COLUMN enrollment;
    """,
            schema,
        )
    )
