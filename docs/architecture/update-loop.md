# Citizen update loop: what exists and what to build

For the 20 November milestone (contribution and update loop). This page separates what is in the
code and tested from what still has to be built. The update loop itself does not exist yet: today
every report is its own investigation, `changes` is always null in receipts, and nothing is
corrected or endorsed.

Owners: Abdel for persistence, worker and access; Salah for the screens; Anas for identity and
integration; Ilias for any corpus change the tests need.

## What is already there (implemented and tested)

These are the identity and integrity rules the loop can build on. All of them are in
`contracts/investigation.py`, `contracts/relationships.py` and `investigation/orchestration.py`.

| Piece | Rule | Tests |
|---|---|---|
| `relationship_id` | Logical identity: source version, target version, type, method name and version. Stays the same when spans or score change. Corrections attach to it | `test_version_identity.py`, `test_update_foundation.py` |
| `content_fingerprint` | Everything a relationship claims (spans with quotes, score, limitations). Scores hashed in one spelling so JSONB round trips keep it | `test_version_identity.py`, Postgres score test |
| `machine_version_id` | Fingerprint of the evidence and findings: artifact versions, relationship fingerprints, methods, run status, stop reason, coverage and analysis limitations, corrections applied, chronology. Not run ID or times, so an unchanged rerun gives the same ID | `test_version_identity.py` |
| `assemble_investigation(..., previous=v1)` | Builds v2 with `changes`: added/removed artifact versions, added/removed/changed relationships, and `other_changes` naming any other part of the ID that changed | `test_update_foundation.py` |
| Diff integrity | A version is rejected if `changes.is_empty` disagrees with "same ID as the previous version". So deciding to store a new version on the ID alone and showing the diff never contradict each other | `test_update_foundation.py` |
| `rejected_relationship_ids` | Rejected findings are left out and listed in `suppressed_by_correction`, also when a rerun rescored them | `test_update_foundation.py`, `test_orchestration.py` |
| Read-time integrity | Every stored version is re-derived when read; a wrong ID fails validation instead of being shown | `test_checkpoint_integration.py` |

## Minimum persistence still needed

Nothing below exists. It is the smallest schema I think covers the five needs; Abdel decides the
final shape.

**1. New evidence on an existing investigation.** Today `investigation_id` is the report ID, so a
second report cannot join the first. Needed:

- `investigations (id, created_at, current_version_id NULL)`.
- `contributions (id, investigation_id, report_id, created_at)`: links each report to one
  investigation. The first report creates the investigation; a later one names it.
- An authorization rule for "add to this investigation". Today the only credential is the per-receipt
  token, so the simplest is: holding a receipt token of the investigation allows adding to it. This
  is an access decision, not something to improvise in the frontend.
- Open decision: the collector takes one `seed_url` per request. Either the update job collects from
  every contribution's URL (several seeds, artifacts already stored are reused by `version_id`), or
  it collects only the new URL and the version is assembled from the union of stored artifacts.
  The first is simpler to make correct; the second is faster.

**2. A second machine version.**

- `machine_versions (machine_version_id PK, investigation_id, job_id, previous_version_id NULL,
  created_at, version JSONB)`, append-only.
- The worker loads `current_version_id`, calls `assemble_investigation(..., previous=current)`,
  and inserts a row only when the new ID differs. An unchanged rerun stores no version; the job can
  record "unchanged" instead. Insert and pointer update go in the same lease-fenced transaction as
  `finish` today.
- `investigation_jobs.investigation` can stay as the per-job record during the transition.

**3. A diff between versions.** No table. The diff is `changes` inside the new version's JSON,
computed against the version that was current. For a diff between any two versions, compute it on
read from the two stored versions (same function, no new rule).

**4. Persistent corrections.**

- `corrections (id, investigation_id, relationship_id, action 'reject', reason, author_ref,
  created_at, withdrawn_at NULL)`.
- The worker passes the active rejected IDs to `assemble_investigation`. Because the rejection is
  part of the version ID (`suppressed_by_correction`), applying a correction produces a new version,
  which is what we want: the receipt shows "this was removed by a reviewer".
- Scope to be aware of: a `relationship_id` includes the artifact versions. If a page's text changes,
  its version changes and the same link or suggestion gets a new ID, so the old correction does not
  carry over. That is deliberate (new text deserves a new look), but the screen should say so.

**5. Endorsement of one frozen version.**

- `endorsements (id, investigation_id, machine_version_id REFERENCES machine_versions, author_ref,
  statement, created_at)`. Never updated when newer versions arrive.
- The screen shows "endorsed version X" next to "current version Y" and the diff between them.
- Read-time check: load the endorsed version and validate it (this re-derives the ID). If it does
  not match, refuse to show it as endorsed.

## One rule to agree before endorsements exist

Migration `0004_content_version_ids` rewrote stored version IDs when the ID scheme changed. That was
fine because nothing referred to them yet. Once an endorsement or correction points at a
`machine_version_id`, an ID scheme change must not rewrite old IDs. It needs a new scheme version
and a mapping table (old ID, new ID), so endorsed versions keep the ID that was endorsed.

## For Salah's screens

- Read `investigation` from the receipt, as in [api-integration.md](api-integration.md). When the
  loop exists, `changes` will be filled; until then it is always `null`, so do not draw a history.
- Show `added_*`, `removed_*`, `changed_relationships` and `other_changes` as plain lists. "Changed"
  means spans, score or limitations differ for the same finding, not that it became truer.
- `suppressed_by_correction` lists findings a reviewer rejected. Show that they were removed and
  why, rather than hiding them silently.

## Suggested first tasks for 20 November

1. Abdel: migration with `investigations`, `contributions` and `machine_versions`; backfill one
   investigation per existing report; worker stores a version row only when the ID changes.
2. Abdel and Anas: decide the "add to investigation" access rule and the multi-seed question above.
3. Salah: render observed and suggested findings, limitations and spans from the current receipt
   (no history yet), using the evidence endpoint for context.
4. Anas: an integration test where a second report on the same investigation adds evidence and
   produces v2 with a non-empty diff, then a rerun produces no v3.
5. Corrections and endorsements after that, in this order.
