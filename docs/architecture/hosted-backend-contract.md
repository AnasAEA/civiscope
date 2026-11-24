# Hosted backend boundary

Draft, 24 November 2026. This is the contract between the API, the deployment described in the
reader runbook (#71) and the hosted web app, and it describes what #76 actually implements. It
provisions nothing and deploys nothing. The hosted reader stays a separate read-only service.

The local demo stays as it is. Development identity, the `prn_` credentials, the bootstrap and the
loopback checks keep working in `development` and `test`. Hosted mode is a second way of starting
the same API and worker, and the two never share a process or a database.

## What we reuse

| Existing mechanism | Hosted use |
|---|---|
| `FirebaseIdentity` from #75 | The only user token verifier: project, issuer, Google sign-in only, verified e-mail flag, no tenant, provider revocation and disabled accounts (`check_revoked=True`) |
| `authorize_principal_scope` from #75 and the `principals` / `principal_permissions` rows | Same investigation lock, same grants and the same order on every hosted read and write. Roles only come from the database |
| Invitations (#64, #67, #70): named contributor-only recipient, issuer recheck, 8 uses, request binding | Same rules, and the signed-in caller must be the named recipient |
| Idempotent contributions and corrections, 409 on a changed body | Same; report keys are scoped to the caller |
| Self-review and unknown-attribution checks | Same; hosted reports carry a verified attribution |
| PostgreSQL queue: leases, 3 attempts, frozen job output, reassembly coalescing | Same queue; a hosted worker only claims hosted jobs and a local one never does |
| `public_boundary` and the collector budgets | Every hosted fetch goes through them |

## Two modes, and the database says which one it is

| Setting | Local demo | Hosted |
|---|---|---|
| `CHECKPOINT_ENVIRONMENT` | `development` or `test` | `hosted` |
| `CHECKPOINT_ENABLED` | `true` | `false` |
| `DEVELOPMENT_IDENTITY_ENABLED` | optional | `false` |
| `LIVE_PILOT_ENABLED` | optional | `false` |
| `HOSTED_API_ENABLED` | `false` | `true` |
| `HOSTED_IDENTITY_PROJECT_ID`, `HOSTED_API_AUDIENCE`, `HOSTED_WORKLOAD_SERVICE_ACCOUNT` | unused | required |
| `HOSTED_SOURCE_PROFILES` | unused | at least one known profile |
| Database marker (`database_environment`) | must be absent | must say `hosted` |

The API and the worker refuse to start on any other combination, with one message listing every
problem. The settings alone are not trusted to tell the modes apart. A hosted database holds one
row in `database_environment`, written once by the operator (`mark-hosted`) and protected against
update, delete and truncate. Every connection checks it:

- a hosted process refuses an unmarked database, at startup and on each connection;
- the local API, the local worker, the bootstrap and the live pilot refuse a marked database. An
  IAP tunnel makes the hosted database look like `127.0.0.1`, which passes the bootstrap's
  loopback check, so the marker is what stops it;
- `mark-hosted` refuses a database that holds development credentials or bootstrap attributions.

## How a request says who sent it

The browser never calls the API. It sends its Firebase ID token to same-origin Next.js route
handlers, and the web server calls the private API with:

```text
Authorization: Bearer <Google ID token of the web server's service account, audience HOSTED_API_AUDIENCE>
Civiscope-Identity: <the signed-in user's Firebase ID token>
Civiscope-Invitation: inv_...        (contributions only)
```

The API checks them in this order and stops at the first failure:

1. **Workload.** Google signature (certificates cached, 5 s timeout), issuer
   `https://accounts.google.com`, audience exactly `HOSTED_API_AUDIENCE`, `email` exactly
   `HOSTED_WORKLOAD_SERVICE_ACCOUNT` and `email_verified`. The user token is not even read
   before this passes.
2. **User.** #75's `FirebaseIdentity.verify`: signature, project, `google.com` sign-in only
   (custom, anonymous, password, phone and other providers are refused), verified e-mail flag, no
   tenant, and Firebase's own revocation and disabled-account check. Custom claims are ignored.
   The API never stores the e-mail address, name or picture.
3. **Enrollment.** The verified `(issuer, subject)` must have an active binding in
   `principal_identities`, to an enabled principal. In a write the binding row, then the principal
   row, are share-locked, always in that order, so an operator's unbind, cut-off or disable waits
   for the write in progress and applies to the next request.
4. **Grants.** The existing `authorize_principal_scope`: verified human, `investigation:read`,
   then the operation permission.

### Errors

Every hosted response body is `{"detail": "..."}` and every private path is `Cache-Control:
no-store`.

| Status | `detail` | Meaning | Web app |
|---|---|---|---|
| 401 | `Service credential required` | Workload token missing or wrong | Configuration problem. Do not ask the user to sign in |
| 401 | `Valid sign-in required` | User token missing, invalid, expired, revoked by the provider, or older than an operator session cut-off | Ask the user to sign in again |
| 403 | `Participant access required` | Signed in, but not enrolled, unbound or disabled | Show "no access". Signing in again does not help |
| 403 | `Verified human identity required` / `Operation permission required` | Enrolled, but not allowed to do this | Hide or disable the action |
| 403 | `Invitation is not usable` | Any invitation problem: missing, malformed, unknown, revoked, expired, used up, for another investigation, naming someone else, issuer lost authority, recipient now a reviewer | Show one message. Never a sign-in prompt |
| 404 | `Resource not found`, `Receipt not found`, `Artifact not found` | Outside the caller's scope, or does not exist | Same message for both |
| 409 | `Idempotency key payload conflict`, `Stale investigation version`, ... | Existing conflicts | Reload |
| 422 | validation | Includes an off-profile URL and a report with an excerpt | Show the field |
| 429 | `Admission limit reached`, with `Retry-After: 60` | Over a quota (below) | Show it with the retry time |
| 503 | `Hosted identity is unavailable`, `Database unavailable`, `Database environment mismatch` | Provider, database or marker problem | Retry later |

## Enrollment and revocation

Only the operator tool creates principals, identities and grants. It runs in the operator session
over IAP with the operator database role and the hosted configuration, and writes an audit row in
the same transaction as each change:

```text
python -m civiscope_api.hosted.operator mark-hosted
python -m civiscope_api.hosted.operator bind --subject <firebase uid> [--label alias] [--verified]
python -m civiscope_api.hosted.operator grant --principal <id> --permission report:create --collection govuk-news
python -m civiscope_api.hosted.operator revoke-grant | disable | enable | unbind | revoke-sessions [--clear]
```

| To stop | Action | Next request |
|---|---|---|
| One person everywhere | `disable` | 403 `Participant access required`. Accepted inputs keep their attribution |
| A provider account | `unbind` | 403 `Participant access required` |
| A stolen session | `revoke-sessions` here, and revoke the refresh tokens in Firebase | 401 `Valid sign-in required` |
| A role | `revoke-grant` | 403 or 404; invitations from that issuer stop (existing recheck) |
| A provider-side ban | disable the account in Firebase | 401 (checked by #75 on every request) |
| One invitation | `DELETE .../invitations/{id}` | 403 `Invitation is not usable` |

The session cut-off compares the token's `auth_time` with `tokens_valid_after`. #75's verifier
does not return `auth_time` yet, so for now a cut-off blocks the account until the operator runs
`revoke-sessions --clear`. It fails closed; the request to pass `auth_time` on is on #75.

## Routes

| Route | Credential | Rule |
|---|---|---|
| `GET /me` | workload + user | Any enrolled principal; only its own grants |
| `GET /me/receipts?before=&limit=` | workload + user | Only the caller's own reports and contributions |
| `POST /reports` | workload + user | `report:create` on the collection |
| `GET /receipts/{id}`, `GET /receipts/{id}/artifacts/{v}` | workload + user | Only the principal the report or contribution is attributed to |
| `GET /investigations/{id}` and its reads | workload + user | `investigation:read` |
| `GET /investigations/{id}/recipients` | workload + user | `investigation:read` + `invitation:manage` |
| `POST`, `DELETE /investigations/{id}/invitations` | workload + user | `investigation:read` + `invitation:manage` |
| `POST /investigations/{id}/contributions` | workload + user + `Civiscope-Invitation` | The caller is the invitation's recipient |
| `POST /investigations/{id}/corrections` | workload + user | `investigation:read` + `correction:write` |

The local `/reports` and `/receipts` routes (anonymous reports, receipt tokens) are not installed in
hosted mode. A `prn_` credential or a receipt token is just an invalid credential there.

### Shapes that differ from the local demo

- `GET /me` returns `principal_id`, `stage` (`rehearsal` or `release`), `can_act`, the
  `collections` and up to 50 `investigations` the caller can read, each with `work`
  (`synthetic` for the training corpus collection, `real` otherwise) and `actions` (`report`,
  `read`, `correct`, `endorse`, `invite`), plus `investigations_truncated`.
- `GET /me/receipts` returns `items` of `{receipt_id, investigation_id, kind, status, work,
  created_at}`, newest first, and `next_before` for the next page. `status` is the job status:
  `queued`, `running`, `succeeded`, `partial`, `blocked` or `failed`. Denied and rate-limited
  submissions are never stored, the web app shows them from the 403 and 429 answers.
- `POST /reports` takes the existing `ReportSubmission` with no `excerpt`, and a `submitted_url`
  the collection's source profile accepts. It answers `202 {receipt_id, investigation_id}`
  without a private token.
- `POST .../contributions` answers `202 {contribution_id, investigation_id, receipt_id,
  accepted_revision}`, without a private token.
- `GET .../recipients` returns `{principal_id, label}` for enrolled participants of the collection
  with no review or management grant on the investigation. `label` is the operator's alias, never
  an address.
- Report idempotency keys are scoped to the verified principal (`hosted:` + SHA-256 of principal
  and key). Two people sending the same key get two reports, and a replay returns the caller's
  own receipt.
- A hosted `reject` may only target a `machine_inferred` relationship (GAP-3), 422 otherwise.
  Withdraw and supersede are unchanged. The local demo keeps its documented behaviour.

## Admission limits (GAP-6)

Each hosted write takes one transaction-scoped advisory lock before any row lock, authenticates,
answers a replay for free, then checks its limits, so parallel requests cannot share the last
place. Event defaults, deliberately small:

| Limit | Setting | Default |
|---|---|---|
| Reports per principal, rolling 24 h | `HOSTED_REPORTS_PER_PRINCIPAL_PER_DAY` | 2 |
| Reports per principal still collecting | `HOSTED_ACTIVE_REPORTS_PER_PRINCIPAL` | 1 |
| Invited contributions per principal, rolling 24 h | `HOSTED_CONTRIBUTIONS_PER_PRINCIPAL_PER_DAY` | 8 |
| Corrections per reviewer, rolling 24 h | `HOSTED_CORRECTIONS_PER_PRINCIPAL_PER_DAY` | 10 |
| Collection jobs queued or running, per investigation | `HOSTED_MAX_PENDING_JOBS_PER_INVESTIGATION` | 2 |
| Collection jobs queued or running, whole service | `HOSTED_MAX_PENDING_JOBS` | 8 |

The invitation's own 8-use limit stays. A correction wakes at most one reassembly per
investigation (later inputs coalesce into the waiting one); when none is waiting, it also needs a
place in the reassembly backlog, bounded by `HOSTED_MAX_PENDING_JOBS`. Over a limit nothing is
written and the answer is 429 with `Retry-After: 60`. Raise the defaults only after the quota race
tests pass on staging.

## Worker and sources

The hosted worker is the existing worker with the hosted settings. It claims only hosted jobs,
refuses a job whose stored request differs from what its source profile builds, fetches only
through `public_boundary` and stops collection after 20 s, inside the 40 s lease.

A source profile is a reviewed source policy, its page rule and its budget, written in code. The
operator only switches profiles on. `govuk-news` covers GOV.UK news stories and speeches with the
live pilot's origins, feed and search index, and 8 pages per run. It has no recorded approval: the
#68 approval covered the drought rehearsal, not this profile.

## Audit

`audit_events` is append-only (update, delete and truncate raise). One row is written in the same
transaction as each hosted write and each operator action: report, contribution and correction
accepted, invitation issued and revoked, identity bound and unbound, principal disabled and
enabled, sessions revoked, grant added and removed, database marked. A row holds the actor
principal (or `operator` and the database role), the action, the investigation and object IDs and
the time. Never tokens, notes, page text or provider claims. Replays and refused requests add no
row.

## Database roles

[`deploy/hosted-api/hosted-runtime-grants.sql`](../../deploy/hosted-api/hosted-runtime-grants.sql)
creates two group roles. The migration owner keeps DDL.

- `civiscope_runtime` (API and worker): read and insert the append-only records; update only the
  queue and investigation pointer columns it moves and an invitation's `revoked_at`. On
  `principals`, `principal_permissions` and `principal_identities` it can read and lock, nothing
  else: PostgreSQL needs UPDATE on one column for `FOR SHARE`, so it gets UPDATE on the key
  column only, and the migration makes those keys impossible to change. It cannot enroll, enable,
  verify, grant, unrevoke, mark the database or rewrite the audit trail.
- `civiscope_operator`: enroll, enable or disable, grant and revoke, cut sessions, mark the
  database, append to the audit trail. It cannot touch investigations, corrections or the queue.

The tests run the whole hosted flow under the runtime role and try each escalation listed above.

## Release gates

`HOSTED_RELEASE_STAGE=release` refuses to start until the gates the code can see have a recorded
decision:

1. **Approved source profile.** Every enabled profile names the review that approved it (licence,
   reuse, origins). `govuk-news` has none yet.
2. **Persistent retention policy.** `HOSTED_RETENTION_POLICY` names the approved decision on how
   long page text, reports and audit rows are kept in the persistent database, and how they are
   deleted.
3. **Network-level egress.** `HOSTED_EGRESS_POLICY` names the firewall rule in place: the worker
   reaches only PostgreSQL, DNS and the enabled profiles' origins, the API only PostgreSQL and
   Google's certificate and token endpoints. The code refuses non-public and off-policy addresses
   too, so the two check each other.

Checked by people before release, not by the code: cross-account receipt and invitation checks,
quota races, the machine-inferred-only correction rule and a restore rehearsal on the hosted
database, all on staging. Staging uses its own database, marker and catalog.

## Migration order

The schema change (`principal_identities`, `report:create`, the `hosted_identity` attribution,
`audit_events`, `database_environment` and the fixed-key triggers) is ready and tested, but its
revision number is not allocated yet: the portal work was told to take 0009. It goes in once the
order is agreed with the portal owner. Its destructive downgrade only accepts
`CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=<its own revision>`, as #74 asks.

## Open points

1. **#75 verifier:** return `auth_time` with the subject so a session cut-off can let a fresh
   sign-in through, and keep the `google.com`-only rule.
2. **Deployment:** confirm the workload audience, the web service account and the private VM
   firewall rules match `HOSTED_API_AUDIENCE`, `HOSTED_WORKLOAD_SERVICE_ACCOUNT` and the egress
   gate. Confirm who runs the operator tool on the day.
3. **Web:** a published request (#71's public catalog drops the request ID) still needs a
   server-side mapping from case, version and request to an action the signed-in user can take.
   Until then, link to the case.
4. **Web:** a reviewer with a collection-wide grant sees the 50 newest investigations in `/me`.
   A paginated investigation list is small to add if the event needs more.
