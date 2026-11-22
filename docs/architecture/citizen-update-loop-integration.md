# Citizen update loop integration

The integration starts from `main` at `afceec5d8c2470caddb057083d73ad6ae1a162d8`. [#42](https://github.com/AnasAEA/civiscope/pull/42) was squash-merged at `b974cc1` and defined the API and transaction contract. The conclusions in its contract supersede the earlier receipt-token suggestions in [#38](https://github.com/AnasAEA/civiscope/issues/38) and [#18](https://github.com/AnasAEA/civiscope/issues/18). The [investigation workflow](investigation-workflow.md) describes the separation between acquisition, machine history and human decisions. [#55](https://github.com/AnasAEA/civiscope/pull/55) identified the supporting-span persistence gap. The baseline already contains the frontend's quote verification.

| Input | Original commits in order | Integration commits in order |
|---|---|---|
| [#51](https://github.com/AnasAEA/civiscope/pull/51) | `8e96760 df0d96d 1897c7f 67e9f6e 547f0cc 3b6b503 316bc27 77a6e78 36f166e c59e2f2 f0621a1` | `f3b9b64 afc6c5e 3733d32 fd8fb04 bd3544a c11cec9 ba906bd 40e5151 3117efe 4ce4794 abc2227` |
| [#52](https://github.com/AnasAEA/civiscope/pull/52) | `43eaaf1 0f3fda8 4e8fb02` | `4ce3b2d c43e410 ca1aea8` |
| [#43](https://github.com/AnasAEA/civiscope/pull/43) | `5814a70` | `059fca8` |

#51 and #52 forked from `fc5bf8f` and #52 contains #51's head. #43 forked from `b974cc1`. The patches applied cleanly in that order. The integration reconciles the runtime schema and fixture DDL, replaces the empty rejection hook and uses the real queue and attribution functions for correction transactions. Migration `0007` calls #43's DDL after `0005` and `0006` create the shared keys. Acceptance cases that use #43's transaction spy remain isolated on the pre-#38 schema.

## Transition audit

The paths in the matrix are under `apps/api`. The [update-loop contract](update-loop.md) has the lock order, and the [authorization contract](m2-authorization-contract.md) has the endpoint shapes.

| Transition | Baseline drafts | Integrated contract and ownership | Verification |
|---|---|---|---|
| Citizen report → investigation, receipt and jobs | #51 atomically creates the investigation and contribution. #52 separates collection and assembly. | `main.py` and `checkpoint_store.intake` commit the report, first contribution, receipt, collection job and aggregate wakeup together. `POST /reports` is anonymous and uses collection-scoped idempotency. `review/bootstrap.py` uses the same intake on the operator's transaction with initial attribution for the demo. | `test_checkpoint_integration.py`, `test_investigation_records_integration.py`, and `test_citizen_update_loop_integration.py` exercise PostgreSQL, HTTP intake and bootstrap rollback. |
| Initial acquisition and analysis → V1 | #52 runs the real worker and union store, with internal calls for updates. | `worker.run_once` collects bounded fixture pages and analyzes them with BM25. The contribution job saves its own receipt result and wakes the aggregate on completion or terminal failure. The aggregate waits for every contribution outcome. `checkpoint_store.finish` validates the version and atomically commits the job outcome, immutable record and current/applied pointers. Lease token, wall-clock expiry, revision, parent record and applied job fence publication. | `test_citizen_update_loop_integration.py` covers V1, correct and incorrect citations, process recovery and expiry during publication. `test_investigation_reassembly_integration.py` exercises rollback and stale snapshots at the store boundary. |
| Citizen B → authorized contribution and durable reassembly | #52 supplies `contribute` and the queue. Invitation API and invitation-scoped replay were missing. | `review/api.py`, `review/access.py` and `checkpoint_store.contribute` use a manager-issued, expiring invitation scoped to one investigation. The transaction locks the investigation, then the invitation, and commits the contribution, server-derived attribution, own receipt/job, revision and coalesced aggregate wakeup. Same invite/key/body gives the original receipt and accepted revision. | `test_citizen_update_loop_integration.py` checks concurrent requests, shared keys under separate invites, duplicate delivery, conflicts, policy, expiry, revocation, foreign scope and pending attribution. |
| Reassembly → V2 and version diff | #52 has real union reassembly and diff via store and worker. Private aggregate reads were missing. | `checkpoint_store.union_for` and `reassembly.union_run` use stored contribution runs, preserve each source's suppliers and deduplicate artifact versions. They recompute observed links and reuse the original BM25 seed. `investigation/orchestration.py` calculates the diff, which publication checks against the real parent. `review/access.py` exposes the scoped history and version-bound evidence. An unchanged hash still advances the applied job for review eligibility. | `test_citizen_update_loop_integration.py` compares the V2 diff to V1, verifies stored evidence through the API and checks duplicate suppliers. `test_investigation_reassembly_integration.py` covers a no-new-version update and retained provenance. |
| Reviewer reject → correction and queue event | #43 has a real API and correction transactions. Its #38 queue and attribution tests use contract fixtures. | `review/store.py` requires a verified local principal with scoped read and correction grants. It checks current hash/revision and target, denies affected-input self-review and unknown attribution, and appends the correction with the revision and durable wakeup on one connection. Authorized replays reuse the event. | `test_citizen_update_loop_integration.py` covers actual scopes, self-review, stale state, repeat requests, spoofed fields and the append-only trigger. `tests/review/test_corrections.py` separately verifies authorization branches and transaction rollback with a queue spy. |
| Durable correction → V3 and later reruns | #52's active rejection loader was empty. #43 tested suppression in fresh analysis with direct assembly. | `checkpoint_store` snapshots the event IDs and their logical relationship scope under the investigation lock. `worker.py` applies them to fresh analysis and fallback assembly. Publication checks that rejected relationships are absent. Withdrawal appends a successor and allows A → B → A with a new record UUID and predecessor. | `test_citizen_update_loop_integration.py` verifies the V3 pointer, immutable history, suppression on rerun, unchanged receipt and restoration under a new publication record. |

## Private frontend contract

Use the paths below relative to `/investigations/{investigation_id}`. Receipts continue to use `/receipts/{receipt_id}` and their own artifact routes. Pass bearer credentials via the server and use the matching credential for each action. These endpoints set `Cache-Control: no-store`.

| UI action | Endpoint and fields |
|---|---|
| Create or revoke an invitation | Manager uses `POST /invitations` with `invitation_id`, a required `recipient_principal_id` (a contributor with no review or management grant) and `expires_in_seconds`. The 201 result has `invitation_id`, `investigation_id`, `expires_at`, `permission` and a one-time delivery of the secret `token`. `DELETE /invitations/{invitation_id}` returns 204. |
| Add evidence | `POST /contributions` with the invitation and `submitted_url`, optional `note` and `idempotency_key`. The 202 result has `investigation_id`, `contribution_id`, `accepted_revision`, `receipt_id` and `private_token`. The latter two open the contributor's own receipt. |
| Poll the current version | `GET /investigations/{investigation_id}` with a read grant returns `revision`, `applied_revision`, `update_pending`, `current_version`, `active_correction_ids` and an empty `endorsements` list. Wait for `update_pending=false` before assuming the current version represents all accepted inputs. |
| Browse past versions and changes | `GET /versions?after_sequence=0&limit=20` returns `items` and `next_after_sequence`. `GET /versions/{version_record_id}` returns the exact publication. Use `sequence`, `version_record_id`, `previous_version_record_id`, `machine_version_id`, `input_revision`, `created_at`, `relationship_refs` and `version`. `version.changes` carries added/removed artifact versions, added/changed/removed relationships and `other_changes`. V1 has null changes. Use `GET /versions/{version_record_id}/artifacts/{artifact_version_id}` for scoped text and provenance. Spans use Unicode code-point offsets. |
| Review and display corrections | `POST /corrections` uses `action`, `target_version_record_id`, `relationship_id`, `reason`, `expected_machine_version_id`, `expected_revision` and `idempotency_key`, plus `prior_correction_id` for withdrawal/supersession. A 202 returns `correction` and `update_pending`. `GET /corrections?state=active\|all` or `GET /corrections/{correction_id}` gives the reason, relationship and target, revision, opaque author, event time, `active` and `successor_id`. After processing, `version.suppressed_by_correction` identifies matching candidates omitted in that version. |

Handle 401 as an unusable credential, 403 as a forbidden action, 404 as a missing or out-of-scope resource, 409 as stale state/conflicting replay or unprocessed attribution, and 422 as a request/source policy error. Use the same idempotency key after a lost response and a fresh key after refreshing and changing the body.

## Local acceptance and limits

Run the database suite with `CIVISCOPE_TEST_DATABASE_URL` pointed at a disposable PostgreSQL instance. From `apps/api`, run `uv run --locked pytest -q`. Provision the attributed demo with `uv run --locked python -m civiscope_api.review.bootstrap <private-bundle-path>` on the migration owner's connection, after `alembic upgrade head`. Use an empty loopback database, checkpoint/development identity opt-in and a directory with mode 0700 outside the repository. The bundle has mode 0600. The ordinary first report HTTP flow is exercised independently and remains anonymous.

The separate HTTP smoke ran with the API bound to loopback, BM25 in fresh worker processes and a PostgreSQL runtime role that had no schema ownership, DDL, history mutation or identity provisioning. This is the grant shape used on the disposable schema after creating the role and applying the migrations:

```sql
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO checkpoint_runtime;
GRANT SELECT, INSERT ON reports, receipts, contributions, artifact_versions, run_artifacts,
    machine_versions, corrections, invitation_capabilities TO checkpoint_runtime;
GRANT SELECT, INSERT, UPDATE ON investigations, investigation_jobs TO checkpoint_runtime;
GRANT UPDATE (revoked_at) ON invitation_capabilities TO checkpoint_runtime;
GRANT SELECT, UPDATE (id) ON principals, principal_permissions TO checkpoint_runtime;
```

The column grants meet PostgreSQL's row-lock privilege requirement. The scoped permission fields and principal credentials are writable only by the operator. Start the local HTTP service with `--host 127.0.0.1 --no-proxy-headers`.

The database suite passed all 501 tests on PostgreSQL 14.19, including ten tests in
`test_citizen_update_loop_integration.py`. In the separate loopback HTTP run, the first private
receipt and its 21 supporting spans remained readable through all updates.

| Version | Record UUID | Content ID | Applied revision | Artifacts / verified spans |
|---|---|---|---:|---:|
| V1 | `73534936-b3f6-4be3-98fb-67acb0f60e22` | `mv_04515df8165dde82ff3ec55f9165107d` | 2 | 6 / 21 |
| V2 | `274a9def-234f-4820-a2c6-c4f0a67a6750` | `mv_7c54b9c9e39fc0dd968467fb38a3b238` | 4 | 7 / 23 |
| V3 | `01d92904-9f4d-40a2-8089-ef967462dd7a` | `mv_3d6c208a1bc2830a819b73b57e5e1d9b` | 6 | 7 / 21 |

V2 added artifact `av_5e3f7fcba2e4df1ccee9e52fa6833b30` and relationship
`rel_4eb9e1e6cc62939b87216aec98ee7388`, and changed five relationship scores.
Event `d4bebf52-145e-4eff-86b2-88500336db38` rejected that relationship. V3 removed it
while preserving the seven artifact versions. The test suite additionally exercised a later
rerun with the rejection still applied, and a withdrawal restoring V2's hash under a fourth
publication UUID.

| Local demo risk | Classification |
|---|---|
| Receipt, invitation and reviewer authority; concurrent inputs; stale or expired publication; citation mismatch | Passed the local acceptance gate. Use the separate runtime role and the supported synthetic configuration. |
| Hosted identity, participant independence, web controls and endorsements | Outside this demo. There is no endorsement write or public release path. Synthetic attribution and source overlap only establish which reports supplied a document. |
| A failed reassembly at the latest revision remains visibly pending after bounded retries | Nonblocking for the tested demo. A newer accepted input wakes fresh work after terminal failure. There is no operator retry API. |
| A worker killed before committing its contribution outcome can acquire the bounded source again | Nonblocking. Assembly retries reuse committed contribution runs. Mid-fetch checkpoint resumption is unverified. |
| Aggregate size, retention and lossy down-migrations | Nonblocking for this finite corpus. No high-volume load gate was run. The documented downgrade through `0004` can fail to preserve/re-upgrade investigations with existing contributions. Use a fresh database for the demo and keep a backup before downgrading. |

Merge recommendation after owner review is #51 → #52 → #43 → integration. Review the three drafts independently first. After any squash merges, replay the integration-only commits onto the resulting main in a new review branch and rerun the disposable database/worker gate. If the owners prefer one coordinated backend merge, review the stacked draft as a unit. The integration supplies the migration glue and queue/attribution adapter changes. Neither original owner needs to add an alternate implementation. Keep development identity off on standalone deployments until the migration and worker integration are both available.
