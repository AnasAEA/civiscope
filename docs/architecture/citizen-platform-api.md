# Citizen platform API contract

For the web app and the backend packages, updated 28 November 2026. Built in #105 (P1), #104
(P2) and #103 (P3), merged into `feat/citizen-platform` at `f772358`, and used by the frontend
(#100), integrated at `1ff1c45`. Nothing is on main or deployed. The
reasons behind each rule are in [citizen-platform.md](citizen-platform.md), the backend split in
[citizen-platform-implementation.md](citizen-platform-implementation.md). Everything here is P0
unless marked **P1**. The changes since `235f08a` and their status are listed under
[amendments](citizen-platform.md#amendments-since-235f08a). Amendment 16 settled the two open
questions. Build against the commit pinned on #98, not the branch head.

## Conventions

- The browser calls only the same-origin handler, `/api/workspace/<route>`, with
  `Authorization: Bearer <Firebase ID token>`. The handler adds the workload token and forwards
  to the private API, as today. Writes need the exact `Origin` (#96).
- JSON in and out, `Cache-Control: no-store` on every answer, errors are `{"detail": "..."}`.
- Lists take `before` (opaque cursor) and `limit` (1 to 50, default 20) and answer
  `{"items": [...], "next_before": "..." | null}`, newest first.
- Creates take a client-chosen `idempotency_key` (`^[A-Za-z0-9_-]{8,128}$`). Same key and body:
  the first answer again. Same key, other body: `409 Idempotency key payload conflict`. What a
  replay checks again is under [Replays](#replays).
- `404 Resource not found` is one answer for unknown, hidden, not yours and not usable any more.
  See [Not found](#not-found).
- Other people only appear as `{"handle": "citizen-7k2m9qxa"}`. No principal ID, e-mail or name
  of anyone else, ever.
- Times are RFC 3339 with an offset. IDs are UUIDs unless shown otherwise.

## Replays

A replay is a signed-in request like any other. The caller is checked again every time, so a
key that went through earlier doesn't help a session that was cut since, or an account that is
suspended or closed since. What a replay skips is the rest: pauses, quotas, terms, hourly rates,
and the state of its target where the table says so.

| Route | Replay of | Checked again | Skipped | Answer |
|---|---|---|---|---|
| `POST /me/registration` | The signed-in identity (no key) | Every caller check, after the admission lock: session age and cut-off, retired issuer or identity, disabled, closed, suspended | Registration pause and switch, terms, hourly rate | `200 {principal_id, handle}`, `locale` ignored |
| `POST /investigations` | Caller and key | Caller | Pauses, quota, lock | `202` with the first `receipt_id`, `investigation_id` and `created`. A join whose investigation was hidden since gets `409 Idempotency key payload conflict` |
| `POST /investigations/{id}/contributions` | Caller, investigation and key | Caller. Investigation visible (`404`) and not locked (`409`) | Pause, quota, source profile, evidence request state | `202`, the first answer |
| `POST /investigations/{id}/corrections` | Caller, investigation and key | Caller. Investigation visible and not locked (an administrator's withdrawal passes the lock) | Pause, quota, stale checks | The first correction, in its current shape |
| `POST /investigations/{id}/comments` | Caller, investigation and key | Caller. Investigation visible and not locked | Pause, quota | `201`, the comment |
| `POST /moderation-requests` | Caller and key | Caller only. The target is **not** checked again | Target checks, quota | `201 {request_id, state: "open"}`, see below |

Only the same key from the same citizen is a replay. Another citizen sending the same key makes
a new request, checked from scratch.

**The replay answer of a moderation request.** It always says `"state": "open"`, even when the
request was resolved in between: it's the state when the request was filed. The current state
(`actioned`, `dismissed`, `upheld`, `overturned`) is in `GET /me/moderation-requests`, which is
the one source for it, and in `GET /me/activity`. The web app shows the state from there and
never from the `POST` answer. Because the target isn't checked again, a replay also stays `201`
with the first `request_id` after the action it disputes was restored, unlocked or superseded.

Amendment 16 makes it the rule for good: the replay answer is the original submission response
and never changes to the current state, so `"open"` in #100's schema stays right. It's policy
accepted: Anas's product approval (#98, 7228477657) and A's independent security acceptance at
`41bd8aa` (#103, 7229104440). It's integrated at `f772358`. Changing it later would come back
through #98.

## Not found

`404 {"detail": "Resource not found"}` means unknown, hidden, not yours, or not usable by you
any more, and the web app can't tell which. The refusals are the same status, the same body and
the same headers apart from `Date` (checked on #103 and #104). Before answering it:

- nothing is written and no quota is counted;
- the caller has already passed the caller checks, so a suspended account gets
  `403 Account suspended`, not a 404;
- on `/admin/...` the permission and the recent sign-in come first, so someone without the
  permission learns nothing about IDs or control keys;
- a `404` about a target comes before any `422` about the same target. A hidden withdrawal event
  is `404`, never `422 Withdrawal corrections cannot be disputed`, so it doesn't show its kind
  ([withdrawal events](#withdrawal-events)).

Where it applies:

- a hidden investigation, on every route under it ([the list](citizen-platform.md#moderation)),
  on `/public-requests/{ref}` and on `PUT /me/follows/{id}`;
- a hidden correction or comment, read alone or targeted by a flag or a dispute. A comment on a
  hidden correction is `404`, superseding one too, and so is withdrawing one, except for an
  administrator;
- someone else's receipt;
- a flag or dispute target that doesn't exist or is hidden, a contribution under a hidden
  investigation, and a moderation action the caller can't dispute
  ([who can](#flags-and-disputes));
- unknown IDs and control keys on the admin routes.

## Handler changes (`apps/web/hosted/app/api/workspace/[...path]/route.ts`)

Four changes to today's handler, in the citizen build:

1. `/contributions` no longer requires the `Civiscope-Invitation` header and doesn't send one.
2. Export `PUT` and forward its body, like `POST`.
3. Allow the new paths in `workspacePath` (`lib/workspace-path.ts`): every route in this file.
4. Pass the `detail` of every 403, 404, 409, 422 and 429 listed under [Errors](#errors)
   through unchanged, with `Retry-After` on 429. Today the handler rewrites them (403 to "You
   do not have access to this action", 429 to "Submission limit reached"). Details not in the
   table keep today's generic message.

## What the browser does with Firebase directly

- Sign-up, sign-in (password or `signInWithPopup` with Google), `sendEmailVerification`,
  `sendPasswordResetEmail`, sign-out. While Firebase client sign-up is closed, a new account or
  a first Google sign-in fails with `ADMIN_ONLY_OPERATION` (`auth/admin-restricted-operation`)
  and the web app says registration is closed. Existing accounts sign in normally. With
  `HOSTED_PASSWORD_AUTH_ENABLED` off (the hackathon setting) the browser only uses
  `signInWithPopup` with Google and sign-out ([Registration](citizen-platform.md#registration)).
- Persistence, set before sign-in: `browserSessionPersistence` by default,
  `browserLocalPersistence` when "Keep me signed in on this device" is ticked. Never
  `inMemoryPersistence`.
- After verifying the e-mail: `user.reload()`, then `getIdToken(true)`, then
  `POST /me/registration`.
- On `403 Recent sign-in required`: `reauthenticateWithCredential` or
  `reauthenticateWithPopup`, then retry once.
- Never `linkWithCredential` or `linkWithPopup`. On
  `auth/account-exists-with-different-credential`, ask for the first sign-in method.
- The reset form always says "If an account exists for this address, we sent a link".
- `/account/action` handles `verifyEmail` (`applyActionCode`) and `resetPassword`
  (`verifyPasswordResetCode`, `confirmPasswordReset`), with `Referrer-Policy: no-referrer`, no
  third-party script, and `history.replaceState` to drop `oobCode`.
- At the venue, offer Google sign-in first: no verification mail to wait for.

## Account

### `POST /me/registration`

```json
{"terms_version": "2026-12-01", "locale": "fr"}
```

`201` for a new account, `200` for an identity already registered:

```json
{"principal_id": "...", "handle": "citizen-7k2m9qxa"}
```

- On `200` the existing account comes back as it is: `locale` is ignored, `terms_version` isn't
  checked, and the pause and the hourly rate don't apply. The caller is still checked like on
  any route: a session older than a cut gets `401 Valid sign-in required`
  (also with a refreshed token that keeps the old `auth_time`), a disabled or retired account
  `403 Participant access required`, a suspended one `403 Account suspended`, a closed one
  `403 Account closed`.
- On a new registration `terms_version` must be the current one (`409 Terms changed`) and
  `locale` is `fr` or `en` (`422`).
- `403 Registration is closed` when paused or switched off, `429 Admission limit reached` over
  the hourly rate, `403 Account closed` for a closed identity.

### `GET /me`

Works for active and suspended accounts.

```json
{
  "principal_id": "...",
  "handle": "citizen-7k2m9qxa",
  "locale": "fr",
  "account_type": "citizen",
  "admin_permissions": [],
  "status": "active",
  "restriction": null,
  "trust": "new",
  "access_mode": "read_write",
  "stage": "rehearsal",
  "controls": {"registration": true, "investigations": true, "contributions": true,
               "corrections": true, "comments": true},
  "limits": {
    "investigations": {"used": 0, "limit": 1, "resets_at": null},
    "contributions": {"used": 1, "limit": 3, "resets_at": "2026-12-03T10:12:00+00:00"},
    "corrections": {"used": 0, "limit": 2, "resets_at": null},
    "comments": {"used": 0, "limit": 10, "resets_at": null},
    "moderation_requests": {"used": 0, "limit": 5, "resets_at": null}
  },
  "collections": [{"collection_id": "...", "work": "synthetic"}]
}
```

- `locale`: `fr` or `en`, set at registration. `null` for an account the operator bound: the
  first administrators never register, so they have no citizen profile. The web app uses its
  default language then (agreed on #98, handled on #100).
- `account_type`: `administrator` when `admin_permissions` isn't empty, otherwise `citizen`.
- `admin_permissions`: any of `admin:accounts`, `admin:moderation`, `admin:investigations`,
  `admin:audit`, `admin:config`.
- `status`: `active` or `suspended` (`restricted` is **P1**). `restriction`:
  `{"kind": "suspended", "reason_code": "...", "ends_at": "..." | null}` or `null`.
- `trust`: `new` for the first 24 hours, then `standard`. It only changes `limits`.
- `controls`: `false` means paused by administrators. Hide or disable the action.
- `limits.*.resets_at`: when the oldest counted action leaves the 24-hour window, `null` when
  `used` is 0.
- `collections`: where the citizen can start investigations. Never hardcode collection IDs.

### Sessions and closing

| Route | Body | Answer |
|---|---|---|
| `POST /me/sessions/revoke` | | `204`. Every session signed in before now gets `401` afterwards, this one too. Allowed for suspended accounts |
| `POST /me/close` | `{"confirm": "close"}` | `204`. Needs a sign-in in the last 5 minutes |

Closing, in this order: reauthenticate, `POST /me/close`, then `user.delete()` right away, then
sign out. If `user.delete()` fails, show "Your Civiscope account is closed. To free your
address for a new account, contact us" (the operator deletes the Firebase user).

`POST /me/close` errors: `403 Recent sign-in required`, `403 Account suspended`,
`403 Account closure needs the operator` (operator-enrolled or administrator accounts).

Both routes check the caller again once they hold the account. A revoke or a
close that waited behind a session cut gets `401 Valid sign-in required`, behind a closure
`403 Account closed`, and a close behind a suspension `403 Account suspended`. Nothing changes
then. A revoke behind a suspension still goes through: a stolen session must stop. Close also
checks the 5 minutes again after the wait.

### Follows

| Route | Answer |
|---|---|
| `GET /me/follows` | `{"items": [{"investigation_id", "title", "created_at"}], "next_before"}`. Hidden investigations left out |
| `PUT /me/follows/{investigation_id}` | `204`, idempotent. `422 Follow limit reached` over 200. `404` if hidden or unknown |
| `DELETE /me/follows/{investigation_id}` | `204`, idempotent |

### Receipts (unchanged)

`GET /me/receipts` and `GET /receipts/{receipt_id}` keep their shapes
([hosted contract](hosted-backend-contract.md#shapes-that-differ-from-the-local-demo)), owner
only. `kind` is `report` or `contribution`. Receipts stay readable when the investigation is
hidden.

### `GET /me/activity`

The caller's own actions, newest first.

```json
{"items": [{"kind": "investigation | contribution | correction | comment | moderation_request",
            "id": "...", "investigation_id": "...", "title": "..." | null,
            "created_at": "...", "receipt_id": "..." | null, "state": "..." | null,
            "moderation_action_id": "..." | null}],
 "next_before": null}
```

`title` is `null` when the investigation is hidden. `state`: the receipt status for
investigations and contributions, `active` or `withdrawn` for corrections, `visible`,
`retracted` or `hidden` for comments, the request state for moderation requests.

`moderation_action_id` is the moderation action that holds this item's state now, so its owner
can dispute it. Otherwise `null`:

- an `investigation` item that is hidden: the newest action in (`hide`, `restore`), which is
  the hide;
- an `investigation` item that is locked and not hidden: the newest in (`lock`, `unlock`), the
  lock;
- a `correction` or `comment` item that is hidden itself: the newest in (`hide`, `restore`);
- anything else is `null`, including every `contribution` and an item that is only inside a
  hidden investigation.

"Newest" is by `(created_at, id)`, the order the dispute check uses, so `POST
/moderation-requests` accepts exactly these IDs from this caller until the state changes.
Nothing else of the action is shown: no administrator, reason code, note or `request_id`.

On an `investigation` item, `title` is `null` exactly when it is hidden. So with a non-null ID,
`title: null` means the ID is the hide, otherwise it's the lock. `state` doesn't tell (it's
the job status).

## Investigations

### `GET /investigations`

Query: `before`, `limit`, `following=true`, `open_requests=true`.

```json
{"items": [{
   "investigation_id": "...",
   "title": "Claims about blue sludge in a river",
   "collection_id": "...",
   "work": "synthetic",
   "created_at": "...",
   "created_by": {"handle": "citizen-7k2m9qxa"},
   "current_version": {"version_record_id": "...", "sequence": 3, "created_at": "..."},
   "open_requests": 2,
   "locked": false,
   "following": true
 }],
 "next_before": "..."}
```

Newest first, never ranked by number of contributions or comments. Hidden investigations are
left out. `current_version` is `null` until the first collection finishes.

### `POST /investigations`

```json
{"collection_id": "...", "submitted_url": "https://...",
 "title": "Claims about blue sludge in a river", "note": "optional, private",
 "idempotency_key": "..."}
```

`202`:

```json
{"receipt_id": "...", "investigation_id": "...", "created": true}
```

- `created: false`: the URL already has an investigation in that collection, the report joins
  it, the title is ignored, and it counts as a contribution, not an investigation.
- `title`: 8 to 160 characters, plain text. `note`: up to 2,000 characters, owner only.
- `422 URL is outside the collection's source profile`, `403 Paused by administrators`,
  `429 Admission limit reached`.

### Reading

Today's routes and shapes, for every active citizen, authors as handles:

| Route | Open-mode change |
|---|---|
| `GET /investigations/{id}` | Adds `title`, `created_by`, `locked`, `lock_action_id`, `following` |
| `GET /investigations/{id}/versions`, `/versions/{version_record_id}` | None |
| `GET /investigations/{id}/versions/{version_record_id}/artifacts/{artifact_version_id}` | None |
| `GET /investigations/{id}/evidence-requests`, `/versions/{version_record_id}/evidence-requests` | None |
| `GET /investigations/{id}/corrections`, `/corrections/{correction_id}` | [Correction shape](#corrections) |

A hidden or unknown investigation is `404 Resource not found` on all of these, same body.

`lock_action_id`: when `locked` is `true`, the lock that holds it (the newest action in
(`lock`, `unlock`)), otherwise `null`. Any active citizen can dispute that lock. It's on this
signed-in route only. If anonymous reading comes later, leave it out there.

### `POST /investigations/{id}/contributions`

No `Civiscope-Invitation` header.

```json
{"submitted_url": "https://...", "evidence_request_id": "erq_..." | null,
 "note": "optional, private", "idempotency_key": "..."}
```

`202 {"contribution_id", "investigation_id", "receipt_id", "accepted_revision"}`.
`409 Evidence request is not open`, `409 Investigation is locked`, `422 URL is outside the
collection's source profile`, `403 Paused by administrators`, `429 Admission limit reached`.

### Corrections

`POST /investigations/{id}/corrections` keeps today's body and answer (`202`). The body,
written out because the web app has to send all of it:

```json
{"action": "reject | withdraw | supersede",
 "target_version_record_id": "...", "relationship_id": "...",
 "prior_correction_id": null,
 "reason": "1 to 2,000 characters",
 "expected_machine_version_id": "...", "expected_revision": 4,
 "idempotency_key": "..."}
```

- `prior_correction_id` is `null` for `reject`, and required for `withdraw` and `supersede`.
- `expected_machine_version_id` and `expected_revision` say which state the caller read: the
  `machine_version_id` of the investigation's current version (in
  `GET /investigations/{id}/versions/{version_record_id}`) and the investigation's `revision`
  (in `GET /investigations/{id}`). If either moved on, `409 Stale investigation version`: read
  again, then submit again with a new key.
- A `reject` targets the current version, otherwise `409 Stale correction target`.

In open mode:

- `reject` only on a `machine_inferred` relationship: `422 Only machine suggestions can be
  rejected`.
- Not on a relationship your own inputs support: `403 Self-review is not permitted`.
  `403 Affected input attribution is unknown` if a contributor can't be resolved.
- `supersede` only on your own correction. `withdraw` on your own, or on any correction with
  `admin:moderation` and a sign-in in the last hour. Otherwise
  `403 Correction author or moderator required`.

Every correction read (list, single, and the `correction` in the `POST` answer) has this shape:

```json
{"correction_id": "...", "investigation_id": "...", "action": "reject",
 "target_version_record_id": "...", "relationship_id": "...", "prior_correction_id": null,
 "reason": "...", "author": {"handle": "citizen-7k2m9qxa"},
 "authority": "citizen", "disputed": false,
 "created_at": "...", "accepted_revision": 4, "active": true, "successor_id": null}
```

- `author` replaces `author_id`.
- `authority`: `citizen`, or `admin_upheld` once an administrator resolved a dispute on it as
  `upheld`. It stays `admin_upheld` after that, even if a later dispute is overturned and the
  correction withdrawn (`active` then says `false`).
- `disputed`: `true` while a dispute on this correction is open.
- Hidden corrections are left out of lists and are `404` alone. Superseding one is `404`, and
  so is withdrawing it, except for an administrator. Its effect on versions stays until an
  administrator withdraws it.

Display rules: label it a citizen correction ("kept after review" for `admin_upheld`), and show
the original relationship from `target_version_record_id`, the reason and the handle next to
it. Never "verified", "confirmed" or "false".

### Comments

`GET /investigations/{id}/comments?target_kind=&target_id=&before=&limit=`

`POST /investigations/{id}/comments`:

```json
{"target": {"kind": "version | relationship | evidence_request | correction",
            "version_record_id": "...", "id": "..."},
 "reply_to": null,
 "stance": "supports | disputes | context | question",
 "body": "plain text, 1 to 2,000 characters, at most 2 links",
 "idempotency_key": "..."}
```

`version_record_id` is required for `version`, `relationship` and `evidence_request` targets.
`id` is the relationship ID, evidence request ID or correction ID (empty for `version`).

`201`:

```json
{"comment_id": "...", "author": {"handle": "..."}, "target": {...}, "reply_to": null,
 "stance": "disputes", "body": "...", "created_at": "...", "state": "visible"}
```

`POST /comments/{comment_id}/retract`, author only: `204`. Someone else's comment gets
`403 Only the comment author can retract a comment`, a hidden one `404`, one on a locked
investigation `409 Investigation is locked`. A retracted comment stays in the list
with `state: "retracted"` and an empty `body`. Hidden comments are left out. A reply to a hidden
comment keeps its `reply_to` and the web app shows "hidden comment".

### Flags and disputes

`POST /moderation-requests`:

```json
{"kind": "flag | dispute",
 "target": {"kind": "investigation | contribution | correction | comment | moderation_action", "id": "..."},
 "reason_code": "spam | abuse | personal_data | misleading | wrong_correction | other",
 "note": "optional, up to 1,000 characters",
 "idempotency_key": "..."}
```

`201 {"request_id", "state": "open"}`. `note` is trimmed, 1 to 1,000 characters when sent. A
dispute targets a correction or a moderation action only (`422` otherwise). Flagging a
contribution is fine: the P0 action on it is hiding its investigation.

Who can flag or dispute what. Anything else is `404 Resource not found`:

| Target | Who | When |
|---|---|---|
| `investigation`, `contribution`, `correction`, `comment` | Any active citizen | The item and its investigation are visible |
| `moderation_action` that is a `hide` | The owner of the item it hides directly: the investigation's creator, the correction's author or the comment's author | The item is hidden and this hide is the newest action in (`hide`, `restore`) |
| `moderation_action` that is a `lock` | Any active citizen | The investigation is visible and locked, and this lock is the newest in (`lock`, `unlock`) |
| `moderation_action` that is a `restore` or an `unlock` | Nobody | |

- `flag` and `dispute` follow the same rules, so a flag can't reach an action a dispute can't.
- An investigation's hide never goes to people who only contributed or commented under it. An
  investigation without a creator (the fixture's cases) has a hide nobody can dispute.
- The IDs come from `moderation_action_id` in `GET /me/activity` and `lock_action_id` in
  `GET /investigations/{id}`. This route accepts exactly the IDs those show the same caller
  (#103 and #104 were checked against each other).
- The state can change between the page and the submit. A `404` then means "can't be disputed
  any more".
- After the admission lock and the caller's rows, the request reads the target's state row
  `FOR SHARE`, so a restore, unlock or new action in progress finishes first.
- [Replays](#replays) are answered before any of this.

#### Withdrawal events

**Amendment 16, policy accepted and integrated.** Product approval by Anas (#98, 7228477657)
and A's independent security acceptance of the production change at `41bd8aa` (#103,
7229104440). Then H's incremental acceptance of `41bd8aa..77fabf6` (#103, 7229690551), which
adds A's two tests for the quota order and the replay below (`a1dc8f8`). Merged with P3 at
`f772358`. Not released.

A withdrawal is a correction event with `action: "withdraw"`, written when the author or an
administrator withdraws a correction. It's final: overturning a dispute on it would have nothing
to undo, so the dispute is refused when it's filed.

| Request on a correction that is a withdrawal event | Answer |
|---|---|
| `dispute`, the correction and its investigation visible | `422 Withdrawal corrections cannot be disputed` |
| `flag`, the correction and its investigation visible | `201`, like any flag (abusive reason text, for example) |
| `flag` or `dispute`, the correction hidden, or its investigation hidden | `404 Resource not found` |
| `flag` or `dispute`, unknown correction ID | `404 Resource not found` |

- The order stays: caller checks, the [replay](#replays) lookup, then the target (`404`, then
  this `422`), then the quota. A `422` writes nothing and counts no quota.
- The `422` only tells the caller what they can already read: a correction's `action` is in the
  correction list. A hidden withdrawal answers `404` first, so its kind doesn't show.
- Disputing the correction that was withdrawn (a `reject` or `supersede`) doesn't change, and
  neither does the resolve route.
- A replay isn't checked again. No open database exists yet, so there is no older dispute on a
  withdrawal to replay. A checked it with a row written directly: the replay answers `201`
  `open`, and resolving it `overturned` writes nothing.

`GET /me/moderation-requests`, the caller's own requests, newest first, also in read-only mode:

```json
{"items": [{"request_id": "...", "kind": "flag | dispute",
            "target": {"kind": "...", "id": "..."}, "investigation_id": "..." | null,
            "reason_code": "...", "note": "..." | null,
            "state": "open | actioned | dismissed | upheld | overturned",
            "resolution_note": "..." | null, "resolved_at": "..." | null,
            "created_at": "..."}],
 "next_before": null}
```

This is where a request's current state is, not in the replay answer of the `POST`. It's the
authoritative one (amendment 16 makes that permanent).

## Admin

`/admin/...` routes need the listed permission, otherwise `403 Administrator access required`.
They need a recent sign-in: within 12 hours for reads, 1 hour for writes. No route returns an
e-mail address. No route gives or removes admin permissions: the operator does. None of them is
served in read-only mode.

| Route | Permission | Body and answer |
|---|---|---|
| `GET /admin/accounts?status=&handle=&before=` | `admin:accounts` | Account items ([shapes](#admin-shapes)) |
| `GET /admin/accounts/{principal_id}` | `admin:accounts` | The item plus restriction history and activity counts |
| `POST /admin/accounts/{principal_id}/restrictions` | `admin:accounts` | `{"kind": "suspended", "reason_code", "note", "ends_at": null}` -> `201 {"restriction_id"}` |
| `POST /admin/restrictions/{restriction_id}/lift` | `admin:accounts` | `{"note"}` -> `204` |
| `POST /admin/accounts/{principal_id}/sessions/revoke` | `admin:accounts` | `204` |
| `GET /admin/moderation-requests?state=open&kind=&before=` | `admin:moderation` | Request, reporter handle, resolution, target summary |
| `POST /admin/moderation-requests/{request_id}/resolve` | `admin:moderation` | `{"outcome": "actioned" \| "dismissed" \| "upheld" \| "overturned", "note"}` -> `204` |
| `POST /admin/moderation-actions` | `admin:moderation`, lock and unlock: `admin:investigations` | `{"target": {"kind": "investigation" \| "correction" \| "comment", "id"}, "action": "hide" \| "restore" \| "lock" \| "unlock", "reason_code", "note", "request_id": null}` -> `201 {"action_id"}` |
| `GET /admin/moderation-actions?target_kind=&target_id=&before=` | `admin:moderation` | Action history with target summaries |
| `POST /investigations/{id}/corrections` with `withdraw` | `admin:moderation` | Today's body, any correction |
| `GET /admin/audit?actor=&action=&investigation_id=&before=` | `admin:audit` | Audit rows, actors as handles or `operator`. `actor` filters on `operator`, a handle or a principal ID |
| `GET /admin/controls` | `admin:config` | `{"registration": true, "investigations": true, "contributions": true, "corrections": true, "comments": true}` |
| `PUT /admin/controls/{key}` | `admin:config` | `{"enabled": false}` -> `204` |

- Restrictions, lifts and session cuts on an account that holds an admin grant:
  `403 Administrator accounts are managed by the operator`.
- P0 restrictions are `suspended` only. `restricted` is **P1** (`422` in P0).
- `lock` and `unlock` target investigations only. Hiding a `contribution` is **P1** (`422` in
  P0).
- Resolve: `actioned` and `dismissed` for flags; `upheld`, `overturned` and `dismissed` for
  disputes, otherwise `422`. A request is resolved once: two moderators resolving it at the same
  time get one `204` and one `409 Moderation request is already resolved`.
- `overturned` on a correction dispute follows the correction's replacement chain to its head.
  While the head is active (a `reject` or a `supersede`): `409 Correction is still active`. The
  administrator withdraws the head first, through the corrections route, then resolves. The
  resolve never writes a correction itself.
- `overturned` on a moderation action dispute locks the target's state row, then looks at the
  newest action on that target in the same dimension (`hide`/`restore` or `lock`/`unlock`):
  - it's the disputed action: the reversing action is written with the resolution. Reversing a
    `lock` or an `unlock` also needs `admin:investigations`, only in that case;
  - a later action already reversed it: `204`, the resolution is recorded, no action written;
  - a later action applied the same effect again: `409 Moderation action was superseded`.
    Nothing is written and the request stays open for `upheld` or `dismissed`. The action to
    dispute is then the later one.
- `POST /admin/moderation-actions` with a `request_id`: the request must be about the same
  target, or be a flag on a contribution when the action hides that contribution's
  investigation. Otherwise `422 Moderation request does not match target`.
- Lifting a restriction that is already lifted: `409 Restriction is already lifted`.
- `PUT /admin/controls/{key}`: the permission check comes before the key, an unknown key is
  `404`.
- `/admin/audit` names a principal actor by handle. A principal without a handle makes the page
  `503 Stored account failed validation`, it's never shown as `operator`. In an open database
  every principal gets a handle (registration, and the operator's `bind`), so this only catches
  a broken database.
- Quota values aren't editable in P0. Archiving is later.

Known limitations, accepted on #103 as not blocking:

- `POST /admin/moderation-actions` accepts a `request_id` that is already resolved.
- An action that changes nothing (hiding something already hidden) is accepted and audited.
  With the overturn rule above, a dispute on the first of two hides answers "superseded", and
  the hide to dispute is the second one.
- A dispute on a withdrawal event can be resolved `overturned`, and nothing changes. Amendment
  16 refuses those disputes when they're filed ([withdrawal events](#withdrawal-events)) and
  leaves the resolve route as it is, so only a dispute filed before it gets there. None exists,
  since no open database does.

### Admin shapes

Accepted on #103 (P3's models, recorded on #98), and #100 parses them since `8789896`. Lists
answer `{"items": [...], "next_before": "..." | null}`, newest first.

```text
GET /admin/accounts
  items[]: {principal_id, handle, account_type, enrollment, status, created_at, open_requests}
  account_type: citizen | administrator      enrollment: operator | self_service
  status: active | suspended | closed | disabled  (GET /me stays active | suspended)
  query: status, handle, before, limit

GET /admin/accounts/{principal_id}
  the item above, plus
  restrictions[]: {restriction_id, kind, reason_code, note, ends_at, actor: {handle},
                   created_at, lifted_at, lifted_by: {handle} | null}
  activity_counts: {investigations, contributions, corrections, comments, moderation_requests}

GET /admin/moderation-requests
  items[]: {request_id, kind, target: {kind, id}, investigation_id, reason_code, note,
            reporter: {handle}, state,
            resolution: {outcome, note, resolved_by: {handle}, resolved_at} | null,
            target_summary, created_at}
  query: state = open (default) | resolved | actioned | dismissed | upheld | overturned | all,
         kind, before, limit

GET /admin/moderation-actions
  items[]: {action_id, target: {kind, id}, investigation_id, action, reason_code, note,
            actor: {handle}, request_id, created_at, target_summary}
  query: target_kind, target_id, before, limit

GET /admin/audit
  items[]: {event_id, occurred_at, actor: "operator" | {handle}, action, investigation_id,
            object_id, detail}

GET /admin/controls
  {registration, investigations, contributions, corrections, comments}, booleans

target_summary: {title, excerpt, author: {handle} | null, hidden, locked}
  always all five fields
```

The admin `note` on a restriction, a lift, a resolution and a moderation action is required,
trimmed, 1 to 1,000 characters. `reason_code` on restrictions and actions is up to 40
characters.

## Errors

New `detail` values, plus the existing ones this contract reuses. The handler passes these
through unchanged.

| Status | `detail` | Web app |
|---|---|---|
| 401 | `Valid sign-in required` | Sign in again (also after the maximum session age or a session cut) |
| 403 | `Email verification required` | "Check your mail", resend, then reload and refresh the token |
| 403 | `Registration required` | Registration step |
| 403 | `Registration is closed` | Registration paused |
| 403 | `Sign-in methods need review` | Contact form. Never link or unlink automatically |
| 403 | `Participant access required` | Sign out, contact form (disabled account, or retired identity) |
| 403 | `Account suspended` | Show the restriction from `GET /me` |
| 403 | `Account closed` | Sign out, explain the account is closed |
| 403 | `Account closure needs the operator` | Contact form |
| 403 | `Recent sign-in required` | Reauthenticate, retry once |
| 403 | `Administrator access required` | Hide admin pages |
| 403 | `Administrator accounts are managed by the operator` | Disable the action for that account |
| 403 | `Paused by administrators` | Hide the action, `controls` in `GET /me` says which |
| 403 | `Self-review is not permitted` | Explain: your own evidence supports it |
| 403 | `Affected input attribution is unknown` | Try later or flag it |
| 403 | `Correction author or moderator required` | Hide the action |
| 403 | `Only the comment author can retract a comment` | Hide the action |
| 403 | `Hosted access is read-only` | Read-only banner (incident mode) |
| 404 | `Resource not found` | Unknown, hidden, not yours or no longer usable, one message ([Not found](#not-found)). On a dispute: "can't be disputed any more" |
| 409 | `Terms changed` | Show the current terms again |
| 409 | `Investigation is locked` | Read only |
| 409 | `Evidence request is not open` | Reload the requests |
| 409 | `Correction is still active` | Withdraw first, then resolve |
| 409 | `Moderation action was superseded` | Reload: a later action holds the state, resolve this one `upheld` or `dismissed` |
| 409 | `Moderation request is already resolved` | Reload the queue |
| 409 | `Restriction is already lifted` | Reload the account |
| 409 | `Idempotency key payload conflict`, `Stale investigation version`, `Stale correction target`, `Relationship already rejected` | Today's meaning |
| 422 | `Only machine suggestions can be rejected` | Hide reject on observed relationships |
| 422 | `URL is outside the collection's source profile` | Show it |
| 422 | `Moderation request does not match target` | Show it (admin) |
| 422 | `Withdrawal corrections cannot be disputed` | Amendment 16 (integrated at `f772358`). Don't offer a dispute on a withdrawal. If it comes back anyway, show it and offer a flag |
| 422 | `Follow limit reached`, validation details | Show it |
| 429 | `Admission limit reached`, with `Retry-After` | Show the time, `limits` in `GET /me` |
| 503 | `Workspace temporarily unavailable` | Today's meaning. The handler also shows it for the API's `503 Stored account failed validation` |

## Frontend compatibility

What the web app has to do for the rules above, and what the integrated frontend does. #100 is
squash-merged into `feat/citizen-platform` at `1ff1c45`, the tree of `358a3c6` that I accepted
(6098342155, CI green in 46152042771). The commits in the last column are where each change came
in on the #100 branch.

| Rule | Web app | Integrated frontend (`1ff1c45`) |
|---|---|---|
| `GET /me` `locale: null` for operator-bound accounts | Use the default language | Done (`8789896`) |
| [Admin shapes](#admin-shapes) | Parse them as they are | Done (`8789896`) |
| Error details | Pass every detail of [Errors](#errors) through | Done. `Withdrawal corrections cannot be disputed` added in `93ccffc`, with a message that points to a flag |
| Discovery IDs | Offer a dispute on a moderation action only for a non-null `moderation_action_id` or `lock_action_id`. A `404` on submit means "can't be disputed any more" | Done |
| Hide or lock on an `investigation` activity item | `title: null` means the hide, otherwise the lock | Done in `4cb3916` (it used `state === "locked"` before, which labelled a lock as a hide) |
| State of a moderation request | From `GET /me/moderation-requests`, never the replay answer. The `POST` answer stays `"open"` for good (amendment 16) | Done in `4cb3916`: the list has its own schema, and the `POST` answer is parsed as `state: "open"`. `93ccffc` adds a client test: a replay answers `open` while the list says `dismissed` |
| Flags and disputes on corrections | Flag any visible correction. Dispute any but a withdrawal event (`action: "withdraw"`) | Done in `93ccffc`: each correction card has a flag button, and a dispute button unless it's a withdrawal (`correctionModerationOptions`). `4ad7cf4` labels the action (Rejection, Withdrawal, Replacement) |
| `404` on a correction flag or dispute | On a dispute, "can't be disputed any more" ([Errors](#errors)). Reloading the corrections is better, not required | Done in `4ad7cf4`: `submitCorrectionModerationRequest` turns a `404` into "no longer available to dispute" (or "to flag"), with nothing about why. The form closes and the investigation reloads, also after a successful submit, so `Disputed` shows. CI covers both: the client test for the helper, the citizen browser test for the form and the reloads |
| Correction preconditions | Send `expected_machine_version_id` and `expected_revision` ([Corrections](#corrections)). `409 Stale investigation version` means read again | Done. The typed `submitCorrection` requires both. The citizen dashboard and the dossier view send the current version's `machine_version_id` and the investigation's `revision`. An administrator's withdrawal reads the investigation and its current version first and sends both. The hosted workspace's form for machine suggestions sends both too (code from main) |
| Current state after a change elsewhere | `GET /me/moderation-requests` and `GET /me/activity` are the current state | `99b9885` reloads them, and `GET /investigations`, when switching to Activity & follows or Explore. The citizen browser test in CI covers the tab switch |
| `target_summary.hidden` and `.locked` | Always sent | Default to `false` when missing. A required field would fail loudly instead (A's note, not blocking) |
| Session cut while an action waits | `401` means sign in again, like any other `401` | Nothing new |

### What the frontend tests cover

Two kinds of tests, kept apart: permanent gates that CI runs on every PR, and local-only checks
that need the Firebase Auth emulator, the real API or a running demo stack. A local-only result
says what was seen on that run, nothing more.

- **CI gates** (`.github/workflows/ci.yml`, job "Frontend lint, types and build"):
  - `pnpm test` (23) and `pnpm test:hosted` (38). `citizen-contract.test.ts` checks the client
    against this contract: schemas, the error passthrough, the moderation helpers;
  - lint, types, the main and hosted builds and the isolated-build check;
  - `pnpm test:hosted:citizen-browser` (`citizen-dashboard-browser.mjs`): Chromium against
    `next start hosted` with stubbed sign-in and API answers. It fails on each of four
    dashboard bugs put in by hand: no investigation reload after a `404`, none after a
    successful submit, the form left open after a `404`, and no list reload on a tab switch.
    For the form, it holds the reload back and checks while the card is still there, so
    removing the card can't hide it. It also checks the correction labels and the lock dispute
    form after a stale `404`;
  - `pnpm test:hosted:admin-browser` (`admin-dashboard-browser.mjs`), same setup: permission
    gating, suspension and lifting, lock and unlock, hide and restore, the active-correction
    dispute path (withdrawal with a fresh `revision` and `machine_version_id`, then
    `overturned`), and the retry after `403 Recent sign-in required`;
  - the synthetic build (`HOSTED_READER_BUILD_PROFILE=synthetic`), its isolated-build check
    and `citizen-csp-origin.mjs`: CSP, Host, Origin, COOP, Referrer-Policy and token checks,
    and the default reader answering `404` on every citizen route;
  - `make smoke`, in its own job.
- **Local only, not in CI:**
  - `pnpm test:hosted:browser`, `citizen-emulator-browser.mjs` (the Firebase Auth emulator,
    with a stubbed API) and `unified-browser.mjs`;
  - the live acceptance harness in `hosted/tests/live-integration/` (README there). It needs
    Docker, `uv` and the Firebase tools. F ran the citizen and administrator flows with it in
    Chromium against the real API at `f772358`, a disposable PostgreSQL 17 with `0011` and the
    Firebase Auth emulator (#100, 7230472865): registration, the admin refusal, corrections,
    the withdrawal `422`, flags, the moderation queue, the replay answer against `GET`, both
    stale `404`s, and a hide dispute found through `GET /me/activity`. That run was at
    `99b9885`, before the merge;
  - the harness replaces the backend's sign-in checks with an emulator bridge: the Firebase
    token is decoded without checking its signature, and any workload token is accepted. So it
    tests what's behind sign-in against the real API, database and grants. The rules on the
    claims are in the backend suite, which stubs firebase-admin too. The signature checks
    themselves need the live project ([not verified yet](citizen-platform.md#not-verified-yet));
  - `pnpm test:citizen-demo`, the invited demo walkthrough
    ([citizen update demo](../project/citizen-update-demo.md)).

## P1 routes, not in the first build

| Route | Note |
|---|---|
| `GET /me/profile`, `PUT /me/profile` | Locale editing. P0 sets `locale` at registration and returns it in `GET /me` |
| `GET /me/notifications`, `POST /me/notifications/seen` | Computed in-app notifications. P0 has `/me/activity`, `/me/receipts`, `/me/follows` |
| `restricted` in restrictions and `status` | Read-only accounts |
| Quota values in `/admin/controls` | P0 has pauses only |
| `contribution` as a hide target | Needs reassembly support |

Later: e-mail notifications, archiving, anonymous access to any of these routes, display names,
provider linking in settings, two-person admin grants.
