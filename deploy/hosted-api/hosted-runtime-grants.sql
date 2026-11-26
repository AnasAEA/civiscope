-- Database roles for the hosted API, worker and operator tool.
--
-- Run as the migration owner after `alembic upgrade head`, with search_path set to the schema
-- the API uses. The deployment creates the login roles and makes each one a member of exactly
-- one of these. Nothing here can change a table definition, and only the operator can change
-- who is enrolled, enabled or granted anything.
--
-- PostgreSQL needs UPDATE on at least one column before a role may take a row lock (FOR SHARE).
-- The runtime and read-only roles get it on key columns only, and migration 0009 makes those
-- keys impossible to change, so the grant is good for locking and nothing else.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_runtime') THEN
        CREATE ROLE civiscope_runtime NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_operator') THEN
        CREATE ROLE civiscope_operator NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_read_only') THEN
        CREATE ROLE civiscope_read_only NOLOGIN;
    END IF;
    -- Owns the citizen platform's SECURITY DEFINER functions (0011). Never a login.
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_registrar') THEN
        CREATE ROLE civiscope_registrar NOLOGIN;
    END IF;
    EXECUTE format('REVOKE CREATE ON SCHEMA %I FROM PUBLIC', current_schema());
    EXECUTE format(
        'GRANT USAGE ON SCHEMA %I '
        'TO civiscope_runtime, civiscope_operator, civiscope_read_only, civiscope_registrar',
        current_schema()
    );
    EXECUTE format(
        'REVOKE ALL ON ALL TABLES IN SCHEMA %I '
        'FROM civiscope_runtime, civiscope_operator, civiscope_read_only, civiscope_registrar',
        current_schema()
    );
END
$$;

-- API and worker. Append-only records: read and add, never change or remove.
GRANT SELECT, INSERT ON reports, receipts, contributions, artifact_versions, run_artifacts,
    machine_versions, corrections, audit_events TO civiscope_runtime;
GRANT SELECT, INSERT ON investigations, investigation_jobs, invitation_capabilities
    TO civiscope_runtime;
GRANT UPDATE (revision, applied_revision, current_version_record_id, applied_job_id)
    ON investigations TO civiscope_runtime;
GRANT UPDATE (status, attempts, available_at, lease_until, lease_token, result,
    failure_reason, investigation, finished_at, assembly_manifest, machine_version_id,
    parent_version_record_id, snapshot_applied_job_id, snapshot_revision)
    ON investigation_jobs TO civiscope_runtime;
-- A manager revoking an invitation through the API.
GRANT UPDATE (revoked_at) ON invitation_capabilities TO civiscope_runtime;
-- Who may do what: read and lock only.
GRANT SELECT, UPDATE (id) ON principals, principal_permissions TO civiscope_runtime;
GRANT SELECT, UPDATE (subject) ON principal_identities TO civiscope_runtime;
GRANT SELECT ON database_environment TO civiscope_runtime;

-- Read-only API (HOSTED_ACCESS_MODE=read_only), no worker. It reads what the read routes show
-- and locks on fixed keys, nothing else: no invitation secrets, no audit trail, and it can't
-- insert, update or delete anything. The API checks that on every connection and refuses to
-- start or answer with a login that could write.
GRANT SELECT ON reports, receipts, contributions, artifact_versions, run_artifacts,
    machine_versions, corrections, investigation_jobs TO civiscope_read_only;
GRANT SELECT, UPDATE (id) ON investigations, principals, principal_permissions
    TO civiscope_read_only;
GRANT SELECT, UPDATE (subject) ON principal_identities TO civiscope_read_only;
GRANT SELECT ON database_environment TO civiscope_read_only;

-- Public request references (0010): the operator publishes and withdraws, the API and the
-- read-only API resolve them, nobody else changes them (and the table refuses any other change).
-- The operator only names the three fixed columns: created_at takes its default, and a reference
-- is withdrawn by UPDATE, never inserted already withdrawn.
GRANT SELECT ON public_request_refs TO civiscope_runtime, civiscope_read_only;
GRANT SELECT, INSERT (ref, investigation_id, evidence_request_id), UPDATE (withdrawn_at)
    ON public_request_refs TO civiscope_operator;

-- Operator session over IAP: enrollment, grants, revocation and the hosted marker.
GRANT SELECT, INSERT ON principals, principal_identities, audit_events, database_environment
    TO civiscope_operator;
