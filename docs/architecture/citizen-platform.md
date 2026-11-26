# Citizen platform

Proposed, 26 November 2026, for independent review. Nothing here is implemented, configured or
deployed. The frontend contract is a separate file,
[citizen-platform-api.md](citizen-platform-api.md), so the web side can pin it to one commit.

Civiscope becomes an open citizen investigation platform. Anyone who registers and verifies their
e-mail can start investigations, add evidence, answer evidence requests, review machine
suggestions, correct them, disagree and follow cases, with no invitation and no manual
activation. Administrators moderate, resolve disputes and manage accounts through an admin API.
Google Cloud access stays a separate, smaller group.

This replaces the invitation-first proposal of the earlier commit on this branch. The hosted
rehearsal (#76, #84, #94, #96) is not changed and stays the fallback for the event.

## Short version

- **Accounts.** Firebase keeps every password, in a new Firebase project only for the citizen
  platform. Civiscope owns the stable ID (`principals.id`). A sign-in identity is
  `(trusted issuer, subject)`, where the issuer names the Firebase project, so we never assume a
  Firebase UID is unique across projects. We never bind or merge by e-mail.
- **Two account types.** Citizen: everything a participant does, granted by policy from a
  verified e-mail and an account in good standing. Administrator: a citizen with explicit admin
  grants, which only the infrastructure operator can add. Registration can't create a grant.
- **What replaces the pilot rules.** Invitations, operator enrollment, collection grants and
  reviewer grants stay in the code for the legacy mode. In the open mode, participation comes from
  one server policy plus quotas, trust tiers, provenance and moderation.
- **Non-destructive.** Evidence, versions, contributions, corrections, comments and moderation
  actions are append-only. A correction makes a new version and never edits an old one. Hiding
  content removes it from views, not from the database or the audit trail.
- **Public vs private.** Investigation content is visible to every signed-in citizen, with a
  generated pseudonym for authors. Receipts, private notes, quotas, follows, notifications and
  account data are visible only to their owner. E-mail addresses stay in Firebase.
- **Hosting.** A new Google Cloud project in Paris (`europe-west9`): Cloud Run for the web app, one
  VM for API, worker and PostgreSQL on a persistent disk, verified backups to Cloud Storage,
  images built in CI. Nothing runs on or depends on a laptop. Expected cost is about $35 to $45 a
  month while it runs (estimate, [below](#expected-costs)).
- **Hackathon scope.** Synthetic training corpus only (no live collection), signed-in visibility
  only, in-app notifications only.

## What changes from the pilot model

| Pilot mechanism | Open platform |
|---|---|
| Operator `bind` of every account | Self-service registration. `bind` only for the first administrators |
| `identity_verified` gates every action | A verified e-mail gates participation. `identity_verified` (a person checked by the operator) is required for an admin grant only |
| `report:create` and `investigation:read` per collection | Computed from the platform policy: every active citizen, on the collections opened to citizens |
| Invitations for contributions, `invitation:manage`, `/recipients` | Not used in open mode (routes not installed). Code kept for the legacy mode |
| `correction:write` for named reviewers | Every active citizen, for `machine_inferred` relationships only, never on their own inputs (existing self-review rule), with quotas, disputes and admin withdrawal |
| `endorsement:write` | Not used. A curated "reviewed" stamp is later work |
| Curated public catalog (#71) | Stays for the anonymous public website. The community view is inside the platform |
| Receipts owner-only, admission limits, audit trail, access modes, database marker | Kept as they are, and extended |

One switch says which mode an API runs: `HOSTED_PARTICIPATION=invited` (default, today's
behaviour) or `open`. The open mode also needs a one-row marker in its database
(`platform_mode = 'open'`, written once at provisioning, like `database_environment`), so an open
API never starts against the rehearsal database. The two modes never share a database.

## Accounts and permission boundary

| | Citizen | Administrator | Infrastructure operator |
|---|---|---|---|
| Who | Anyone with a verified e-mail | Named citizens, `identity_verified` | Anas and one named backup |
| Signs in with | Firebase (password or Google) on the platform | Same, plus a recent sign-in for admin actions | Google Cloud IAM, IAP, Cloud Shell |
| Can | [Citizen policy](#authorization-in-open-mode) | Citizen policy plus the [admin API](citizen-platform-api.md#admin) for their grants | Deploy, network, VM, database operator role, backups, Firebase console, add or remove admin grants, emergency stop |
| Can't | Anything admin, other people's private data | Any Google Cloud access, SSH, direct database access, read e-mail addresses, add admin grants, raise quotas above the deployment ceilings, change source profiles or network rules | Use the database tool for moderation outside an incident (it works, but the web admin API keeps a better trail) |

Admin permissions are separate, so each one can be given alone:

| Permission | Covers |
|---|---|
| `admin:accounts` | List accounts, suspend, restrict, lift, cut sessions |
| `admin:moderation` | Moderation queue, hide and restore content, withdraw any correction, resolve disputes |
| `admin:investigations` | Lock, unlock and archive investigations |
| `admin:audit` | Read the audit trail |
| `admin:config` | Platform controls (pauses, lower quotas) within the deployment ceilings |

Grants live in a new `admin_grants` table. Only `civiscope_operator` can insert or revoke them,
through the operator tool over IAP, and a trigger refuses a grant to a principal that is not
`identity_verified`. So an administrator can never make another administrator, and a
compromised web session can't either. Two-person approval for admin grants comes later.

## Data classes

| Class | Examples | Who sees it |
|---|---|---|
| Investigation content | Title, versions, collected evidence, machine suggestions, evidence requests, accepted contributions (URL and collected page), corrections with reasons, comments | Every signed-in citizen, unless hidden by moderation. Authors shown by pseudonym |
| Private submissions | Receipts and their processing state, report and contribution notes, refused or blocked submissions, idempotency keys | The owner. Administrators with `admin:moderation` when the item is reported |
| Personal account data | Profile settings, follows, notifications, quotas, sessions, restrictions | The owner. Administrators see status and restrictions, never e-mail |
| Credentials and e-mail | Password, e-mail address, Google profile | Firebase only. The API keeps a keyed digest of the e-mail ([abuse controls](#abuse-model-and-controls)) |
| Operations | Audit trail, moderation queue, platform controls | Administrators by permission |

The pseudonym is a generated `handle` (`citizen-` and 8 random characters), fixed for the
account. No real name by default. Chosen display names come later, with moderation.

The existing read routes return principal UUIDs in some places (for example a correction's
`author_id`). In open mode every view of investigation content maps them to the author's
`handle`. Before implementation we go through every read route and list each field that names a
principal or carries a private note. That list is a review item for A.

The anonymous public website keeps serving only the curated catalog. Anonymous access to
community investigations is later work: content written by users and shown to anyone needs a
moderation response time and a notice-and-action process we don't have yet.

## Identity

### Issuers and the stable ID

- `principals.id` (UUID) is the citizen's ID everywhere: attribution, receipts, audit,
  moderation. It never changes and never depends on a provider.
- `principal_identities (issuer, subject)` is a sign-in identity. The issuer is
  `https://securetoken.google.com/<project>`, so the same UID string in two Firebase projects is
  two identities.
- New table `identity_issuers (issuer, label, created_at, retired_at)`, written by the operator.
  `principal_identities.issuer` references it. The API refuses to start unless its configured
  project's issuer is listed and not retired. A retired issuer's tokens are refused, and its
  principals keep everything they own.
- For the hackathon, one principal has one identity (today's `UNIQUE (principal_id)`). Moving a
  principal to another issuer is later work and changes this to `UNIQUE (principal_id, issuer)`
  (see [receipt ownership](#receipt-ownership-across-environments)).

### Registration

```text
 1. browser -> Firebase    createUserWithEmailAndPassword        account and UID, e-mail not verified
 2. browser -> Firebase    sendEmailVerification                 Firebase sends our branded mail
 3. citizen opens the link /account/action on our origin         applyActionCode: e-mail verified
 4. browser                user.reload(), getIdToken(true)       fresh ID token, email_verified true
 5. browser -> handler     POST /api/workspace/me/registration   {terms_version, locale} + ID token
 6. handler -> API         same request + workload token
 7. API                    workload token, ID token, account lookup (next section)
 8. API -> PostgreSQL      admission lock, registration rate, e-mail key check,
                           register_citizen(...) = principal, identity, profile with handle,
                           e-mail key, audit row. No grant of any kind
 9. API -> browser         201 {principal_id, handle}
10. browser -> API         GET /me                               account_type citizen, can participate
```

Google sign-in starts at step 5. The account pages (sign-up, sign-in, verification, password
reset, the action page) are ours, on our origin, using the Firebase SDK. Firebase sends the mail.

### What we check on every request

Today `verify_id_token(check_revoked=True)` makes one account lookup per request
(`_check_jwt_revoked_or_disabled` in firebase-admin 7.8.0: `get_user(uid)`, disabled check, token
`iat` against the account's valid-since time). We keep one lookup and do the checks ourselves:

1. Token signature, project, issuer, audience, `auth_time`, no tenant (as today).
2. `sign_in_provider` is `password` or `google.com`. Anything else is refused.
3. `email_verified` is true in the token. A `password` token without it gets
   `403 Email verification required`.
4. `get_user(uid)`: refused if disabled (403) or if the token was issued before the account's
   valid-since time (401). This is exactly firebase-admin's own rule.
5. On the same record: every linked provider is `password` or `google.com`, every Google provider
   has the account's own e-mail, the record's e-mail equals the token's and is verified.
   Otherwise `403 Sign-in methods need review`.
6. Then today's steps: binding, session cut-off, principal, plus the account's restrictions.

Check 5 runs on every request, so a provider linked at any time and by anyone is caught.

### Account-linking guarantees

What Civiscope guarantees with its own checks:

1. An account is one `(issuer, subject)`. No code looks up, links or merges accounts by e-mail.
2. A foreign Google account attached to someone's Firebase user can't act as them (check 5).
3. One verified mailbox has at most one active account (e-mail key, enforced in our database).
4. Suspension and closure are enforced in our database on every request.
5. The browser never links providers in the MVP. On
   `auth/account-exists-with-different-credential` it asks the citizen to use their first method.

What we don't rely on, even where Firebase documents it: one account per e-mail address,
Firebase replacing an unverified password when the gmail owner signs in with Google, password
resets cutting sessions, e-mail enumeration protection. We turn them on because they help. No
guarantee above needs them.

One thing we do rely on: "sign out everywhere" compares `auth_time` with a cut-off. Firebase
documents `auth_time` as "the time when the user authenticated" and uses it this way in its own
revocation example, but doesn't say in so many words that a refreshed token keeps it. Release
check RC-1 tests it on the citizen project: after a cut-off, a token refreshed from an old
session must be refused. Suspension doesn't depend on it.

### Sessions and "remember me"

The Firebase SDK supports three persistence types. In-memory (today) loses the session on
reload, which the product doesn't want.

| Choice on the sign-in page | Persistence | Survives |
|---|---|---|
| Default | `browserSessionPersistence` | Reloads. Ends when the tab closes |
| "Keep me signed in on this device" | `browserLocalPersistence` | Reloads and closing the browser, until sign-out |

The checkbox is off by default, which suits shared computers at the venue. Local persistence
keeps the refresh token in browser storage, where any script on our origin could read it, so it
needs #96's nonce CSP on every platform page and no third-party script. That holds for the
synthetic build today.

Server side, whatever the browser keeps:

- `HOSTED_MAX_SESSION_AGE` (default 30 days): a token whose `auth_time` is older gets 401.
- Admin actions need `auth_time` within 12 hours, account actions within 10 minutes
  (`403 Recent sign-in required`, then the web app reauthenticates).
- Self-service "sign out everywhere" and admin "cut sessions" move the binding's cut-off.

### Receipt ownership across environments

- A receipt belongs to `contributions.contributor_principal_id`, a principal UUID. Never to a
  UID, an issuer or an e-mail. Registration never attaches existing receipts to a new account
  (no claim by e-mail, and hosted mode has no receipt tokens).
- Each environment has its own database. Rehearsal receipts stay in the rehearsal database and
  are only reachable through the rehearsal API. Citizen platform receipts stay in the citizen
  database. Nothing is copied. Someone with accounts in both has two principals and two
  histories, which is right for test data.
- If the citizen platform ever changes Firebase project, ownership stays by adding the new
  issuer's identity to the same principal: an operator-run `link-identity`, with fresh tokens
  from both projects at the same time. We never create a new principal and re-attribute
  (contributions are append-only anyway). That is later work.

## Lifecycle

| State | How | Effect |
|---|---|---|
| Firebase account, e-mail not verified | Sign-up | `403 Email verification required` everywhere |
| Registered (active) | `POST /me/registration` | Full citizen policy. Trust tier `new` for 24 hours (lower quotas) |
| Restricted | Admin, with reason and optional end | Reads only. Writes get `403 Account restricted` |
| Suspended | Admin, with reason and optional end | `403 Account suspended` on every route but `GET /me`. The e-mail key stays blocked |
| Sessions cut | Citizen or admin | Sign in again |
| Closed | `POST /me/close`, recent sign-in | Identity retired, principal disabled, profile and follows deleted, e-mail key freed |
| Disabled by the operator | Operator tool (`disable`) | As today, infrastructure-level stop |

Closed accounts keep their contributions, corrections and comments under the handle (append-only,
and other people's versions are built on them). A suspended citizen can't close their account to
get around the suspension. Erasure requests go to the operator (retention and erasure are
release gate 2, later work).

## Authorization in open mode

An active citizen: binding active, principal enabled, no suspension, token passed every check.

| Action | Who | Conditions |
|---|---|---|
| Read an investigation and its versions, evidence, requests, corrections, comments | Active citizen | Not hidden by moderation (admins with `admin:moderation` still see it, labelled) |
| Start an investigation (`POST /investigations`) | Active citizen | Investigations not paused, collection open to citizens, URL in its source profile, quota |
| Add evidence | Active citizen | Investigation visible and not locked, contributions not paused, URL in profile, quota. Optional `evidence_request_id` must name a request open in the current version |
| Correct (reject) | Active citizen | `machine_inferred` relationship only (GAP-3), not supported by the citizen's own inputs (existing self-review rule), quota, not locked |
| Withdraw or supersede a correction | Its author, or `admin:moderation` | Not locked (admins can) |
| Comment, agree, disagree | Active citizen | Not paused, quota, not locked |
| Flag or dispute | Active citizen | Quota |
| Follow | Active citizen | Visible investigation, at most 200 |
| Restricted citizen | Reads, own data, close account | Nothing else |
| Admin actions | Admin grant for that permission | Recent sign-in |

A route takes no principal, role or collection from the client. It all comes from the token, the
binding and the database, as today. Investigation locks and the admission lock keep today's
[lock order](hosted-backend-contract.md#lock-order). `principal_permissions` is not read in open
mode.

## Reviews, corrections and disputes

All three are append-only and attributed.

- **Comments** are the citizen's review: on a version, a machine relationship, an evidence
  request or a correction, with a stance (`supports`, `disputes`, `context`, `question`) and
  text. They never change machine output. No vote counts and no ranking by volume, the team
  rule from #6 ("volume is not credibility").
- **Corrections** use today's pipeline. A reject on a `machine_inferred` relationship queues a
  reassembly, and the next version shows the relationship as rejected, with the reason and the
  author's handle. The earlier version stays as it was. The author can withdraw or supersede it,
  and an administrator can withdraw any correction.
- **Disputes** are how a citizen disagrees with a correction or a moderation action and asks for
  a decision. They go into the admin queue with flags. An administrator resolves them
  (`upheld`, `overturned`, `dismissed`) with a note. Overturning a correction is an admin
  withdrawal, so it is a new event too.

## Moderation and administration

- `moderation_requests` (flags and disputes, from citizens) and `moderation_resolutions` (from
  administrators): append-only.
- `moderation_actions`: `hide`, `restore`, `lock`, `unlock`, `retract` (author on their own
  comment), each with a target (`investigation`, `contribution`, `correction`, `comment`), a
  reason code, a note and the actor. Append-only. The current state per target is kept in
  `content_states`, updated in the same transaction. A trigger checks that the actor holds the
  matching admin grant (or is the author, for `retract`).
- `account_restrictions`: `suspended` or `restricted`, reason, optional end, actor, lift time.
  Same trigger idea.
- `platform_controls`: pauses for registration, new investigations, contributions, corrections
  and comments, and quota values. Administrators with `admin:config` can pause and lower quotas.
  The deployment sets the ceilings and the API clamps to them.
- Every admin action writes an `audit_events` row with the admin's principal.

Hiding never deletes: evidence, versions and contributions stay, and a hidden item disappears from
citizen views and lists. Real deletion (for example personal data in a page, or a legal order)
needs a redaction procedure that the append-only triggers don't allow today. That is operator
work and later.

## Abuse model and controls

| Threat | Server-side control |
|---|---|
| Mass registration (scripts, throwaway mailboxes) | Verified mailbox per account. E-mail key: HMAC-SHA256, with a secret held in Secret Manager, of the normalised e-mail (lower case, `+tag` removed, dots removed for gmail), unique among active and suspended accounts. Registration rate across the service (`HOSTED_REGISTRATIONS_PER_HOUR`, 60). Registration pause. New accounts start in the `new` tier |
| Sockpuppets correcting or supporting their own claims | One account per mailbox, self-review rule on corrections, comments don't change output and aren't counted, disputes and admin withdrawal, quotas |
| Flooding the worker | Today's GAP-6 limits per principal and the service-wide pending job caps, plus a service-wide rate of new investigations |
| Spam and abuse in text (titles, comments, reasons) | Length limits, plain text only (escaped on render), at most 2 links per comment, quotas, flags, hide, restrict, suspend, pauses |
| Ban evasion | The suspended account's e-mail key stays blocked. A new mailbox gives a `new` tier account. Firebase-level disable is extra |
| Account takeover through provider linking | [Linking guarantees](#account-linking-guarantees) |
| Stolen session | Session cut-off, maximum session age, recent sign-in for close and admin actions |
| Privilege escalation | No grant at registration, admin grants by the operator role only, `identity_verified` trigger, runtime can't write authority tables, functions not executable by PUBLIC |
| Cross-account data exposure | Every `/me/...` route keyed by the caller, receipts keep `_OWNED`, handles instead of principal IDs, private notes never in content views |
| Enumeration | The API never answers anything about an e-mail. Registration's `409` only reaches someone who proved the mailbox. The reset form gives one message |

The e-mail key changes the old rule "the API never stores the e-mail address": it stores a keyed
digest, which is still personal data. It is the only server-side way to stop one mailbox from
making many accounts, and to keep a suspended person from registering again with the same
address. The secret never leaves Secret Manager and the VM, so a database copy alone can't
confirm a guessed address. This needs A's agreement.

Quota starting values, per account, rolling 24 hours (`new` tier in brackets). Over a limit
nothing is written and the answer is `429 Limit reached` with `Retry-After`:

| Action | Limit | Also |
|---|---|---|
| New investigations | 3 (1) | Service: 20 an hour |
| Evidence contributions | 10 (3) | Per investigation: 2 pending jobs. Service: 8 pending jobs (today's caps) |
| Corrections | 10 (2) | Reassembly backlog cap (today) |
| Comments | 40 (10) | Service: 300 an hour |
| Flags and disputes | 20 (5) | |
| Follows | 200 in total | |

Each limit is counted from append-only rows under the admission advisory lock, like today, so
parallel requests can't share the last place. At hackathon scale one lock for all writes is fine.
Per-account locks are later.

Firebase limits per IP (100 new accounts an hour per IP address) are a second layer we don't
count on. They can hurt us at the venue: everybody on the venue Wi-Fi shares one address.

## Schema changes

One migration, additive. Number agreed with Abdel (main's head is `0010_public_request_refs`,
nothing else has 0011 on any branch except the superseded `feat/public-request-refs`).

| Change | Notes |
|---|---|
| `identity_issuers`, FK from `principal_identities.issuer` | Existing issuers inserted by the migration |
| `principals.enrollment` (`operator`, `self_service`), `principals.created_at` | Trust tier from `created_at` |
| `platform_mode` one-row marker (`open`) | Written once by the operator, refuses update and delete |
| `email_keys (email_key bytea PK, principal_id UNIQUE, blocked_at)` | Written only by the functions |
| `citizen_profiles (principal_id PK, handle UNIQUE, locale, terms_version, terms_accepted_at, notifications_seen_at, updated_at)` | |
| `investigation_topics (investigation_id PK, title, created_by, created_at)` | Title from the first report. Today an investigation has only a seed URL |
| `contributions`: attribution kind `citizen` | Contributor and attributor the same principal, no invitation, idempotency key required, unique per (investigation, contributor, key). `_OWNED` includes it, so receipts work unchanged |
| `investigation_follows (principal_id, investigation_id, created_at)` | |
| `comments` | Append-only, target columns, stance, body, reply, idempotency key |
| `moderation_requests`, `moderation_resolutions`, `moderation_actions`, `content_states` | Append-only except the current-state table |
| `account_restrictions` | Lift time can be set once |
| `admin_grants` | Operator only, `identity_verified` trigger |
| `platform_controls` | Admin-writable through the API, ceilings in settings |
| `audit_events` actions | `identity.registered`, `account.closed`, `account.restricted`, `account.lifted`, `content.hidden`, `content.restored`, `investigation.locked`, ... |

The downgrade refuses while any of the new rows exist, unless
`CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE` names this revision, like 0009 and 0010.

## Database privileges

The runtime still has no INSERT or UPDATE on `principals`, `principal_identities`,
`principal_permissions`, `identity_issuers`, `admin_grants` or `email_keys`. Changes to those go
through `SECURITY DEFINER` functions owned by a `NOLOGIN` role, `civiscope_registrar`, which has
only what the functions need. Each function has `SET search_path = pg_catalog, pg_temp` and
schema-qualified names, because of the trap we already hit with `audit_operator_actor` in 0009.

| Function | Does | Never |
|---|---|---|
| `register_citizen(issuer, subject, email_key, terms_version, locale)` | Principal (`human`, `self_service`, enabled, not `identity_verified`), identity, profile with a new handle, e-mail key, audit row. Idempotent for an active identity | Grants, admin grants, binding to an existing principal, a retired identity, a blocked key |
| `revoke_own_sessions(issuer, subject)` | Moves the caller's cut-off to now | Clear a cut-off |
| `close_citizen_account(issuer, subject)` | Retires the identity, disables the principal, deletes profile and follows, frees the e-mail key | Anything for operator-enrolled, admin or suspended accounts |
| `admin_cut_sessions(actor, target)` | Moves the target's cut-off | Act unless `actor` holds `admin:accounts` and is active |
| `admin_set_key_block(actor, target, blocked)` | Blocks or frees the target's e-mail key with a suspension | Same check |

| Role | New grants |
|---|---|
| `civiscope_runtime` | EXECUTE on the functions above. SELECT, INSERT on follows, comments, moderation tables, restrictions. UPDATE on `content_states`, `platform_controls`, `citizen_profiles (locale, notifications_seen_at, updated_at)`, `account_restrictions (lifted_at, lifted_by)`. DELETE on follows. SELECT on `admin_grants`, `identity_issuers`, `platform_mode` |
| `civiscope_read_only` | SELECT on what citizen reads show. No EXECUTE |
| `civiscope_operator` | INSERT and UPDATE (`revoked_at`) on `admin_grants`, INSERT on `identity_issuers` and `platform_mode`, UPDATE (`retired_at`) on `identity_issuers` |
| `civiscope_registrar` | Only the inserts, updates and deletes its functions make |
| `PUBLIC` | `REVOKE EXECUTE` on every new function. PostgreSQL gives EXECUTE to PUBLIC by default |

Two honest limits:

- The functions trust the `(issuer, subject)` and `actor` the API passes. A compromised runtime
  could register any UID, cut anyone's sessions or act as any administrator. It still can't
  create an admin grant, verify a person, touch the source profiles or rewrite evidence and
  audit. Moving the admin API into its own service with its own database login is later work.
- The triggers that check the actor's admin grant protect against bugs, not against a
  compromised runtime, for the same reason.

The read-only login check (`hosted/modes.py: writable_tables`) looks only at tables today. It
must also refuse a login that can execute any `SECURITY DEFINER` function in the schema.

## Hosting

### Topology

Everything lives in a new Google Cloud project, which is also the citizen Firebase project. Same
region and the same reviewed patterns as the integration staging (#77), in a separate project, so
IAM, billing, quotas and network are separate from the rehearsal.

```text
citizen's browser
   |  HTTPS, Firebase SDK (sign-in, mail actions) ---------> Firebase Authentication (citizen project)
   v
Cloud Run "civiscope-citizen-web" (europe-west9)           Next.js: account pages, platform, admin pages
   |  same-origin handler adds the workload token          nonce CSP (#96), exact Host and Origin
   |  Direct VPC egress, dedicated subnet
   v
VM "civiscope-citizen-api" (europe-west9-a, e2-medium, Shielded COS), no public IP, no internet egress
   |-- API container   TLS listener 10.x:8443, reachable only from the Cloud Run subnet
   |-- worker          rehearsal-fixture profile only, loopback corpus server, nothing outside
   |-- PostgreSQL 17   Unix socket only, data on a separate persistent disk
   |-- timers          Firebase lookup token (2 min), verified backup (daily), snapshots
   |
   |-- Private Google Access --> identitytoolkit / www.googleapis.com (token checks, account lookups)
   |                         --> Artifact Registry (images), Cloud Storage (backups), Secret Manager
   v
Cloud Storage "...-citizen-backups" (regional, versioned)    Secret Manager: receipt key, e-mail key secret
Cloud Monitoring: uptime check, error-rate and budget alerts by e-mail
```

| Piece | Setting |
|---|---|
| Web | Cloud Run, 1 vCPU, 512 MiB, min 0 (min 1 during demo slots), max 3, concurrency 8, 15 s timeout, synthetic build profile |
| API host | e2-medium (2 shared vCPU, 4 GB), 10 GiB boot, 20 GiB `pd-balanced` data disk, IAP-only SSH, metadata blocked for containers (as on the integration VM) |
| Database | PostgreSQL 17 by digest in a container, the roles from `hosted-runtime-grants.sql` plus the new ones, separate logins for API, worker, operator, migrator |
| Identity | API service account with `firebaseauth.users.get` only (the existing `identity-reader-role.yaml`). Reader service account with its own workload audience |
| Images | Built from a reviewed commit by Cloud Build (or GitHub Actions with workload identity federation), pushed to Artifact Registry, deployed by digest |
| Operations | Cloud Shell or any operator workstation with IAP. Runbook commands only. No tunnel or secret on a personal machine |

Why a VM and not Cloud SQL: the VM pattern (Unix-socket PostgreSQL, role checks, verified
backups) is already reviewed and running for the rehearsal, and a smaller Cloud SQL instance
costs more and needs its own review (private service access, no superuser). Moving to Cloud SQL
with point-in-time recovery is the first post-hackathon infrastructure change.

### Persistent storage and recovery

- PostgreSQL data sits on its own persistent disk, not the boot disk. Losing the VM doesn't lose
  data.
- Daily logical backup with the existing `backup.sh`: upload with a generation precondition,
  checksum the uploaded bytes, restore into a throwaway container, check a probe row, write a
  `.verified.json` marker. Bucket versioning on, 30-day lifecycle. The runtime can't overwrite or
  delete backups.
- A snapshot schedule on the data disk every 6 hours, kept 7 days, for fast recovery.
- During the event: a manual verified backup before opening and at the end of each day.
- Recovery point: 6 hours from snapshots, 24 hours from verified backups (less on event days).
  Recovery time: about an hour to restore into a new disk or VM (not measured yet).
- The rehearsal acceptance asked for a restore check on real case data, because the probe row
  alone proves little (#84). Same requirement here.

### Firebase configuration of the citizen project

Done when the project is created, not before:

- Providers: e-mail/password and Google. E-mail link sign-in off. Anonymous off.
- One account per e-mail address and e-mail enumeration protection on (helpful, not relied on).
- Authorized domains: the platform origin and the project's own auth domain. Nothing else.
- Browser API key restricted to the platform origin (HTTP referrer) and to the Identity Toolkit
  and Secure Token APIs.
- Templates for verification and password reset in French and English, sender name "Civiscope",
  action URL `https://<platform origin>/account/action`.
- The sign-up quota per IP: check whether it can be raised for the event days (not verified).
- Blaze plan (the project has billing for the VM anyway). No Identity Platform upgrade in the
  MVP. It is needed later for TOTP second factor, blocking functions and reCAPTCHA.

Our action page handles `verifyEmail` and `resetPassword` with `applyActionCode` and
`confirmPasswordReset`. It sends `Referrer-Policy: no-referrer`, loads no third-party script and
removes `oobCode` from the address bar after use.

### E-mail delivery limits

From [Firebase Authentication limits](https://firebase.google.com/docs/auth/limits), per day per
project (Blaze, Spark in brackets): verification 100,000 (1,000), password reset 10,000 (150),
address change 10,000 (1,000). New accounts: 100 an hour per IP address. Firebase says these can
change without notice.

So limits aren't the problem for the event. Deliverability might be: the default sender is the
project's `firebaseapp.com` address, which may land in spam folders. Sending from our own domain
needs a domain and DNS records (decision 4). Not tested yet.

### Isolation

- Separate project: own IAM, billing, quotas, VPC, firewall, registry, buckets, secrets.
- Separate Firebase project: its issuer differs, so citizen tokens never pass the rehearsal API
  and rehearsal tokens never pass the citizen API.
- Separate database with its own `platform_mode` marker. The rehearsal database stays at its
  current migration.
- Separate workload audience and service accounts, as the hosted contract already requires.
- Only the fixture profile is enabled, so the worker has no internet egress at all.
- The rehearsal project, its Firebase settings, VM, database and images are not touched. It stays
  the fallback with its own URL.

### Rollback

| Level | Lever |
|---|---|
| Feature | Admin pauses (registration, investigations, contributions, corrections, comments) |
| Service | `HOSTED_ACCESS_MODE=read_only` (citizens keep reading) or `closed`, `HOSTED_REGISTRATION_ENABLED=false` |
| Deploy | Cloud Run traffic back to the previous revision. API and worker back to the previous image digest |
| Data | Restore a verified backup or snapshot into a new database or disk and repoint. Never downgrade the only copy in place |
| Event | Point the demo link and QR code back at the rehearsal stack |
| Teardown | After the retention decision: final verified backup, export what we keep, shut down the project |

### Expected costs

Estimates, to confirm in the Google Cloud pricing calculator before provisioning. The VM figure
comes from a third-party price list ([gcloud-compute.com](https://gcloud-compute.com/europe-west9.html)),
not from Google.

| Item | Estimate |
|---|---|
| e2-medium in Paris, on demand | About $28 a month (about $0.04 an hour) |
| Disks (10 + 20 GiB) and snapshots | A few dollars a month |
| Cloud Run | Inside the free tier at event traffic with min 0. The free tier is per billing account, so shared with the rehearsal project. A minimum instance during demo slots is billed while idle |
| Firebase Authentication | $0 up to 50,000 monthly active users ([Firebase pricing](https://firebase.google.com/pricing)) |
| Artifact Registry, Cloud Storage, Secret Manager, logging | Under a few dollars at this size |
| **Total** | **About $35 to $45 a month while running.** From provisioning (around 28 November) to the end of the event, about $10 to $15 |

Budget alerts on the new project like the integration project (€5, €10, €15, then gross alerts),
and a VM stop deadline after the event, as on the integration VM.

## Hackathon MVP and later

The MVP is large for the time left. P0 is what the demo needs. P1 hardens it before we open it to
people we don't know. The fallback covers us if P0 isn't accepted in time.

**P0, for 2 December**

- Citizen project and hosting as above (provisioning only after authorization).
- Token and account checks, issuers, registration with e-mail key and handle, profile, sessions,
  close, remember-me.
- Open policy: list, read, start investigations, add evidence (with or without a request),
  corrections, comments, follows, receipts, computed activity and notifications.
- A fixture profile with seeds from several training families (`ville_a` excluded). Today's
  fixture accepts only the one corpus seed, so every report would join the same investigation.
- Admin API: suspend and lift, hide and restore, lock and unlock, withdraw corrections, the
  moderation queue with resolutions, audit read, pauses.
- Quotas and trust tiers. Handles in every content view. The privilege and isolation tests.

**P1, before opening to strangers**

- Restricted (read-only) accounts next to suspension. Quota values in admin controls.
- Our own sender domain if decision 4 says so.
- Load test of the quota race tests on staging, like the rehearsal (#84).

**Later**

- Anonymous public view of community investigations, with a moderation response time and a
  notice-and-action process.
- TOTP second factor for administrators (Identity Platform), two-person admin grants, separate
  admin service and database login.
- reCAPTCHA or App Check on sign-up, blocking functions (disposable domains), Cloud Armor rate
  limits per IP.
- Chosen display names, reputation, curated "reviewed" stamp (the old endorsement), search,
  investigation merge.
- E-mail notifications and digests (needs consent and a mail service), stored notifications.
- Linking Google and password in account settings, issuer migration (`link-identity`).
- Live source profiles with recorded approvals, egress, retention and erasure (release gates),
  a redaction procedure, data export.
- Cloud SQL with point-in-time recovery.

## Implementation and migration plan

1. **Review.** A reviews this file and the API contract. F confirms the contract. Abdel and we
   agree the migration number. No code before that.
2. **Backend PR** from main in its own worktree: settings and mode switch, token and account
   checks, migration, functions, grants, routes, operator commands (`mark-open`, `add-issuer`,
   `grant-admin`, `revoke-admin`), multi-family fixture. Tests as the runtime, read-only and
   operator logins with the real grants file, like the hosted suite today:
   - registration: replay, parallel registration of one UID, same mailbox with another UID,
     `+tag` and gmail dots, blocked key, retired identity, unverified e-mail, other providers,
     foreign Google provider, registration paused, rate race;
   - every citizen route for two citizens: no access to the other's receipts, notes, follows,
     notifications, profile, restrictions;
   - no principal UUID or private note in any content view;
   - self-review on corrections, locked investigations, hidden content, quotas and their races;
   - admin: each permission alone, no admin route without it, no admin grant from the runtime or
     registration, `identity_verified` trigger, recent sign-in;
   - privileges: no PUBLIC EXECUTE, read-only check refuses EXECUTE, runtime can't write the
     authority tables;
   - mutation checks on the triggers, the provider check and the e-mail key normalisation.
3. **Frontend** (F) against the contract with fixtures and the Firebase emulator, then against
   the backend branch.
4. **Migration** on a disposable database: fresh chain and upgrade from 0010, schemas compared,
   downgrade guard checked.
5. **Provisioning,** only with authorization: project, Firebase settings, network, VM, buckets,
   secrets, images by digest, `mark-hosted`, `mark-open`, `add-issuer`, the first admin.
6. **Acceptance** on the live citizen stack: RC-1 (session cut-off with a refreshed token), the
   linking cases with real Firebase accounts, two-account isolation, quotas, admin boundary,
   backup restore with real case data, mail delivery to two providers.
7. **Go or no-go** for the event, with the rehearsal stack ready as fallback.

## Decisions for review

1. **E-mail key** (keyed digest of the e-mail) for one account per mailbox and ban enforcement.
   Recommended. Needs A.
2. **Visibility:** signed-in citizens only for the MVP (recommended), anonymous later.
3. **Citizen corrections apply right away** (non-destructive, withdrawable, disputable),
   recommended for an open platform, or go through an admin queue first.
4. **Domain** for the sender address and the platform origin.
5. **Admin grants by the operator only** in the MVP (recommended).
6. **Project name, billing account,** and who the second infrastructure operator is.
7. **Abdel's portal:** keep its listing tables next to the community list, or fold it in.

## Not verified yet

- Firebase limits and prices are from the linked pages on 26 November. The VM price is from a
  third-party list.
- RC-1 (`auth_time` after refresh), mail deliverability, the venue's shared IP and the
  restore time need the live citizen project.
- Which read routes expose principal IDs or notes: to list before coding (see [data classes](#data-classes)).
