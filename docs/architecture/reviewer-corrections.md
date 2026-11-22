# Reviewer correction implementation boundary (#18)

The authorization contract was accepted and squash-merged in
[PR #42](https://github.com/AnasAEA/civiscope/pull/42), commit `b974cc1`. This first implementation
slice adds the correction API, authentication/authorization and append-only event storage. It
does not implement #38's persistence/worker work, the local bootstrap or endorsement.

## Available code, disabled by default

`review/api.py` exposes the accepted `POST /investigations/{id}/corrections`,
`GET /investigations/{id}/corrections?state=active|all` and
`GET /investigations/{id}/corrections/{correction_id}` shapes. Reject, withdrawal and supersession
append events; they never rewrite a prior reason or machine version. Reasons and version/revision
preconditions are required. Idempotent retries return the existing event before stale checks,
after checking current authority; conflicting payloads and concurrent changes return 409.

Reviewer use requires `DEVELOPMENT_IDENTITY_ENABLED=true`, an enabled development/test checkpoint,
configured receipt credentials and a direct loopback client. The switch defaults to false. Hosted
opt-in fails application creation. Forwarding headers are rejected even from a loopback peer.
There is no identity header, role selector, registration route, implicit reporter or shared token.
The existing receipt/report endpoints and acquisition/retrieval defaults are unchanged.

Only server-stored `prn_` credential digests, enabled verified human principals and scoped grants
authorize correction. Receipt/invitation credentials cannot review. Self-review and unknown affected
input attribution return 403. Latest applied input attribution includes all contributors to a
deduplicated artifact, even when no new machine version was created. For a page admitted by an
invitation, the issuer counts as a contributor next to the recipient it named. Unprocessed input attribution
returns 409. Foreign resources are concealed with 404. Correction responses and errors have
`Cache-Control: no-store`; validation errors omit request values. On `/investigations/...` they
are one generic message; on `POST /reports` they keep FastAPI's list shape with only `type` and the
field location, so the web form can still say which field is wrong.

## Integration with Abdel's #38 work

There was no published #38 implementation branch when this slice started. The
[coordination request](https://github.com/AnasAEA/civiscope/issues/38#issuecomment-6944835680)
asks Abdel to confirm the following seams. The hooks are proposed Python integration interfaces;
they do not change the accepted HTTP contract.

`create_app(..., correction_integration=...)` accepts a trusted server-side `CorrectionIntegration`:

- `load_attributions(conn, investigation_id, applied_job_id)` returns `AppliedAttributions` from
  the latest durable input manifest: matching investigation/job IDs, the complete contribution
  ID set, and all supplying principal IDs (or explicit unknown) for each artifact version.
- `request_reassembly(conn, investigation_id, expected_revision)` advances revision once and
  durably enqueues/coalesces reassembly, returning the new revision. It must use the supplied
  connection and must not commit. Event insertion and queue/revision changes roll back together.

#18 locks the investigation, rechecks principal/grants under locks, validates target/current JSON
and IDs, then performs these calls inside its transaction. Without an integration, new writes fail
closed with 503. #38 retains ownership of schema/backfill for investigations, contributions,
invitations, versions and jobs, plus intake, acquisition checkpoints, queue and lease-fenced finish.

`review/schema.py` contains only #18 DDL hooks, not an installed Alembic migration. Create principals
before invitation FKs, then scoped permissions/corrections after the investigation/version keys.
Abdel must confirm migration ordering and runtime grants. No API startup creates tables, installs
DDL or provisions credentials. Existing migrations and the current worker/store are untouched.

During #38's locked input snapshot call
`active_rejected_relationship_ids(conn, investigation_id)` and pass the returned IDs to
`assemble_investigation(..., rejected_relationship_ids=...)`. Persist them in that job's input
manifest and retain the existing revision/parent/lease fences at finish. Retain unfiltered
candidates for withdrawal; loading suppression only after analysis cannot bypass a stale fence.

The accepted local bootstrap still needs #38's intake writes to support an externally owned
transaction. Do not call today's independently committing `submit` and then reattribute an
anonymous report. No bootstrap command is supplied by this slice. Endorsement remains separate;
its accepted endpoints, immutable version binding and independent-review checks are unchanged.

## Tests and remaining security dependencies

`tests/review/` exercises the actual FastAPI routes, PostgreSQL event tables and database-loaded
rejection IDs through repeated real fixture collection/BM25/assembly. It verifies suppression after
rescoring/restart, unchanged reruns, reason-preserving withdrawal/supersession, concurrent retries,
competing corrections and rollback. Negative cases include self-review with otherwise valid grants,
unknown inputs, service credentials, stale hash/revision, revoked authority, foreign resources,
proxy headers, body-selected identities and corrupted stored versions. SQL triggers reject update,
delete and truncate of correction history.

The shared #38 tables/manifests and reassembly hook are clearly labelled test-only contract fixtures.
Their queue hook records a transaction request; it is not a worker or a version-publishing substitute.
These tests do not establish the full deployed rejection → worker → persisted current-version loop.
Replace the dependency fixtures with #38 migrations/adapters and add that acceptance test before
marking #18's correction flow complete.

Runtime credentials must not own the schema or have DDL, role-grant or bootstrap authority; triggers
do not protect history against a database owner who can drop them. Principal/permission revocation,
claim/recovery and publication must share the accepted lock order. A verified fixture principal is
not proof of real-world identity or independence: hosted reviewer use stays disabled. These items,
durable wakeups, bootstrap atomicity and producer-side attribution coverage require integration
review with Abdel before this draft is ready to merge. No outward release path is introduced.
