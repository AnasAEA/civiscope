# Evidence-request API integration & historical stability audit (#41)

Stacked on PR #69 (`1aa8dc5385eed5e4727e71c5e4ebda59d70233b7`, `evidence-request-1`).

## 1. Endpoint specification

### Read endpoints

1. **Historical publication read**: `GET /investigations/{investigation_id}/versions/{version_record_id}/evidence-requests`
   - Strictly bound to the requested `machine_versions` row (`version_record_id`) and its publishing `job_id`.
   - Uses the deployed rules version. Later contributions, unchanged reruns, and later versions do not change the inputs to this read.
   - `comparison` compares the requested publication against `previous_version_record_id` (`None` for V1).
2. **Current applied state read**: `GET /investigations/{investigation_id}/evidence-requests`
   - Reads from the investigation's `current_version_record_id` + latest `applied_job_id`.
   - When an addressed contribution re-submits an already-stored source, reassembly updates `applied_job_id` without creating a new `machine_versions` row (preserving `machine_version_id` identity). This endpoint makes the newly applied `addressed` candidate visible immediately once processing finishes, with `applied_revision` reflecting the investigation's `applied_revision`.
   - `comparison` consistently compares against the current publication's parent (`previous_version_record_id`, or `None` for V1), with provenance validated on both the current applied state and the parent baseline (marking `comparable: false` if either side fails provenance validation).
   - Before any publication exists, returns `state: "unavailable"`, `unavailable_reason: "provenance_missing"`, `comparison: null`.

Both endpoints:
- Are mounted on the existing `/investigations/{investigation_id}` router in `apps/api/src/civiscope_api/review/api.py`.
- Inherit all existing private-route guards: `CHECKPOINT_ENABLED=true`, `DEVELOPMENT_IDENTITY_ENABLED=true`, `development`/`test` environment, direct loopback client with no forwarding headers, `Cache-Control: no-store` on every response/error, and sanitized `422` errors.
- Authorize via `authorize_scope(conn, token, investigation_id)` (`investigation:read`, enabled verified human principal) inside the same PostgreSQL transaction as the read:
  - Missing/invalid bearer -> `401` (`WWW-Authenticate: Bearer`)
  - Receipt or invitation credential -> `403`
  - Missing `investigation:read`, unknown investigation, or foreign `version_record_id` -> uniform `404` (`{"detail": "Resource not found"}`)
- Validate every returned `artifact_version_id`, span range, and `limitation_code` against the target publication's manifest and stored artifact texts (and validate the parent publication before reporting a `comparable: true` transition); mismatches downgrade to `state: "unavailable"`, `unavailable_reason: "provenance_mismatch"`.

### Request-bound invitations & contribution addressing (P1 fix)

To eliminate any request-state oracle on invitation tokens, request eligibility is checked **only** by an authorized manager when issuing an invitation, never by an invitation holder probing `POST /contributions`:

- `POST /investigations/{investigation_id}/invitations`:
  - Accepts optional `evidence_request_id: RequestId | None = None` (`^erq_[0-9a-f]{32}$`).
  - Manager already holds `investigation:read` + `invitation:manage`; under the investigation lock, the server checks that `evidence_request_id` exists in the investigation's current applied `evidence-request-1` set and `gap.state != "resolved"` (`422` otherwise).
  - Stores `evidence_request_id` on `invitation_capabilities` and echoes it on `InvitationIssued`.
