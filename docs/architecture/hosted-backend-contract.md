# Hosted backend boundary

Draft, 24 November 2026. This is the contract between the API, the deployment described in the
reader runbook (#71) and the hosted web app, and it describes what #76 actually implements, except
the one section marked proposed. It provisions nothing and deploys nothing. The hosted reader stays a separate read-only service.

The local demo stays as it is. Development identity, the `prn_` credentials, the bootstrap and the
loopback checks keep working in `development` and `test`. Hosted mode is a second way of starting
the same API and worker, and the two never share a process or a database.

## What we reuse

| Existing mechanism | Hosted use |
|---|---|
| `HostedIdentity.authenticate` from #75 | The only hosted credential check, on every request: the reader's workload token (Google signature, exact audience, exact numeric service account subject), then the user's Firebase token (project, Google sign-in only, verified e-mail flag, no tenant, `auth_time`, provider revocation and disabled accounts) |
| `authorize_hosted_scope` from #75, with #76's binding loader | Every investigation read and write. #76 provides `load_binding` from PostgreSQL (`hosted/enrollment.py`); #75 applies the binding, cut-off and principal rules, then `authorize_principal_scope` |
| `authorize_principal_scope` and the `principals` / `principal_permissions` rows | Same investigation lock, same grants and the same order as the local demo. Roles only come from the database |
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
| `HOSTED_ACCESS_MODE` | unused | `closed` (default), `read_only` or `read_write`, see [Access modes](#access-modes) |
| `HOSTED_IDENTITY_PROJECT_ID`, `HOSTED_WORKLOAD_AUDIENCE`, `HOSTED_WORKLOAD_SUBJECT` | unused | required |
| `HOSTED_SOURCE_PROFILES` | unused | `read_write`: at least one known profile, as a JSON list. Otherwise left out |
| `RECEIPT_SIGNING_KEY` | required | `read_write` only |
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

## Access modes

`HOSTED_ACCESS_MODE` says what a hosted API serves. It is `closed` unless set, so a hosted API
nobody configured serves nothing private.

| Mode | Serves | Everything else | Source profiles | Worker | Database login |
|---|---|---|---|---|---|
| `closed` | `/health`, `/ready` | 503 `Hosted access is closed` | none | refuses to start | any hosted login |
| `read_only` | also `GET` of `/me`, `/me/receipts`, `/receipts/{id}`, `/receipts/{id}/artifacts/{v}` and the investigation reads (state, corrections, evidence requests, versions, artifacts) | 403 `Hosted access is read-only` | none | refuses to start | member of `civiscope_read_only` |
| `read_write` | every route below | | at least one | runs | member of `civiscope_runtime` |

In `read_only` mode, everything else means every write (reports, corrections, invitations,
contributions), every method but `GET`, any path not in the list, and
`GET /investigations/{id}/recipients`, which is a read but only serves to pick who to invite.

Two checks refuse a write, and each one is enough on its own:

1. **The API.** A middleware compares each request with the list for the mode
   (`hosted/modes.py`) and answers the refusal itself. It runs before the workload and user
   tokens are read and before any database access, so the write handlers never run, whatever
   the web app does. The list names what is allowed: a route added later is refused until
   someone adds it there.
2. **The database login.** `read_only` refuses a login that can insert, delete, truncate or
   update anything (only the lock-only key columns are allowed). It is checked on every
   connection, with the hosted marker. With the runtime or owner login the API refuses to
   start, and a write grant added later makes the next request answer 503 `Database
   environment mismatch`. So a route listed by mistake, or a read that writes, still can't
   change a row, and the read-only login can't take a job off the queue.

Everything else stays as in `read_write`: the workload token, the Firebase checks, enrollment,
the session cut-off, revocation and the grants. `/me` says `access_mode: "read_only"` and lists
no action but `read`. Owner-only receipts stay owner-only.

`read_only` and `closed` need no source profile and no receipt signing key, and refuse a source
profile: nothing is collected, so a profile there means someone expects collection. The worker
and `collect_hosted` refuse both modes. Only `read_write` runs the worker and needs at least one
known profile. The release stage needs `read_write` (see [Release gates](#release-gates)).

### Startup and readiness

Startup refuses any combination above with one `ValueError` that lists every problem, before a
route is built. A hosted API then opens one connection, the same way a request does: hosted
marker, and in `read_only` the login check. If that fails, it doesn't start.

| Endpoint | Answer |
|---|---|
| `GET /health` | Always 200 `{"status": "ok", "check": "liveness", ...}`, in every mode. It says nothing about dependencies |
| `GET /ready` | 200 `{"status": "ready", "check": "readiness", "checks": {"database": "ok", "environment": "ok"}, "access_mode": "<mode>"}` when a connection passes the same checks as a request |
| | 503 with `"checks": {"database": "ok", "environment": "mismatch"}`: unmarked database, or in `read_only` a login that can write |
| | 503 with `"checks": {"database": "unavailable", "environment": "unknown"}`: database unreachable |

`/ready` doesn't call Google or Firebase. A missing lookup credential or unreachable Google
endpoint shows up as 503 `Hosted identity is unavailable` on the first signed request. The local
demo's `/ready` is unchanged and has no `access_mode`.

[`deploy/hosted-api/read-only.env.example`](../../deploy/hosted-api/read-only.env.example) is
the read-only configuration for staging.

## How a request says who sent it

The browser never calls the API. It sends its Firebase ID token to a same-origin Next.js route
handler. The handler discards any workload header the browser sent and calls the private API
with:

```text
Authorization: Bearer <the signed-in user's Firebase ID token>
X-Civiscope-Workload-Authorization: Bearer <Google ID token for the reader's service account, audience HOSTED_WORKLOAD_AUDIENCE>
Civiscope-Invitation: inv_...        (contributions only)
```

The handler gets the workload token from its own Cloud Run metadata identity endpoint. The
deployment notes on #75 (`deploy/google-cloud/hosted-auth/README.md`) cover the service
account, the audience and the private network path.

The API checks them in this order and stops at the first failure:

1. **Workload,** by #75's `HostedIdentity.authenticate`: Google signature and issuer
   (5 s timeout, no redirects), audience exactly `HOSTED_WORKLOAD_AUDIENCE`, `sub` exactly
   `HOSTED_WORKLOAD_SUBJECT`, the service account's immutable numeric unique ID (an address can
   be reassigned, the ID cannot). The user token is not even read before this passes.
2. **User,** by the same call: #75's `FirebaseIdentity.verify` checks the signature, project,
   `google.com` sign-in only (custom, anonymous, password, phone and other providers are
   refused), verified e-mail flag, no tenant, a valid `auth_time`, and Firebase's own revocation
   and disabled-account check. It returns `HostedSubject(issuer, subject, auth_time)`. Custom
   claims are ignored. The API never stores the e-mail address, name or picture.
3. **Enrollment,** in PostgreSQL. The `(issuer, subject)` must have a binding in
   `principal_identities` that is not revoked, to an enabled principal, and the token's
   `auth_time` must not be older than the binding's session cut-off. In a write the binding
   row, then the principal row, are share-locked, always in that order, so an operator's
   unbind, cut-off or disable waits for the write in progress and applies to the next request.
4. **Grants.** The existing `authorize_principal_scope`: verified human, `investigation:read`,
   then the operation permission.

Step 3 has one implementation, #75's `load_hosted_principal(conn, identity, load_binding,
lock)`, with #76's binding loader. Investigation routes reach it through #75's
`authorize_hosted_scope`, routes outside one investigation (`/me`, reports, receipts) through
`EnrolledCaller.load`. `test_every_hosted_route_uses_the_shared_principal_step` replaces it with a
stub and checks that every documented hosted route ends there.

### Errors

Every hosted response body is `{"detail": "..."}` and every private path is `Cache-Control:
no-store`.

| Status | `detail` | Meaning | Web app |
|---|---|---|---|
| 403 | `Workload access required` | Workload token missing, malformed, forged, for another audience or another service account | A private service failure. The handler answers the browser with a generic 503 and never a sign-in prompt |
| 401 | `Valid sign-in required` | User token missing, invalid, expired, not a Google sign-in, revoked by the provider, or signed in before an operator session cut-off | Ask the user to sign in again |
| 403 | `Participant access required` | Signed in, but not enrolled, binding revoked, principal disabled, or account disabled in Firebase | Show "no access". Signing in again does not help |
| 403 | `Verified human identity required` / `Operation permission required` | Enrolled, but not allowed to do this | Hide or disable the action |
| 403 | `Invitation is not usable` | Any invitation problem: missing, malformed, unknown, revoked, expired, used up, for another investigation, naming someone else, issuer lost authority, recipient now a reviewer | Show one message. Never a sign-in prompt |
| 404 | `Resource not found`, `Receipt not found`, `Artifact not found` | Outside the caller's scope, or does not exist | Same message for both |
| 409 | `Idempotency key payload conflict`, `Stale investigation version`, ... | Existing conflicts | Reload |
| 422 | validation | Includes an off-profile URL and a report with an excerpt | Show the field |
| 429 | `Admission limit reached`, with `Retry-After: 60` | Over a quota (below) | Show it with the retry time |
| 503 | `Hosted identity is unavailable`, `Database unavailable`, `Database environment mismatch` | Google certificates, Firebase or the lookup credential unreachable, database, marker or read-only login problem | Retry later |
| 403 | `Hosted access is read-only` | `read_only` mode: any write, before the tokens are read | Hide the action. Not a sign-in problem |
| 503 | `Hosted access is closed` | `closed` mode: any route but `/health` and `/ready` | Service unavailable |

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

The operator tool works whatever `HOSTED_ACCESS_MODE` says, so people can be enrolled and
sessions cut while the API is read-only. The mode is what the API serves; the operator connects
with its own login, which can write enrollment, and the read-only login check is not applied to
it.

| To stop | Action | Next request |
|---|---|---|
| One person everywhere | `disable` | 403 `Participant access required`. Accepted inputs keep their attribution |
| A provider account | `unbind` | 403 `Participant access required` |
| A stolen session | `revoke-sessions` here, and revoke the refresh tokens in Firebase | 401 `Valid sign-in required` for every session signed in before the cut-off. A fresh sign-in passes |
| A role | `revoke-grant` | 403 or 404; invitations from that issuer stop (existing recheck) |
| A provider-side ban | disable the account in Firebase | 403 `Participant access required` (checked by #75 on every request) |
| One invitation | `DELETE .../invitations/{id}` | 403 `Invitation is not usable` |

The session cut-off compares the signed `auth_time` from #75 with `tokens_valid_after`. Both are
whole seconds for the comparison: the cut-off is rounded up, so a sign-in in the same second as
the cut-off is refused too and the next second passes. `revoke-sessions --clear` removes the
cut-off. A binding is kept after `unbind`, so an unbound account stays retired and `bind`
refuses it.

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

In `read_only` mode only the `GET` routes are served, except `/recipients`. The local `/reports`
and `/receipts` routes (anonymous reports, receipt tokens) are not installed in hosted mode. A `prn_` credential or a receipt token is just an invalid credential there.

### Shapes that differ from the local demo

- `GET /me` returns `principal_id`, `stage` (`rehearsal` or `release`), `access_mode`
  (`read_only` or `read_write`; in `read_only` no action but `read` is listed), `can_act`, the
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
- `civiscope_read_only` (the API in `read_only` mode, no worker): read what the read routes show,
  and lock on the same key columns, plus `investigations.id`. Nothing else: no invitation
  secrets, no audit trail, no insert, update or delete. The API checks this on every
  connection.
- `civiscope_operator`: enroll, enable or disable, grant and revoke, cut sessions, mark the
  database, append to the audit trail. It cannot touch investigations, corrections or the queue.

Every hosted integration test runs the API and the worker as a member of `civiscope_runtime`
(or `civiscope_read_only` for the read-only API) and the operator tool as a member of
`civiscope_operator`, with this file's grants, and tries each escalation listed above. CI runs them on every push with PostgreSQL, and
`CIVISCOPE_REQUIRE_FULL_SUITE=1` fails the job if any test is skipped.

## Release gates

`HOSTED_RELEASE_STAGE=release` refuses to start until the gates the code can see have a recorded
decision. It also needs `HOSTED_ACCESS_MODE=read_write`: what a read-only release may show depends
on the source approvals of the data it holds, which the code can't see, so it isn't defined yet.

1. **Approved source profile.** Every enabled profile names the review that approved it (licence,
   reuse, origins). `govuk-news` has none yet.
2. **Persistent retention policy.** `HOSTED_RETENTION_POLICY` names the approved decision on how
   long page text, reports and audit rows are kept in the persistent database, and how they are
   deleted.
3. **Network-level egress.** `HOSTED_EGRESS_POLICY` names the firewall rule in place: the worker
   reaches only PostgreSQL, DNS and the enabled profiles' origins; the API only PostgreSQL, the
   metadata server, and `www.googleapis.com` and `identitytoolkit.googleapis.com` through
   Private Google Access (see #75's deployment notes). The code refuses non-public and
   off-policy addresses too, so the two check each other.

Checked by people before release, not by the code: cross-account receipt and invitation checks,
quota races, the machine-inferred-only correction rule and a restore rehearsal on the hosted
database, all on staging. Staging uses its own database, marker and catalog.

## Migration order

Hosted takes `0009_hosted_identity`, chained from `0008_evidence_request_id`. It adds
`principal_identities`, the `report:create` permission, the `hosted_identity` attribution,
`audit_events`, `database_environment` and the fixed-key triggers (principals, permissions,
identities and `investigations.id`, so the lock-only grants can't change a row). The portal migration comes
next as 0010, on top of it. The destructive downgrade only accepts
`CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0009_hosted_identity`, as #74 asks, so it never shares a
switch with another revision.

## Proposed: public request references (not implemented)

Nothing below is in the code yet. It needs agreement on #76 from the web (Agent D) and security
(Agent A) before any schema or catalog change. It answers the open point from #71: a published
evidence request should lead a signed-in participant to what they can do about it, without the
public catalog holding a private ID.

**The reference.** `prq_` + 26 lowercase base32 characters (130 random bits), one per published
request: a (version record, request ID) pair in an approved publication. It is an identifier,
not a credential: it can sit in a URL or a log, it grants nothing, and it says nothing about the
investigation, the request ID, invitations or contributors. `prq_` and not the engine's `erq_`:
the engine ID is derived from the investigation ID and a URL, so publishing it would let anyone
holding a private ID check it against the catalog.

**Lifecycle.** The operator tool creates the references when it approves a publication that has
request items (`reference-requests --version-record <id>`), in `public_request_references`
(reference, investigation, version record, request ID, created, retired). The same pair in a
later publication keeps its reference. A reference is never reused or deleted; unlisting a
version or case retires it. #71's export reads the table in its read-only transaction and puts
`ref` in each catalog request item. It cannot create one, so an unmapped request fails the
export.

**Resolution.** `GET /request-references/{ref}`, hosted, after the usual workload, sign-in and
enrollment checks. A caller is eligible with `investigation:read` on the investigation, or (in
`read_write` mode) as the named recipient of a usable invitation bound to that request. Answer:

```json
{
  "ref": "prq_...",
  "investigation_id": "...",
  "request_id": "erq_...",
  "published_version_record_id": "...",
  "current": false,
  "current_gap": "open | resolved | withdrawn | unknown",
  "actions": ["read", "invite", "contribute"]
}
```

`actions` follows the grants and the mode: `read` with `investigation:read`, `invite` with
`invitation:manage`, `contribute` for the invitation's recipient, and nothing but `read` in
`read_only`.

**Stale version.** The reference names the published version. When the investigation has a newer
applied version, `current` is false and `current_gap` is the same request ID's state there, or
`withdrawn` when it is gone. `invite` and `contribute` are only listed while `current_gap` is
`open`. The web app then says the request changed since publication and links to the case.

**Missing, retired or not yours.** One answer, 404 `Resource not found`: unknown reference,
malformed reference (404, not 422, so the format can't be probed), retired reference, gone
investigation, or a caller who is neither eligible case. Not signed in or not enrolled gets the
usual 401 or 403 first, before the reference is looked at. References are public, so the 404
only tells a caller that they have no access.

**What it never does.** It doesn't authorize a write. A contribution still needs the signed-in
named recipient and the request-bound invitation secret in `Civiscope-Invitation`, and the API
ignores any reference on a POST.

**Schema, after agreement.** The table (operator: insert and retire; runtime and read-only:
select), two operator commands, a migration after Abdel's 0010, and `ref` in #71's catalog
schema and `validate-catalog.mjs`.

**Receipts (asked on #76).** Today an owned receipt has `receipt_id`, `status` (the
contribution's own collection job), `failure_reason`, `machine_version` and `investigation`
(the version of that run only). None of them names a request or says whether the input made it
into a published version. Proposed for hosted owned receipts only: `evidence_request_id` (the
request the caller's own contribution addressed, already known to them through the invitation)
and `incorporation` with `state` `pending`, `included` (with the `version_record_id` and
`sequence` of the first applied version that includes it) or `failed` (the reassembly that took
it failed for good and no later version includes it). Both describe the caller's own input only.

## Open points

1. **Deployment:** confirm the reader's audience and service account unique ID for
   `HOSTED_WORKLOAD_AUDIENCE` and `HOSTED_WORKLOAD_SUBJECT`, the private VM firewall rules for
   the egress gate, and who runs the operator tool on the day.
2. **Web and security:** agree on the public request reference above before it is built. Until
   then, link to the case.
3. **Web:** a reviewer with a collection-wide grant sees the 50 newest investigations in `/me`.
   A paginated investigation list is small to add if the event needs more.
4. **Release:** a read-only release is refused until someone decides what it may show.