GRANT UPDATE (enabled, identity_verified) ON principals TO civiscope_operator;
GRANT UPDATE (revoked_at, tokens_valid_after, label) ON principal_identities TO civiscope_operator;
GRANT SELECT, INSERT, DELETE ON principal_permissions TO civiscope_operator;
GRANT SELECT ON investigations TO civiscope_operator;
-- mark-hosted refuses a database that ran the local bootstrap.
GRANT SELECT (attribution_kind) ON contributions TO civiscope_operator;

-- Citizen platform (0011). Nothing below changes what an invited (rehearsal) deployment can do:
-- the new tables stay empty there, and the functions refuse a database without the open marker.
-- The API and the read-only API read everything new (the read-only API serves GET /me, follows,
-- activity and the caller's own moderation requests). citizen_admin_grants is a security-invoker
-- view, read with the caller's own privileges.
GRANT SELECT ON identity_issuers, platform_mode, principal_handles, citizen_profiles,
    investigation_topics, investigation_follows, comments, comment_retractions,
    moderation_requests, moderation_resolutions, moderation_actions, content_states,
    account_restrictions, admin_grants, platform_controls, citizen_admin_grants
    TO civiscope_runtime, civiscope_read_only;
-- Participation and moderation rows the API appends.
GRANT INSERT ON investigation_topics, investigation_follows, comments, comment_retractions,
    moderation_requests, moderation_resolutions, moderation_actions, content_states,
    account_restrictions TO civiscope_runtime;
-- The only changes: the current moderation state, lifting a restriction (once), the pauses
-- (also what lets a write share-lock a pause row), and unfollowing.
GRANT UPDATE (hidden, locked, last_action_id) ON content_states TO civiscope_runtime;
GRANT UPDATE (lifted_at, lifted_by) ON account_restrictions TO civiscope_runtime;
-- updated_at as in the contract: the trigger sets it to clock_timestamp() whatever was sent.
GRANT UPDATE (enabled, updated_by, updated_at) ON platform_controls TO civiscope_runtime;
GRANT DELETE ON investigation_follows TO civiscope_runtime;

-- The four SECURITY DEFINER functions belong to civiscope_registrar, which holds exactly what
-- they write. EXECUTE: the runtime only. Named one by one on purpose: a REVOKE ... ON ALL
-- FUNCTIONS would also change the functions of earlier migrations.
GRANT SELECT, INSERT ON principals, principal_identities, principal_handles, citizen_profiles
    TO civiscope_registrar;
GRANT UPDATE (enabled, closed_at) ON principals TO civiscope_registrar;
GRANT UPDATE (revoked_at, tokens_valid_after) ON principal_identities TO civiscope_registrar;
GRANT DELETE ON citizen_profiles TO civiscope_registrar;
GRANT SELECT, DELETE ON investigation_follows TO civiscope_registrar;
GRANT INSERT ON audit_events TO civiscope_registrar;
GRANT SELECT ON platform_mode, identity_issuers, admin_grants, account_restrictions,
    citizen_admin_grants TO civiscope_registrar;
DO $$
DECLARE
    definer regprocedure;
BEGIN
    -- ALTER ... OWNER needs the new owner to have CREATE on the schema and this login to be
    -- able to act as it. CREATE is only needed for the ALTER, so it is taken back right after.
    EXECUTE format('GRANT civiscope_registrar TO %I', current_user);
    EXECUTE format('GRANT CREATE ON SCHEMA %I TO civiscope_registrar', current_schema());
    FOREACH definer IN ARRAY ARRAY[
        'register_citizen(text, text, text, text)'::regprocedure,
        'revoke_own_sessions(text, text)'::regprocedure,
        'close_citizen_account(text, text)'::regprocedure,
        'admin_cut_sessions(uuid, uuid)'::regprocedure
    ] LOOP
        EXECUTE format('ALTER FUNCTION %s OWNER TO civiscope_registrar', definer);
        EXECUTE format('REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC, civiscope_read_only, '
                       'civiscope_operator', definer);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO civiscope_runtime', definer);
    END LOOP;
    EXECUTE format('REVOKE CREATE ON SCHEMA %I FROM civiscope_registrar', current_schema());
END
$$;

-- Operator session over IAP: the open marker, trusted issuers, handles for accounts it binds in
-- an open database, and admin grants. Only the named columns: a grant's role and time, an
-- issuer's creation time and the marker's time take their defaults (and triggers).
GRANT SELECT, INSERT (mode) ON platform_mode TO civiscope_operator;
GRANT SELECT, INSERT (issuer, label), UPDATE (retired_at) ON identity_issuers
    TO civiscope_operator;
GRANT SELECT, INSERT (principal_id, handle) ON principal_handles TO civiscope_operator;
GRANT SELECT, INSERT (principal_id, permission), UPDATE (revoked_at) ON admin_grants
    TO civiscope_operator;
