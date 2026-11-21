# Citizen update loop: persistence contract

Proposed for independent review, 17 November 2026. This and the
[authorization/API contract](m2-authorization-contract.md) are the implementation baseline proposed
for #38 and #18. Approval is still required. This PR adds no tables, handlers or credentials.

M2 (20 November) covers the product loop in #18 and #35–#38. The
restores both corrections and endorsements to M2, immediately after #38. Keep #18 open until its
implementation and acceptance tests land. #39 (multilingual discovery), #40 (passage filtering)
and #41 (evidence-gap requests) remain M3 research/enhancement work. The audit's 7/8 and
5/8 → 8/8 figures still need reproducible confirmation; they are not CI-verified metrics.

## Implemented baseline

Inspected at main `f60342e`. Each report still creates an isolated job, `investigation_id` is the
report ID, and receipts have `changes: null`. There is no invitation, investigation history,
persistent correction or endorsement API. Receipt tokens authorize only their receipt and that
run's artifacts. They never authorize contributions or reviewer actions.

| Existing rule | Source / existing tests |
|---|---|
| `relationship_id` covers source/target artifact versions, relationship type, method name/version; spans and score can change without changing it | `contracts/relationships.py`; `test_version_identity.py`, `test_update_foundation.py` |
| Relationship `content_fingerprint` covers claims, spans, score and limitations; JSONB score normalization preserves it | `test_version_identity.py`; score round-trip in `test_checkpoint_integration.py` |
| `machine_version_id` covers evidence, findings, methods, status, limitations, correction suppression and chronology; excludes run/time/predecessor | `contracts/investigation.py`; `test_version_identity.py` |
| `assemble_investigation(..., previous=v1)` computes `changes`; unchanged content has the same ID and an empty diff | `investigation/orchestration.py`; `test_update_foundation.py` |
| Passing `rejected_relationship_ids` suppresses those candidates even after rescoring | `test_update_foundation.py`, `test_orchestration.py`; pure functions only |
| Stored versions are validated and their IDs re-derived on receipt reads | `checkpoint_store.py`; `test_checkpoint_integration.py` |
| Intake is atomic/idempotent; job finish checks lease token and expiry in one transaction | `checkpoint_store.py`; `test_checkpoint_integration.py`, `test_family_integration.py` |

Tests named above live in `apps/api/tests/` or its `investigation/` subdirectory. Their existence
does not prove the proposed API or persistence behavior below.

### Implemented by #38, first part (one contribution per investigation)

Details, commits and next steps: [issue-38-status.md](issue-38-status.md).

Migration `0005_investigation_records` adds `investigations`, `contributions` and
`machine_versions`, plus `investigation_id`, `contribution_id`, `kind`, `snapshot_revision` and
`parent_version_record_id` on jobs. Tests: `test_investigation_records_integration.py`.

- Backfill as specified: investigation ID = report ID, anonymous first contribution, a stored
  version becomes sequence 1, revisions 2/2 (version), 1/1 (finished without one) or 1/0 (pending).
- `POST /reports` creates investigation, contribution, job and receipt in one transaction through
  `checkpoint_store.intake(conn, …)`, which never commits, so a caller can own the transaction.
- `claim()` locks the investigation, then the job (`SKIP LOCKED`, never waiting), and records the
  revision, current record and applied job. Expired-lease recovery and `retry_or_fail()` use the
  same order. `finish()` locks the investigation, then the job; checks the lease; re-queues without
  using an attempt if the revision, pointer or applied job moved; appends a record only when the
  hash differs from the current one; then sets `applied_revision` and `applied_job_id`, including
  on unchanged reruns. The worker assembles with `previous`.
- `intake(..., attribution=BootstrapAttribution(...))` writes the bootstrap's trusted attribution
  in the contribution's own INSERT; HTTP reports never pass one.
- The database checks each record's JSON against its row, including that
  `changes.previous_version_id` equals the extra column `previous_machine_version_id`.
