# Investigation reassembly (#38, part 2)

Written 19 November 2026 by Abdel (backend). This is how an investigation grows: a contribution
adds evidence, and the investigation's next version is rebuilt from **all** its evidence. It
implements the persistence contract in [update-loop.md](update-loop.md), with the four decisions
Anas approved on 18 November in his
[38a audit](https://github.com/AnasAEA/civiscope/issues/38#issuecomment-6982282309). Part 1 (tables,
backfill, intake, fences) is described in [issue-38-status.md](issue-38-status.md).

Branch `feat/Abdel-investigation-reassembly`, stacked on `feat/Abdel-investigation-versions`
(38a). Commits: `43eaaf1` (building blocks) and `0f3fda8` (reassembly). 455 tests pass against
PostgreSQL 17, `make lint` passes, and the project smoke script passes on the real stack.

## 1. In one paragraph

A report or a contribution creates a **contribution job**, which only collects: it stores its own
run and the version shown on its private receipt, exactly as before. When that collection ends,
whether it succeeded or failed for good, the same transaction wakes the investigation's **reassemble
job**. The reassemble job collects nothing. It takes the stored runs of every contribution, builds
their **union**, analyses it and publishes a new version record only if the content changed. It
is the only kind of job that publishes. So V1 → contribution → V2 is: report collected → reassembly
publishes V1 → contribution collected → reassembly publishes V2 with its diff. A reassembly with no
new evidence publishes nothing (no V3) but still marks the investigation up to date.

```
POST /reports ─► contribution job ──collect──► finish: run + receipt version ─┐
contribute()  ─► contribution job ──collect──► finish ────────────────────────┤ wake (same commit)
request_reassembly() (a #18 correction) ──────────────────────────────────────┤
                                                                              ▼
                       reassemble job (one per investigation, queued or running)
   claim: waits until no contribution is collecting; freezes the inputs in assembly_manifest
   work:  union of the stored runs → analysis (BM25 anchored on the seed) → assembly vs. previous
   finish: lease, staleness and applied fences → publish record only if the hash changed
```

## 2. The four approved decisions, and where each one is implemented

| Decision (18 Nov) | Implementation |
|---|---|
| **A. Union assembly** is Abdel's, in the worker/store path: deterministic union of all processed contribution evidence; deduplicate artifact versions but keep every contribution and attribution; recompute relationships across the union; keep failed/partial limitations, never call an incomplete collection complete; union manifest immutable and publication-bound | `reassembly.union_run()` (pure function) builds the union; `checkpoint_store._assembly_manifest()` records every contribution, its attribution and outcome, and every supplier of each artifact version; the collector's observed-relationship rule is now a pure function (`acquisition.collector.observed_relationships`) applied to the whole union; migration 0006 freezes a finished job's manifest; `finish()` refuses a version whose pages differ from the manifest (section 4) |
| **B. BM25 anchor** = the investigation's original seed URL, resolved explicitly to its artifact version, not any artifact with `discovery_method = seed` | The manifest's `anchor_version_id` is the version that the oldest contribution stored for `investigations.seed_url`. The worker passes it with `retrieval.with_anchor(provider, version_id)`; `SeedAnchoredBM25` and `NeuralRetrieval` gained an `anchor_version_id` field. Without the original page there is no anchor: the version has observed relationships only and says why (`ANCHOR_MISSING_LIMITATION`) |
| **C. A contribution** is a depth-0 fetch of one registered, in-policy HTML document of the investigation's own synthetic family: no feed crawling, no other family, no new policy, no arbitrary URL | `checkpoint_corpus.contributable()` and `contribution_request()`: the URL must be a document of the family's manifest, `text/html`, not an out-of-policy control, permitted by the policy; `max_depth = 0`, budget of one page fetch and zero discovery requests. `collect_corpus()` accepts exactly that request or a seed run, and refuses anything else before fetching |
| **D. V2 fixture** = `http://global-eco.example/english_paraphrase.html`; fixture timestamps are synthetic | The seed run of `boue_bleue_toxique` does not collect it (its feed item is below the relevance threshold). The gate test contributes it and checks the V2 diff (section 7) |

## 3. Data model added by migration `0006_investigation_reassembly`

No new table (the tripwire stays at 9). On `investigation_jobs`:

