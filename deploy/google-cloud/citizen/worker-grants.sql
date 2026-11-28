-- Run after the hosted grants in the citizen database as the local cluster admin.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'civiscope_worker') THEN
        CREATE ROLE civiscope_worker NOLOGIN;
    END IF;
END
$$;

REVOKE civiscope_runtime FROM citizen_worker;
GRANT civiscope_worker TO citizen_worker;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM civiscope_worker;
GRANT USAGE ON SCHEMA public TO civiscope_worker;

-- The worker checks the hosted markers, then claims jobs and publishes versions.
GRANT SELECT ON database_environment, platform_mode, identity_issuers, contributions, corrections,
    investigations, investigation_jobs, artifact_versions, run_artifacts, machine_versions
    TO civiscope_worker;
GRANT INSERT (id, request, investigation_id, kind) ON investigation_jobs TO civiscope_worker;
GRANT INSERT ON artifact_versions, run_artifacts, machine_versions TO civiscope_worker;
GRANT UPDATE (revision, applied_revision, current_version_record_id, applied_job_id)
    ON investigations TO civiscope_worker;
GRANT UPDATE (status, attempts, available_at, lease_until, lease_token, result,
    failure_reason, investigation, finished_at, assembly_manifest, machine_version_id,
    parent_version_record_id, snapshot_applied_job_id, snapshot_revision)
    ON investigation_jobs TO civiscope_worker;