- History is protected by triggers refusing UPDATE/DELETE/TRUNCATE on `machine_versions` and
  `contributions`. A separate runtime database role without DDL rights is still to do. Downgrading
  0005 drops all investigations, contributions and records (documented data loss).
- Not yet in this first part: reassembly of the union, invitations, principals, read endpoints.
  `contributions` has no foreign keys to principals or invitations until those tables exist.

### Implemented by #38, second part (reassembly)

Details: [investigation-reassembly.md](investigation-reassembly.md). Migration
`0006_investigation_reassembly`; tests: `test_investigation_reassembly_integration.py`.

- Contribution jobs only collect; their finish (also a terminal failure) wakes the investigation's
  reassemble job in the same transaction. At most one reassemble job is queued or running per
  investigation; it is claimed only when no contribution is collecting.
- At claim, under the investigation lock, the job freezes its input manifest: every contribution
  with its attribution and outcome, every supplier of each artifact version, the BM25 anchor (the
  investigation's seed URL resolved to its version) and active rejections. A finished job's
  manifest and snapshot cannot change (trigger).
- The union of the contributions' own stored runs is deduplicated by `version_id`, observed
  relationships are recomputed across it, every coverage limitation is kept and a missing
  contribution makes it partial. Finish applies the lease, staleness (revision, pointer, applied
  job) and membership fences, then publishes only a changed hash.
- `contribute()` adds one registered, in-policy HTML page of the investigation's family at depth 0
  (no HTTP route until invitations). `request_reassembly`, `load_attributions` and
  `active_rejections` are the #18 hooks.

## Minimum schema for #38 and #18 (all proposed)

IDs below are UUIDs unless labelled text. Times are UTC `timestamptz`, assigned by the database.
Use restrictive foreign keys, not cascading deletion of history. Required fields are non-null
unless marked `?`. `reports`, `receipts`, `artifact_versions`, `run_artifacts` and
`investigation_jobs` already exist; the other tables below do not.

| Table | Minimum columns and constraints |
|---|---|
| `investigations` | `id PK`, `collection_id text`, `source_policy_id text`, `source_policy_version text`, `seed_url text`, `created_at`, `current_version_record_id?`, `applied_job_id?` (same-investigation FK to jobs), `revision bigint DEFAULT 0`, `applied_revision bigint DEFAULT 0`; `0 <= applied_revision <= revision`. Collection/policy/seed are server-bound from the first permitted report, never inferred from later payloads |
| `contributions` | `id PK`, `investigation_id FK`, `report_id UNIQUE FK reports`, `invitation_id?`, `contributor_principal_id? FK principals`, `attribution_kind text DEFAULT 'anonymous' CHECK IN ('anonymous','development_bootstrap','invitation')`, `attributed_by_principal_id? FK principals`, `attributed_at?`, `created_at`; `UNIQUE(id, investigation_id)`, same-investigation composite FK to invitation. Attribution fields immutable; anonymous rows have all three attribution references/time null, known rows have all non-null. `invitation` attribution requires a bound invitation matching principal/issuer; `development_bootstrap` is local-only. First reports/backfills have no invitation; anonymous attribution stays null |
| `machine_versions` | `version_record_id PK`, `investigation_id FK`, `sequence bigint > 0`, `machine_version_id text`, `job_id FK`, `previous_version_record_id?`, `input_revision bigint`, `id_scheme text`, `created_at`, `version JSONB`; unique `(investigation_id, sequence)`, `(investigation_id, version_record_id)`, `(investigation_id, version_record_id, machine_version_id)` and `(investigation_id, job_id)`. Same-investigation composite FKs for predecessor, job and current pointer; validate JSON investigation/hash/previous hash against those references |
| `invitation_capabilities` | `id PK`, `investigation_id FK`, `issued_by FK principals`, `recipient_principal_id? FK principals`, `token_digest text UNIQUE`, `created_at`, `expires_at`, `revoked_at?`, `revoked_by? FK principals`; unique `(investigation_id, id)`, expiry 60–86400 seconds after creation, revocation fields both null or both set. Fixed permission `contribution:create`; no caller-supplied role/scope list |
| `principals` | `id PK`, `kind text CHECK IN ('human','service')`, `credential_digest text UNIQUE`, `enabled boolean`, `identity_verified boolean`; opaque references only. Operator provisioned; no registration/role API. See development restrictions in the authorization contract |
| `principal_permissions` | `id PK`, `principal_id FK`, `permission text CHECK IN ('investigation:read','invitation:manage','correction:write','endorsement:write')`, `investigation_id? FK`, `collection_id? text`; exactly one scope non-null. Unique `(principal_id, permission, investigation_id)` and `(principal_id, permission, collection_id)` on their respective non-null scopes |
| `corrections` | `id PK`, `investigation_id FK`, `relationship_id text`, `target_version_record_id FK`, `action text CHECK IN ('reject','withdraw','supersede')`, `prior_correction_id? FK`, `reason text`, `author_id FK principals`, `created_at`, `accepted_revision bigint`, `idempotency_key text`, `payload_fingerprint text`; unique `(investigation_id, id)`, `(investigation_id, author_id, idempotency_key)` and non-null `prior_correction_id` (one successor). Same-investigation composite FKs for targets and prior events; append-only |
| `endorsements` | `id PK`, `investigation_id FK`, `version_record_id FK`, `machine_version_id text`, `reviewer_id FK principals`, `statement text`, `uncertainty text`, `evidence_refs JSONB`, `created_at`, `accepted_revision bigint`, `idempotency_key text`, `payload_fingerprint text`; unique `(investigation_id, reviewer_id, idempotency_key)` and `(version_record_id, reviewer_id)`. Composite FK to the exact investigation/version/hash; frozen assessment fields |

For contributions add `idempotency_key` and `payload_fingerprint`, unique on
`(investigation_id, invitation_id, idempotency_key)` when an invitation is present. Preserve legacy
`reports UNIQUE(collection_id, idempotency_key)` for initial reports. Internally namespace invited
report keys as `invited:` plus a digest of investigation/invitation/client key. The colon is outside
the public key alphabet, so initial reports cannot collide with that namespace. Never store the
invitation secret in report JSON.

Extend jobs with `investigation_id FK`, `contribution_id? FK`, `kind` (`contribution` or
`reassemble`), `snapshot_revision?`, `parent_version_record_id?` and a validated assembly input
manifest (included contribution IDs and their frozen attribution tuples, artifact versions and
their provenance, active correction IDs, unfiltered candidates/methods). Keep all supplying
contribution attributions when artifacts are deduplicated. Remove the existing requirement that *every* job has a
unique non-null report: contribution jobs retain one report/receipt each; correction-only jobs
have no report/receipt. Add unique `(investigation_id, id)` for composite job FKs and validate
contribution/job/report membership. A partial unique index allows at most one queued/running
`reassemble` job per investigation. Reuse the existing queue/lease infrastructure.

### Why the row ID differs from the content ID

#38 initially proposed `machine_version_id PK`. It cannot represent A → B → A: withdrawing a
correction can restore A's content hash, but that publication has a different predecessor, run
and diff. Use `version_record_id` as the immutable publication identity and keep the existing
content hash unchanged and non-unique. A rerun equal to the *current* hash adds no row. Returning
to older content after a real change adds a new record, with its own sequence and diff.
Endorsements reference the record as well as its hash, so an earlier endorsement cannot reappear
on the later publication. No additional history table is needed.

Rows and their JSON are append-only. Application database permissions must forbid updating or
deleting machine versions/correction events. Validate IDs on read with the recorded `id_scheme`.
After references exist, never repeat migration 0004's in-place ID rewrite: a new scheme needs a
new version and an explicit old/new mapping, preserving old records and validators.

## Transaction and worker rules

Use one lock order everywhere: investigation row, invitation/permission rows when needed, then
jobs in ID order. Recheck authorization inside mutation transactions. Revocation locks the same
invitation row as submission. Check expiry with the database wall clock after acquiring the lock.
If submission commits first, its accepted work remains valid; revocation prevents later submissions.
Permission disabling must serialize with reviewer writes.

1. Initial `POST /reports`: keep the current request/response and idempotency behavior. In its
   existing intake transaction create one investigation, first contribution, job and receipt.
   Set revision to 1 and enqueue/coalesce aggregate reassembly. Bind the approved family/policy;
   grant no permissions from `session_ref`.
   Backfill one investigation/contribution per existing report with the same investigation ID.
   Preserve existing receipt tokens and frozen run results; a validated existing version becomes
   sequence 1. Backfill processed revisions consistently; pending jobs remain pending. All legacy
   and normal HTTP reports remain anonymously attributed. The separately proposed
   [local demo bootstrap](m2-authorization-contract.md#development-identity-bootstrap-for-20-november)
   creates its first report with trusted R attribution in that same initial transaction; it never
   patches attribution after intake or changes the public request schema.
2. Invited submission: under the investigation/invitation locks validate capability, expiry,
   revocation, source policy and scoped idempotency. Same key/body returns the original receipt
   without new work; a different body gives 409. Atomically insert report, contribution, own job
   and receipt, and increment revision. A rollback creates none of them. Each distinct accepted
   contribution gets durable work even when another run is in progress. Enqueue/coalesce an
   aggregate `reassemble` job too; contribution jobs keep their own acquisition/receipt output.
3. Correction: lock the investigation, compare expected hash and revision, validate target and
   current active correction state and the latest applied-job attribution. If contributions are
   still unprocessed, return 409 for refresh/retry before accepting the correction. Otherwise append
   the event, increment revision, and enqueue/coalesce
   `reassemble` in the same transaction. Withdrawal/supersession closes the prior event logically;
   never edit its reason/target. Under this lock permit only one active rejection root per
   `(investigation_id, relationship_id)`. A competing reject/second successor gives 409.
4. Claim: snapshot revision, current version record and all committed inputs/corrections under
   the investigation lock, then take the job lease. Fetch/analysis runs outside locks. Use only
   stored evidence acquired for this investigation, plus this contribution's bounded acquisition.
   Store acquisition checkpoints under the same lease so an assembly retry can reuse them.
5. Aggregate reassembly waits until every contribution included by its snapshot has a durable
   terminal acquisition outcome (success/partial/blocked/failure). A still-pending acquisition
   cannot be treated as processed: keep `update_pending` true and defer reassembly until that
   acquisition completes. Finishing acquisition wakes/enqueues reassembly atomically, so a
   deferral cannot lose its wakeup. Union successful artifact versions, deduplicate
   by `version_id`, retain acquisition provenance, and recompute findings on that union. Keep the
   original investigation seed as the BM25 query anchor. Apply active rejection IDs to the
   unfiltered candidates, then call `assemble_investigation(..., previous=current)`. Never build
   solely from the last published (already suppressed) relationships: withdrawal must be able to
   recover a candidate. Failed acquisitions do not erase earlier evidence. Keep existing finite
   acquisition/analysis limits and record omissions; do not expand retrieval modes or thresholds.
6. Finish: lock investigation then job. Check running state, exact lease token, unexpired lease,
   snapshot revision and parent pointer. If any fence fails, write no aggregate version or pointer.
   A lost lease cannot change job state. A valid lease with a stale snapshot requeues assembly
   against the latest committed union/corrections; keep acquired evidence and do not spend a
   network-failure attempt for this conflict. Terminal acquisition failures still trigger assembly
   of useful retained evidence. Crash recovery retains bounded lease attempts as today.
7. When fences pass, validate the candidate and diff. If its hash differs from current, insert
   one immutable row with the next sequence, advance the pointer and increment revision. If equal,
   record the unchanged job outcome without a version row. Set applied_revision to the final
   revision and applied_job_id to this aggregate job, including on unchanged reruns, so reviewer
   eligibility sees every processed input attribution. Finish the job in that same transaction,
   with artifact/provenance writes. Empty
   evidence records a blocked/failed outcome without inventing a version. Never claim clean
   processing while another committed input is omitted.
8. Endorsement: under the same investigation lock recheck human identity/permission/conflicts,
   expected hash/revision and exact current record; require `applied_revision == revision` and
   no unresolved correction processing. Insert the frozen assessment in one transaction. It never
   advances a machine pointer. A concurrent input either commits first and blocks endorsement with 409,
   or commits after and makes the endorsement visibly historical/pending review.

Example: contributions C1/C2 commit at revisions 5/6. A worker built at 5 cannot publish after 6;
it reassembles including both. A correction racing unprocessed contributions returns 409 and must
retry after they settle. If correction commits first, the next contribution similarly fences the
older output, so assembly includes both its evidence and the rejection. No lock spans network work.

Receipt reads stay tied to their own job and its permitted artifact copies, including that job's
provenance. Do not replace them with the growing investigation or another job's shared artifact
JSON. Keep a per-job receipt projection when assembling the separate aggregate version. Current
and historical aggregate reads use the new permission-checked endpoints. This deliberately
supersedes #38's suggestion to return current aggregate content through every receipt.

## Assumptions Abdel must confirm before #38 implementation

These are migration/worker prerequisites for the proposed contract, not already verified behavior.
Record confirmation or a concrete alternative on PR #42 before starting #38; do not silently use
the old three-table plan or infer reviewer identity from existing reports.

- Migration shape: publication UUID/composite FKs, applied-job pointers and nullable report IDs for reassembly jobs fit
  the migration order; backfills preserve receipt credentials/results and leave attribution null.
  Add attribution constraints and a database path that prevents later reassignment. Normal
  application credentials cannot run the local bootstrap or rewrite immutable history.
- Bootstrap transaction: #18's local fixture operation can reuse intake validation/writes in an
  externally owned transaction after #38 migrations. The current `submit` opens/commits its own
  connection; it cannot provide this atomicity unchanged. A fresh, quiescent demo database/schema
  and separate migration/bootstrap versus runtime database authority must be available.
- Input identity: acquisition/assembly manifests retain all contributor attribution through artifact
  reuse and deduplication, including no-new-version runs; reviewer eligibility follows applied_job_id
  rather than the original version manifest. Backfill its pointer to the validated original job
  where processing is complete. Keep attribution out of receipts and aggregate read responses.
- Queue serialization: claim, acquisition checkpoint, terminal failure recovery, deferral/wakeup,
  revocation and aggregate finish can all honor the documented lock order. In particular, lease
  expiry recovery currently locks jobs directly; confirm how to acquire investigation locks first,
  and how waiting reassembly is woken atomically without consuming retry attempts or losing work.
- Fences and budgets: revision/parent/lease checks cover simultaneous contributions and corrections;
  pending acquisitions cannot mark a revision applied. Retained candidates support withdrawal,
  aggregate analysis fits bounded work, and the fixture has permitted new evidence for V2 while
  retaining the original BM25 anchor and existing retrieval defaults.

## Handoff

- Abdel (#38): implement the schema, scoped invitation submission, union assembly and fences above
  after contract approval. Start with PostgreSQL race/idempotency tests in the acceptance matrix.
  Invitations require server-provisioned management authority; do not mint one with every receipt.
- Salah (#35/#36): the three existing endpoints and evidence rendering rules remain usable now.
  Keep current/history/invitation/reviewer actions pending until their handlers land. On history,
  use `version_record_id` for selection, display sequence/hash separately, and retain limitations.
  Correction reasons come from the authorized corrections endpoint, not from suppression IDs.
- Anas (#18): own authorization dependencies and review checks, then persistent correction and
  endorsement handlers/tests for M2, immediately after #38. Implement the local five-identity
  bootstrap and normal/self-review/unknown-attribution cases above; hosted identity policy remains
  separate. A successful machine run is still unendorsed and has no automatic public release path.
