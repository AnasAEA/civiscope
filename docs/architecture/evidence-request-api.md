# Evidence-request API integration & historical stability audit (#41)

Stacked on PR #69 (`1aa8dc5385eed5e4727e71c5e4ebda59d70233b7`, `evidence-request-1`).

## 1. Endpoint specification

### Read endpoint

`GET /investigations/{investigation_id}/versions/{version_record_id}/evidence-requests`

- Mounted on the existing `/investigations/{investigation_id}` router in `apps/api/src/civiscope_api/review/api.py`.
- Inherits all existing private-route guards: `CHECKPOINT_ENABLED=true`, `DEVELOPMENT_IDENTITY_ENABLED=true`, `development`/`test` environment, direct loopback client with no forwarding headers, `Cache-Control: no-store` on every response/error, and sanitized `422` errors.
- Authorizes via `authorize_scope(conn, token, investigation_id)` (`investigation:read`, enabled verified human principal) inside the same PostgreSQL transaction as the read:
  - Missing/invalid bearer -> `401` (`WWW-Authenticate: Bearer`)
  - Receipt or invitation credential -> `403`
  - Missing `investigation:read`, unknown investigation, or foreign `version_record_id` -> uniform `404` (`{"detail": "Resource not found"}`)
- Calls `gaps.store.read_requests(conn, investigation_id, version_record_id)` and `gaps.store.read_request_changes(conn, investigation_id, version_record_id)`.
- Validates returned `artifact_version_id` references, span bounds, and `limitation_codes` against the requested publication's manifest and stored artifact texts; any mismatch downgrades to `state: "unavailable"`, `unavailable_reason: "provenance_mismatch"`.
- Returns `EvidenceRequestsResponse` (`EvidenceRequestSet` + `comparison: RequestComparison | null`).

### Contribution addressing

`POST /investigations/{investigation_id}/contributions`

- Adds optional `evidence_request_id: RequestId | None = None` (`^erq_[0-9a-f]{32}$`) to `ContributionRequest`.
- Validated under the investigation row lock before intake:
  - Requires a published `current_version_record_id` whose `evidence-request-1` set is `available` and contains `evidence_request_id` with `gap.state != "resolved"`. Otherwise returns `422` (`"Evidence request is not open in this investigation"`).
  - Exact idempotent replays of an already accepted `(investigation_id, invitation_id, idempotency_key)` return the original `202` even if the request later resolved; changing `evidence_request_id` under the same key returns `409` (`"Idempotency key payload conflict"`).
- Does **not** infer candidate evidence from BM25 similarity or free-text notes.

## 2. Migration `0008_evidence_request_id` and manifest implications

- **Schema change**: `ALTER TABLE contributions ADD COLUMN evidence_request_id text CHECK (evidence_request_id IS NULL OR evidence_request_id ~ '^erq_[0-9a-f]{32}$');`
- **No new tables**: existing table count (`13`) is unchanged.
- **Immutability**: `contributions` is already protected by `contributions_immutable` and `contributions_no_truncate` triggers, so the association cannot be modified after acceptance.
- **Assembly manifest (`assembly-manifest-1`)**: `_assembly_manifest` includes `"evidence_request_id": "<erq_...>"` on contribution entries only when non-null. Existing manifests without the key remain valid and unchanged. Finished jobs' manifests remain frozen by `investigation_jobs_frozen_inputs`.
- **Upgrade / downgrade**:
  - Upgrade is additive and nullable: zero impact on existing rows, legacy investigations, or backfilled 0005 records.
  - Downgrade drops `contributions.evidence_request_id` (documented data loss for stored request associations; existing contributions, versions, and receipts survive).
  - Note for Abdel's portal proposal: if `portal_listings` becomes a migration, it should take `0009` after `0008_evidence_request_id`.

## 3. Historical stability audit (on-read derivation)

Because `GET .../versions/{version_record_id}/evidence-requests` recomputes requests on read from immutable stored inputs (`machine_versions.version`, `investigation_jobs.result`, `assembly_manifest`, and included contribution runs), there are two distinct stability boundaries:

1. **Within one deployed rules version (`civiscope-evidence-rules` v1)**:
   - Historical reads are **strictly version-bound and deterministic**. Publishing V2, V3, or a reviewer correction never alters the inputs of V1's publishing job (frozen by `machine_versions_append_only`, `investigation_jobs_frozen_inputs`, and `investigation_jobs_frozen_output`), so reading V1 after V3 produces byte-identical JSON.
2. **Across future rules-engine upgrades (e.g. `civiscope-evidence-rules` v2)**:
   - On-read derivation does **not** freeze the derived request JSON at publication time.
   - If a future code change alters a rule threshold (e.g. `DATE_CONFLICT_MIN_GAP`), wording template, candidate matching rule, or closure rule in place, historical publications will report the **new** derived state on subsequent reads.
   - Worse, if a future rules change alters `request_id_for` inputs or removes a request that a past contribution durably addressed via `contributions.evidence_request_id`, that historical `evidence_request_id` would stop matching on read.

### Recommendation

Do **not** claim that on-read derivation provides immutable historical request snapshots across code upgrades. To guarantee historical stability once rules evolve beyond v1:

- **Option A (smallest, recommended before v2 rules)**: Keep `civiscope-evidence-rules` v1 frozen once shipped; introduce any rule change as a new rules version (`v2`) in a versioned dispatcher, and record `evidence_rules_version` on `machine_versions` (or default pre-column rows to `"1"`). On read, dispatch to the rules version recorded for that publication.
- **Option B (strongest, if wording/output must be audit-frozen)**: Materialize the derived `EvidenceRequestSet` JSON in a separate append-only table keyed by `(version_record_id, rules_version)` at publication time (still outside `machine_version_id`, so version hashes never change).

Until Option A or B is implemented, `rules: {"name": "civiscope-evidence-rules", "version": "1"}` in every response identifies which rules produced the payload, and historical stability is guaranteed **only for a fixed rules implementation**.
