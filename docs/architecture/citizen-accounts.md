# Citizen accounts

Proposed, 26 November 2026. Nothing here is implemented, configured or deployed. It extends the
[hosted backend boundary](hosted-backend-contract.md) (#75, #76, #87, #90, #94) with self-service
registration, e-mail and password sign-in next to Google, a private citizen profile, follows and
account lifecycle. The frontend prototype (F, `feat/citizen-accounts-dashboard`) builds against
the [contract below](#api-contract). Review is needed from Security (A) before any code.

## Short version

- Firebase keeps every credential. We add its e-mail/password provider next to Google. We
  never store a password, an e-mail address, a name or a picture.
- A citizen is a principal like today, bound by `(issuer, Firebase UID)`. The only difference is
  who creates the binding: the citizen, through `POST /me/registration`, with a verified e-mail.
- Registration gives an account and nothing else: no grant, `identity_verified = false`. The
  citizen gets a dashboard, a private profile, follows and their own receipts. Reporting and
  receiving invitations still need an operator to activate the account, with the existing
  operator role. Review, invitation and operator roles can't come from registration at all
  (no code path, and a trigger refuses them on an unactivated self-service account).
- The runtime database role still can't write `principals`, `principal_identities` or
  `principal_permissions`. It gets EXECUTE on three small `SECURITY DEFINER` functions instead
  (register, cut own sessions, close own account), which only ever create an account with no
  rights or take rights away.
- Development uses the Firebase Auth emulator. Staging uses a new, separate Firebase project.
  The project that serves the hosted rehearsal is not touched.

## What we reuse

| Existing | Use for citizens |
|---|---|
| `HostedIdentity.authenticate` (#75): workload token, then Firebase token with `check_revoked` | Same call. One change in `FirebaseIdentity.verify`: accept `password` next to `google.com` (below) |
| `principal_identities (issuer, subject) -> principal_id`, kept after unbind | The citizen's identity. Same keys, same retirement rule: a retired binding never registers again |
| `load_hosted_principal`, `binding_loader`, lock order | Unchanged. Every `/me/...` route loads the caller the same way |
| Session cut-off `tokens_valid_after` against the signed `auth_time` | "Sign out everywhere". A refreshed ID token keeps its original `auth_time`, so the cut-off also stops a stolen refresh token |
| Operator tool, its role and its audit rows | Activation, suspension, reinstatement. One new command, `activate` |
| Receipts: `_OWNED` join, `/me/receipts`, `/receipts/{id}`, 404 for anything not yours | Unchanged. This is the "my reports and contributions" list |
| Invitations: named recipient, `_contributor_only`, 8 uses, request binding | Unchanged. Only activated citizens are verified humans, so only they can be invited |
| Admission advisory lock and limits (GAP-6) | Same lock for registration, plus a registration rate |
| `HOSTED_ACCESS_MODE` allowlist and the read-only login check | New routes are `read_write` only, except two reads. The login check gets one addition (below) |
| Public catalog (#71) with case `slug` and request `ref`, `GET /public-requests/{ref}` (#90) | Discovery of evidence requests and follows, by public names only |
| `audit_events`, append-only | New actions `identity.registered`, `account.closed`. `sessions.revoked` now also from a principal |

## Account creation and authentication

### E-mail and password

```text
 1. browser -> Firebase    createUserWithEmailAndPassword        account and UID, e-mail not verified
 2. browser -> Firebase    sendEmailVerification                 Firebase sends the link
 3. citizen opens the link                                       e-mail verified
 4. browser                user.reload(), getIdToken(true)       fresh ID token, email_verified true
 5. browser -> handler     POST /api/workspace/me/registration   {terms_version, locale} + ID token
 6. handler -> API         same request + workload token
 7. API                    workload token, then ID token (provider, verified e-mail, check_revoked)
 8. API -> Firebase        get_user(uid)                         sign-in methods check (below)
 9. API -> PostgreSQL      admission lock, registration rate, register_citizen(issuer, uid, ...)
                           = principal (human, self_service, not verified), binding, profile, audit row
10. API -> browser         201 {principal_id}
11. browser -> API         GET /me                               can_act false, no collections
```

Google is the same from step 5: `signInWithPopup(GoogleAuthProvider)` already gives a token with
a verified e-mail.

Every later request is today's path: workload token, ID token, binding, cut-off, principal, then
grants. Registration doesn't add a second way in.

### Changes to the token check

`FirebaseIdentity.verify` today refuses anything but `sign_in_provider == "google.com"`. It
becomes:

- `google.com` or `password`. Still refused: anonymous, phone, custom tokens, every other
  provider, and any tenant. E-mail link sign-in stays off in the project, since its token may
  not be told apart from a password sign-in.
- `email_verified` must be true. For a `password` token that is not verified yet the answer is
  `403 Email verification required` instead of the current 401, so the web app shows "check your
  mail" and not "sign in again". A valid signature is checked first, so this says nothing to
  anyone but the account holder.
- Everything else stays: project, issuer, audience, `auth_time`, `check_revoked`, disabled
  accounts.

### Account linking

This is the part where Firebase can get us in trouble, so we keep it narrow.

- **We bind the UID, never the e-mail.** No code ever looks up or merges accounts by e-mail. Two
  Firebase UIDs are two citizens.
- **One account per e-mail address** stays on in the Firebase project (it is Firebase's
  default; we check it when the staging project is created). Signing up with the e-mail of an
  existing Google account then fails. For a gmail address Firebase treats Google as the owner of
  the address and should drop an unverified password when the owner signs in with Google (to
  confirm on the staging project, we don't depend on it).
- **Pre-registration takeover.** The case to stop: someone creates a password account with a
  victim's e-mail, can't verify it, but links their own Google account to it. Later the victim
  resets the password, verifies the e-mail and registers, and the attacker still signs in through
  the linked Google provider with the same UID. The ID token can't show this (a linked account
  and a plain Google account look the same). So registration does one `get_user(uid)` (the
  lookup permission the API already has, `firebaseauth.users.get`) and refuses with
  `403 Sign-in methods need review` unless every linked provider is `password` or `google.com`
  and every Google provider has the account's own e-mail. After registration, linking a provider
  needs a session on the account, so that check is only needed once.
- **No linking in the MVP.** The web app never calls `linkWithCredential` or `linkWithPopup`. On
  `auth/account-exists-with-different-credential` it tells the citizen to use the method they
  signed up with. "Add Google to my account" is post-hackathon, after reauthentication.

### Unverified, unregistered, retired

| Caller | `/me` and every other route |
|---|---|
| Password account, e-mail not verified | `403 Email verification required` |
| Verified, no binding, registration open | `403 Registration required` |
| Verified, no binding, registration closed | `403 Participant access required` (today's answer) |
| Binding retired (operator unbind or closed account) | `403 Participant access required`, and registration refuses it too |
| Disabled in Firebase or principal disabled | `403 Participant access required` (today) |
| Signed in before a session cut-off | `401 Valid sign-in required` (today) |

## Lifecycle

| State | How it gets there | What the citizen can do |
|---|---|---|
| Registered | `POST /me/registration` | `/me`, profile, follows, own receipts (empty), read the public catalog, resolve a `ref` only if they already have access |
| Activated | Operator `activate`: `identity_verified = true`, `report:create` on named collections, optional label | Also report, and be picked as an invitation recipient (existing rules) |
| Reviewer or manager | Operator `grant`, after activation, as today | Existing review and invitation routes |
| Suspended | Operator `disable` **and** disable the Firebase account | Nothing. 403 on every route. A disabled Firebase user can't delete their account, so they can't free the e-mail and register again |
| Reinstated | Operator `enable` and re-enable in Firebase | Back to where they were |
| Sessions cut | `POST /me/sessions/revoke` or operator `revoke-sessions` | Sign in again. Firebase also cuts sessions by itself on a password change or reset, and `check_revoked` sees that |
| Closed | `POST /me/close`, recent sign-in | Nothing. Binding retired, principal disabled, profile and follows deleted |

Closing keeps the reports and contributions, attributed to the principal ID (no name or e-mail
anywhere). Those rows are append-only and the self-review check needs them. After a successful
close the web app deletes the Firebase user. If that fails, the UID just stays retired. Someone
who closes and comes back with the same e-mail gets a new UID and a new account with no rights,
which is fine. A suspended citizen can't close their own account (every route answers 403), so
closing is not a way around a suspension. Erasure requests for suspended accounts go to the
operator.

Operator-provisioned reviewers and managers keep the current `bind` path and can't self-close.
They can cut their own sessions.

## Schema changes

One migration, additive, on top of the current head. The number: `0010_public_request_refs` is
main's head and Abdel's portal was told to take the next free number. Whoever lands first takes
`0011`, the other changes its `down_revision`. We check his branch before writing it.

```sql
-- principals: who created the account. Existing rows are operator rows.
ALTER TABLE principals ADD COLUMN enrollment text NOT NULL DEFAULT 'operator'
    CHECK (enrollment IN ('operator', 'self_service'));

-- Registration rate and account age read this.
CREATE INDEX principal_identities_created ON principal_identities (created_at);

CREATE TABLE citizen_profiles (
    principal_id uuid PRIMARY KEY REFERENCES principals(id),
    -- Private, only shown back to the citizen. No '@' and no URL, so nobody stores contact details.
    display_name text CHECK (display_name IS NULL OR (length(btrim(display_name)) BETWEEN 1 AND 40
        AND display_name !~ '@' AND display_name !~* '://')),
    locale text NOT NULL DEFAULT 'fr' CHECK (locale IN ('fr', 'en')),
    terms_version text NOT NULL CHECK (terms_version ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
    terms_accepted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- Public names only: the catalog slug. Never an investigation ID.
CREATE TABLE case_follows (
    principal_id uuid NOT NULL REFERENCES principals(id),
    case_slug text NOT NULL CHECK (case_slug ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (principal_id, case_slug)
);
```

Three `SECURITY DEFINER` functions, each with `SET search_path = pg_catalog, pg_temp` and
schema-qualified names (the trap we already hit with `audit_operator_actor` in 0009), owned by a
new `NOLOGIN` role `civiscope_registrar` that has only the inserts and updates they need:

| Function | Does | Refuses |
|---|---|---|
| `register_citizen(issuer, subject, terms_version, locale) -> uuid` | Unmarked database refused. Existing active binding: returns its principal (idempotent). Otherwise inserts principal (`human`, `self_service`, enabled, not verified, no credential), binding (no label), profile, `identity.registered` audit row | A retired binding. Never inserts a grant |
| `revoke_own_sessions(issuer, subject) -> uuid` | `tokens_valid_after = clock_timestamp()`, `sessions.revoked` audit row with the principal as actor | No active binding. Can only move the cut-off forward, never clear it (only the operator clears) |
| `close_citizen_account(issuer, subject) -> uuid` | Binding `revoked_at`, principal `enabled = false`, deletes profile and follows, `account.closed` audit row | Operator-enrolled principals, principals with any grant other than `report:create` |

The API passes the `(issuer, subject)` it just verified. A compromised runtime could therefore
register any UID or cut anyone's sessions. It still can't grant, verify, enable or bind to an
existing principal. That is the same trust we already give it for `principal` audit rows.

And one trigger, as a second line behind "registration grants nothing":

```sql
-- A self-service principal gets no grant until an operator verified it.
CREATE TRIGGER self_service_grant_needs_verification BEFORE INSERT ON principal_permissions ...
    -- refuse when principals.enrollment = 'self_service' AND NOT identity_verified
```

`activate` verifies first and grants second in one transaction, so it passes.

### Grants

| Role | New |
|---|---|
| `civiscope_runtime` | EXECUTE on the three functions. `SELECT, INSERT, DELETE` on `case_follows`. `SELECT` and `UPDATE (display_name, locale, updated_at)` on `citizen_profiles` |
| `civiscope_read_only` | `SELECT` on `citizen_profiles`, `case_follows`. No EXECUTE |
| `civiscope_operator` | `SELECT` on both tables (support). Enrollment grants unchanged |
| `civiscope_registrar` (owner of the functions, no login) | `INSERT` on `principals`, `principal_identities`, `citizen_profiles`, `audit_events`; `UPDATE (tokens_valid_after, revoked_at)` on `principal_identities`, `UPDATE (enabled)` on `principals`; `DELETE` on `citizen_profiles`, `case_follows`; `SELECT` where the functions read |
| `PUBLIC` | `REVOKE EXECUTE` on the three functions. PostgreSQL grants EXECUTE to PUBLIC by default, so without this every login could register |

The read-only login check (`hosted/modes.py: writable_tables`) only looks at table privileges
today. It must also refuse a login with EXECUTE on any `SECURITY DEFINER` function of the
schema, otherwise a read-only API could still write through one.

The downgrade refuses while self-service principals, profiles or follows exist, unless
`CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE` names this revision, like 0009 and 0010.

## API contract

All routes are behind the existing workload and sign-in checks, `Cache-Control: no-store`,
errors are `{"detail": "..."}`. No route takes a principal ID, a UID or an e-mail: the caller is
always the token's binding. `HOSTED_REGISTRATION_ENABLED` (default `false`),
`HOSTED_TERMS_VERSION` and `HOSTED_REGISTRATIONS_PER_HOUR` are new API settings. Startup refuses
registration enabled outside `read_write`, or without a terms version.

| Route | Mode | Answer |
|---|---|---|
| `POST /me/registration` | `read_write`, registration enabled | `201 {principal_id}` new, `200 {principal_id}` already registered |
| `GET /me` | as today | Adds `enrollment: "operator" \| "self_service"` and `registered_at` |
| `GET /me/profile` | `read_only`, `read_write` | `{display_name, locale, terms_version, updated_at}` |
| `PUT /me/profile` | `read_write` | Body `{display_name: string \| null, locale: "fr" \| "en"}`, answers the profile |
| `GET /me/follows` | `read_only`, `read_write` | `{items: [{case_slug, created_at}]}`, newest first, at most 100 |
| `PUT /me/follows/{case_slug}` | `read_write` | `204`, idempotent. `422 Follow limit reached` over 100 |
| `DELETE /me/follows/{case_slug}` | `read_write` | `204`, idempotent |
| `POST /me/sessions/revoke` | `read_write` | `204`. Every session signed in before now gets 401 after it |
| `POST /me/close` | `read_write` | Body `{"confirm": "close"}`. `204`. `403 Operation permission required` for operator-enrolled accounts and accounts with review or invitation grants |
| `GET /me/receipts`, `/receipts/{id}`, `/public-requests/{ref}`, `POST /reports`, investigation routes | as today | Unchanged |

`POST /me/registration` body: `{"terms_version": "2026-12-01", "locale": "fr"}`.
`terms_version` must equal `HOSTED_TERMS_VERSION`, otherwise `409 Terms changed` and the web app
shows the current terms again.

New `detail` values the web handler has to pass through (today it turns an unknown 403 into a
generic message and an unknown 401 into 503):

| Status | `detail` | Web app |
|---|---|---|
| 403 | `Email verification required` | "Check your mail", resend button, then `reload()` and `getIdToken(true)` |
| 403 | `Registration required` | Show the registration step (terms, locale) |
| 403 | `Registration is closed` | Registration off, `POST /me/registration` only |
| 403 | `Sign-in methods need review` | Contact support. Never offer to link or unlink automatically |
| 403 | `Recent sign-in required` | `POST /me/close` only, older than 5 minutes: reauthenticate, then retry |
| 409 | `Terms changed` | Reload the terms |
| 422 | `Follow limit reached` | Show it |
| 429 | `Registration limit reached`, `Retry-After` | Show it with the time |

What the browser does with Firebase directly, no API involved: sign-up, sign-in,
`sendEmailVerification`, `sendPasswordResetEmail` (always the same "if an account exists, we
sent a link" message), `reauthenticateWithCredential` or `reauthenticateWithPopup` before close,
`user.delete()` after a successful close, sign-out.

Discovery of evidence requests stays on the public side: the catalog lists each case's open
requests with their `ref`, the dashboard shows the ones of followed cases from the catalog, and
`GET /public-requests/{ref}` says what this citizen can do about one (today's resolver, today's
rules: an unactivated citizen without access gets 404, and the page says contributions are by
invitation). The API never needs to know which slug is which investigation. Unknown slugs in
follows are harmless, the web app only shows slugs that are in the current catalog.

The web handler (`app/api/workspace/[...path]/route.ts`) needs `PUT` next to `GET`, `POST` and
`DELETE`, the new paths in `workspacePath`, and the details above. Writes keep the existing
Origin and Host checks from #96.

## Authorization rules

1. Registration creates exactly one principal with no grant and `identity_verified = false`, for
   the token's own UID. Nothing in the request can change that.
2. `identity_verified`, grants and bindings to an existing principal come only from the operator
   role. The runtime still has no INSERT or UPDATE on `principals`, `principal_identities` or
   `principal_permissions`.
3. A self-service principal can't receive any grant before it is verified (trigger), so a
   mistaken `grant` on a fresh account fails.
4. Reporting needs `report:create` and a verified human (today). Invitations need a verified,
   contributor-only recipient (today). So an unactivated citizen can do neither, and never shows
   up in `/recipients`.
5. Every `/me/...` read and write is keyed by the caller's principal. Other people's profiles,
   follows and receipts are never readable, not even as counts.
6. Receipts keep their owner-only rule and the `incorporation` projection accepted on #83.
7. A retired binding never comes back, through `bind` or through registration.

## Abuse controls

| Threat | Control |
|---|---|
| Mass registration | A verified mailbox per account; Firebase's per-IP sign-up quota, set lower in the console; `HOSTED_REGISTRATIONS_PER_HOUR` across the service (default 20) under the admission lock, 429; `HOSTED_REGISTRATION_ENABLED=false` as the kill switch. And a fresh account can't start any collection, so bulk accounts cost rows, not jobs |
| Many activated accounts filling the queue | Unchanged GAP-6 limits per principal, plus the service-wide caps (`HOSTED_MAX_PENDING_JOBS`) |
| Duplicate identities | `(issuer, subject)` primary key and unique `principal_id`; registration serialised by the admission lock and idempotent; one account per e-mail in Firebase. Two UIDs for one person (two e-mails) stay two accounts: the operator activates one per person at the event |
| Account-linking takeover | UID binding, the provider check at registration, no client-side linking |
| Unauthorized enrollment | No subject or principal in any body; retired and disabled accounts refused; registration only in `read_write` and only when switched on |
| Privilege escalation | No grant from registration, trigger, runtime still can't write authority tables, `REVOKE EXECUTE ... FROM PUBLIC`, read-only check extended to functions |
| Ban evasion | Suspension disables the Firebase account too, so the e-mail stays taken. A new e-mail gives a new account with no rights that needs activation again |
| Account enumeration | The API knows no e-mail. Firebase e-mail enumeration protection stays on; the reset form gives one message |
| Stolen session | Self-service cut-off, Firebase revocation on password change, both checked on every request |
| Abusive display names | Private in the MVP (nobody else sees them), 40 characters, no address or URL |

## Firebase environments

We should not develop registration against the project that serves the hosted rehearsal.
Turning on the password provider, editing the e-mail templates or the action URL, or adding an
authorized domain there is a live settings change, and it lets anyone create accounts in the
project our enrolled participants are in, even if the API refuses them.

- **Development:** Firebase Auth emulator for F's prototype (sign-up, verification and reset
  links show up in the emulator, no real mail, no quota). The hosted API refuses the emulator on
  purpose, so backend tests keep stubbing `FirebaseIdentity.verify` and `get_user`, like today.
- **Staging:** a new Firebase project only for citizen accounts, with password and Google on,
  one account per e-mail, enumeration protection, a password policy, its exact staging origin as
  the only authorized domain, and Civiscope wording in the verification and reset templates. Its
  own API project ID, audience, service account and database, like every hosted environment. Its
  issuer is different, so its tokens never pass the rehearsal API and the other way round.
- **Not a tenant:** the verifier refuses tenants, and a tenant shares the project's settings
  and quotas anyway.
- **Event and release:** to decide after the rehearsal. Bindings are per project (the issuer is
  part of the key), so moving the event to the citizen project means participants register again
  and get activated again. For test accounts that is a clean cut rather than a problem.

Branded mail in the MVP is Firebase's own templates with our sender name and text, and Firebase's
default action page. Our own action page (on our origin, with `Referrer-Policy: no-referrer`,
no third-party script, and the `oobCode` removed from the URL after use) and a custom sender
domain come after the hackathon.

Not checked yet, because it needs the staging project: the gmail behaviour above, that a
password change or reset moves the revocation time `check_revoked` reads, the per-IP sign-up
quota setting, which template texts Firebase lets us edit, and the mail sending quota.

## Hackathon scope and after

**MVP, before 2 December**

- Token check: `password` provider, `Email verification required`.
- Migration: `enrollment`, `citizen_profiles`, `case_follows`, three functions, trigger, grants,
  read-only check for functions, downgrade guard.
- Routes: registration, profile, follows, cut own sessions, close; `/me` additions; mode
  allowlist; settings `HOSTED_REGISTRATION_ENABLED`, `HOSTED_TERMS_VERSION`,
  `HOSTED_REGISTRATIONS_PER_HOUR`.
- Operator: `activate --principal <id> --collection <c> [--label <alias>]` (verify, grant,
  label, audit, one transaction). Suspension runbook: `disable` plus Firebase disable.
- Web handler: paths, `PUT`, details. F's pages: sign-up, verify, sign-in, reset, registration,
  dashboard (profile, follows, receipts, open requests of followed cases), sessions, close.

**After the hackathon**

- Automatic participation (a self-service `report:create` on some collections) with lower
  quotas, a minimum account age and reCAPTCHA or App Check on sign-up.
- Our own action page and sender domain, French and English templates.
- Linking Google to a password account (and back) after reauthentication.
- A participation request queue for the operator instead of activation by hand.
- `/me/activity` timeline, follows of single requests, opt-in e-mail digests (needs a mail
  service and consent).
- Opt-in public pseudonym for contributors.
- TOTP second factor, required before a self-service account gets any review role.
- Data export, retention and erasure (this is release gate 2), account merge by the operator.

## Implementation and migration plan

1. **Contract review.** A reviews the security parts of this document, F confirms the API
   contract. Only then code.
2. **Backend PR** from main, in its own worktree: token check, migration, functions, grants,
   routes, operator `activate`, tests. Tests to add, as the runtime, read-only and operator
   logins with the real grants file, like the current hosted suite:
   - registration: new, replay, two parallel registrations of one UID (one principal), retired
     binding, disabled account, unverified e-mail, other providers, foreign Google provider on
     the account, registration off, read-only mode, rate limit race;
   - no grant after registration, the trigger on a direct `grant`, `activate` order;
   - two citizens: no access to each other's profile, follows or receipts, from every route;
   - cut sessions and close: old `auth_time` refused, close needs a recent sign-in, close
     refused for operator-enrolled and suspended accounts, closed UID can't register again;
   - privileges: every login without EXECUTE can't call the functions, read-only check refuses
     a login with EXECUTE, runtime still can't insert into authority tables;
   - mutation checks on the trigger, the provider check and the `REVOKE ... FROM PUBLIC`.
3. **Frontend** (F) against fixtures that follow this contract and the emulator, then against
   the backend branch locally.
4. **Disposable database run** of the migration on a copy at 0010 and on a fresh chain, schemas
   compared, downgrade guard checked.
5. **Citizen staging,** only with authorization: create the separate Firebase project, deploy
   with `HOSTED_REGISTRATION_ENABLED=true` on its own database, run the checks above live.
6. **Rollback:** `HOSTED_REGISTRATION_ENABLED=false` stops new accounts at once; the new routes
   can be dropped from the allowlist; the migration is additive, and a restore uses a verified
   backup in a separate database, never an in-place downgrade.

Nothing in this plan touches the rehearsal stack, its Firebase project, its databases or its
images. The current deployments run at 0009 and 0010 and never see the new settings.

## Decisions for review

1. **Activation by the operator for the MVP** (recommended) or automatic `report:create` on the
   synthetic collection at registration. Automatic makes a nicer live demo but means relaxing
   the "verified human" rule for reports, which I would rather not do a week before the event.
2. **Firebase project** for citizen staging: new project (recommended), name and owner to pick.
3. **Event project:** stay on the rehearsal project with Google only, or move to the citizen
   project after the rehearsal.
4. **Session persistence in the browser:** in memory today (lost on reload). Citizens will want
   to stay signed in; `browserLocalPersistence` is reasonable once #96's CSP is on every
   citizen page. F's call with A.
5. **Migration number** with Abdel.
