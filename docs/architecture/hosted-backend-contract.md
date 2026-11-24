# Hosted backend boundary

Proposed, 24 November 2026. This is the contract between the API, the cloud deployment
([hosted reader runbook](../../deploy/google-cloud/README.md) in #71) and the hosted web app. It
covers what the backend needs before anybody outside the operator team can write to it. It
provisions nothing, deploys nothing and does not touch the hosted reader, which stays a separate
read-only service with no database.

The local demo stays exactly as it is. Development identity, the `prn_` credentials, the bootstrap
and the loopback checks keep working in `development` and `test`. Hosted mode is a second way of
starting the same API, and the two never run in one process.

## What we reuse

Hosted mode adds an identity front door. Everything behind it already exists and is reused as it is:

| Existing mechanism | Hosted use |
|---|---|
| `principals` and scoped `principal_permissions` (`authorize_scope`) | Same rows and the same check on every read and write. Roles live only in the database |
| Invitations (#64, #67): named contributor-only recipient, issuer recheck, 8 uses, request binding (#70) | Same rules, plus the caller must be the named recipient |
| Idempotent contributions and corrections, 409 on a changed body | Same, keys are scoped to the caller |
| Self-review and unknown-attribution checks on corrections | Same, hosted reports now carry a verified attribution |
| PostgreSQL queue with leases, 3 attempts, frozen job output | Same queue, hosted jobs only |
| Collector limits and `public_boundary` (address checked at connect time, no redirects followed blindly, robots, budgets) | Every hosted fetch goes through it |

## Two modes, chosen at startup

| Setting | Development demo | Hosted |
|---|---|---|
| `CHECKPOINT_ENVIRONMENT` | `development` or `test` | `hosted` |
| `CHECKPOINT_ENABLED` | `true` | `false` |
| `DEVELOPMENT_IDENTITY_ENABLED` | optional | must be `false` |
| `HOSTED_API_ENABLED` | must be `false` | `true` |
| `LIVE_PILOT_ENABLED` | optional | must be `false` |
| Caller identity | `prn_` bearer, loopback only | Firebase ID token |

Startup fails if a hosted process sees development identity, the live pilot, the checkpoint
switch, a missing receipt signing key, a missing identity project or no enabled source profile.
A development process fails if `HOSTED_API_ENABLED` is set. In hosted mode a `prn_` credential is
just an invalid token (401), even if the database holds a principal with that digest.

## Identity

The hosted web app signs people in with Firebase Authentication (Google provider to start). It
sends the user's Firebase **ID token** to the API in `Authorization: Bearer <token>`. The API
checks it on every request, with no session of its own:

- RS256 only, `kid` must be in Google's published keys (fetched over HTTPS from
  `https://www.googleapis.com/service_accounts/v1/jwk/securetoken%40system.gserviceaccount.com`
  and cached as the response allows);
- `iss` is `https://securetoken.google.com/<project>`, `aud` is `<project>`;
- `exp` in the future, `iat` and `auth_time` not in the future (30 s leeway);
- `sub` present, at most 128 characters;
- `firebase.sign_in_provider` is in `HOSTED_SIGN_IN_PROVIDERS` (default `google.com`).

The API never reads the e-mail address, name or picture in the token and stores none of them.
Custom claims are ignored: a role in a token is never a role.

A verified token is only a key into the database. An operator binds `(issuer, sub)` to a principal
with the command line tool (no HTTP endpoint creates principals, identities or grants):

```text
principal_identities(issuer, subject) -> principal_id, tokens_valid_after, revoked_at
```

A user nobody has bound gets 401 with the same message as a bad token. The principal must be
`enabled`, `kind = human` and `identity_verified`, exactly like today.

### Revocation

| To stop | Operator action | Effect |
|---|---|---|
| One person, everywhere | `disable` | Next request 401. Accepted inputs keep their attribution |
| A stolen session | `revoke-sessions` | Tokens with `auth_time` before now get 401; signing in again works |
| A provider account | `unbind` | The subject maps to nothing (401) |
| A role | `revoke-grant` | Next request 403 or 404, invitations from that issuer stop (existing recheck) |
| One invitation | `DELETE .../invitations/{id}` | Existing route, existing rules |

Firebase tokens live one hour. We do not call the Firebase admin API: revocation is decided in our
own database on every request.

## Who can do what

| Route | Hosted credential | Permission |
|---|---|---|
| `GET /me` | ID token | any bound principal; returns its own ID and grants only |
| `POST /reports` | ID token | `report:create` on the collection |
| `GET /receipts/{id}`, `GET /receipts/{id}/artifacts/{v}` | ID token | the principal the report or contribution is attributed to |
| `GET /investigations/{id}` and its reads (`/versions`, `/evidence-requests`, artifacts, corrections) | ID token | `investigation:read` |
| `POST/DELETE /investigations/{id}/invitations` | ID token | `investigation:read` + `invitation:manage` |
| `POST /investigations/{id}/contributions` | ID token **and** `Civiscope-Invitation: inv_...` | the caller is the invitation's recipient |
| `POST /investigations/{id}/corrections` | ID token | `investigation:read` + `correction:write` |

`report:create` is a new permission value, granted per collection like the others. Paths, bodies
and response shapes are the ones in the [M2 contract](m2-authorization-contract.md) and the
[evidence-request API](evidence-request-api.md), with these differences:

- `POST /reports` answers `202 {receipt_id, investigation_id}`. There is no `private_token`: a
  hosted receipt is read with the owner's identity, so there is no secret to forward or lose.
  The body is the existing `ReportSubmission`; `excerpt` is refused (422) and `submitted_url` must
  be a seed of an enabled source profile for that collection.
- `POST .../contributions` answers `202 {contribution_id, investigation_id, receipt_id,
  accepted_revision}`, again without `private_token`.
- `POST .../invitations` still returns the invitation `token` once. The manager hands it over
  out of band; it is useless without the recipient's own sign-in.
- Idempotency keys are scoped to the caller: two users with the same key get two reports.
- A hosted `reject` correction may only target a `machine_inferred` relationship. Rejecting an
  observed hyperlink or shared text is 422 (GAP-3). Withdraw and supersede are unchanged.
  Development mode keeps today's behaviour until the team decides GAP-3 for the demo.

Errors keep the existing order and wording: 401 bad or unknown identity (`WWW-Authenticate:
Bearer`), 403 known caller without the permission, 404 for anything outside the caller's scope,
409 conflicts, 422 validation, 429 admission, 503 database or configuration. Every response on
these paths is `Cache-Control: no-store`.

## Admission limits (GAP-6)

Every hosted write that creates acquisition work is admitted inside its own transaction, under one
transaction-scoped advisory lock, so parallel requests cannot go past a limit:

| Limit | Default setting |
|---|---|
| Reports per principal, rolling 24 h | `HOSTED_REPORTS_PER_PRINCIPAL_PER_DAY=5` |
| Invited contributions per principal, rolling 24 h | `HOSTED_CONTRIBUTIONS_PER_PRINCIPAL_PER_DAY=20` |
| Contribution jobs queued or running, per investigation | `HOSTED_MAX_PENDING_JOBS_PER_INVESTIGATION=4` |
| Jobs queued or running, whole service | `HOSTED_MAX_PENDING_JOBS=50` |

Over a limit the answer is `429 {"detail": "Admission limit reached"}` with `Retry-After: 60` and
nothing is written. A retry of an already accepted key returns its original answer first and
never counts. Corrections create no acquisition work and are not counted.

## Worker and sources

The hosted worker is the existing worker started with the hosted settings. It claims only hosted
jobs, refuses a job whose stored request is not exactly the request the server would build for
that profile, and fetches only through `public_boundary`. Time limits, the 3-attempt lease, the
analysis child process and the per-run budget are unchanged.

A source profile is a reviewed source policy plus its seed rule and budget. Profiles are code,
not configuration; the operator only picks which ones are on with `HOSTED_SOURCE_PROFILES`. The
first one is `govuk-news`: GOV.UK news stories and speeches, the same origins, robots result,
Atom feed and search index as the live pilot, a seed must be a `/government/news/` or
`/government/speeches/` page, at most 8 pages per run. Its reuse note differs from the pilot's
(text is kept in the private hosted database, not a disposable schema), so it needs a licence and
retention review before it is switched on outside a rehearsal.

## Audit

`audit_events` is append-only (no update, delete or truncate, like `corrections`). One row is
written in the same transaction as each hosted write and each operator action: report accepted,
invitation issued or revoked, contribution accepted, correction accepted, identity bound or
unbound, principal disabled or enabled, sessions revoked, grant added or removed. A row holds the
actor principal (or `operator` and the database role), the action, the investigation and object
IDs and the time. Never tokens, notes, page text or provider claims. Denied requests go to the
logs only, so a flood of bad tokens cannot fill the table.

## What the deployment needs

- **Network.** The API and worker are private. Only the hosted web app's server reaches the API.
  If Cloud Run IAM protects that hop, the web server sends its Google token in
  `X-Serverless-Authorization` and keeps `Authorization` for the user's ID token. PostgreSQL has a
  private address only.
- **Egress.** API: PostgreSQL and HTTPS to `www.googleapis.com` (signing keys). Worker:
  PostgreSQL, DNS and HTTPS to the origins of the enabled profiles (`www.gov.uk` for
  `govuk-news`). Nothing else. The worker also refuses non-public addresses and off-policy URLs
  itself, so the network rule and the code check each other.
- **Database roles.** The migration owner runs `alembic upgrade head`. The runtime role used by
  the API and the worker gets the grants in [hosted-runtime-grants.sql](../../deploy/hosted-api/hosted-runtime-grants.sql):
  no DDL, no `DELETE`, append-only audit. The operator tool uses a third role that can write
  principals, identities and grants.
- **Secrets.** `DATABASE_URL` and `RECEIPT_SIGNING_KEY` from a secret store, never in the image.
  No Firebase admin key is needed: the API only verifies public signatures.
- **Identity project.** `HOSTED_IDENTITY_PROJECT_ID` is the Firebase project. Authorized domains
  are the hosted web app's domain only.

## What the web app needs

- Sign in with the Firebase JS SDK and send `await user.getIdToken()` to the web server in an
  `Authorization` header on same-origin requests. If a cookie is used instead, every write needs
  an `Origin` check, like the local demo.
- The web server calls the API from route handlers, forwarding that header. The browser never
  calls the API directly and never sees the API's address.
- Invitation links put the token in the URL fragment (`#inv_...`), never in the query string. The
  page sends it as `Civiscope-Invitation` with the signed-in user's ID token.
- Show the user's own reports with `GET /receipts/{id}` (identity only, no receipt token) and the
  `GET /me` answer for "who am I". Show 429 with its `Retry-After`.

## Open points for the deployment and web owners

1. Firebase Authentication on the same Google Cloud project as the reader, and Google as the only
   provider for the event? Adding e-mail/password only needs `HOSTED_SIGN_IN_PROVIDERS`.
2. API and worker on the private VM from the reader doc, or the API on Cloud Run with internal
   ingress? The code does not care; the egress rules above apply either way.
3. Are the admission defaults right for the event (5 reports a day per person, 50 jobs in total)?
4. Who runs the operator tool on the day, and from where (it needs the operator database role)?
5. Does the web app want a "my reports" list? Today the user keeps the receipt IDs; a
   `GET /me/receipts` read would be small.
