# Issue #38 status: investigations and version history

Written 18 November 2026 by Abdel (backend), updated 19 November after Anas's 38a audit
([#38 comment](https://github.com/AnasAEA/civiscope/issues/38#issuecomment-6982282309)).
Contract: [update-loop.md](update-loop.md) and
[m2-authorization-contract.md](m2-authorization-contract.md), merged in #42 (`b974cc1`).
Branch `feat/Abdel-investigation-versions`, based on main `fc5bf8f`.

#38 is split into four parts. **Part 1 (38a) is done, including the audit fixes that belong to it
(section 1.7).** Part 2 (38b) is on the stacked branch `feat/Abdel-investigation-reassembly`.

| Part | Delivers | State |
|---|---|---|
| 38a | Tables, backfill, intake, version records published with fences, worker passes `previous` | **done**, audit fixes in 1.7 |
| 38b | Contribution and reassemble jobs, union of all evidence → V2 with a diff | stacked branch, decisions A–D approved |
| 38c | Invitations and `POST /investigations/{id}/contributions` | after 38b and principals |
| 38d | `GET /investigations/{id}`, history, one version, its artifacts (for #36) | after principals |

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
  can reference `machine_versions (investigation_id, version_record_id)` directly. Still to agree:
  the migration that creates `principals` and `principal_permissions` (proposal: 0006, before
  invitations), and your two hooks (`load_attributions`, `request_reassembly`), which belong in 38b.
- **Salah (#35, #36):** nothing changes for the web app. History reads come in 38d.
- **Everyone running this branch:** `make dev` or `make smoke` upgrades your dev database to 0005.
  Before going back to main: `cd apps/api && .venv/bin/alembic downgrade 0004_content_version_ids`.
  If the worker refuses to start ("checkpoint requires explicit development/test configuration"),
  your `.env` predates #33: run `apps/api/.venv/bin/python scripts/configure-local.py`.

## 3. What comes next (38b), in order

Target: Friday 20 November (M2). Goal: a second contribution produces V2 with a diff, a rerun
produces no V3, proven in PostgreSQL.

**Approved by Anas on 18 November** (audit comment on #38):
- **A:** Abdel writes the union assembly, in the worker/store path: deterministic union of all
  processed contribution evidence, artifact versions deduplicated but every supplying contribution
  and attribution kept, observed relationships recomputed across the union, failed/partial
  collection limitations kept (an incomplete collection is never called complete), union manifest
  immutable and bound to its publication;
- **B:** BM25 anchor = the investigation's original seed URL, resolved explicitly to its artifact
  version (not "any artifact with `discovery_method = seed`");
- **C:** a contribution is a depth-0 fetch of one registered, in-policy HTML document of the
  investigation's own synthetic family: no feed crawling, no other family, no new policy, no
  arbitrary public URL;
- **D:** the V2 fixture is `http://global-eco.example/english_paraphrase.html` (not collected by V1,
  so V2 has a visible diff). Fixture timestamps are synthetic.

Steps:
1. **Migration 0006:** `investigation_jobs.report_id` nullable with
   `CHECK ((kind = 'contribution') = (report_id IS NOT NULL))`; a partial unique index allowing
   one queued or running `reassemble` job per investigation; an `assembly_manifest` JSONB column
   (included contribution IDs and their attribution, artifact versions and provenance).
2. **Contribution jobs only collect:** save pages and the receipt's own result, then in the same
   transaction create or reuse the investigation's reassemble job, also after a terminal failure,
   so the wake-up cannot be lost.
3. **Union input:** every successful acquisition of the investigation, deduplicated by
   `version_id`, keeping every supplying contribution; anchor and assembly per A and B.
4. **New claim order:** pick a candidate, lock its investigation `FOR UPDATE SKIP LOCKED`, then the
   job; a reassemble job is claimable only while no contribution job of that investigation is
   queued or running. Expired-lease recovery and `retry_or_fail` follow the same lock order.
5. **Reassemble finish:** reuses this part's fences and publication; `applied_job_id` moves on
   every finish, as now. Add `load_attributions` and `request_reassembly` for #18.
6. **Tests:** second contribution → V2 with a diff; rerun → no V3; two concurrent contributions
   both in the next version; crash and retry; a stale worker cannot publish; a failed contribution
   still triggers reassembly.

Then: principals in Alembic (with Anas), 38c invitations (Sun 22–Mon 23), 38d reads (Mon 23–Tue
24), crash/flood/restore demo scripts (Wed 25). Also before the 27 November freeze: a runtime
database role without DDL or TRIGGER rights.
