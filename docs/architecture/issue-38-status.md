# Issue #38 status: investigations and version history

This is the 19 November review record for the 38a and 38b branches. For the current
schema and supported recovery paths, start with [architecture and release status](README.md).

Written 18 November 2026 by Abdel (backend), updated 19 November after Anas's 38a audit
([#38 comment](https://github.com/AnasAEA/civiscope/issues/38#issuecomment-6982282309)).
Contract: [update-loop.md](update-loop.md) and
[m2-authorization-contract.md](m2-authorization-contract.md), merged in #42 (`b974cc1`).
38a: branch `feat/Abdel-investigation-versions`, based on main `fc5bf8f`. 38b: branch
`feat/Abdel-investigation-reassembly`, stacked on 38a.

#38 is split into four parts. **38a and 38b are done**: the issue's "done when" (two contributions
give V1 then V2 with an inspectable diff in Postgres, and a rerun with no new evidence gives no V3)
is met and tested through the real worker. 38c and 38d need principals and permissions (section 3).

| Part | Delivers | State |
|---|---|---|
| 38a | Tables, backfill, intake, version records published with fences, worker passes `previous` | **done**, audit fixes in 1.7 |
| 38b | Contribution and reassemble jobs, union of all evidence → V2 with a diff | **done**: [investigation-reassembly.md](investigation-reassembly.md) |
| 38c | Invitations and `POST /investigations/{id}/contributions` | after principals; calls 38b's `contribute()` |
| 38d | `GET /investigations/{id}`, history, one version, its artifacts (for #36) | after principals |

> **Since 38b, contribution jobs no longer publish.** Sections 1.5 and 1.6 describe 38a alone; with
> 38b the reassemble job is the only publisher, and the 38a publication tests moved to
> `test_investigation_reassembly_integration.py`. The fences described in 1.5 are the ones the
> reassemble job uses.

## 1. What 38a implements

One report still makes one investigation; a second contribution exists only in tests (see 1.6).
**No API change:** requests, responses and receipts are the same as on main.

### 1.1 Commits

| Commit | Step | Tests after |
|---|---|---|
| `8e96760` | Migration 0005: tables, constraints, triggers | 413 |
| `df0d96d` | Backfill of existing reports | 414 |
| `1897c7f` | Intake creates investigation and contribution | 416 |
| `67e9f6e` | `finish()` publishes records only on changed content, with fences | 427 |
| `547f0cc` | The worker assembles with `previous` | 429 |
| `3b6b503`, `316bc27` | "Implemented" section in `update-loop.md`, this status document | 429 |
| `77a6e78` | Audit fixes (section 1.7) | 437 |
| `c59e2f2` | 0005's downgrade also works on a database that ran its first version | 437 |

Checks: 437 passed, 0 skipped, against PostgreSQL 17; `make lint` and `make smoke` pass.

### 1.2 Schema (`apps/api/migrations/versions/0005_investigation_records.py`)

- `investigations`: `id` (= first report ID), `collection_id`, `source_policy_id`,
  `source_policy_version`, `seed_url` (all copied from the server-built job request),
  `current_version_record_id`, `applied_job_id`, `revision`, `applied_revision`
  (`0 <= applied_revision <= revision`; `revision > applied_revision` means an update is pending).
- `contributions`: `id`, `investigation_id`, `report_id` (unique), `invitation_id`,
  `contributor_principal_id`, `attribution_kind` (`anonymous` | `development_bootstrap` |
  `invitation`), `attributed_by_principal_id`, `attributed_at`, `created_at`. Anonymous rows have
  every attribution field null; others have all of them set. No foreign keys to principals or
  invitations yet: those tables don't exist in Alembic.
- `machine_versions`: `version_record_id`, `investigation_id`, `sequence` (1, 2, 3…),
  `machine_version_id` (content hash, **not unique**), `job_id`, `previous_version_record_id`,
  `previous_machine_version_id`, `input_revision`, `id_scheme` (`mv-content-1`), `created_at`,
  `version` (JSONB). Unique `(investigation_id, sequence)` and `(investigation_id, job_id)`.
- New job columns: `investigation_id` (NOT NULL), `contribution_id`, `kind` (`contribution` |
  `reassemble`; `contribution` ⇔ `contribution_id` set), and the claim-time snapshot
  `snapshot_revision`, `parent_version_record_id`, `snapshot_applied_job_id`.
- Composite foreign keys keep a job's contribution, its claim-time parent record and applied job,
  a record's job and predecessor, the current pointer and `applied_job_id` inside the same
  investigation.
- The database checks each record's JSON against its row: same hash, same investigation, and
  `changes.previous_version_id` equal to `previous_machine_version_id`.
- Triggers refuse UPDATE, DELETE and TRUNCATE on `machine_versions` and `contributions` (a plain
  TRUNCATE already fails on the foreign keys; the triggers stop `TRUNCATE … CASCADE`). They do not
  stop the database owner from disabling them; a separate runtime role is still to do (section 3).
- **Downgrade loses data.** `alembic downgrade 0004_content_version_ids` drops investigations,
  contributions and every record. Each job keeps its own run and version, so receipts still work,
  but versions after the first and all attributions are gone. Back up first.

### 1.3 Backfill (inside the same migration)

For each existing report: an investigation with the same ID (so no stored hash changes), one
anonymous contribution, and the job linked to both. A stored version becomes record 1. Revisions:
2/2 if a version was stored, 1/1 if finished without one, 1/0 if still queued or running (the
worker then finishes it normally). `applied_job_id` is set for finished jobs.

### 1.4 Intake (`checkpoint_store.intake` / `submit`)

- `intake(conn, report, signing_key, *, attribution=None)` writes report, investigation (revision
  1, applied 0), contribution, job and receipt, and **never commits**. `submit(settings, report)`
  opens the transaction, calls it and commits; `POST /reports` uses `submit`. #18's bootstrap can
  call `intake` inside its own transaction.
- `attribution=BootstrapAttribution(contributor_principal_id, attributed_by_principal_id)` is for
  that bootstrap only. It is written in the contribution's INSERT (`development_bootstrap`, with
  `attributed_at = now()`), never patched later: contributions are append-only. HTTP reports never
  pass it and stay anonymous.
- A retry with the same idempotency key returns the first receipt and writes nothing. A trusted
  retry naming a different attribution raises `IdempotencyConflict`.

### 1.5 Publication (`checkpoint_store.claim`, `finish`, `previous_version`; `worker.py`)

1. `claim()` scans the oldest available jobs, locks the job's **investigation first**
   (`FOR UPDATE SKIP LOCKED`), then leases the job and records `snapshot_revision`,
   `parent_version_record_id` and `snapshot_applied_job_id`, all read under that lock. A busy
   investigation is skipped, never waited for. Expired-lease recovery and `retry_or_fail()` use the
   same order.
2. The worker calls `previous_version(settings, job)`: the record current at claim time, validated
   again (hash recomputed, `id_scheme` checked), or `None`. It passes it to assembly as `previous`,
   on the normal and the fallback paths, so the new version's `changes` describe the difference.
3. `finish()` locks the investigation, then the job (this order everywhere), then:
   - **lease fence** (unchanged): lease lost → nothing saved, returns `False`;
   - **staleness fence**: revision, current record or applied job changed since the claim →
     nothing saved, job re-queued with its attempt given back, returns `False`; the retry starts
     from the new state;
   - saves artifacts, run pages and the job's result as before (this is what receipts read);
   - if the hash differs from the current record's: appends the next record, moves the pointer,
     `revision + 1`. If equal: no record. A version whose `changes` don't name the current hash
     is refused with `ValueError`;
   - sets `applied_revision = revision` and `applied_job_id` to this job, also on unchanged reruns.

### 1.6 Tests (`apps/api/tests/test_investigation_records_integration.py`)

Backfill; intake under concurrent retries; intake inside a caller's transaction; record 1; unchanged
rerun adds nothing; changed content gives record 2 with its diff; stale worker re-queued then
A → B → A as three records; contribution accepted after the claim; uncompared version refused;
publication all or nothing; history and contributions append-only; real worker V1 → V2 → no V3;
fallback version also lists its changes. `test_checkpoint_integration.py`: table count 6 → 9, and
the lease test now checks that a fenced worker adds no record.

`add_contribution()` in that file is a **test-only stand-in** for 38b/38c: it attaches one more
report, contribution and job to an investigation and increments the revision. It is not product code.

### 1.7 Audit fixes (Anas's 38a audit, 18 November)

The audit found no P0 defect and accepted 38a as the base for 38b, subject to four fixes. Where
each one lands:

| Fix | Where | How |
|---|---|---|
| P1: investigation-before-job lock order | **38a** (`77a6e78`) | `claim()`, expired-lease recovery and `retry_or_fail()` lock the investigation first. `claim()` uses `SKIP LOCKED` on both rows, so it never waits and can't deadlock with `finish()` or intake |
| P1: a stale assembly must not overwrite `applied_job_id` after another job finished unchanged | **38a** (`77a6e78`) | The staleness fence also compares `applied_job_id` with `snapshot_applied_job_id`. An unchanged finish moves neither revision nor pointer, but it does move `applied_job_id`, so the stale job is now re-queued |
| P1: terminal contribution failures must not leave `update_pending` stuck | **38b** | Needs reassemble jobs: a contribution's terminal failure wakes the investigation's reassemble job in the same transaction. See the 38b documentation |
| Bootstrap attribution at intake, not patched afterwards | **38a** (`77a6e78`) | `intake(..., attribution=BootstrapAttribution(...))` (section 1.4) |
| Parent-version composite FK, TRUNCATE protection, downgrade data loss documented | **38a** (`77a6e78`) | Section 1.2 and the migration's docstring |

Migration 0005 was changed in place because it is not merged. **If you ran this branch before
19 November, rebuild it:** `cd apps/api && .venv/bin/alembic downgrade 0004_content_version_ids
&& .venv/bin/alembic upgrade head` (development data only: see the downgrade warning in 1.2).
The downgrade drops the new constraints with `IF EXISTS` (`c59e2f2`), so it works on a database
upgraded with the first version of 0005; this was checked on a fresh database migrated by
`316bc27`.

New tests: TRUNCATE refused (3 cases), parent FK across investigations, stale job after an
unchanged finish, claim skips a locked investigation, expired-lease recovery waits for the
investigation lock, bootstrap attribution at intake. Each fix was checked by breaking it on purpose
and seeing a test fail.

## 2. Notes for the team

- **Anas (#18, #43):** the table and column names in your #43 stand-ins match 0005, so corrections
  can reference `machine_versions (investigation_id, version_record_id)` directly. Your two hooks
  are implemented in 38b with the signatures you proposed (`load_attributions`,
  `request_reassembly`), plus `active_rejections` for worker suppression
  ([investigation-reassembly.md, section 8](investigation-reassembly.md#8-integration-with-18--43-anas)).
  Still to agree: the migration (after 0006) that installs principals, permissions and corrections.
- **Salah (#35, #36):** nothing changes for the web app: receipts still show their own run's
  version. Investigation history reads come in 38d.
- **Everyone running these branches:** `make dev` or `make smoke` upgrades your dev database (to
  0005 on 38a, 0006 on 38b). Before going back to main:
  `cd apps/api && .venv/bin/alembic downgrade 0004_content_version_ids` (loses all investigation
  history, development data only).
  If the worker refuses to start ("checkpoint requires explicit development/test configuration"),
  your `.env` predates #33: run `apps/api/.venv/bin/python scripts/configure-local.py`.

## 3. What 38b adds, and what comes next

**38b** (details, tests and examples: [investigation-reassembly.md](investigation-reassembly.md)):
migration 0006 (reassemble jobs, assembly manifest, frozen inputs); contribution jobs only collect
and wake reassembly, also on terminal failure (the third audit P1); one reassemble job per
investigation builds the deterministic union of all contributions (decision A), anchors BM25 on the
investigation's own seed (decision B) and publishes only changed content; `contribute()` adds one
registered page of the family at depth 0 (decision C); the gate is tested on
`english_paraphrase.html` (decision D); hooks for #18: `load_attributions`, `request_reassembly`,
`active_rejections`. 455 tests pass, `make lint` passes, smoke passes on the real stack.

**Next, in order** (target: the 27 November freeze):
1. **Principals, permissions and corrections in Alembic** (migration after 0006), from #43's
   `review/schema.py`, plus the `contributions` FKs to `principals`. Proposal: Abdel writes the
   migration and keeps the #38 hooks; Anas keeps #18's API, authorization and tests, switches #43's
   fixtures to the real tables and turns on `active_rejections`. To confirm with Anas (audit question 4).
2. **38c:** invitations (`invitation_capabilities`, issue/revoke by a manager principal) and
   `POST /investigations/{id}/contributions`, which checks the invitation and calls `contribute()`.
3. **38d:** `GET /investigations/{id}` (with `update_pending = revision > applied_revision`), version
   history, one version and its artifacts, behind `investigation:read`.
4. Demo operations (crash and recovery, flood script, backup/restore) and a runtime database role
   without DDL or TRIGGER rights.
