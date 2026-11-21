"""Investigations, their contributions and an append-only history of machine version records.

An investigation is bound at creation to one collection, source policy and seed. Each report that
adds evidence to it is a contribution. Each publication of a machine version is a record with its
own ID and sequence number: the content hash ``machine_version_id`` is kept but is not unique, so
A -> B -> A gives three records.

The database checks that a record's JSON names its investigation, its own hash and, in
``changes.previous_version_id``, exactly the hash of the record it follows. Triggers refuse any
UPDATE, DELETE or TRUNCATE on records and contributions. Foreign keys to principals and
invitations are added by the migrations that create those tables.

Existing reports are backfilled: each becomes an investigation with the same ID, its first
anonymous contribution and, if the worker stored a version, record 1.

DOWNGRADE LOSES DATA. It drops investigations, contributions and every version record. What
survives is what main already had: each job keeps its own run and version (``result``,
``investigation``), so receipts still work. Versions after the first, which exist only as
records, and every contribution attribution are lost for good. Back up before downgrading a
database you care about.

See docs/architecture/update-loop.md and docs/architecture/issue-38-status.md.
"""

from alembic import op

revision = "0005_investigation_records"
down_revision = "0004_content_version_ids"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        -- One row per story. Family, policy and seed are fixed by the first report.
        CREATE TABLE investigations (
            id uuid PRIMARY KEY,
            collection_id text NOT NULL,
            source_policy_id text NOT NULL,
            source_policy_version text NOT NULL,
            seed_url text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            -- Latest published record (FK added below, once machine_versions exists).
            current_version_record_id uuid,
            -- Last job whose inputs the current state reflects (FK added below).
            applied_job_id uuid,
            -- +1 per accepted change; applied_revision catches up when a job applies it.
            -- revision > applied_revision means an update is pending.
            revision bigint NOT NULL DEFAULT 0,
            applied_revision bigint NOT NULL DEFAULT 0,
            CONSTRAINT investigations_revisions
                CHECK (0 <= applied_revision AND applied_revision <= revision)
        );

        -- One row per report added to an investigation. Never changed after insert.
        CREATE TABLE contributions (
            id uuid PRIMARY KEY,
            investigation_id uuid NOT NULL REFERENCES investigations (id),
            -- A report joins exactly one investigation.
            report_id uuid NOT NULL UNIQUE REFERENCES reports (id),
            -- No FKs yet: invitations and principals tables come in later migrations.
            invitation_id uuid,
            contributor_principal_id uuid,
            attribution_kind text NOT NULL DEFAULT 'anonymous'
                CHECK (attribution_kind IN ('anonymous', 'development_bootstrap', 'invitation')),
            attributed_by_principal_id uuid,
            attributed_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            -- Target of composite FKs: a job can't use another investigation's contribution.
            UNIQUE (id, investigation_id),
            -- Anonymous: all attribution fields empty. Otherwise: all set.
            CONSTRAINT contributions_attribution CHECK (
                (attribution_kind = 'anonymous'
                    AND contributor_principal_id IS NULL
                    AND attributed_by_principal_id IS NULL
                    AND attributed_at IS NULL)
                OR (attribution_kind <> 'anonymous'
                    AND contributor_principal_id IS NOT NULL
                    AND attributed_by_principal_id IS NOT NULL
                    AND attributed_at IS NOT NULL)
            )
        );
        CREATE INDEX contributions_investigation ON contributions (investigation_id);

        -- Link each job to its investigation and contribution.
        -- Two rules on these columns are added after the backfill, at the end of upgrade().
        ALTER TABLE investigation_jobs
            ADD COLUMN investigation_id uuid REFERENCES investigations (id),
            ADD COLUMN contribution_id uuid,
            -- contribution = collect one report's pages; reassemble = rebuild the version.
            ADD COLUMN kind text NOT NULL DEFAULT 'contribution'
                CHECK (kind IN ('contribution', 'reassemble')),
            -- What the worker saw at claim time; finish() compares them before saving.
            ADD COLUMN snapshot_revision bigint,
            ADD COLUMN parent_version_record_id uuid,
            ADD COLUMN snapshot_applied_job_id uuid,
            -- Target of composite FKs ("this job of this investigation").
            ADD CONSTRAINT investigation_jobs_scoped UNIQUE (investigation_id, id),
            ADD CONSTRAINT investigation_jobs_contribution
                FOREIGN KEY (contribution_id, investigation_id)
                REFERENCES contributions (id, investigation_id);
        -- The applied job seen at claim time is a job of the same investigation.
        ALTER TABLE investigation_jobs
            ADD CONSTRAINT investigation_jobs_snapshot_applied_job
                FOREIGN KEY (investigation_id, snapshot_applied_job_id)
                REFERENCES investigation_jobs (investigation_id, id);

        -- The history: one row per publication, append-only.
        CREATE TABLE machine_versions (
            version_record_id uuid PRIMARY KEY,
            investigation_id uuid NOT NULL REFERENCES investigations (id),
            -- 1, 2, 3... within the investigation.
            sequence bigint NOT NULL CHECK (sequence > 0),
            -- Content hash. Not unique: A, then B, then A again gives three records.
            machine_version_id text NOT NULL,
            -- The job that published this record.
            job_id uuid NOT NULL,
            -- The record this one follows (empty for sequence 1).
            previous_version_record_id uuid,
            previous_machine_version_id text,
            -- The investigation revision this version takes into account.
            input_revision bigint NOT NULL CHECK (input_revision > 0),
            -- How machine_version_id was computed, so a future scheme never rewrites old IDs.
            id_scheme text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            version jsonb NOT NULL,
            UNIQUE (investigation_id, sequence),
            -- The next two exist as targets for composite FKs.
            UNIQUE (investigation_id, version_record_id),
            UNIQUE (investigation_id, version_record_id, machine_version_id),
            -- A job publishes at most once, even if retried.
            UNIQUE (investigation_id, job_id),
            FOREIGN KEY (investigation_id, job_id)
                REFERENCES investigation_jobs (investigation_id, id),
            -- The previous record is in the same investigation and has that exact hash.
            FOREIGN KEY (
                investigation_id, previous_version_record_id, previous_machine_version_id
            ) REFERENCES machine_versions (investigation_id, version_record_id, machine_version_id),
            CONSTRAINT machine_versions_first_has_no_previous
                CHECK ((sequence = 1) = (previous_version_record_id IS NULL)),
            CONSTRAINT machine_versions_previous_pair
                CHECK ((previous_version_record_id IS NULL)
                       = (previous_machine_version_id IS NULL)),
            -- The JSON must agree with the row: same hash, same investigation,
            -- and its diff names the previous record's hash (NULL for the first record).
            CONSTRAINT machine_versions_json_hash
                CHECK (version->>'machine_version_id' = machine_version_id),
            CONSTRAINT machine_versions_json_investigation
                CHECK (version->>'investigation_id' = investigation_id::text),
            CONSTRAINT machine_versions_json_previous
                CHECK (version->'changes'->>'previous_version_id'
                       IS NOT DISTINCT FROM previous_machine_version_id)
        );

        -- Added last because investigations, jobs and machine_versions point at each other.
        -- Composite keys keep the pointer, the applied job and the version a job was claimed
        -- against inside the same investigation.
        ALTER TABLE investigations
            ADD CONSTRAINT investigations_current_version
                FOREIGN KEY (id, current_version_record_id)
                REFERENCES machine_versions (investigation_id, version_record_id),
            ADD CONSTRAINT investigations_applied_job
                FOREIGN KEY (id, applied_job_id)
                REFERENCES investigation_jobs (investigation_id, id);
        ALTER TABLE investigation_jobs
            ADD CONSTRAINT investigation_jobs_parent_version
                FOREIGN KEY (investigation_id, parent_version_record_id)
                REFERENCES machine_versions (investigation_id, version_record_id);

        -- History is enforced by the database: any UPDATE, DELETE or TRUNCATE raises an error.
        -- (TRUNCATE skips row triggers, so it needs its own statement trigger.)
        CREATE FUNCTION refuse_history_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $$;
        CREATE TRIGGER machine_versions_append_only BEFORE UPDATE OR DELETE ON machine_versions
            FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
        CREATE TRIGGER machine_versions_no_truncate BEFORE TRUNCATE ON machine_versions
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
        CREATE TRIGGER contributions_immutable BEFORE UPDATE OR DELETE ON contributions
            FOR EACH ROW EXECUTE FUNCTION refuse_history_change();
        CREATE TRIGGER contributions_no_truncate BEFORE TRUNCATE ON contributions
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_history_change();
    """)
    _backfill()
    # Checked against existing rows, so only once the backfill has linked them.
    op.execute("""
        -- Every job has an investigation: old jobs from the backfill, new ones from intake.
        ALTER TABLE investigation_jobs
            ALTER COLUMN investigation_id SET NOT NULL,
            -- A contribution job collects for one contribution; a reassemble job for none.
            ADD CONSTRAINT investigation_jobs_contribution_kind
                CHECK ((kind = 'contribution') = (contribution_id IS NOT NULL));
    """)


def _backfill() -> None:
    """Give every existing report its investigation, contribution and, if processed, record 1."""
    op.execute("""
        -- Investigation ID = report ID: the ID is inside every stored hash, so no hash changes.
        -- Family, policy and seed come from the job request the server built, not the report.
        -- Revision 1 = report accepted; +1 if a version was published.
        -- applied_revision 0 = still queued or running: the worker finishes it as usual.
        INSERT INTO investigations (id, collection_id, source_policy_id, source_policy_version,
                                    seed_url, created_at, revision, applied_revision)
        SELECT r.id, r.collection_id,
               j.request->'source_policy'->>'policy_id',
               j.request->'source_policy'->>'version',
               j.request->>'seed_url',
               r.created_at,
               CASE WHEN j.investigation IS NOT NULL THEN 2 ELSE 1 END,
               CASE WHEN j.investigation IS NOT NULL THEN 2
                    WHEN j.status IN ('queued', 'running') THEN 0
                    ELSE 1 END
        FROM reports r JOIN investigation_jobs j ON j.report_id = r.id;

        -- Each report is the first, anonymous contribution of its own investigation.
        INSERT INTO contributions (id, investigation_id, report_id, created_at)
        SELECT gen_random_uuid(), i.id, i.id, i.created_at FROM investigations i;

        UPDATE investigation_jobs j
        SET investigation_id = c.investigation_id, contribution_id = c.id
        FROM contributions c WHERE c.report_id = j.report_id;

        -- A stored version becomes record 1. The CHECKs reject it if its JSON disagrees.
        INSERT INTO machine_versions (version_record_id, investigation_id, sequence,
                                      machine_version_id, job_id, input_revision, id_scheme,
                                      created_at, version)
        SELECT gen_random_uuid(), investigation_id, 1, machine_version_id, id, 1, 'mv-content-1',
               COALESCE(finished_at, created_at), investigation
        FROM investigation_jobs WHERE investigation IS NOT NULL;

        UPDATE investigations i SET current_version_record_id = m.version_record_id
        FROM machine_versions m WHERE m.investigation_id = i.id;

        -- A finished job (with or without a version) is the last job applied.
        UPDATE investigations i SET applied_job_id = j.id
        FROM investigation_jobs j
        WHERE j.investigation_id = i.id AND j.status NOT IN ('queued', 'running');
    """)


def downgrade() -> None:
    # LOSES DATA (see the module docstring): every investigation, contribution and record.
    # Triggers do not fire on DROP TABLE, so the history tables can be removed as a whole.
    # Reverse order of upgrade(): break the circular FKs first, then drop dependents first.
    op.execute("""
        ALTER TABLE investigations
            DROP CONSTRAINT investigations_applied_job,
            DROP CONSTRAINT investigations_current_version;
        -- IF EXISTS: these were added to 0005 after its first push (18 November); a database
        -- upgraded with that first version lacks them and must still be able to downgrade.
        ALTER TABLE investigation_jobs
            DROP CONSTRAINT IF EXISTS investigation_jobs_parent_version,
            DROP CONSTRAINT IF EXISTS investigation_jobs_snapshot_applied_job;
        DROP TABLE machine_versions;
        ALTER TABLE investigation_jobs
            DROP CONSTRAINT investigation_jobs_contribution,
            DROP CONSTRAINT investigation_jobs_contribution_kind,
            DROP CONSTRAINT investigation_jobs_scoped,
            DROP COLUMN IF EXISTS snapshot_applied_job_id,
            DROP COLUMN parent_version_record_id,
            DROP COLUMN snapshot_revision,
            DROP COLUMN kind,
            DROP COLUMN contribution_id,
            DROP COLUMN investigation_id;
        DROP TABLE contributions;
        DROP TABLE investigations;
        DROP FUNCTION refuse_history_change();
    """)
