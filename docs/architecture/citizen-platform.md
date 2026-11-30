# Citizen platform

Implementation contract, updated 27 November 2026. The proposal at `f490bc4` got a conditional
accept (#97, review comment 7195530056). `521d74b` applied the five required corrections and the
P0 scope cuts from that review, `235f08a` aligned it with the reviewed foundation (#101).
`c394dad` folded in the amendments agreed or proposed since then on #98, #103, #104 and #105
([list below](#amendments-since-235f08a)). This version records the two acceptances of #105,
A's technical acceptance and H's independent security acceptance, its merge, and what a marking
does to requests that arrive while it waits, amendment 16, and the merges of P2 and P3. The
backend, the frontend (#100) and the deployment runbook (#110) are integrated, and nothing is
configured or deployed. The current status is in [architecture and release status](README.md).
Anas's decisions for final integration, and what's left before the PR to main, are
[listed below](#before-final-integration).

Three files, pinned together on #98:

- this file: the design and why;
- [citizen-platform-api.md](citizen-platform-api.md): the API the web app builds against;
- [citizen-platform-implementation.md](citizen-platform-implementation.md): the migration, the
  three backend packages, who owns which file, the merge order and the integration steps.

## Amendments since 235f08a

"Accepted" means a review by someone who didn't write the code accepted the code that does it.
For #105 there are two, kept apart: A's technical acceptance (7222536000) and H's independent
security acceptance (7223164249), both at `22ae1d8`. H's covers the production code only and
didn't rely on A's.

The Status column is about the rule, not where its code is. Three levels are kept apart:

- **Policy accepted:** the rule is the contract. It has the product approval where it changes
  what citizens can do, and an independent acceptance of the code that does it, at one head.
- **Integrated:** merged into `feat/citizen-platform`, with green CI and the user's go.
- **Released:** merged into main and deployed. Nothing in the citizen platform is, and no
  deployment is authorized.

Where the code is:

- The backend is integrated: `feat/citizen-platform` is at `f772358`, with P1, P2 and P3
  squash-merged in that order. Each merge has exactly the tree of the head that was accepted:
  - P1 `cda2e16`, the tree of `e97fd9f`, which only adds tests to `22ae1d8` (A's technical
    acceptance, H's independent security acceptance);
  - P2 `d226ae6`, the tree of `78361e0` (A's incremental acceptance, #104, 7228929578);
  - P3 `f772358`, the tree of `77fabf6` (H's incremental acceptance, #103, 7229690551).
- CI 4/4 on `77fabf6` (run 46075568883): 1138 passed, 2 xfailed. No CI runs on a push to the
  integration branch. After the merge, G ran the full backend suite on `f772358` itself (#98,
  7236252898): 1138 passed, 2 xfailed (GAP-3 and GAP-6), 0 skipped, with
  `CIVISCOPE_REQUIRE_FULL_SUITE=1` and the hosted extra on a disposable PostgreSQL 17.11. Ruff
  and the repository safety check were clean.
- The frontend (#100) is integrated: squash-merged at `1ff1c45`, the tree of `358a3c6`, which I
  accepted (6098342155) with CI green (46152042771). What it does for each rule is in the
  [table](citizen-platform-api.md#frontend-compatibility).
- The deployment runbook (#110) is integrated at `19b290a`. It describes a service that is
  integrated and not deployed: nothing is provisioned ([runbook](citizen-deployment.md)).
- Nothing is released.

| # | Amendment | Source | Status |
|---|---|---|---|
| 1 | `GET /me` gives `locale: null` for an operator-bound account | #98 (7203803684) | Agreed, #100 handles it |
| 2 | Exact admin response shapes, admin account status adds `closed` and `disabled` | #98 (7203884014, 7203912297) | Accepted on #103, #100 aligned |
| 3 | Overturning a moderation action goes by the newest action in its dimension, new `409 Moderation action was superseded` | #103 (B1) | Accepted |
| 4 | Overturning a correction dispute follows the replacement chain to its head | #103 (B2) | Accepted |
| 5 | Audit actors by handle, `503` when a handle is missing, never `operator` | #103 | Accepted |
| 6 | A manual action's `request_id` must match its target (`422`), the controls key is checked after the permission | #103 | Accepted |
| 7 | Discovery fields `moderation_action_id` and `lock_action_id` | #98 (7213030014), #104 | Accepted (joint review of #103 and #104) |
| 8 | Who can flag or dispute a moderation action, and the uniform 404 | #98 (7213030014), #103 | Accepted (joint review) |
| 9 | Lock order for moderation requests and actions (`content_states`) | #98 (7213030014), #103 | Accepted (joint review) |
| 10 | Replay rules per route, and the moderation replay answering the state when filed | #103 and #104 reviews | Written down as built. The replay answer stays the state when filed (amendment 16) |
| 11 | A registration replay checks the caller like any request | #105 (D, finding 1) | Accepted on #105: technical (A), independent security (H) |
| 12 | Revoke and close lock the own account, then check the caller again | #105 (D, finding 2), #98 (7212925372) | Accepted on #105: technical (A), independent security (H) |
| 13 | Transition lock between marking a database and enrolling | #105 (D, finding 3), #98 (7212925372) | Accepted on #105: technical (A), independent security (H) |
| 14 | Open API refuses live profiles and `rehearsal-fixture` by name. P2's profile is `citizen-fixture`, its corpus in `fixtures/citizen_corpus/` | #104, #105 | Accepted on both |
| 15 | Requests that arrive while a marking waits queue behind it, up to the operator's 5 seconds ([below](#environment-markers-and-the-transition-lock)) | #105 (A's finding 3, H's runbook note) | Written down. Expected behaviour, no code change |
| 16 | A dispute on a correction withdrawal event is refused when filed (`422 Withdrawal corrections cannot be disputed`), a flag on it is still accepted, a hidden one stays `404`. The replay answer of a moderation request stays `"open"` for good, and `GET /me/moderation-requests` is the current state ([API](citizen-platform-api.md#withdrawal-events)) | G, `1c70bc2`, on #103 as `41bd8aa`; #98 (7228427286) | **Policy accepted:** product approval (Anas, #98, 7228477657) and independent security acceptance (A, #103, 7229104440) at `41bd8aa`. **Integrated** at `f772358` with P3, after H's incremental acceptance of `41bd8aa..77fabf6` (#103, 7229690551). Not released |

The two questions that were open are decided as product rules. Anas approved both on #98
(7228477657), and they're amendment 16:

- a dispute on a visible correction withdrawal event is refused when filed, rather than accepted
  and limited to `upheld` and `dismissed` ([API](citizen-platform-api.md#withdrawal-events));
- the replay answer of a moderation request is the original submission response, `"open"`, and
  never the current state ([API](citizen-platform-api.md#replays)).

A accepted the production change on #103 at `41bd8aa` (7229104440), so amendment 16 is the
contract. It's integrated at `f772358` with the rest of P3, and not released.

## Short version

- **Open participation.** Anyone who signs up and verifies their e-mail can start
  investigations, add evidence, review, correct, comment, dispute and follow cases. No
  invitation, no activation by the operator.
- **Two account types.** Citizen, by policy. Administrator: a citizen with admin permissions
  that only the infrastructure operator grants, one by one.
- **Corrections are not findings.** A citizen correction applies right away and is visible,
  attributed, disputable and withdrawable, but it is never shown or exported as an authoritative
  result.
- **Accounts.** Firebase keeps the passwords. Civiscope owns the stable ID (`principals.id`). A
  sign-in is `(issuer, subject)`, never an e-mail. We never bind or merge by e-mail.
- **Non-destructive.** Evidence, versions, contributions, corrections, comments and moderation
  are append-only. Hiding takes content out of views, not out of the database.
- **Visibility.** Signed-in citizens only for the event. Anonymous reading of community
  investigations is the product target, once the [moderation gates](#visibility) are met.
- **Hosting.** Fully hosted in a separate Google Cloud project, which is also the citizen
  Firebase project. Nothing runs on a laptop. The hosted rehearsal (#76, #84, #94, #96) is not
  touched and stays the fallback.

## Decisions

| # | Topic | Decision |
|---|---|---|
| 1 | E-mail key (one account per mailbox) | Deferred to P1, required before opening to people we don't know. The risks we accept for the event are [listed below](#accepted-risks-for-the-event) |
| 2 | Visibility | Signed-in citizens for the event. Anonymous community reading is the target, gated on moderation readiness |
| 3 | Citizen corrections | Apply right away, non-authoritative, disputable, withdrawable by the author or an administrator |
| 4 | Sender domain | Optional for 2 December, required for P1. Google sign-in is the recommended path at the venue (no mail needed) |
| 5 | Admin grants | Operator only, explicit, one permission at a time |
| 6 | Environment | Separate citizen Firebase and Google Cloud project. Abdel Kader is the second infrastructure operator (#98, 7236255515). That names him and nothing else: it authorizes no IAM change, provisioning, spending or deployment |
| 7 | Citizen portal | Superseded by the hosted reader (#71) and this platform (#98, 7236255515). No portal tables and no portal migration: the chain stays `0010_public_request_refs`, then `0011_citizen_platform`. Abdel's portal contract (`af9d5ca`) is superseded by #97 |
| 8 | Final integration checks | On the final integration candidate, Abdel owns the migration, downgrade, grants and database verification, and H owns the independent acceptance of the complete integration (#98, 7236255515) |
| 9 | Reader extras | The "needs evidence" filter on `/cases` and the per-case activity timeline wait until after the hackathon (#98, 7236255515) |

### Before final integration

Anas decided the last four open points on #98 (7236255515), decisions 6 to 9 above. What's left
before the PR to main, in order:

1. **#100 merged into `feat/citizen-platform`**, done with Anas's go (`1ff1c45`, the tree of
   I's accepted `358a3c6`), then #110 (`19b290a`). The release candidate adds #109, this
   contract and the repository guide updates on top. Its head is the candidate for the steps
   below. A check run before something else lands counts for the old SHA only.
2. **CI and the full suite** on the candidate.
3. **Abdel's database verification** on the candidate (decision 8), on a disposable PostgreSQL
   17, results on #98:
   - a fresh `0001` to `0011` and an upgrade from `0010` give the same schema;
   - the downgrade guard and the chain down to `0010`;
   - the grants file against the
     [Grants table](citizen-platform-implementation.md#grants);
   - the full backend suite.
4. **H's independent acceptance of the complete integration** on the candidate (decision 8):
   all of `main..<candidate>`, backend, migration, grants and frontend. It can run alongside
   step 3.
5. **Anas's go** for the PR to main.

None of this authorizes provisioning or deployment.

## What changes from the pilot model

One switch says which mode an API runs: `HOSTED_PARTICIPATION=invited` (default, today's
behaviour) or `open`. An open API also needs the one-row marker `platform_mode = 'open'` in its
database, written once by the operator, and an invited API refuses a database that has it. The
two modes never share a database, and marking a database never overlaps with enrolling people
in it ([transition lock](#environment-markers-and-the-transition-lock)).

| Pilot | Open mode |
|---|---|
| Operator `bind` for every account | Self-service registration. `bind` only for the first administrators |
| `identity_verified` gates every read and write | Not checked for citizens ([below](#authorization)). Still required for admin grants and for invited mode |
| `principal_permissions` per collection | Not read. Permissions come from one server policy |
| Invitations, `invitation:manage`, `/recipients`, `/reports` | Routes not installed. Code kept for invited mode |
| `correction:write` for named reviewers | Every active citizen, `machine_inferred` relationships only, never on their own inputs |
| `endorsement:write` | Not used |
| Curated public catalog (#71) | Unchanged, still the only anonymous view |
| Receipts owner-only, admission limits, audit trail, access modes | Kept, and extended |

## Accounts and permission boundary

| | Citizen | Administrator | Infrastructure operator |
|---|---|---|---|
| Who | Anyone with a verified e-mail | Named citizens, `identity_verified` by the operator | Anas and one named backup |
| Signs in with | Firebase (password or Google) | Same, plus a recent sign-in for admin routes | Google Cloud IAM, IAP, Cloud Shell |
| Can | The [citizen policy](#authorization) | Citizen policy plus the admin routes of their grants | Deploy, VM, database operator role, backups, Firebase console, admin grants, emergency stop |
| Can't | Anything admin, other people's private data | Google Cloud, SSH, the database, e-mail addresses, admin grants, act on another administrator's account | Moderate through the database tool outside an incident |

| Admin permission | Covers (P0) |
|---|---|
| `admin:accounts` | List accounts, suspend, lift, cut sessions. Never on an account that holds an admin grant |
| `admin:moderation` | Moderation queue, hide and restore, withdraw any correction, resolve flags and disputes |
| `admin:investigations` | Lock and unlock investigations |
| `admin:audit` | Read the audit trail |
| `admin:config` | Pause and resume registration, investigations, contributions, corrections, comments |

Grants live in `admin_grants`. Only `civiscope_operator` inserts or revokes them (operator tool
over IAP). A trigger refuses a grant to a principal that isn't a verified, enabled human, and a
revocation is final. Removing an administrator is operator work too, so a stolen admin session
can't lock the other administrators out.

## Data classes

| Class | Examples | Who sees it |
|---|---|---|
| Investigation content | Title, versions, evidence, machine suggestions, evidence requests, accepted contributions, corrections and reasons, comments | Every signed-in citizen, unless hidden. Authors as handles |
| Private submissions | Receipts and their state, report and contribution notes, refused submissions, idempotency keys | The owner |
| Personal account data | Locale, follows, quotas, sessions, restrictions | The owner. Administrators see status and restrictions |
| Credentials and e-mail | Password, e-mail address, Google profile | Firebase only. PostgreSQL keeps nothing derived from the e-mail in P0 |
| Operations | Audit trail, moderation queue, platform controls | Administrators, by permission |

Every principal in an open database has a `handle` (`citizen-` and 8 random characters), kept
forever, also after the account is closed. Registration and the operator's `bind` give it, and
`mark-open` needs an empty database, so no older principal goes without one. A missing handle
is a broken database: the routes that show it answer `503`, they never guess. Other people only ever appear as
`{"handle": "citizen-..."}`. Every read route that returns a principal ID or a private note
today (a correction's `author_id`, for example) gets the handle instead, or drops the field.
Package 2 lists those fields as its first commit and A reviews the list.

## Identity

### Issuers and the stable ID

- `principals.id` is the citizen's ID everywhere and never depends on a provider.
- `principal_identities (issuer, subject)` is one sign-in identity. The issuer is
  `https://securetoken.google.com/<project>`, so the same UID in two Firebase projects is two
  identities.
- `identity_issuers` lists the issuers the operator trusts. The API refuses to start if its
  project's issuer is missing or retired. In an open database a trigger refuses to bind an
  identity of an unlisted or retired issuer. It is a trigger and not a foreign key because
  invited (rehearsal) databases bind identities without listing issuers, and keep doing so.
- A retired issuer's identities stop counting everywhere: the API refuses their sign-in, and
  the database stops counting their admin grants (`citizen_admin_grants`, below).
- One principal has one identity for now (today's `UNIQUE (principal_id)`).

### Registration

```text
1. browser -> Firebase   createUserWithEmailAndPassword, sendEmailVerification
2. citizen opens the link: /account/action on our origin, applyActionCode
3. browser               user.reload(), getIdToken(true)
4. browser -> handler    POST /api/workspace/me/registration {terms_version, locale} + ID token
5. API                   token checks and the Firebase account lookup (next section),
                         all before any database connection is opened
6. API -> PostgreSQL     admission lock, registration pause and hourly rate,
                         register_citizen(...): principal, identity, handle, profile, audit row.
                         No grant of any kind
7. API -> browser        201 {principal_id, handle}
```

Google sign-in starts at step 4. The account pages are ours, Firebase sends the mail.

Step 1 only works while Firebase client sign-up is open. The deployment keeps it closed
(**Enable create (sign-up)** off, `disabledUserSignup: true`) through C and again for
containment and after the cutoff, so a new password account or a first Google sign-in gets
`ADMIN_ONLY_OPERATION` (`auth/admin-restricted-operation` in the SDK), and the web app says
registration is closed. Existing accounts sign in normally. From D1 until the 5 December
cutoff it is open for Google only. Civiscope's own switch, `HOSTED_REGISTRATION_ENABLED` and
the registration pause, is separate, and both have to be open for someone new to register
([runbook](citizen-deployment.md#hosted-acceptance-and-gono-go)).

For the hackathon, e-mail/password sign-up and account e-mail are deferred: the web runs with
`HOSTED_PASSWORD_AUTH_ENABLED` unset, so the account pages offer Google only, `/recover` points to
Google Account recovery and `/account/action` drops its code without using it. Steps 1 to 3 above
then don't happen, and a Google sign-in starts at step 4. The web also hides registration unless
its write switch and its copy of `HOSTED_REGISTRATION_ENABLED` are on. These are page choices,
not checks: Firebase and the API still decide, and setting the web flag to `true` brings the
password pages back as they were.

- A replay by an already registered identity gets `200` with the existing
  `{principal_id, handle}`. `locale` is ignored and `terms_version` is only checked for new
  registrations.
- A replay is still a signed-in request. After the admission lock the
  caller is loaded `FOR SHARE` and checked like on any route: session age and cut-off, retired
  issuer or identity, disabled, closed, suspended. Only the pause, the terms and the hourly
  rate are skipped. Before this, a session cut by "sign out everywhere" could still get the
  account back through a replay with a refreshed token (D's finding 1 on #105).
- `register_citizen` draws the handle and retries on a uniqueness collision, at most 5 times,
  inside the same call.
- Two parallel first registrations of one UID: the unique `(issuer, subject)` decides, the
  loser gets the winner's answer as a replay, checked the same way. The same goes when the
  operator's `bind` creates the identity between the API's check and the function.

### What we check on every request

Today `verify_id_token(check_revoked=True)` does one account lookup per request. We keep one
lookup and do the checks ourselves, in the auth dependency, before the database:

1. Signature, project, issuer, audience, `auth_time`, no tenant (as today).
2. `sign_in_provider` is one the deployment allows in `HOSTED_SIGN_IN_PROVIDERS`: `google.com`
   only by default and for the hackathon, `google.com` and `password` once password sign-in
   comes back. Otherwise `401 Valid sign-in required`, before any lookup. This is about how the
   session signed in: a Google session of an account that also has a password linked passes,
   and check 5 still applies to it.
3. `email_verified` is true in the token, otherwise `403 Email verification required`.
4. `get_user(uid)`: disabled is `403` (today's detail), a token issued before the account's
   valid-since time is `401` (firebase-admin's own rule).
5. On the same record: every linked provider is `password` or `google.com`; the token's
   `email`, the record's `email` and every `provider_data[].email` are equal once lowercased,
   and none is empty; the record's e-mail is verified. Otherwise
   `403 Sign-in methods need review`. Lowercasing matters: Google can return the address with
   capitals, and a case difference must not lock someone out.
6. Then the database side: identity, session cut-off, maximum session age, principal, closure,
   suspension.

Check 5 runs on every request, so a provider linked later, by anyone, is caught. The browser
never links providers in P0.

### Sessions and recent sign-in

Persistence is `browserSessionPersistence` by default and `browserLocalPersistence` with "Keep
me signed in on this device" (off by default, shared computers at the venue). Local persistence
keeps the refresh token where any script on our origin can read it, so every platform page keeps
#96's nonce CSP and loads no third-party script.

Server side, whatever the browser keeps:

| Action | `auth_time` must be within | Otherwise |
|---|---|---|
| `POST /me/close` | 5 minutes. The web app reauthenticates right before the call | `403 Recent sign-in required` |
| Every admin write, including an administrator withdrawing someone else's correction | 1 hour | `403 Recent sign-in required` |
| Admin reads | 12 hours | `403 Recent sign-in required` |
| Everything else | `HOSTED_MAX_SESSION_AGE` (30 days) | `401 Valid sign-in required` |

"Sign out everywhere" and an admin's "cut sessions" move the identity's cut-off to now, and
tokens with an older `auth_time` are refused.

**RC-1 is a hard launch gate.** The API service account only has `firebaseauth.users.get`, so it
can't call `revoke_refresh_tokens`. Session cut-off therefore rests entirely on a refreshed
Firebase token keeping its original `auth_time`. Firebase documents `auth_time` as the time the
user authenticated, but we haven't seen it hold on a refresh. Before go-live we test it on the
live citizen project: cut off, refresh an old session, the new token must be refused. If it
fails there is no go-live with "sign out everywhere" until A decides (give the API the
revocation permission, or drop the promise). Suspension doesn't depend on it.

### Closing an account

```text
1. browser   reauthenticate (password or Google popup)
2. browser   POST /me/close {"confirm": "close"}         auth_time within 5 minutes
3. API       close_citizen_account: identity retired, principal disabled and closed_at set,
             profile and follows deleted, audit row. Handle and content stay
4. browser   user.delete() right away, then sign out
```

Database first, Firebase second: the API can't verify a token of a deleted Firebase user, so
the other order can't work. The 5-minute window matches Firebase's own recent-login rule for
`user.delete()`, so step 4 normally succeeds.

If step 4 fails anyway (network, window passed), the Firebase user is still there but its
identity is retired: every API call answers `403 Account closed`, and Firebase refuses a new
sign-up with the same address while that user exists. Recovery: the citizen writes through
the contact form, the operator takes the subject from the `account.closed` audit row and deletes
the Firebase user from Cloud Shell with the Admin SDK (`auth.delete_user(uid)`). The address can
then sign up again, as a new principal. The runbook gets this step.

Who can't close: operator-enrolled accounts and accounts holding an admin grant
(`403 Account closure needs the operator`), suspended accounts (`403 Account suspended`).

### Receipt ownership across environments

A receipt belongs to a principal UUID, never a UID, an issuer or an e-mail, and registration
never attaches existing receipts. Each environment has its own database: rehearsal receipts
stay in the rehearsal, citizen receipts in the citizen database, nothing is copied. Moving the
citizen platform to another Firebase project later would add an identity to the same principal
(operator `link-identity`), never re-attribute. That is later work.

## Lifecycle

| State | How | Effect |
|---|---|---|
| E-mail not verified | Sign-up | `403 Email verification required` everywhere |
| Not registered | Verified, before `POST /me/registration` | `403 Registration required` everywhere else |
| Active | `POST /me/registration` | Citizen policy. Trust `new` for 24 hours (lower quotas), then `standard` |
| Suspended | Admin, with reason and optional end | `403 Account suspended` everywhere except `GET /me` and `POST /me/sessions/revoke` |
| Sessions cut | Citizen or admin | Sign in again |
| Closed | `POST /me/close` | `403 Account closed` everywhere. Content stays under the handle |
| Disabled | Operator tool | Today's infrastructure stop: `403 Participant access required` everywhere |

`restricted` (read-only account) is P1. The schema accepts it, the P0 API doesn't create it.

## Authorization

An **active citizen**: the identity exists and isn't retired, the principal is `human`, enabled
and not closed, no suspension is in force, the token passed every check. In open mode this
replaces the `identity_verified` checks for citizen reads and writes:

- `authorize_principal_scope` (`review/store.py:155`) requires `identity_verified` on the
  caller. In open mode the caller goes through the citizen policy instead, which checks "active
  citizen" and never reads `identity_verified` or `principal_permissions`.
- `_check_input_authority` (`review/store.py:212`) requires every contributor behind the target
  relationship to be `identity_verified`. In open mode it requires each of them to be a `human`
  principal of this database, whatever their status now. The self-review rule is unchanged.
  Why not "active" here too: a closed or suspended account keeps its contributions, and
  requiring "active" would freeze every relationship that touches them, which is exactly what
  moderation needs to be able to correct.
- Invited mode keeps both checks as they are. Admin grants always need `identity_verified`: the
  trigger checks it at grant time, and every admin route and admin trigger checks it again at
  use.

| Action | Who | Conditions |
|---|---|---|
| Read an investigation, its versions, evidence, requests, corrections, comments | Active citizen | Not hidden |
| Start an investigation | Active citizen | Not paused, collection open to citizens, URL in its source profile, quota |
| Add evidence | Active citizen | Visible, not locked, not paused, URL in profile, quota. `evidence_request_id` must be open in the current version |
| Reject a machine suggestion | Active citizen | `machine_inferred` only, not supported by the caller's own inputs, not locked, not paused, quota |
| Withdraw or supersede a correction | Its author. Withdraw only: `admin:moderation` with a recent sign-in | Not locked (administrators can) |
| Comment | Active citizen | Visible, not locked, not paused, quota |
| Flag or dispute | Active citizen | Quota |
| Follow | Active citizen | Visible, at most 200 |
| Admin routes | Holder of that admin permission | Recent sign-in, per the table above |

No route takes a principal, role or collection from the client. Investigation locks and the
admission lock keep today's [lock order](hosted-backend-contract.md#lock-order), with the
transition lock before them and account changes and moderation state after the caller
([full order](#lock-order-for-account-changes)).

## Corrections and disputes

- **Applied right away.** A reject on a `machine_inferred` relationship queues a reassembly. The
  next version lists the relationship in `suppressed_by_correction`. The earlier version stays
  as it was.
- **Never authoritative.** Every correction read carries `authority` (`citizen`, or
  `admin_upheld` once an administrator resolved a dispute on it as `upheld`, which then stays)
  and `disputed` (true while a dispute on it is open). The web app labels each one as a citizen correction and
  shows, next to it, the original machine relationship from the target version, the reason and
  the author's handle. Never "verified", "confirmed" or "false" for a citizen correction.
- **Not in the public catalog by itself.** `publication_export.py` only exports records the
  operator approved. Corrections never get there on their own, and that stays the only way into
  the anonymous catalog.
- **Withdraw and supersede.** The author can do both. An administrator with `admin:moderation`
  can withdraw any correction (new event, recent sign-in).
- **Disputes.** A citizen disputes a correction or a moderation action. An administrator resolves
  it: `upheld` (the item stands), `overturned` (the item is reversed) or `dismissed` (not a
  valid dispute). Overturning a correction means an admin withdrawal first, then the
  resolution: the API refuses `overturned` while the correction is still active, following
  its replacement chain to the head (a superseded correction is "active" through its
  successor). Overturning a hide or a lock writes the reversing action with the resolution,
  but only while the disputed action still holds the state ([Moderation](#moderation)).
- **Comments** are the citizen's review, with a stance (`supports`, `disputes`, `context`,
  `question`). They never change machine output and are never counted or ranked by volume (#6:
  volume is not credibility).

## Moderation

- `moderation_requests` (flags and disputes) and `moderation_resolutions`: append-only.
- `moderation_actions`: `hide`, `restore`, `lock`, `unlock`, with a target, a reason code, a
  note and the actor. Append-only. `content_states` holds the current state per target, updated
  in the same transaction.
- **Hide targets in P0: `investigation`, `correction`, `comment`.** Not `contribution`: a
  contribution's page is already inside `machine_versions.version` and `artifact_versions`, and
  reassembly can't leave a contribution out yet, so hiding it would hide nothing. The P0 answer to
  a bad contribution is hiding its investigation. Contribution hiding is P1, together with
  reassembly support.
- **A hidden investigation is `404 Resource not found`** on `GET /investigations/{id}` and on
  every route under it (`/versions`, `/versions/{id}`, `/versions/{id}/artifacts/{id}`,
  `/evidence-requests`, `/versions/{id}/evidence-requests`, `/corrections`,
  `/corrections/{id}`, `/comments`) and every write under it (`/contributions`,
  `/corrections`, `/comments`), on `/public-requests/{ref}` when the ref points to it, and it
  is left out of `GET /investigations` and `GET /me/follows`. The owner's receipts stay
  readable (their own submission).
- A hidden correction leaves the correction reads, but its effect on versions stays until an
  administrator withdraws it. A hidden comment leaves the list, and replies to it show
  `reply_to` as hidden.
- In P0, administrators don't read hidden content through the citizen routes either. They see a
  target summary in the queue and in the action history, which is enough to decide a restore.
- A locked investigation refuses citizen writes with `409 Investigation is locked`.
  Administrators can still withdraw corrections and moderate it.
- **Disputing a moderation action.** A citizen can dispute (or flag) a hide only on an item
  they own directly, and a lock on a visible investigation, and only while that action holds
  the state now: the newest action in its dimension by `(created_at, id)`. Everything else
  gets the same `404` as an unknown ID. The IDs reach exactly those people, through
  `GET /me/activity` (owner only) and `GET /investigations/{id}` (the lock), with no
  administrator, reason or note. Action IDs can't be guessed, so who sees them is who can
  dispute. The table is in the [API contract](citizen-platform-api.md#flags-and-disputes).
- **Overturning a moderation action.** The resolve locks the target's state row and looks at
  the newest action in the same dimension (`hide`/`restore` or `lock`/`unlock`). If the
  disputed action is still the newest, the reversing action is written. If a later action
  already reversed it, the outcome is recorded and nothing else. If a later action applied the
  same effect again, `409 Moderation action was superseded`, nothing is written and the request
  stays open. Without that, overturning an old hide would undo a later hide nobody disputed,
  and with `personal_data` hides that puts the content back in view (A's B1 on #103).
- **Replays of a moderation request** answer `"state": "open"` even after the request was
  resolved: it's the state when filed, and the list has the real one
  ([API](citizen-platform-api.md#replays)). Amendment 16 (policy accepted) makes that the rule
  for good instead of a limitation.
- **Disputes on withdrawal events** (amendment 16, policy accepted). Withdrawing a correction
  writes a new correction event with `action = 'withdraw'`, and that event is final. A dispute
  on it could only be overturned with nothing to undo, so it's refused when filed. A flag on it
  still goes through, for example for abusive reason text, and a hidden one stays `404` like any
  hidden correction.
- `account_restrictions`: `suspended` in P0, reason, optional end, actor, lift time set once.
  No admin can restrict, suspend or cut the sessions of an account holding an admin grant.
- `platform_controls`: five pause switches in P0. Quota values come from deployment settings
  and are not editable in P0.
- Every admin action writes an `audit_events` row with the admin's principal.

Hiding never deletes. Real deletion (personal data in a page, a legal order) needs a redaction
procedure the append-only triggers don't allow today. Operator work, later.

## Abuse model and controls

| Threat | Control in P0 |
|---|---|
| Mass registration | Verified mailbox per account, hourly registration rate across the service, registration pause, `new` trust tier |
| Sockpuppets correcting or supporting their own claims | Self-review rule, comments not counted, corrections non-authoritative, disputes and admin withdrawal, quotas |
| Flooding the worker | Today's per-principal and service-wide pending job caps, hourly rate of new investigations |
| Spam in titles, comments, reasons | Length limits, plain text, at most 2 links per comment, quotas, flags, hide, suspend, pauses |
| Account takeover by provider linking | Provider check on every request, no linking in the browser |
| Stolen session | Session cut-off (citizens can cut their own even when suspended), maximum session age, recent sign-in |
| Stolen admin session | 1-hour recent sign-in for admin writes, no admin action on admin accounts, grants by the operator only |
| Privilege escalation | No grant at registration, `identity_verified` trigger on grants, runtime can't write authority tables, functions not executable by `PUBLIC` |
| Cross-account exposure | Every `/me` route keyed by the caller, receipts owner-only, handles instead of IDs, no private notes in content views |
| Enumeration | The API never answers anything about an e-mail address |

### Accepted risks for the event

Without the e-mail key, nothing in our database ties an account to a mailbox. For the event
we accept:

1. **Same-address ban evasion.** Suspension doesn't disable the Firebase user, so a suspended
   citizen can delete their own Firebase user from the browser and sign up again with the same
   address, as a new principal. For a serious case the operator also disables the Firebase user
   in the console: a disabled user can't sign in to delete itself, and the address stays taken.
2. **Alias sockpuppets.** `+tag` and gmail dot variants are different addresses for Firebase,
   so one mailbox can hold several accounts: self-review gets around, quotas multiply.
3. **Close and register again.** Closing and signing up again gives fresh quotas (in the `new`
   tier). Even the P1 e-mail key needs a cooldown on closed keys to stop this.
4. Any number of real mailboxes gives any number of accounts. That stays true with the e-mail key.

Why it's acceptable for 2 to 4 December: synthetic corpus only, a short window, administrators
watching live, the registration pause, the service-wide rates, the `new` tier, and corrections
that are non-authoritative and reversible. The e-mail key (HMAC of the normalised address with a
secret in Secret Manager, cooldown on closed keys, block on suspension) is a P1 launch blocker
before the platform opens to people we don't know.

### Quotas

Per account, rolling 24 hours, `new` tier in brackets. Over a limit nothing is written and the
answer is `429 Admission limit reached` with `Retry-After`, the detail the API already uses.

| Kind | Counted as | Limit | Also |
|---|---|---|---|
| `investigations` | `investigation_topics` rows created by the caller | 3 (1) | Service: 20 an hour. One report in collection at a time (today) |
| `contributions` | The caller's contributions that didn't found an investigation: open contributions, and reports that joined an existing one | 10 (3) | Today's pending job caps |
| `corrections` | The caller's correction events | 10 (2) | Today's reassembly backlog cap |
| `comments` | The caller's comments | 40 (10) | Service: 300 an hour |
| `moderation_requests` | The caller's flags and disputes | 20 (5) | |
| Follows | Current follows | 200 in total | `422 Follow limit reached` |

Open reports keep `attribution_kind = 'hosted_identity'` (receipt kind `report`), open
contributions use the new kind `citizen`. The counts never rely on the kind alone, they use
`investigation_topics.founding_contribution_id`. All counts run under the admission advisory
lock, so parallel requests can't share the last place. One module computes them, for both the
refusals and the `limits` in `GET /me`, so the two can't disagree.

## Database

One additive migration, `0011_citizen_platform`. Column-level schema, grants and the downgrade
guard are in the [implementation file](citizen-platform-implementation.md#migration-0011_citizen_platform).

### Privileges

The runtime still can't insert or update `principals`, `principal_identities`,
`principal_permissions`, `principal_handles`, `citizen_profiles`, `identity_issuers`,
`admin_grants` or `platform_mode`. Changes go through `SECURITY DEFINER` functions owned by the
`NOLOGIN` role `civiscope_registrar`, each with `SET search_path = pg_catalog, pg_temp` and
schema-qualified names (the `audit_operator_actor` trap from 0009).

| Function | Does | Refuses |
|---|---|---|
| `register_citizen(issuer, subject, terms_version, locale)` | Principal (`human`, `self_service`, enabled, not verified), identity, handle (5 tries), profile, audit row. Replay returns the existing account | Retired issuer, retired identity, any grant |
| `revoke_own_sessions(issuer, subject)` | Moves the caller's cut-off to now | Clearing a cut-off |
| `close_citizen_account(issuer, subject)` | Retires the account's identity, disables and closes the principal, deletes profile and follows, audit row | Operator-enrolled, admin grant holder, suspended, identity already retired (read under the lock) |
| `admin_cut_sessions(actor, target)` | Moves the target's cut-off | Actor not an active admin with `admin:accounts`, target holding an admin grant |

In the deployment the worker doesn't run as `civiscope_runtime`.
[`worker-grants.sql`](../../deploy/google-cloud/citizen/worker-grants.sql) takes that role away
from the `citizen_worker` login and gives it `civiscope_worker`, which can:

- read the markers, the queue, investigations, contributions, corrections, artifacts and versions;
- insert jobs, artifacts and versions;
- update a few job and investigation columns.

It has no EXECUTE on these functions and no moderation, restriction or control writes, so the
`actor` they trust can only come from the API's login (worker grants review on #110,
7237403999).

Rules for every new function:

- `REVOKE EXECUTE ... FROM PUBLIC` in the migration, one function at a time, never
  `ON ALL FUNCTIONS`: that would also change the functions of earlier migrations. PostgreSQL
  gives EXECUTE to `PUBLIC` by default. The grants file then revokes it from
  `civiscope_read_only` and `civiscope_operator` too, gives EXECUTE to `civiscope_runtime`
  only, and hands the four functions to `civiscope_registrar`.
- The DB-side admin check on `actor` (in `admin_cut_sessions` and in the triggers on
  `moderation_actions`, `moderation_resolutions`, `account_restrictions` and
  `platform_controls`) is one security-invoker view, `citizen_admin_grants`. A grant counts
  when it is not revoked and its holder is human, enabled, verified, not closed, has no
  suspension in force, and has a current identity. In an open database that identity's issuer
  must also be listed and not retired. `policy.admin_permissions` reads the same view.
- Finality triggers on `account_restrictions.lifted_at`, `admin_grants.revoked_at` and
  `identity_issuers.retired_at`: set once, never cleared or changed, like
  `invitation_revocation_final` in 0009.

#### Lock order for account changes

A request holds its caller's identity, then its caller's principal, `FOR SHARE`
(`CitizenCaller.load(lock=True)`, like `hosted/enrollment.py` today). Every account change
locks in the same order, `FOR UPDATE`: the target's identities in `(issuer, subject)` order,
then the target's principal, and only then reads what it decides on (`revoked_at`,
`closed_at`). That covers the three functions and `policy.lock_account`. So a change waits for
the requests in progress on that account, and the next request sees it. Two rules keep it free
of cycles:

- an administrator is never the target of an account change, and that is refused before any
  lock (two administrators acting on each other would each hold their own rows and wait for
  the other's);
- a route that calls `revoke_own_sessions` or `close_citizen_account` loads its caller with
  `lock=False`, then locks its own account `FOR UPDATE` in this order and loads the caller again
  under those locks, before the function (`accounts.lock_own_account`). Two
  requests of one person that both held their rows `FOR SHARE` first would both wait to
  upgrade. And a session cut, suspension or closure that committed while the request waited
  must stop it: before this, a close queued behind a cut still closed the account with the old
  session (D's finding 2 on #105). The function then takes locks it already holds.

The full order. A path takes only the steps it needs, always in this order:

```text
1. transition lock, shared               every checked connection. Exclusive: mark-hosted,
                                         mark-open (next section)
2. admission lock                        every write that counts against a quota or a rate:
                                         registration, investigations, contributions,
                                         corrections, comments, follows, moderation requests
   registration lock (issuer, subject)   inside register_citizen only
3. investigation row                     writes on an investigation
4. caller's identity, then principal     FOR SHARE (load(lock=True)). FOR UPDATE when the
                                         change is to the caller's own account
5. target's identities, then principal   FOR UPDATE, an administrator changing an account
6. target's content_states row           FOR SHARE: a citizen's flag or dispute on a
                                         moderation action. FOR UPDATE: an administrator's
                                         moderation action or dispute resolution
7. platform_controls row                 FOR SHARE, the pause switch
```

P2 never locks `content_states`, it reads the state without a lock. Admin routes take no
admission lock. One step is out of order and that's fine: an administrator's moderation action
holds the state row, and its insert then key-shares the investigation row (foreign key). A
citizen write on that investigation waits for it and then sees the lock
(`409 Investigation is locked`). The citizen write never asks for the state row, so there is no
cycle. A raced these paths three ways on the combined #103 and #104 tree, in both orders, with
no deadlock.

Two honest limits: the functions trust the `(issuer, subject)` and `actor` the API passes, so a
compromised runtime could register any UID or act as any administrator. It still can't create
an admin grant, verify a person, touch source profiles or rewrite evidence and audit. The admin
triggers protect against bugs, not against a compromised runtime. A separate admin service with
its own login is later work.

### Environment markers and the transition lock

Two one-row markers say what a database is. `database_environment = 'hosted'` is written by the
operator's `mark-hosted` on a freshly migrated database. `platform_mode = 'open'` is written by
`mark-open` on a hosted database with no principal and no investigation. The API, the worker,
the local tools and the operator read them before anything else (`hosted/environment.py`,
`hosted/operator.py`).

Reading a marker and then writing must not race with writing the marker. D showed it on #105:
an invited `bind` and a `mark-open` both committed, which left an open database with an
invited identity and no handle (finding 3). So there is one transaction advisory lock,
`environment.TRANSITION_LOCK`:

- `mark-hosted` and `mark-open` take it exclusively, then check that the database is still
  fresh, then write the marker;
- every connection checked by `environment.check` takes it shared before reading the markers:
  API, worker, the review bootstrap, the local demo. It keeps it until its first transaction
  ends, and that's the transaction that does the work;
- every other operator command takes it shared in its database check, and `bind` takes it
  again before reading the marker that decides the handle, so it also holds when `bind` is
  called directly;
- the operator sets its 5-second `lock_timeout` before that check, so a marking command waits
  at most 5 seconds, then stops without changing anything.

So a marking waits for the writes in progress and then sees them (refused: not a fresh
database), and a write that waited for a marking sees the new marker: an invited process
refuses the open database, an open `bind` gives the handle. #105 tests both orders, through
the command line and through the functions, plus `mark-hosted` against a local write and
against the development bootstrap.

The other side of this: PostgreSQL grants lock requests in the order they arrive. While a
marking waits for its exclusive lock, every new checked connection queues behind it, even
though it only asks for a shared one. A measured it on #105: an API connection waited 4.98
seconds, the operator's whole timeout, then went on. So running `mark-hosted` or `mark-open`
on a database that is already serving requests can hold every new request (API, worker, local
tools) for up to 5 seconds, and the marking changes nothing in the end: it either gives up or
finds that the database isn't fresh. Run both only on the new, empty database, before the API
or the worker starts on it. `/health` doesn't check the markers, so it stays up and doesn't
show the wait.

One rule for package code: a checked connection holds the lock for its first transaction only.
Don't commit and keep writing on the same connection expecting the markers to stay put. Nothing
does that today.

### Read-only mode

- `hosted/modes.py: check_login` also refuses a login that could execute any
  `SECURITY DEFINER` function in any schema it can reach, through itself, `PUBLIC` or any role
  it is a member of (with or without INHERIT, since `SET ROLE` still reaches it): every
  `pg_proc` row with `prosecdef`, for every role `r` with
  `pg_has_role(current_user, r, 'MEMBER')`, where `r` has USAGE on the schema and EXECUTE on
  the function.
- `READ_ONLY_ROUTES` gets the open-mode reads: `GET /investigations`,
  `/investigations/{id}/comments`, `/me/follows`, `/me/activity`, `/me/moderation-requests`.
- `GET /admin/*` is **not** allowed in read-only mode. Read-only is the incident lever:
  citizens keep reading, nobody moderates through the API, and the surface stays small.

## Visibility

Signed-in citizens only for the event. The anonymous public website keeps serving the curated
catalog. Anonymous reading of community investigations is the product target, and it opens only
when all of these hold:

- public DTOs on an allowlist, tested free of private notes, principal UUIDs, receipts and
  hidden items;
- a moderation response time we can keep, and a notice-and-action process;
- rate limiting at the edge (Cloud Armor or equivalent);
- the P1 hardening below.

## Hosting

Everything lives in a new Google Cloud project, which is also the citizen Firebase project:
own IAM, billing, quotas, network, registry, buckets and secrets. Same region and patterns as
the integration staging (#77). The settings below follow the accepted
[deployment runbook](citizen-deployment.md), which has the commands. Nothing is provisioned.

```text
browser --HTTPS, Firebase SDK--> Firebase Authentication (citizen project)
   |
Cloud Run "civiscope-citizen-web" (europe-west9): account pages, platform, admin pages,
   |  same-origin handler adds the workload token, nonce CSP (#96), exact Host and Origin
   |  Direct VPC egress, dedicated subnet
VM "civiscope-citizen-api" (europe-west9-a, Shielded COS, no public IP, no internet egress)
   |-- API container    TLS 10.x:8443, reachable only from the Cloud Run subnet
   |-- worker           citizen fixture profile only, loopback corpus server
   |-- PostgreSQL 17    Unix socket, data on its own persistent disk
   |-- timers           Firebase lookup token (2 min), verified backup (daily)
   |-- Private Google Access: identitytoolkit, Artifact Registry, Cloud Storage, Secret Manager
Cloud Storage "...-citizen-backups" (regional, versioned). Secret Manager: receipt key
Cloud Monitoring: uptime check, error-rate and budget alerts
```

| Piece | Setting |
|---|---|
| Web | Cloud Run, 1 vCPU, 512 MiB, min 0, max 2, concurrency 8, 15 s timeout. Two instances at 8 requests stay under the 19 ordinary PostgreSQL connections, with room for the worker |
| API host | Shielded COS e2-standard-2 (2 vCPU, 8 GiB), 10 GiB boot, 20 GiB `pd-balanced` data disk, IAP-only SSH, metadata blocked for containers |
| Database | PostgreSQL 17 by digest, Unix socket only, 24 connections: 3 for the peer superuser, 2 reserved for the operator, 19 for the rest. Logins for migrator, operator, API (`civiscope_runtime`), read-only API and worker (`civiscope_worker`, [above](#privileges)) |
| Identity | API service account with `firebaseauth.users.get` only. Reader service account with its own workload audience |
| Images | Built once for `linux/amd64` from `prepare-build.sh`'s archive of the release SHA, in the authorized build environment, deployed by digest |
| Operations | Cloud Shell or an operator workstation with IAP. Nothing on a personal machine |

Operational points from the review, all part of acceptance:

- **Memory.** The 8 GiB host holds the 768 MiB API, 2 GiB worker, 1 GiB PostgreSQL and 768 MiB
  backup verifier, each with its own limit. The worker runs one job at a time, and we measure
  peak RAM during a multi-job fixture run.
- **Venue IP.** Firebase allows 100 sign-ups an hour per IP, and the venue Wi-Fi is probably
  one NAT address. We check Google sign-in against that during acceptance and keep the rehearsal
  stack as fallback.
- **Restore time.** Measured on real case data, not only the probe row (#84).
- **Second operator.** Abdel Kader (decision 6), so recovery doesn't depend on one person.
  Naming him authorizes no IAM change, provisioning, spending or deployment.

Storage and recovery: data disk separate from the boot disk; daily verified backup with the
existing `backup.sh` (generation precondition, checksum, restore into a throwaway container,
`.verified.json`), bucket versioning and 30-day lifecycle, runtime can't delete backups; disk
snapshots every 6 hours kept 7 days; a manual verified backup before opening and at the end of
each event day.

Firebase settings, done at provisioning: e-mail/password and Google only; one account per
e-mail and enumeration protection on (helpful, not relied on); authorized domains limited to
the platform origin and the auth domain; browser API key restricted to the origin and the
Identity Toolkit and Secure Token APIs; verification and reset templates in French and English
pointing at `/account/action`; client sign-up off except from D1 to the cutoff, and
Email/Password off from D1 ([Registration](#registration)); Blaze plan, no Identity Platform upgrade in P0 unless the
sign-up setting needs it, which is a separate approval. Mail comes from
the project's `firebaseapp.com` sender, which university and company mailboxes may put in spam,
hence Google sign-in first at the venue.

Rollback levers: admin pauses; `HOSTED_ACCESS_MODE=read_only` or `closed`;
`HOSTED_REGISTRATION_ENABLED=false` and Firebase client sign-up off; previous Cloud Run revision
and image digests; restore a
verified backup into a new disk (never downgrade the only copy); point the demo link and QR code
back at the rehearsal stack.

Cost: the runbook's estimate of 28 November, for e2-standard-2, is about $63 to $76 a month,
$7 to $12 for 72 hours, plus storage after the stop. The VM price comes from a third-party list,
to confirm in Google's calculator. Budget alerts as on the integration project, and a VM stop
deadline after the event.

## P0, P1 and later

**P0, for 2 December**

- Separate project, Cloud Run web, VM (API, worker, PostgreSQL 17, data disk, verified
  backups), `platform_mode = 'open'`, `identity_issuers`, a multi-family synthetic fixture
  (`ville_a` excluded).
- Registration and sign-in: password and Google, `/account/action`, session and local
  persistence, provider check, `POST /me/registration`, `GET /me`, `POST /me/sessions/revoke`,
  `POST /me/close`.
- Participation: `GET` and `POST /investigations` (title, private note), handle projection on
  every read, open contributions, non-authoritative corrections (self-review, `disputed`,
  `authority`), comments (list, create, retract), follows, receipts, `GET /me/activity`.
- Moderation and admin: flags and disputes, operator-only admin grants, suspend and lift, hide
  and restore (investigation, correction, comment), lock and unlock, the queue and its
  resolutions, admin correction withdrawal, audit read, pauses.

**P1, before opening to people we don't know**

- E-mail key with cooldown on closed keys, and `admin_set_key_block`.
- Notifications (`GET /me/notifications`, `POST /me/notifications/seen`).
- Profile editing (`GET` and `PUT /me/profile`).
- `restricted` accounts, quota values in admin controls.
- Contribution-level hiding, with reassembly support.
- Our own sender domain with SPF, DKIM and DMARC.
- Quota race load test on staging (#84).

**Later**

- Anonymous community reading, once the [visibility gates](#visibility) hold.
- TOTP for administrators, two-person admin grants, a separate admin service and login.
- reCAPTCHA or App Check, blocking functions, per-IP rate limits.
- Chosen display names, a curated "reviewed" stamp, search, investigation merge.
- E-mail notifications, provider linking in settings, issuer migration.
- Live source profiles, egress, retention and erasure, redaction, data export, Cloud SQL.
- In the reader, a "needs evidence" filter on `/cases` and a per-case activity timeline, after
  the hackathon (decision 9).

## Not verified yet

- RC-1 (`auth_time` after a refresh), mail deliverability, the venue IP limit, peak memory and
  restore time all need the live citizen project.
- Firebase limits and prices are from Firebase's pages on 26 November. The VM price is from a
  third-party list.
- The list of read fields that carry principal IDs or notes is package 2's first commit
  (`CONTENT_FIELD_INVENTORY`, reviewed on #104).
- The full backend suite has run on P1 alone (1091 passed, 2 xfailed at `e97fd9f`), on P2 and P3
  together (1050 passed, 2 xfailed, A), on a local merge of all three with E's and G's fixture
  changes (1131 passed, 2 xfailed), and on the integration branch at `f772358` (G, #98,
  7236252898: 1138 passed, 2 xfailed, 0 skipped). Not yet on the release candidate (steps 2
  and 3 under [Before final integration](#before-final-integration)).
- The Firebase token signature and the workload token against Google's real keys. Every test
  stubs firebase-admin and Google's token check, the live browser harness too. They need the
  live citizen project.
