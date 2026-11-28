# Citizen platform: implementation plan

How the backend of [citizen-platform.md](citizen-platform.md) and
[citizen-platform-api.md](citizen-platform-api.md) gets built by three agents in parallel,
26 November 2026, updated 27 November. The frontend (F) builds against the API contract with
the Firebase emulator and is not part of these packages. Provisioning and deployment are
separate and need their own authorization.

Where it stands on 27 November:

| Package | PR | Head | Review |
|---|---|---|---|
| Foundation | #101 | merged into `feat/citizen-platform` at `32ecd2d` | Accepted (H) |
| P1 identity | #105 | merged into `feat/citizen-platform` at `cda2e16` | Technical acceptance (A) and independent security acceptance (H) at `22ae1d8`. Merged at `e97fd9f`, which only adds A's three probes as tests |
| P2 participation | #104 | merged into `feat/citizen-platform` at `d226ae6` | Accepted at `1dbbd66`, incremental acceptance (A) at `78361e0`, the head that was merged, CI 4/4 |
| P3 moderation | #103 | merged into `feat/citizen-platform` at `f772358` | Accepted at `d69e658`. Amendment 16: security acceptance (A) of the policy at `41bd8aa`. Incremental acceptance (H) at `77fabf6`, the head that was merged, CI 4/4. G's run on `f772358` after the merge (#98, 7236252898): 1138 passed, 2 xfailed, 0 skipped |
| Frontend | #100 | `99b9885`, draft into `feat/citizen-platform` | `f772358` merged in, CI 4/4. Compatible with the contract ([API](citizen-platform-api.md#frontend-compatibility)). Not merged |

