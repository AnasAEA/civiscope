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
    EXECUTE format('REVOKE CREATE ON SCHEMA %I FROM PUBLIC', current_schema());
    EXECUTE format(
        'GRANT USAGE ON SCHEMA %I TO civiscope_runtime, civiscope_operator, civiscope_read_only',
        current_schema()
    );
    EXECUTE format(
        'REVOKE ALL ON ALL TABLES IN SCHEMA %I '
        'FROM civiscope_runtime, civiscope_operator, civiscope_read_only',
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
