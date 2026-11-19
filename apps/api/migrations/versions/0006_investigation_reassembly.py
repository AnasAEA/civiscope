"""Reassemble jobs: one investigation version built from all its contributions (#38, part 2).

A contribution job collects one contribution's pages. A reassemble job collects nothing: it builds
the investigation's next version from the stored evidence of every contribution, and is the only
kind of job that publishes version records. It belongs to no report, so ``report_id`` becomes
optional (required exactly for contribution jobs).

Its inputs are frozen in ``assembly_manifest`` when it is claimed (under the investigation lock):
included contributions with their attribution and outcome, artifact versions with every
contribution that supplied them, the BM25 anchor and active rejections. Once the job is finished,
its manifest and claim-time snapshot can never change, so a published record stays bound to the
inputs it was built from.

DOWNGRADE LOSES DATA. Reassemble jobs cannot exist before this migration, so the downgrade
deletes them together with every version record they published, and points each investigation
back at its last record published by a contribution job (none for investigations created after
this migration). Those investigations are left pending (``applied_revision = 0``). Contribution
jobs, their runs and receipts are kept. Back up before downgrading a database you care about.

See docs/architecture/investigation-reassembly.md.
"""

from alembic import op

revision = "0006_investigation_reassembly"
down_revision = "0005_investigation_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- A reassemble job has no report and no receipt; a contribution job has exactly one.
        ALTER TABLE investigation_jobs
            ALTER COLUMN report_id DROP NOT NULL,
            ADD CONSTRAINT investigation_jobs_report_kind
                CHECK ((kind = 'contribution') = (report_id IS NOT NULL)),
            -- The inputs a reassemble job is built from. Only reassemble jobs have one.
            ADD COLUMN assembly_manifest jsonb,
            ADD CONSTRAINT investigation_jobs_manifest_kind
                CHECK (assembly_manifest IS NULL OR kind = 'reassemble'),
            -- One collection job per contribution (it is retried in place).
            ADD CONSTRAINT investigation_jobs_one_per_contribution UNIQUE (contribution_id);

        -- A contribution job collects for its own contribution's report, not another one.
        ALTER TABLE contributions
            ADD CONSTRAINT contributions_membership UNIQUE (id, investigation_id, report_id);
        ALTER TABLE investigation_jobs
            DROP CONSTRAINT investigation_jobs_contribution,
            ADD CONSTRAINT investigation_jobs_contribution
                FOREIGN KEY (contribution_id, investigation_id, report_id)
                REFERENCES contributions (id, investigation_id, report_id);

        -- At most one waiting or running reassemble job per investigation: new inputs coalesce
        -- into it instead of queueing duplicate work.
        CREATE UNIQUE INDEX investigation_jobs_one_reassemble
            ON investigation_jobs (investigation_id)
            WHERE kind = 'reassemble' AND status IN ('queued', 'running');
        -- claim() defers a reassemble job while a contribution of its investigation is collecting.
        CREATE INDEX investigation_jobs_collecting ON investigation_jobs (investigation_id)
            WHERE kind = 'contribution' AND status IN ('queued', 'running');

        -- A finished job's inputs never change: its manifest stays bound to what it published.
        CREATE FUNCTION freeze_finished_job_inputs() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status NOT IN ('queued', 'running') AND (
                NEW.assembly_manifest IS DISTINCT FROM OLD.assembly_manifest
                OR NEW.snapshot_revision IS DISTINCT FROM OLD.snapshot_revision
                OR NEW.parent_version_record_id IS DISTINCT FROM OLD.parent_version_record_id
                OR NEW.snapshot_applied_job_id IS DISTINCT FROM OLD.snapshot_applied_job_id
            ) THEN
                RAISE EXCEPTION 'the inputs of finished job % are frozen', OLD.id;
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER investigation_jobs_frozen_inputs BEFORE UPDATE ON investigation_jobs
            FOR EACH ROW EXECUTE FUNCTION freeze_finished_job_inputs();
    """)


def downgrade() -> None:
    # LOSES DATA (see the module docstring): reassemble jobs and the records they published.
    op.execute("""
        DROP TRIGGER investigation_jobs_frozen_inputs ON investigation_jobs;
        DROP FUNCTION freeze_finished_job_inputs();
        DROP INDEX investigation_jobs_collecting;
        DROP INDEX investigation_jobs_one_reassemble;

        -- Detach everything that points at a reassemble job or at a record it published.
        CREATE TEMPORARY TABLE reassembly_records ON COMMIT DROP AS
            SELECT m.version_record_id FROM machine_versions m
            JOIN investigation_jobs j ON j.id = m.job_id WHERE j.kind = 'reassemble';
        UPDATE investigation_jobs SET parent_version_record_id = NULL
            WHERE parent_version_record_id IN (SELECT version_record_id FROM reassembly_records);
        UPDATE investigation_jobs SET snapshot_applied_job_id = NULL
            WHERE snapshot_applied_job_id IN
                (SELECT id FROM investigation_jobs WHERE kind = 'reassemble');
        UPDATE investigations i SET
            current_version_record_id = (
                SELECT m.version_record_id FROM machine_versions m
                JOIN investigation_jobs j ON j.id = m.job_id
                WHERE m.investigation_id = i.id AND j.kind = 'contribution'
                ORDER BY m.sequence DESC LIMIT 1),
            applied_job_id = NULL, applied_revision = 0
        WHERE i.applied_job_id IN (SELECT id FROM investigation_jobs WHERE kind = 'reassemble')
           OR i.current_version_record_id IN (SELECT version_record_id FROM reassembly_records);

        -- History is append-only, so its trigger is lifted for this one deletion.
        ALTER TABLE machine_versions DISABLE TRIGGER machine_versions_append_only;
        DELETE FROM machine_versions
            WHERE version_record_id IN (SELECT version_record_id FROM reassembly_records);
        ALTER TABLE machine_versions ENABLE TRIGGER machine_versions_append_only;
        DELETE FROM investigation_jobs WHERE kind = 'reassemble';

        ALTER TABLE investigation_jobs
            DROP CONSTRAINT investigation_jobs_contribution,
            ADD CONSTRAINT investigation_jobs_contribution
                FOREIGN KEY (contribution_id, investigation_id)
                REFERENCES contributions (id, investigation_id);
        ALTER TABLE contributions DROP CONSTRAINT contributions_membership;
        ALTER TABLE investigation_jobs
            DROP CONSTRAINT investigation_jobs_one_per_contribution,
            DROP CONSTRAINT investigation_jobs_manifest_kind,
            DROP COLUMN assembly_manifest,
            DROP CONSTRAINT investigation_jobs_report_kind,
            ALTER COLUMN report_id SET NOT NULL;
    """)