The steps to put them together are under [Integration](#integration).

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
   on a disposable database and an independent acceptance ([what's left](#integration)).
   Frontend integration against the branch happens before this merge.

Migration numbering is settled on #98 (7230172270): the portal is superseded and adds no
migration (decision 7, 7236255515), so
`0011_citizen_platform` follows `0010_public_request_refs` and nothing is renamed. Only P1
touches it.

## Foundation (P1, step F)

Built in #101. The list below is what it contains. Where the foundation turned out different
from the first version of this file, this file now follows the code (changes listed on #98).

- `apps/api/migrations/versions/0011_citizen_platform.py`: the [schema below](#migration-0011_citizen_platform).
- `deploy/hosted-api/hosted-runtime-grants.sql`: the [new grants](#grants), EXECUTE revoked
  function by function (never `ON ALL FUNCTIONS`), given to the runtime on the four functions
  only, and the four functions handed to `civiscope_registrar`.
- `apps/api/src/civiscope_api/settings.py`: every [new setting](#settings).
- `apps/api/src/civiscope_api/hosted/audit.py`: every [new audit action](#audit-actions).
- `apps/api/src/civiscope_api/hosted/modes.py`: the open-mode read-only routes and the
  `prosecdef` login check, over every schema and role the login can reach.
- `apps/api/src/civiscope_api/hosted/environment.py` and `hosted/config.py`: the `platform_mode`
  marker both ways (open API needs it, invited API and local tools refuse it), the API's issuer
  listed and current, and the open-mode settings checks.
- `apps/api/src/civiscope_api/hosted/http.py`: the gate hands out a `CitizenCaller` in open
  mode.
- `apps/api/src/civiscope_api/citizen/`: the shared modules (`policy.py`, `handles.py`,
  `limits.py`, `controls.py`, [interfaces](#shared-interfaces)) and empty `install(app,
  settings, caller)` functions in `accounts.py`, `participation.py`, `moderation.py`,
  `admin.py`.
- `apps/api/src/civiscope_api/main.py` and `hosted/routes.py`: in open mode, install the four
  citizen modules and skip `/me`, `/reports` and `/recipients` from `hosted/routes.py`.
- `apps/api/tests/conftest.py`: the downgrade chain with 0011. `apps/api/tests/citizen/citizen_platform.py`
  (the directory's `conftest.py` installs its fixtures): `open_platform` and
  `invited_platform` (the demo database with the deployed grants and one login per role), a
  `firebase` stand-in for app tests, and helpers to register, add or retire an issuer, make an
  admin, suspend and moderate. Test modules import them with `from citizen_platform import ...`.
  The `get_user` records come with P1's identity work.

## Migration `0011_citizen_platform`

`down_revision = "0010_public_request_refs"`. Additive. Every new table is append-only unless
stated (triggers refuse UPDATE, DELETE and TRUNCATE, like `audit_events`).

```sql
-- Issuers
identity_issuers (
  issuer      text PRIMARY KEY
              CHECK (issuer ~ '^https://securetoken\.google\.com/[a-z][a-z0-9-]{4,28}[a-z0-9]$'),
  label       text NOT NULL CHECK (length(label) BETWEEN 1 AND 80),
  created_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
  retired_at  timestamptz)                        -- set once, never deleted
-- Starts empty: the operator lists issuers. No foreign key from principal_identities: a
-- BEFORE INSERT trigger on principal_identities refuses an unlisted or retired issuer, only
-- once platform_mode has its row. Invited databases bind without listing issuers.

-- Principals
principals ADD enrollment text NOT NULL DEFAULT 'operator'
               CHECK (enrollment IN ('operator', 'self_service')),
           ADD created_at timestamptz NOT NULL DEFAULT now(),
           ADD closed_at  timestamptz              -- set once
           CHECK (closed_at IS NULL OR NOT enabled)
           -- trigger: enrollment and created_at never change, closed_at is final

platform_mode (mode text PRIMARY KEY CHECK (mode = 'open'),
               marked_at timestamptz NOT NULL DEFAULT now())   -- one row, immutable

principal_handles (principal_id uuid PRIMARY KEY REFERENCES principals,
                   handle text NOT NULL UNIQUE CHECK (handle ~ '^citizen-[a-z0-9]{8}$'))
                                                   -- immutable, kept after closing

citizen_profiles (principal_id uuid PRIMARY KEY REFERENCES principals,
                  locale text NOT NULL CHECK (locale IN ('fr', 'en')),
                  terms_version text NOT NULL CHECK (terms_version ~ '^[A-Za-z0-9._-]{1,40}$'),
                  terms_accepted_at timestamptz NOT NULL DEFAULT now())
                                                   -- deleted on close, no UPDATE in P0

-- Participation
investigation_topics (investigation_id uuid PRIMARY KEY REFERENCES investigations,
                      title text NOT NULL CHECK (char_length(title) BETWEEN 8 AND 160
                                                 AND title = btrim(title)),  -- send it trimmed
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
          reply_to uuid,                           -- FK (investigation_id, reply_to): same case
          -- FK (investigation_id, version_record_id) REFERENCES machine_versions
          -- target_id: 1 to 200 characters
          stance text NOT NULL CHECK (stance IN ('supports', 'disputes', 'context', 'question')),
          body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2000),
          idempotency_key text NOT NULL CHECK (idempotency_key ~ '^[A-Za-z0-9_-]{8,128}$'),
          payload_fingerprint text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (author_id, idempotency_key))

comment_retractions (comment_id uuid PRIMARY KEY REFERENCES comments,
                     retracted_by uuid NOT NULL REFERENCES principals,   -- P2 sends the caller
                     retracted_at timestamptz NOT NULL DEFAULT now())
                     -- trigger: retracted_by is the comment's author; retracted_at set by it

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
                     note text CHECK (char_length(note) BETWEEN 1 AND 1000),  -- NULL, not ''
                     idempotency_key text NOT NULL CHECK (idempotency_key ~ '^[A-Za-z0-9_-]{8,128}$'),
                     payload_fingerprint text NOT NULL,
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
                    reason_code text NOT NULL,     -- 1 to 40 characters
                    note text NOT NULL,            -- 1 to 1000 characters
                    actor_id uuid NOT NULL REFERENCES principals,
                    request_id uuid REFERENCES moderation_requests,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    CHECK (action NOT IN ('lock', 'unlock') OR target_kind = 'investigation'))
                    -- trigger: hide/restore need admin:moderation, lock/unlock admin:investigations,
                    -- and the target is in investigation_id (the case itself, or one of its
                    -- corrections or comments)

content_states (target_kind text NOT NULL, target_id uuid NOT NULL,
                hidden boolean NOT NULL DEFAULT false,
                locked boolean NOT NULL DEFAULT false,
                last_action_id uuid NOT NULL REFERENCES moderation_actions,
                PRIMARY KEY (target_kind, target_id))
                -- current state, INSERT and UPDATE; trigger: last_action_id is the newest
                -- action on that target, and hidden/locked follow it (the other flag kept)

account_restrictions (id uuid PRIMARY KEY,
                      principal_id uuid NOT NULL REFERENCES principals,
                      kind text NOT NULL CHECK (kind IN ('suspended', 'restricted')),
                      reason_code text NOT NULL,   -- 1 to 40 characters
                      note text NOT NULL,          -- 1 to 1000 characters
                      ends_at timestamptz,
                      actor_id uuid NOT NULL REFERENCES principals,
                      created_at timestamptz NOT NULL DEFAULT now(),
                      lifted_at timestamptz, lifted_by uuid REFERENCES principals,
                      CHECK ((lifted_at IS NULL) = (lifted_by IS NULL)))
                      -- UPDATE of (lifted_at, lifted_by) once; trigger: actor and lifter hold
                      -- admin:accounts, target holds no active admin grant

admin_grants (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
              principal_id uuid NOT NULL REFERENCES principals,
              permission text NOT NULL CHECK (permission IN ('admin:accounts', 'admin:moderation',
                'admin:investigations', 'admin:audit', 'admin:config')),
              granted_by_role text NOT NULL,       -- set to session_user by the trigger
              granted_at timestamptz NOT NULL DEFAULT now(),
              revoked_at timestamptz)              -- set once
              UNIQUE INDEX (principal_id, permission) WHERE revoked_at IS NULL
              -- trigger on INSERT: session_user is the operator (or the table owner), principal
              -- is human, enabled, identity_verified, not closed

platform_controls (key text PRIMARY KEY CHECK (key IN
                     ('registration', 'investigations', 'contributions', 'corrections', 'comments')),
                   enabled boolean NOT NULL DEFAULT true,
                   updated_by uuid REFERENCES principals,
                   updated_at timestamptz NOT NULL DEFAULT now())
                   -- the five rows inserted by the migration, UPDATE only; trigger:
                   -- updated_by holds admin:config right now, updated_at = clock_timestamp()
                   -- whatever the UPDATE sent
```

"Suspension in force": `kind = 'suspended' AND lifted_at IS NULL AND (ends_at IS NULL OR
ends_at > now())`.

The admin check used by the triggers, `admin_cut_sessions` and `policy.admin_permissions` is
one security-invoker view (not a function, so nothing extra to revoke):

```sql
CREATE VIEW citizen_admin_grants WITH (security_invoker = true) AS
  SELECT g.principal_id, g.permission
  FROM admin_grants g JOIN principals p ON p.id = g.principal_id
  WHERE g.revoked_at IS NULL
    AND p.kind = 'human' AND p.enabled AND p.identity_verified AND p.closed_at IS NULL
    AND EXISTS (SELECT 1 FROM principal_identities i
                WHERE i.principal_id = p.id AND i.revoked_at IS NULL
                  AND (NOT EXISTS (SELECT 1 FROM platform_mode)      -- invited: unchanged
                       OR EXISTS (SELECT 1 FROM identity_issuers s
                                  WHERE s.issuer = i.issuer AND s.retired_at IS NULL)))
    AND NOT EXISTS (<suspension in force for p>)
```

The four `SECURITY DEFINER` functions are described in
[citizen-platform.md](citizen-platform.md#privileges), owned by `civiscope_registrar`
(`NOLOGIN`), with their [lock order](citizen-platform.md#lock-order-for-account-changes).
They raise SQLSTATE `CV001` to `CV021`, mapped to API answers by `policy.function_error`.

### Grants

In `deploy/hosted-api/hosted-runtime-grants.sql`, applied after every `alembic upgrade head`
(the operator's `bind` reads `platform_mode` through the issuer trigger, so the grants must
follow the migration):

| Role | New privileges |
|---|---|
| `civiscope_runtime` | SELECT on every new table and on `citizen_admin_grants`. INSERT on `investigation_topics`, `investigation_follows`, `comments`, `comment_retractions`, `moderation_requests`, `moderation_resolutions`, `moderation_actions`, `content_states`, `account_restrictions`. UPDATE (`hidden`, `locked`, `last_action_id`) on `content_states`, (`lifted_at`, `lifted_by`) on `account_restrictions`, (`enabled`, `updated_by`, `updated_at`) on `platform_controls`. DELETE on `investigation_follows`. EXECUTE on the four functions |
| `civiscope_read_only` | SELECT on every new table and on `citizen_admin_grants`. No EXECUTE on anything new |
| `civiscope_operator` | SELECT, INSERT (`mode`) on `platform_mode`. SELECT, INSERT (`issuer`, `label`), UPDATE (`retired_at`) on `identity_issuers`. SELECT, INSERT (`principal_id`, `handle`) on `principal_handles` (for `bind` in open mode). SELECT, INSERT (`principal_id`, `permission`), UPDATE (`revoked_at`) on `admin_grants` |
| `civiscope_registrar` | Owns the four functions. SELECT, INSERT on `principals`, `principal_identities`, `principal_handles`, `citizen_profiles`; UPDATE (`enabled`, `closed_at`) on `principals`, (`revoked_at`, `tokens_valid_after`) on `principal_identities`; DELETE on `citizen_profiles`; SELECT, DELETE on `investigation_follows`; INSERT on `audit_events`; SELECT on `platform_mode`, `identity_issuers`, `admin_grants`, `account_restrictions`, `citizen_admin_grants` |
| `PUBLIC`, `civiscope_read_only`, `civiscope_operator` | No EXECUTE on any 0011 function (trigger functions included) |

The ownership transfer grants `civiscope_registrar` to the role running the file and, for the
`ALTER FUNCTION ... OWNER TO` only, CREATE on the schema (taken back right after). It works as
the VM's `postgres` superuser and as a fresh non-superuser `CREATEROLE` owner that creates the
role itself. On Cloud SQL, if `civiscope_registrar` already exists and another role created
it, the login running the file also needs ADMIN OPTION on it (PostgreSQL 16 `CREATEROLE`
rule).

**Downgrade**: the five seeded `platform_controls` rows (enabled, `updated_by` NULL) don't
block it. Anything real does: the open marker, an issuer, a self-service or closed principal,
a citizen contribution, a row in any other new table, or a control an administrator changed.
`CIVISCOPE_ALLOW_DESTRUCTIVE_DOWNGRADE=0011_citizen_platform` (that name only) overrides it:
citizen contributions become anonymous, like hosted ones in 0009, and self-registered
principals are disabled.

## Settings

All in `settings.py`, added in the foundation step.

| Setting | Default | Notes |
|---|---|---|
| `HOSTED_PARTICIPATION` | `invited` | `open` needs the `platform_mode` marker |
| `HOSTED_REGISTRATION_ENABLED` | `false` | The deployment turns it on. Admin pause on top |
| `HOSTED_REGISTRATIONS_PER_HOUR` | 60 | Service-wide |
| `HOSTED_TERMS_VERSION` | none | Required when registration is enabled |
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
    settings: Settings
    def load(self, conn, lock: bool, *, allow_suspended: bool = False) -> dict
        # registered, active citizen, or ReviewError: 403 Registration required,
        # 403 Account closed, 403 Participant access required (identity retired or disabled),
        # 403 Account suspended, 401 past the session age, the cut-off or a retired issuer.
        # lock=True: identity then principal FOR SHARE. Use lock=False before calling
        # revoke_own_sessions or close_citizen_account: the route then locks its own
        # account FOR UPDATE and loads again under the lock (accounts.lock_own_account).
    def permissions(self, conn, principal: dict) -> set[str]
        # the citizen permissions of the access mode, plus the caller's admin permissions
    def authorize(self, conn, investigation_id, permission: str | None)
        -> tuple[dict, dict, set[str]]
        # same signature and lock order as authorize_principal_scope, so review/store.py
        # works unchanged: 404 if missing or hidden, 409 Investigation is locked for any
        # citizen write permission. Permissions: investigation:read, report:create,
        # contribution:write, correction:write, comment:write (writes only in read_write
        # mode), plus the caller's admin permissions. Never reads identity_verified or
        # principal_permissions.

def trust(principal: dict) -> str                       # 'new' for 24 hours, then 'standard'
def admin_permissions(conn, principal_id) -> set[str]   # reads citizen_admin_grants
def require_admin(conn, caller, permission: str, *, write: bool) -> dict
    # 403 Administrator access required; 403 Recent sign-in required (1 h write, 12 h read)
def require_recent_sign_in(identity, seconds: int) -> None   # CLOSE_SIGN_IN_SECONDS = 300
def holds_admin_grant(conn, principal_id) -> bool
def lock_account(conn, principal_id) -> None
    # before an admin changes an account: 404 unknown, 403 Administrator accounts are managed
    # by the operator (checked before and after locking), then the target's identities and
    # principal FOR UPDATE, in the lock order
def content_state(conn, target_kind: str, target_id) -> ContentState   # hidden, locked
def hidden_ids(conn, target_kind: str, ids) -> set
def function_error(error) -> ReviewError | None   # API answer for a CV0xx from the functions
SUSPENSION_IN_FORCE: str   # SQL condition on principal p, for queries that list accounts

# citizen/handles.py
def handles(conn, principal_ids) -> dict[UUID, str]   # 503 if any principal has no handle
def author(conn, principal_id) -> dict[str, str]      # {"handle": ...}

# citizen/limits.py
def usage(conn, settings, principal: dict) -> dict[str, Usage]    # for GET /me
    # Usage(used, limit, resets_at), resets_at None when nothing is counted
def admit(conn, settings, principal: dict, kind: str) -> None    # raises AdmissionRefused
    # caller already holds admission.lock(conn), checked: RuntimeError otherwise.
    # Counting rules from citizen-platform.md, plus the hourly service limits
def admit_registration(conn, settings) -> None   # hourly registrations, same lock rule

# citizen/controls.py
def controls(conn) -> dict[str, bool]          # a missing row counts as paused
def require_enabled(conn, settings, key: str) -> None
    # FOR SHARE on the row, after authorize. 'registration' also needs
    # HOSTED_REGISTRATION_ENABLED: 403 Registration is closed. Others: 403 Paused by
    # administrators
KEYS = ("registration", "investigations", "contributions", "corrections", "comments")

# hosted/environment.py
TRANSITION_LOCK: int                 # pg_advisory_xact_lock key, used by these two only
def hold_markers(conn) -> None       # shared: environment.check, operator commands, bind
def lock_markers(conn) -> None       # exclusive: mark-hosted and mark-open only
```

Package code never calls the two marker functions itself: `checkpoint_store.connection` takes
the shared lock through `environment.check`. A change to these signatures goes through #98,
like a schema change.

## Package 1: identity, migration, registration, privileges

After the foundation:

- `hosted_identity.py`: accept `password` and `google.com` in open mode, replace
  `check_revoked=True` with one `get_user` and the checks of
  [citizen-platform.md](citizen-platform.md#what-we-check-on-every-request), lowercased e-mail
  comparison, all before any database connection.
- Done in the foundation: the gate returning a `CitizenCaller`, the `platform_mode` marker
  both ways and the issuer check at startup, the terms and registration checks in
  `hosted/config.py`.
- `hosted/config.py`: never open next to a live source profile, and refuse
  `rehearsal-fixture` by name in open mode. P2's `citizen-fixture` then passes the usual
  fixture rules with no change here.
- `hosted/operator.py`: `mark-open`, `add-issuer`, `retire-issuer`, `grant-admin`,
  `revoke-admin`; `bind` creates a handle in an open database.
- `hosted/environment.py` and `hosted/operator.py`: the
  [transition lock](citizen-platform.md#environment-markers-and-the-transition-lock).
- `citizen/accounts.py`: `POST /me/registration` (a replay loads the caller), `GET /me`,
  `POST /me/sessions/revoke`, `POST /me/close` (both lock the own account and load again).
- Tests: `tests/citizen/test_sign_in.py` (not `test_identity.py`: `tests/gaps/` already has
  that module name), `test_registration.py`, `test_accounts.py`, `test_operator.py`. The
  foundation already has `test_privileges.py`, `test_migration_0011.py`, `test_policy.py`,
  `test_lock_order.py` and `test_open_mode.py`.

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
- invited mode: the existing hosted suite passes unchanged;
- D's findings on #105: a replay after a cut (refreshed `iat`, old `auth_time`), disabled and
  suspended accounts; revoke and close queued behind a cut, a suspension and a closure on real
  locks; `mark-open` against an invited `bind` and `mark-hosted` against local writes, both
  orders;
- A's probes on #105: a close that waited past the 5 minutes, a first registration that loses
  to the operator's `bind` (also with the account disabled), `mark-open` giving up after the
  5-second `lock_timeout`. Without them, removing any of these three guards left every P1 test
  passing (A's mutations M2, M4 and M6).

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
- `hosted/sources.py` and `fixtures/citizen_corpus/`: the `citizen-fixture` profile with seeds
  from five training families, `ville_a` excluded, every collection `synthetic`. Outside
  `fixtures/corpus/`, which the checkpoint corpus test reads whole.
- `citizen/participation.py`: `GET` and `POST /investigations`, comments (list, create,
  retract), follows, `GET /me/activity` with `moderation_action_id`, and `lock_action_id` on
  `GET /investigations/{id}` (in `review/access.py`).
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
- Resolution `overturned` on a correction dispute only checks that the head of the
  correction's replacement chain is no longer active (`409 Correction is still active`). It
  never writes a correction itself, so P3 doesn't touch P2's code.
- Resolution `overturned` on a moderation action dispute goes by the newest action in the
  dimension, under the state row lock (`409 Moderation action was superseded`).
- `POST /moderation-requests` on a `moderation_action` target follows the
  [authorization table](citizen-platform-api.md#flags-and-disputes), for flags and disputes
  alike, and agrees with P2's discovery fields.
- Amendment 16, policy accepted (Anas's product approval, A's security acceptance at `41bd8aa`):
  a `dispute` on a correction that is a withdrawal event answers
  `422 Withdrawal corrections cannot be disputed`, after the `404` checks and before the quota.
  Flags unchanged, the resolve route unchanged, the replay answer stays `"open"`. Merged with P3
  at `f772358` (G's `1c70bc2`, `41bd8aa` on #103). A's two tests are in `a1dc8f8`: a refused
  dispute counts no quota, also at quota (`422`, not `429`), and a replay of an older dispute on
  a withdrawal still answers `201` `open`.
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
| `tests/conftest.py`, `tests/citizen/conftest.py`, `tests/citizen/citizen_platform.py` | P1 |
| `src/civiscope_api/review/{store,access,api}.py` | P2 |
| `src/civiscope_api/checkpoint_store.py`, `receipts.py` | P2 |
| `src/civiscope_api/hosted/{admission,routes,sources}.py` (`routes.py` after the foundation) | P2 |
| `src/civiscope_api/fixtures/citizen_corpus/` | P2 |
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

## Integration

The order stays P1, P2, P3 into `feat/citizen-platform`, each after merging the integration
branch in and running the full suite there. Every merge needs its accepted review, green CI and
the user's go. Nothing here deploys anything.

A merged the three accepted heads in a scratch clone (`ff4bb1e`: P1 `22ae1d8`, P2 `1dbbd66`, P3
`d69e658`). It merges clean as text, and the joint tests pass once they collect with
`citizen-fixture`. 14 of P2's and P3's own tests fail there, all on test fixtures. E and G fixed
them on local scratch branches, in tests only:

- E, `scratch/p2-p1-compat` at `c492968` (P2 with P1 `22ae1d8` merged in). P2's tests collect
  with `citizen-fixture` and its corpus seeds instead of `govuk-news`. `citizen_platform.py`
  drops P1's stand-in `citizen-test-fixture` and imports `CITIZEN_FIXTURE` from
  `hosted/sources.py`. P2's one `firebase.sign_in` call becomes `firebase.account`.
- G, `scratch/p3-integration-compat` at `eb25b56` (P1, P2 and P3 merged). The 4 P3 tests that
  called `firebase.sign_in` call `firebase.account`, and there's a new end-to-end test of an
  administrator's withdrawal, then `overturned`.

The old `firebase.sign_in(subject, at=...)` helper doesn't come back. P1's Firebase stand-in has
one way to change a sign-in, `firebase.account(subject, auth_time=..., issued_at=...)`, so each
test says which timestamp it means. A fresh sign-in after a session cut is an `auth_time` after
the cut-off, `int(time.time()) + 1` in G's test.

G's `eb25b56`, E's `c492968` and P1's `e97fd9f` merge clean as text. On that local merge,
the full backend suite gives 1131 passed, 2 xfailed (GAP-3 and GAP-6), nothing skipped
(`CIVISCOPE_REQUIRE_FULL_SUITE=1`, hosted extra, disposable PostgreSQL on 55114). It's a check of
the fixture changes, not the integration branch: each package still merges in order, with its
own full suite and CI.

1. **P1 (#105), done.** A's technical acceptance (7222536000) and H's independent security
   acceptance (7223164249) at `22ae1d8`. `e97fd9f` only adds A's three probes as tests, which
   both reviews said doesn't reopen them. CI 4/4 on `e97fd9f`, then squash-merged with the
   user's go: `feat/citizen-platform` is at `cda2e16`, the same tree as `e97fd9f`.
2. **P2 (#104), done.** `feat/citizen-platform` is at `d226ae6`, #104 squashed at `78361e0`
   (same tree, single parent `cda2e16`). `78361e0` is the merge `90236f7` of `cda2e16`, then E's
   `c492968` with the cleanup (the no-op `citizen_fixture_profile` and the stand-in docstring
   removed). A's incremental acceptance (7228929578): P2's production code is byte for byte
   what A accepted at `1dbbd66`, full suite 1107 passed, 2 xfailed, CI 4/4. No CI ran on the
   push to `feat/citizen-platform` itself. A's three surviving mutations were already there
   at `1dbbd66` and don't block. One is worth a test: create-or-join with the seed of a hidden
   case must not hand out its ID.
3. **P3 (#103), done.** Squash-merged at `77fabf6`: `feat/citizen-platform` is at `f772358`,
   the same tree, single parent `d226ae6`. CI 4/4 on `77fabf6` (run 46075568883, 1138 passed,
   2 xfailed). What's in it:
   - `41bd8aa`: `d69e658` plus amendment 16 (G's `1c70bc2`);
   - `a1dc8f8`: A's two amendment 16 tests;
   - `6be27b6`: `feat/citizen-platform` at `d226ae6` merged in. It's the plain merge, nothing
     changed by hand;
   - `460ba83` and `f15646b`: G's `eb25b56` (the 4 `firebase.account` calls and the
     withdrawal-then-`overturned` test) and `f8be371` (the joint P2/P3 tests and the audit
     handle test), the same patches;
   - `77fabf6`: A's two notes on the joint tests.

   Nothing outside `apps/api/tests` changed since the merge, and the production code is the
   same as at G's scratch `f8be371`, the one A ran in the forward tree. H's incremental
   acceptance covered `41bd8aa..77fabf6` (7229690551). After the merge, G ran the full suite on
   `f772358` (#98, 7236252898): 1138 passed, 2 xfailed, 0 skipped, on a disposable PostgreSQL
   17.11, with Ruff and the repository safety check clean.
4. **Cross-package tests:**
   - an administrator's withdrawal through P2's route, then `overturned`, end to end: G's
     `test_e2e_admin_withdrawal_then_overturn_across_p1_p2_p3`, landed with P3;
   - one permanent test that runs P2 and P3 together through their routes: G's `f15646b`
     (`f8be371` on the scratch branch), a port of A's joint probes. A checked the port
     (7229104440): every assertion kept, the replay ones stricter. `77fabf6` puts back the old
     timing margins (a 2 s pause, 0.6 and 0.4 s gaps) and fails if the requests didn't
     overlap, so a race that isn't exercised shows up as a failure. Landed with P3, and H checked
     the overlap in `pg_stat_activity` (7229690551);
   - every principal that can write an audit row in an open database has a handle,
     `citizen-fixture` included, so `/admin/audit` never answers `503` for the whole page: G's
     `test_audit_handle_coverage_for_citizen_fixture_principals` in `f15646b`. `77fabf6` adds
     A's suggestion: the event IDs across the pages are distinct and as many as the rows in
     `audit_events`.
5. **Contract.** Amendments 11 to 14 are accepted
   ([list](citizen-platform.md#amendments-since-235f08a)). Amendment 16 is policy accepted:
   Anas's product approval (#98, 7228477657) and A's independent security acceptance at
   `41bd8aa` (#103, 7229104440). Integrated with P3 at `f772358`.
6. **Frontend (#100).** At `99b9885`, a draft PR into `feat/citizen-platform` with `f772358`
   merged in, CI 4/4 (run 46082301939). Compatible with the contract
   ([API](citizen-platform-api.md#frontend-compatibility)). What its tests cover, in CI and
   locally, is [written down](citizen-platform-api.md#what-the-frontend-tests-cover). Before
   it merges: the prototype README and screenshots under
   `docs/evaluation/results/citizen-admin-prototype/` (26 November) still describe a gate,
   `HOSTED_CITIZEN_PROTOTYPE_ENABLED`, that the code no longer reads. Merging #100 needs the
   user's go.
7. **Integration PR to main.** Not opened. The order and the owners are under
   [Before final integration](citizen-platform.md#before-final-integration):
   - #100 merged into `feat/citizen-platform` (the user's go). That head is the candidate;
   - CI and the full suite on the candidate;
   - Abdel's migration, downgrade, grants and database checks on a disposable database;
   - H's independent acceptance of the complete integration;
   - the user's go for the PR to main.

   Migration numbering is settled: ours stays `0011`.

## After the backend

Not part of these packages, and each needs the user's authorization: frontend integration
against the integration branch, provisioning of the citizen project, live acceptance (RC-1,
real Firebase linking cases, two-account isolation, quota race, memory under load, mail
delivery, restore on real case data), then go or no-go with the rehearsal as fallback.