| Change | Why |
|---|---|
| `report_id` nullable, `CHECK ((kind = 'contribution') = (report_id IS NOT NULL))` | A reassemble job belongs to no report and has no receipt |
| `assembly_manifest jsonb`, only on reassemble jobs | The inputs the job was built from (section 4) |
| `UNIQUE (contribution_id)` | One collection job per contribution; it is retried in place |
| Composite FK `(contribution_id, investigation_id, report_id)` → `contributions (id, investigation_id, report_id)` (replaces 0005's two-column FK) | A contribution job collects for its own contribution's report, in the same investigation |
| Unique index on `investigation_id` where `kind = 'reassemble' AND status IN ('queued','running')` | At most one waiting or running reassembly per investigation: new inputs coalesce into it |
| Index of collecting contribution jobs per investigation | Makes the deferral check in `claim()` cheap |
| Trigger `investigation_jobs_frozen_inputs` | Once a job is finished, its `assembly_manifest`, `snapshot_revision`, `parent_version_record_id` and `snapshot_applied_job_id` can never change, so a published record stays bound to its inputs |

**Downgrade loses data.** Reassemble jobs cannot exist before 0006, so `alembic downgrade
0005_investigation_records` deletes them and every record they published, points each investigation
back at its last record published by a contribution job (38a era; none for newer investigations)
and leaves those investigations pending (`applied_revision = 0`). Contribution jobs, their runs and
receipts are kept. The append-only trigger is lifted only for that one deletion. Back up first.

## 4. The assembly manifest

Written by `claim()` under the investigation lock, stored on the job, frozen when it finishes.
Schema `assembly-manifest-1`:

```jsonc
{
  "schema": "assembly-manifest-1",
  "investigation_id": "…", "job_id": "…",            // bound to this investigation and job
  "snapshot_revision": 3,                             // revision it was built against
  "parent_version_record_id": "…" | null,             // version it is compared with
  "seed_url": "http://eco-lanceur.example/…",          // the investigation's own seed
  "anchor_version_id": "av_…" | null,                 // decision B
  "contributions": [                                  // all of them, oldest first
    { "contribution_id": "…", "job_id": "…",
      "outcome": "succeeded" | "partial" | "blocked" | "failed",
      "attribution": { "kind": "anonymous" | "development_bootstrap" | "invitation",
                       "contributor_principal_id": "…" | null,
                       "attributed_by_principal_id": "…" | null,
                       "attributed_at": "…" | null },
      "artifact_version_ids": ["av_…"] }
  ],
  "artifacts": {                                      // every supplier of each version
    "av_…": { "contribution_ids": ["…", "…"], "contributor_principal_ids": ["…", null] }
  },
  "rejected_relationship_ids": []                     // active reviewer rejections (#18)
}
```

`null` in `contributor_principal_ids` means an anonymous supplier: explicitly unknown, never
dropped. A page supplied by two contributions lists both, even though the union holds it once.

What makes it immutable and publication-bound:
1. The frozen-inputs trigger refuses any change once the job is finished.
2. The record a job publishes references the job (`machine_versions (investigation_id, job_id)`).
3. `finish()` checks under the investigation lock that every contribution of the investigation is
   in the manifest, and refuses a version whose artifact versions differ from the manifest's.
4. The worker loads each contribution's **own stored run** (`union_for`), checks that its status and
   pages still match the manifest, and never uses the shared `artifact_versions` copy (which can
   carry another investigation's provenance).

## 5. Job lifecycle, step by step

**Intake** (`POST /reports`, unchanged API): report, investigation (revision 1, applied 0), first
contribution, contribution job, receipt, in one transaction (38a). No reassemble job yet.

**Adding a page** (`checkpoint_store.contribute(conn, investigation_id, report, signing_key, *,
attribution=None)`): locks the investigation, checks decision C and that the report names the
investigation's collection, then writes report, contribution, contribution job (depth-0 request) and
receipt, and increments the revision. Never commits: the caller (38c's invitation endpoint, or the
demo bootstrap) owns the transaction. Idempotency keys are scoped to the investigation (stored as
`contribution:` + SHA-256 of investigation and client key; `:` is outside the public alphabet, so it
can't collide with a first report). Same key and payload → same receipt, no new work; same key,
other payload → `IdempotencyConflict`. Unknown investigation → `LookupError`; refused page or
collection → `ValueError`. **There is no HTTP route for it in 38b**: that is 38c, behind invitations.

**Contribution job finish** (`finish()`): investigation lock, then job lock, lease fence; stores the
pages (`artifact_versions`, `run_artifacts`), its run and receipt version; then `_wake_reassembly()`
inserts a reassemble job unless one is already queued or running (`ON CONFLICT … DO NOTHING` on the
partial unique index). Same transaction, so the wakeup can't be lost. A contribution job never
publishes a record and needs no staleness fence.

**Terminal failures (audit P1).** A contribution job that fails for good also wakes reassembly, in
the transaction that marks it failed: `retry_or_fail()` on the third execution error, the
expired-lease sweep in `claim()` after the third crashed lease, and a collector result whose status
is `failed`/`blocked`. Its manifest outcome is then `failed` (or `blocked`) with no pages: it is
**processed**, never counted as evidence, and the union is `partial`, with a limitation saying how
many contributions could not be collected.

**Claim** (`claim()`): scans the oldest claimable jobs, skipping reassemble jobs whose investigation
still has a contribution job queued or running; locks the investigation (`SKIP LOCKED`), re-checks
under the lock, builds the manifest, then leases the job and stores the snapshot (revision, current
record, applied job) and the manifest in one statement. The lock order is the same everywhere:
investigation, then job.

**Reassemble work** (`worker.run_once`): `union_for()` → `previous_version()` → analysis in the child
process with the anchored provider → `assemble_investigation(…, previous=…,
rejected_relationship_ids=manifest…)`. Fallbacks (timeout, crashed analysis, no time left) keep
working and still compare with `previous`. An empty union (nothing was ever collected) gives no
version.

**Reassemble finish** (`finish()`): investigation lock, job lock, then:

| Check | If it fails |
|---|---|
| Lease fence: still my lease | store nothing, return `False` |
| Staleness fence: revision, current record and applied job unchanged since the claim | store nothing, re-queue without using an attempt, return `False` |
| Every contribution of the investigation is in the manifest | same as staleness (defence in depth: catches an input recorded without moving the revision) |
| A new version names the current hash as its predecessor | `ValueError`, nothing stored |
| A new version's pages are exactly the manifest's | `ValueError`, nothing stored |

Then it stores the union run and version on the job, appends a record only if the hash differs
from the current one (moving the pointer and the revision), and sets `applied_revision = revision`
and `applied_job_id` to this job, also when nothing was published.

**Example of the fences.** C2 is accepted at revision 3 and collected; reassembly R is claimed at
3. C3 is accepted (revision 4) while R is analysing. R's finish sees revision 4 ≠ 3: R is re-queued,
deferred until C3 has collected, then claimed again and its new manifest includes C1, C2 and C3. The
published version includes both contributions. Tested by
`test_a_contribution_accepted_during_reassembly_requeues_it_and_both_are_included`.

## 6. Union rules (`reassembly.union_run`)

- **Order:** contributions oldest first (`created_at`, then ID), each run's pages in run order. Same
  inputs give the same union and the same `machine_version_id`.
- **Pages:** one entry per artifact version; the first contribution's copy is kept (identical text by
  construction). The manifest keeps every supplier.
- **Observed relationships:** hyperlinks and identical passages, recomputed across all pages with
  the collector's own rule, so a link from a contributed page to a page collected earlier is
  observed.
- **Coverage limitations:** every run's limitations, deduplicated, plus "N contribution(s) could not
  be collected…" when some failed. Each one is true of a collection that fed the version.
- **Status:** `complete` only if every contribution's run is complete; otherwise `partial` with the
  stop reason of the oldest contribution that collected something. No pages at all: `blocked` if
  every run was blocked, else `failed`; then no version is published, but the investigation is still
  marked up to date (its inputs are processed).
- The union's request is the reassemble job's own (nominal, `run_id` = job ID); its discovery trace
  is empty (each contribution's trace stays on its own receipt) and its budget is the sum.

## 7. Tests

`apps/api/tests/test_investigation_reassembly_integration.py` (28 tests, PostgreSQL), helpers in
`tests/investigation_steps.py` (they call the product functions; they never write rows directly):

| Test | Proves |
|---|---|
| `test_a_contribution_gives_v2_with_a_diff_and_a_rerun_gives_no_v3` | **The 20 November gate**, through the real API, queue, worker and BM25 on `boue_bleue_toxique`: V1; contributing `english_paraphrase.html` collects that page alone at depth 0 and publishes V2, whose diff names V1 and adds exactly that page; BM25 suggestions all involve the original seed; the same page again publishes no V3 |
| first version published by the reassemble job | the record, pointer, revisions and manifest of V1 |
| a rerun without new evidence | no record, investigation applied, `applied_job_id` moves |
| reassembly waits | deferred while a contribution is collecting |
| a contribution during reassembly | stale job re-queued, attempt given back, both contributions in the next version |
| stale reassembly vs. applied job | the applied fence |
| not compared / not built from the manifest | both refused with `ValueError` |
| all or nothing | a failure after the last write leaves nothing |
| frozen inputs, coalescing | the 0006 trigger and the one-reassembly index |
| terminal failure (execution error, expired lease) | reassembly still runs; the failure is in the manifest; status `partial`; earlier pages kept |
| unprocessed evidence | an input recorded without moving the revision is still not marked applied |
| no original page | empty union gives no version; a later contribution gives a version without suggestions, saying why |
| BM25 anchor | with the contributed page first, the named anchor is used, not the first seed-collected page |
| decision C (5 refused URLs), idempotency per investigation, depth-0 request | section 5 |
| attribution through deduplication | `load_attributions` lists both suppliers of a shared page |
| `request_reassembly` | moves the revision once, coalesces, `StaleRevision`, writes nothing until the caller commits |
| rejections | a rejected relationship is suppressed in V2 and recorded in the manifest; withdrawing it restores V1's content as V3 (A → B → A) |
| worker fallback, downgrade | fallback V2 lists its changes; downgrading 0006 removes reassembly history only |

Existing tests changed where the model changed (documented in the commit): the queue now also
holds the reassemble job, so tests that drained the queue run one more job, and the 38a publication
tests moved to the new file, rewritten for reassembly. Every main rule was also checked by breaking
it on purpose (no wakeup on failure, no deferral, no membership check, no manifest binding, anchor
ignored, union always complete, no wakeup after collection): each break made tests fail.

Live check on 19 November (throwaway database, real API and worker, BM25): `scripts/checkpoint-smoke.py`
passed, then contributing `english_paraphrase.html` gave V2 (1 page and 1 BM25 relationship added,
chronology and coverage changed) and contributing it again gave no V3.

## 8. Integration with #18 / #43 (Anas)

Ready on this branch, matching the hooks proposed in the
[#38 coordination comment](https://github.com/AnasAEA/civiscope/issues/38#issuecomment-6944835680):

| Hook | Contract |
|---|---|
| `checkpoint_store.load_attributions(conn, investigation_id, applied_job_id) -> AppliedAttributions` | Same fields as #43's dataclass: `investigation_id`, `applied_job_id`, `contribution_ids`, `artifact_contributors` (`version_id → frozenset` of principal IDs, `None` = anonymous). Read from the applied job's frozen manifest, so it covers unchanged reruns. Jobs applied before reassembly (backfill, 38a) fall back to their own contribution and pages. `LookupError` if the job is not in that investigation |
| `checkpoint_store.request_reassembly(conn, investigation_id, expected_revision) -> int` | Increments the revision once and coalesces a reassemble job. The caller holds the investigation lock and owns the transaction (never commits). `StaleRevision` if the revision moved |
| `checkpoint_store.active_rejections(conn, investigation_id) -> frozenset[str]` | Worker suppression. Returns an empty set until the corrections table is installed by a migration; the integration makes it return `review.store.active_rejected_relationship_ids(conn, investigation_id)`. Read at claim under the lock, frozen in the manifest; a correction accepted later moves the revision, so the stale job is re-queued. Candidates are always recomputed from evidence, so a withdrawal brings a relationship back |
| `checkpoint_store.intake(conn, report, key, *, attribution=BootstrapAttribution(...))` and `contribute(..., attribution=...)` | The bootstrap writes trusted attribution in the contribution's own INSERT (38a) |

Not done here, and why:
- **Principals, permissions and corrections in Alembic.** `review/schema.py` (#43) is not merged and
  its owner may still change it. Proposal: one migration after 0006 that installs it (principals,
  then invitation FKs in 38c, then permissions and corrections) and adds the `contributions` FKs to
  `principals`. Who writes it is question 4 of the audit, to confirm with Anas.
- **Invitations and `POST /investigations/{id}/contributions` (38c)**, **read endpoints (38d)**: they
  need principals and permissions; `contribute()` is the store function 38c's endpoint will call.
- **A runtime database role** without DDL or TRIGGER rights (the triggers don't stop a table owner).

## 9. Known limitations

- A contributed page adds its own run's coverage limitations (for example "depth 0"), so
  contributing a page already in the investigation still changes the version once (its coverage
  changes); contributing it again changes nothing. Refining this (for example recomputing date
  coverage over the union) is a decision for the assembly owner.
- If a reassemble job fails three times, the investigation stays pending with the job's
  `failure_reason` recorded; the next accepted input wakes a new one. No automatic retry loop, on
  purpose.
- `claim()` looks at the 20 oldest claimable jobs per call (`CLAIM_SCAN`); deferred reassemble jobs
  are excluded from that window, so they cannot starve it.
- The union run stored on a reassemble job repeats the pages' text (fine at checkpoint scale).

## 10. How to try it locally

```bash
cd apps/api
export CIVISCOPE_TEST_DATABASE_URL=postgresql://civiscope:ci-placeholder@127.0.0.1:55433/civiscope_test
env -u PYTHONPATH uv run --locked pytest -q tests/test_investigation_reassembly_integration.py
```

`make dev` / `make smoke` upgrade your development database to 0006. To go back to main:
`.venv/bin/alembic downgrade 0004_content_version_ids` (loses all investigation history; see
section 3 and [issue-38-status.md](issue-38-status.md)).
