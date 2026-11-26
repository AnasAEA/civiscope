# Citizen platform: implementation plan

How the backend of [citizen-platform.md](citizen-platform.md) and
[citizen-platform-api.md](citizen-platform-api.md) gets built by three agents in parallel,
26 November 2026. The frontend (F) builds against the API contract with the Firebase emulator
and is not part of these packages. Provisioning and deployment are separate and need their own
authorization.

## Rules

- **One migration, one owner.** The whole P0 schema is `0011_citizen_platform`, written by
  package 1 in the foundation step. Packages 2 and 3 never add or edit a migration. If they need
  a column, they ask on #98 and package 1 changes 0011. 0011 can still change until the
  integration branch merges into main, because no shared database has it before that.
- **Every file has one owner.** The [ownership table](#file-ownership) is the reference. A
  package that needs a change in someone else's file asks the owner on #98.
- **Shared code lands first.** Everything two packages both need (schema, settings, audit
  actions, the citizen policy, handles, quota counting, pauses, read-only routes, route
  installation, test fixtures) is in the foundation step, so nobody edits it in parallel.
- **No force-push.** Branches are updated by merging the integration branch in, as on the
  other stacked PRs.
- **Invited mode doesn't change.** With `HOSTED_PARTICIPATION=invited` (the default) every
  existing test passes untouched. Open-mode behaviour sits behind the switch.

## Branches and order

```text
main (4685b81 or later)
 └─ feat/citizen-platform                  integration branch, PR to main at the end
     ├─ feat/citizen-foundation  (P1, F)   merged first, SHA posted on #98
     ├─ feat/citizen-identity    (P1)      from F
     ├─ feat/citizen-participation (P2)    from F
     └─ feat/citizen-moderation  (P3)      from F
```

1. **Foundation (P1, blocking, target 27 November).** Draft PR into `feat/citizen-platform`.
   A reviews the migration and grants. Once merged, P1 posts the SHA on #98.
2. **Packages in parallel (target 27 to 29 November).** P1, P2 and P3 branch from the
   foundation merge and open draft PRs into the integration branch.
3. **Merge into the integration branch in this order: P1, P2, P3.** Each merges the
   integration branch in first, runs the full backend suite, then merges. The order follows the
   real dependencies: P2 reads P1's caller, P3's correction-dispute resolution reads what P2
   writes.
4. **Integration PR to main (target 30 November)** after the full suite, the migration checks
   on a disposable database and A's review. Frontend integration against the branch happens
   before this merge.

Migration numbering with Abdel follows #98: whoever opens a PR with a migration on main first
takes 0011. If his portal lands first, P1 sets `down_revision` to his revision when merging main
into the integration branch, and renames ours `0012_citizen_platform`. Only P1 touches it.

## Foundation (P1, step F)

Small and mechanical: everything below follows the contract, so it shouldn't need design.

- `apps/api/migrations/versions/0011_citizen_platform.py`: the [schema below](#migration-0011_citizen_platform).
- `deploy/hosted-api/hosted-runtime-grants.sql`: new grants, `REVOKE EXECUTE ON ALL FUNCTIONS`
  from `PUBLIC`, then EXECUTE to the runtime on the four functions and the trigger helper only.
- `apps/api/src/civiscope_api/settings.py`: every [new setting](#settings).
- `apps/api/src/civiscope_api/hosted/audit.py`: every [new audit action](#audit-actions).
- `apps/api/src/civiscope_api/hosted/modes.py`: open-mode `READ_ONLY_ROUTES` and the
  `prosecdef` login check.
- `apps/api/src/civiscope_api/citizen/`: the shared modules (`policy.py`, `handles.py`,
  `limits.py`, `controls.py`, [interfaces](#shared-interfaces)) and empty `install(app,
  settings, caller)` functions in `accounts.py`, `participation.py`, `moderation.py`,
  `admin.py`.
- `apps/api/src/civiscope_api/main.py` and `hosted/routes.py`: in open mode, install the four
  citizen modules and skip `/me`, `/reports` and `/recipients` from `hosted/routes.py`.
- `apps/api/tests/conftest.py`: the downgrade chain with 0011. `apps/api/tests/citizen/conftest.py`:
  an open-mode app factory, a fake Firebase (tokens and `get_user` records), helpers to
  register a citizen, grant an admin permission (operator login) and suspend an account.

## Migration `0011_citizen_platform`

`down_revision = "0010_public_request_refs"`. Additive. Every new table is append-only unless
stated (triggers refuse UPDATE, DELETE and TRUNCATE, like `audit_events`).

```sql
-- Issuers
identity_issuers (
  issuer      text PRIMARY KEY CHECK (issuer ~ '^https://securetoken\.google\.com/[a-z0-9-]{6,30}$'),
  label       text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  retired_at  timestamptz)                        -- set once (finality trigger)
-- the migration inserts the distinct issuers already in principal_identities, then:
principal_identities.issuer REFERENCES identity_issuers

-- Principals
principals ADD enrollment text NOT NULL DEFAULT 'operator'
               CHECK (enrollment IN ('operator', 'self_service')),
           ADD created_at timestamptz NOT NULL DEFAULT now(),
           ADD closed_at  timestamptz              -- set once

platform_mode (mode text PRIMARY KEY CHECK (mode = 'open'),
               marked_at timestamptz NOT NULL DEFAULT now())   -- one row, immutable

principal_handles (principal_id uuid PRIMARY KEY REFERENCES principals,
                   handle text NOT NULL UNIQUE CHECK (handle ~ '^citizen-[a-z0-9]{8}$'))
                                                   -- immutable, kept after closing

citizen_profiles (principal_id uuid PRIMARY KEY REFERENCES principals,
                  locale text NOT NULL CHECK (locale IN ('fr', 'en')),
                  terms_version text NOT NULL,
                  terms_accepted_at timestamptz NOT NULL DEFAULT now())
                                                   -- deleted on close, no UPDATE in P0

-- Participation
investigation_topics (investigation_id uuid PRIMARY KEY REFERENCES investigations,
                      title text NOT NULL CHECK (char_length(title) BETWEEN 8 AND 160),
                      created_by uuid NOT NULL REFERENCES principals,
                      founding_contribution_id uuid NOT NULL UNIQUE REFERENCES contributions,
                      created_at timestamptz NOT NULL DEFAULT now())

contributions: attribution kind 'citizen'
  contributions_attribution_kind_check   adds 'citizen'
  contributions_attribution              adds: attribution_kind = 'citizen'
                                         AND contributor_principal_id IS NOT NULL
                                         AND attributed_by_principal_id = contributor_principal_id
                                         AND attributed_at IS NOT NULL AND invitation_id IS NULL
  contributions_invitation_replay        adds: attribution_kind = 'citizen' AND invitation_id IS NULL
                                         AND idempotency_key IS NOT NULL
                                         AND payload_fingerprint IS NOT NULL AND accepted_revision > 0
  UNIQUE INDEX (investigation_id, contributor_principal_id, idempotency_key)
                                         WHERE attribution_kind = 'citizen'

investigation_follows (principal_id uuid REFERENCES principals,
                       investigation_id uuid REFERENCES investigations,
                       created_at timestamptz NOT NULL DEFAULT now(),
                       PRIMARY KEY (principal_id, investigation_id))   -- INSERT and DELETE only

comments (id uuid PRIMARY KEY,
          investigation_id uuid NOT NULL REFERENCES investigations,
          author_id uuid NOT NULL REFERENCES principals,
          target_kind text NOT NULL CHECK (target_kind IN
                      ('version', 'relationship', 'evidence_request', 'correction')),
          version_record_id uuid,                  -- required unless target_kind = 'correction'
          target_id text,                          -- NULL only for 'version'
          reply_to uuid REFERENCES comments,
          stance text NOT NULL CHECK (stance IN ('supports', 'disputes', 'context', 'question')),
          body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000),
          idempotency_key text NOT NULL, payload_fingerprint text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (author_id, idempotency_key))

comment_retractions (comment_id uuid PRIMARY KEY REFERENCES comments,
                     retracted_at timestamptz NOT NULL DEFAULT now())

-- Moderation
moderation_requests (id uuid PRIMARY KEY,
                     kind text NOT NULL CHECK (kind IN ('flag', 'dispute')),
                     requester_id uuid NOT NULL REFERENCES principals,
                     target_kind text NOT NULL CHECK (target_kind IN
                       ('investigation', 'contribution', 'correction', 'comment', 'moderation_action')),
                     target_id uuid NOT NULL,
                     investigation_id uuid REFERENCES investigations,
                     reason_code text NOT NULL CHECK (reason_code IN
                       ('spam', 'abuse', 'personal_data', 'misleading', 'wrong_correction', 'other')),
                     note text CHECK (char_length(note) <= 1000),
                     idempotency_key text NOT NULL, payload_fingerprint text NOT NULL,
                     created_at timestamptz NOT NULL DEFAULT now(),
                     UNIQUE (requester_id, idempotency_key),
                     CHECK (kind = 'flag' OR target_kind IN ('correction', 'moderation_action')))

moderation_resolutions (request_id uuid PRIMARY KEY REFERENCES moderation_requests,
                        outcome text NOT NULL CHECK (outcome IN
                          ('actioned', 'dismissed', 'upheld', 'overturned')),
                        note text NOT NULL CHECK (char_length(note) BETWEEN 1 AND 1000),
                        resolved_by uuid NOT NULL REFERENCES principals,
                        resolved_at timestamptz NOT NULL DEFAULT now())
                        -- trigger: resolver holds admin:moderation (admin check below),
                        -- outcome fits the request kind (flag: actioned or dismissed)

moderation_actions (id uuid PRIMARY KEY,
                    target_kind text NOT NULL CHECK (target_kind IN
                      ('investigation', 'correction', 'comment')),
                    target_id uuid NOT NULL,
                    investigation_id uuid NOT NULL REFERENCES investigations,
                    action text NOT NULL CHECK (action IN ('hide', 'restore', 'lock', 'unlock')),
                    reason_code text NOT NULL, note text NOT NULL,
                    actor_id uuid NOT NULL REFERENCES principals,
                    request_id uuid REFERENCES moderation_requests,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    CHECK (action NOT IN ('lock', 'unlock') OR target_kind = 'investigation'))
                    -- trigger: hide/restore need admin:moderation, lock/unlock admin:investigations

content_states (target_kind text NOT NULL, target_id uuid NOT NULL,
                hidden boolean NOT NULL DEFAULT false,
                locked boolean NOT NULL DEFAULT false,
                last_action_id uuid NOT NULL REFERENCES moderation_actions,
                PRIMARY KEY (target_kind, target_id))
                -- current state, INSERT and UPDATE; trigger: last_action_id is a new action
                -- on the same target whose action matches the change

account_restrictions (id uuid PRIMARY KEY,
                      principal_id uuid NOT NULL REFERENCES principals,
                      kind text NOT NULL CHECK (kind IN ('suspended', 'restricted')),
                      reason_code text NOT NULL, note text NOT NULL,
                      ends_at timestamptz,
                      actor_id uuid NOT NULL REFERENCES principals,
                      created_at timestamptz NOT NULL DEFAULT now(),
                      lifted_at timestamptz, lifted_by uuid REFERENCES principals,
                      CHECK ((lifted_at IS NULL) = (lifted_by IS NULL)))
                      -- UPDATE of (lifted_at, lifted_by) once; trigger: actor and lifter hold
                      -- admin:accounts, target holds no active admin grant

admin_grants (id uuid PRIMARY KEY,
              principal_id uuid NOT NULL REFERENCES principals,
              permission text NOT NULL CHECK (permission IN ('admin:accounts', 'admin:moderation',
                'admin:investigations', 'admin:audit', 'admin:config')),
              granted_by_role text NOT NULL DEFAULT current_user,
              granted_at timestamptz NOT NULL DEFAULT now(),
              revoked_at timestamptz)              -- set once
              UNIQUE INDEX (principal_id, permission) WHERE revoked_at IS NULL
              -- trigger on INSERT: principal is human, enabled, identity_verified, not closed

platform_controls (key text PRIMARY KEY CHECK (key IN
                     ('registration', 'investigations', 'contributions', 'corrections', 'comments')),
                   enabled boolean NOT NULL DEFAULT true,
                   updated_by uuid REFERENCES principals,
                   updated_at timestamptz NOT NULL DEFAULT now())
                   -- the five rows inserted by the migration, UPDATE only
```

"Suspension in force": `kind = 'suspended' AND lifted_at IS NULL AND (ends_at IS NULL OR
ends_at > now())`.

The admin check used by the triggers and `admin_cut_sessions` is one SQL function,
`citizen_admin_holds(actor uuid, permission text) RETURNS boolean`: enabled, verified, not
closed, the grant not revoked, no suspension in force. It is not `SECURITY DEFINER` (the
runtime can already read those tables), but it still gets `REVOKE EXECUTE FROM PUBLIC`.

The four `SECURITY DEFINER` functions are described in
[citizen-platform.md](citizen-platform.md#privileges), owned by `civiscope_registrar`
(`NOLOGIN`).

**Grants** (migration and grants file, the same lists):

| Role | New privileges |
|---|---|
| `civiscope_runtime` | SELECT on every new table. INSERT on `investigation_topics`, `investigation_follows`, `comments`, `comment_retractions`, `moderation_requests`, `moderation_resolutions`, `moderation_actions`, `content_states`, `account_restrictions`. UPDATE (`hidden`, `locked`, `last_action_id`) on `content_states`, (`lifted_at`, `lifted_by`) on `account_restrictions`, (`enabled`, `updated_by`, `updated_at`) on `platform_controls`. DELETE on `investigation_follows`. EXECUTE on the four functions and `citizen_admin_holds` |
| `civiscope_read_only` | SELECT on every new table. No EXECUTE on anything new |
| `civiscope_operator` | INSERT, UPDATE (`revoked_at`) on `admin_grants`. INSERT, UPDATE (`retired_at`) on `identity_issuers`. INSERT on `platform_mode`, `principal_handles` (for `bind` in open mode) |
| `civiscope_registrar` | Exactly what the functions write: INSERT on `principals`, `principal_identities`, `principal_handles`, `citizen_profiles`, `audit_events`; UPDATE (`revoked_at`, `tokens_valid_after`) on `principal_identities`, (`enabled`, `closed_at`) on `principals`; DELETE on `citizen_profiles`, `investigation_follows`; SELECT on what they read |
| `PUBLIC`, `civiscope_read_only` | `REVOKE EXECUTE` on every new function |

**Downgrade**: refuses while any row exists in the new tables or any contribution has kind
`citizen`, unless `CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0011_citizen_platform`, like 0009 and
0010.

## Settings

All in `settings.py`, added in the foundation step.

| Setting | Default | Notes |
|---|---|---|
| `HOSTED_PARTICIPATION` | `invited` | `open` needs the `platform_mode` marker |
| `HOSTED_REGISTRATION_ENABLED` | `false` | The deployment turns it on. Admin pause on top |
| `HOSTED_REGISTRATIONS_PER_HOUR` | 60 | Service-wide |
| `HOSTED_TERMS_VERSION` | none | Required in open mode |
| `HOSTED_MAX_SESSION_AGE_SECONDS` | 2,592,000 (30 days) | |
| `HOSTED_OPEN_LIMITS` | `{"investigations": [3, 1], "contributions": [10, 3], "corrections": [10, 2], "comments": [40, 10], "moderation_requests": [20, 5]}` | `[standard, new]` per 24 hours |
| `HOSTED_OPEN_INVESTIGATIONS_PER_HOUR` | 20 | Service-wide |
| `HOSTED_OPEN_COMMENTS_PER_HOUR` | 300 | Service-wide |

Today's pending job caps and `HOSTED_ACTIVE_REPORTS_PER_PRINCIPAL` apply in both modes.

## Audit actions

`audit_events.action` must match `^[a-z]+\.[a-z]+$` (no underscore). New names:
`identity.registered`, `account.closed`, `sessions.cut`, `investigation.created`,
`comment.created`, `comment.retracted`, `flag.created`, `dispute.created`, `request.resolved`, `content.hidden`, `content.restored`,
`investigation.locked`, `investigation.unlocked`, `account.suspended`, `account.lifted`,
`controls.changed`, `issuer.added`, `issuer.retired`, `platform.marked`, `admin.granted`,
`admin.revoked`. Existing names (`contribution.accepted`, `correction.accepted`,
`sessions.revoked`, ...) keep their meaning.

## Shared interfaces

Written in the foundation step by P1. P2 and P3 only import them.

```python
# citizen/policy.py
class CitizenCaller:                       # the caller in open mode, like EnrolledCaller
    identity: HostedSubject
    def load(self, conn, lock: bool, *, allow_suspended: bool = False) -> dict
        # registered, active citizen, or ReviewError: 403 Registration required,
        # 403 Account closed, 403 Account suspended, 401 past the session age or cut-off
    def authorize(self, conn, investigation_id, permission: str | None)
        -> tuple[dict, dict, set[str]]
        # same signature and lock order as authorize_principal_scope, so review/store.py
        # works unchanged: 404 if missing or hidden, 409 Investigation is locked for any
        # citizen write permission. Permissions: investigation:read, report:create,
        # contribution:write, correction:write, comment:write (writes only in read_write
        # mode), plus the caller's admin permissions. Never reads identity_verified or
        # principal_permissions.

def admin_permissions(conn, principal_id) -> set[str]
def require_admin(conn, caller, permission: str, *, write: bool) -> dict
    # 403 Administrator access required; 403 Recent sign-in required (1 h write, 12 h read)
def require_recent_sign_in(identity, seconds: int) -> None
def content_state(conn, target_kind: str, target_id) -> ContentState   # hidden, locked
def hidden_ids(conn, target_kind: str, ids) -> set

# citizen/handles.py
def handles(conn, principal_ids) -> dict[UUID, str]   # 503 if any principal has no handle

# citizen/limits.py
def usage(conn, settings, principal: dict) -> dict[str, Usage]    # for GET /me
def admit(conn, settings, principal: dict, kind: str) -> None    # raises AdmissionRefused
    # caller already holds admission.lock(conn); counting rules from citizen-platform.md

# citizen/controls.py
def controls(conn) -> dict[str, bool]
def require_enabled(conn, key: str) -> None                      # 403 Paused by administrators
```

A change to these signatures goes through #98, like a schema change.

## Package 1: identity, migration, registration, privileges

After the foundation:

- `hosted_identity.py`: accept `password` and `google.com` in open mode, replace
  `check_revoked=True` with one `get_user` and the checks of
  [citizen-platform.md](citizen-platform.md#what-we-check-on-every-request), lowercased e-mail
  comparison, all before any database connection.
- `hosted/enrollment.py`, `hosted/http.py`: the open-mode binding loader and gate returning a
  `CitizenCaller`.
- `hosted/environment.py`: the `platform_mode` marker both ways, the issuer listed and not
  retired at startup.
- `hosted/config.py`: open-mode startup checks (terms version, registration settings, never
  open next to a live source profile).
- `hosted/operator.py`: `mark-open`, `add-issuer`, `retire-issuer`, `grant-admin`,
  `revoke-admin`; `bind` creates a handle in an open database.
- `citizen/accounts.py`: `POST /me/registration`, `GET /me`, `POST /me/sessions/revoke`,
  `POST /me/close`.
- Tests: `tests/citizen/test_identity.py`, `test_registration.py`, `test_accounts.py`,
  `test_privileges.py`, `test_migration_0011.py`.

Done when, as the runtime, read-only and operator logins with the real grants file:

- registration: replay with another locale, parallel first registration of one UID, handle
  collision retry, retired issuer, retired identity, unverified e-mail, other provider, foreign
  Google provider, mixed-case e-mail, pause, hourly rate race;
- `GET /me` for active, suspended and administrator accounts, `resets_at` null at 0;
- sessions: self cut while suspended, 30-day age, close at 4 and 6 minutes, close refused for
  operator-enrolled, admin and suspended accounts;
- privileges: no `PUBLIC` or read-only EXECUTE on any new function, read-only login with
  EXECUTE refused, runtime can't write the authority tables, admin grant refused for an
  unverified principal, finality triggers;
- migration: fresh chain and upgrade from 0010 give the same schema, downgrade guard;
- invited mode: the existing hosted suite passes unchanged.

## Package 2: open participation and citizen activity

- `review/store.py`: open-mode `_check_input_authority` (authors are known `human`
  principals, any status), correction reads with `author`, `authority`, `disputed`, hidden
  corrections filtered, withdrawal by author or `admin:moderation` through `require_admin`.
  Exposes nothing new to P3.
- `review/access.py`, `review/api.py`: open contributions (kind `citizen`, no invitation
  header, `evidence_request_id`, pause, lock, quota), invitation routes not installed in open
  mode, handle projection on every read route.
- `checkpoint_store.py`: the `citizen` kind in contribution inserts, receipts (`contribution`)
  and `load_attributions`.
- `hosted/admission.py`: open-mode admission using `citizen/limits.py`, the hourly service
  rates, today's pending job caps.
- `hosted/routes.py` (after the foundation): receipts unchanged in open mode,
  `/public-requests/{ref}` 404 for a hidden investigation.
- `hosted/sources.py` and `fixtures/corpus/`: a citizen fixture profile with seeds from several
  training families, `ville_a` excluded, every collection `synthetic`.
- `citizen/participation.py`: `GET` and `POST /investigations`, comments (list, create,
  retract), follows, `GET /me/activity`.
- First commit: the list of read fields that carry a principal ID or a private note, for A.
- Tests: `tests/citizen/test_participation_*.py`.

Done when: two citizens never see each other's receipts, notes, follows or activity; no
principal UUID or note in any content view; self-review, locked, hidden (every route in the
[404 list](citizen-platform.md#moderation)), paused and quota races; `created: false` counted
as a contribution; reject on an observed relationship refused; a closed author's inputs still
correctable; correction `disputed` and `authority` from rows inserted directly in the test.

## Package 3: administration and moderation

- `citizen/moderation.py`: `POST /moderation-requests`, `GET /me/moderation-requests`.
- `citizen/admin.py`: every `/admin/...` route of the API contract: accounts, suspend and
  lift, session cut (through `admin_cut_sessions`), the queue and resolutions, moderation
  actions writing `moderation_actions` and `content_states` in one transaction, action
  history, audit read, pauses.
- Resolution `overturned` on a correction dispute only checks that the correction is no longer
  active (`409 Correction is still active`). It never writes a correction itself, so P3 doesn't
  touch P2's code.
- Tests: `tests/citizen/test_moderation_*.py`, `test_admin_*.py`.

Done when: each admin permission alone, every admin route refused without it; recent sign-in
at 59 and 61 minutes for writes; no action on an account holding an admin grant; suspended,
revoked or unverified admin refused by the API and by the triggers (insert as the runtime
directly); hide, restore, lock and unlock visible through P2's routes once merged; dispute
outcomes per kind; every admin write has its audit row; admin routes refused in read-only mode.

## File ownership

| Path (under `apps/api/` unless stated) | Owner |
|---|---|
| `migrations/versions/0011_citizen_platform.py` | P1 |
| `deploy/hosted-api/hosted-runtime-grants.sql` (repo root) | P1 |
| `src/civiscope_api/settings.py`, `main.py` | P1 |
| `src/civiscope_api/hosted_identity.py` | P1 |
| `src/civiscope_api/hosted/{audit,config,enrollment,environment,http,modes,operator}.py` | P1 |
| `src/civiscope_api/citizen/{__init__,policy,handles,limits,controls,accounts}.py` | P1 |
| `tests/conftest.py`, `tests/citizen/conftest.py` | P1 |
| `src/civiscope_api/review/{store,access,api}.py` | P2 |
| `src/civiscope_api/checkpoint_store.py`, `receipts.py` | P2 |
| `src/civiscope_api/hosted/{admission,routes,sources}.py` (`routes.py` after the foundation) | P2 |
| `src/civiscope_api/fixtures/corpus/` (new citizen fixture only) | P2 |
| `src/civiscope_api/citizen/participation.py` | P2 |
| `src/civiscope_api/citizen/{moderation,admin}.py` | P3 |
| `apps/web/hosted/**`, including the handler and `lib/workspace-path.ts` | F (frontend) |
| `docs/architecture/citizen-platform*.md` | Contract: changes only through #98, with a new pin |

Not touched by anyone: `reassembly.py`, `publication_export.py`, `investigation/`, `gaps/`,
other migrations, the rehearsal fixture profile.

## Test databases

Each package runs its own disposable PostgreSQL, so parallel runs don't collide:

| Package | `COMPOSE_PROJECT_NAME` | Postgres port |
|---|---|---|
| P1 | `civiscope-citizen-p1` | 55111 |
| P2 | `civiscope-citizen-p2` | 55112 |
| P3 | `civiscope-citizen-p3` | 55113 |
| Integration | `civiscope-citizen-int` | 55114 |

Each run ends with `down -v`. Never point a test at a shared or hosted database.

## After the backend

Not part of these packages, and each needs the user's authorization: frontend integration
against the integration branch, provisioning of the citizen project, live acceptance (RC-1,
real Firebase linking cases, two-account isolation, quota race, memory under load, mail
delivery, restore on real case data), then go or no-go with the rehearsal as fallback.