- `POST /investigations/{investigation_id}/contributions`:
  - Accepts optional `evidence_request_id: RequestId | None = None`.
  - Compares `body.evidence_request_id` **only** against the invitation's own bound `invitation_capabilities.evidence_request_id` (zero queries against live investigation requests):
    - If `body.evidence_request_id` is omitted, the contribution inherits the invitation's bound `evidence_request_id` (or `None` for an unbound invitation).
    - If `body.evidence_request_id` is provided and does not match the invitation's bound `evidence_request_id` (including when the invitation is unbound), returns the same `422` (`"Contribution request does not match invitation"`) regardless of whether the probed ID is open, closed, or unknown, and regardless of whether the submitted URL is in-policy or out-of-policy.
  - Exact idempotent replays return the original `202`; changing `submitted_url` or `note` under the same idempotency key returns `409` (`"Idempotency key payload conflict"`). Supplying a mismatched `evidence_request_id` (one that does not match `invitation_capabilities.evidence_request_id`) is rejected with `422` (`"Contribution request does not match invitation"`) before the idempotency check, so an invitation token can never distinguish open, closed, or previously submitted request IDs. Non-invitation `checkpoint_store.contribute(...)` retries compare the fingerprint including `evidence_request_id` and raise `IdempotencyConflict` on mismatch.
  - Does **not** infer candidate evidence from BM25 similarity or free-text notes.

## 2. Migration `0008_evidence_request_id` and manifest implications

- **Schema change**: adds nullable `evidence_request_id text CHECK (evidence_request_id IS NULL OR evidence_request_id ~ '^erq_[0-9a-f]{32}$')` to both `invitation_capabilities` and `contributions`.
- **No new tables**: existing table count (`13`) is unchanged.
- **Immutability**: `contributions` is protected by `contributions_immutable` and `contributions_no_truncate` triggers, so the association cannot be modified after acceptance.
- **Assembly manifest (`assembly-manifest-1`)**: `_assembly_manifest` includes `"evidence_request_id": "<erq_...>"` on contribution entries only when non-null. Existing manifests without the key remain valid and unchanged. Finished jobs' manifests remain frozen by `investigation_jobs_frozen_inputs`.
- **Append-only representation for unchanged reruns (P2)**: Every reassembly job (including unchanged reruns that do not publish a new `machine_versions` row) is already an append-only row in `investigation_jobs` whose `assembly_manifest` and `result` are frozen by triggers once finished, and `investigations.applied_job_id` advances to it atomically. `GET /investigations/{id}/evidence-requests` reads from `applied_job_id`, while `GET /investigations/{id}/versions/{version_record_id}/evidence-requests` remains bound to `machine_versions.job_id`.
- **Upgrade / downgrade**:
  - Upgrade is additive and nullable: zero impact on existing rows, legacy investigations, or backfilled 0005 records.
  - **Guarded destructive downgrade**: `alembic downgrade 0007_investigation_access` drops `contributions.evidence_request_id` and `invitation_capabilities.evidence_request_id`. To prevent silent data loss, `downgrade()` refuses to run when any non-null `evidence_request_id` exists in either table unless `CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0008_evidence_request_id` is explicitly set. Back up before setting the override. Existing invitations, contributions, versions, and receipts survive.
  - Note for Abdel's portal proposal: if `portal_listings` becomes a migration, it should take `0009` after `0008_evidence_request_id`.

## 3. Rules version and historical reads

Both endpoints derive requests on read using the currently deployed rules. The response's
`rules.name` and `rules.version` disclose the rules used for the request set and its comparison.
For example, under rules version 2, a historical publication created under version 1 gets the
corrected wording and roles. Within one deployment, a historical read is deterministic for its
frozen publishing inputs, even after later publications or corrections.

The stored machine version, publishing job result, assembly manifest, and included contribution
runs remain immutable. The stored `contributions.evidence_request_id` association, invitation
binding and public `prq_` mapping continue to identify the same request across v1 and v2 because
both use the same `evidence-request-1` keys. Eligibility and state are evaluated on read, so a
stable ID alone does not guarantee a request is currently listed or available to contribute to.

The v2 exporter accepts reviewed v1 and v2 responses that match the publication. A saved catalog
remains as exported until replaced through the publication workflow. A code rollback to v1
returns v1 derivations on later API reads, including the original wording and grouping. The v1
exporter refuses a saved v2 response. Re-exporting with v1 needs a matching reviewed v1 response.
Keep the saved response and its rules version when exact historical request output is needed.
