# Citizen platform API contract

Proposed, 26 November 2026, for the frontend (F) and independent review. Not implemented. The
architecture and the reasons behind each rule are in [citizen-platform.md](citizen-platform.md).
Routes marked **later** are not part of the hackathon MVP. Everything else is MVP.

## Conventions

- The browser calls only the same-origin handler, `/api/workspace/<route>`, with
  `Authorization: Bearer <Firebase ID token>`. The handler adds the workload token and forwards
  to the private API, as today. Writes need the exact `Origin` (#96).
- JSON in and out. Every answer has `Cache-Control: no-store`. Errors are `{"detail": "..."}`.
- Lists take `before` (an opaque cursor from the previous page) and `limit` (1 to 50, default
  20), and answer `{"items": [...], "next_before": "..." | null}`, newest first.
- Creates take a client-chosen `idempotency_key` (`^[A-Za-z0-9_-]{8,128}$`). The same key with the
  same body returns the first answer. The same key with another body is `409`.
- Other people appear only as `{"handle": "citizen-7k2m9qxa"}`. No principal ID, e-mail or name
  of anyone else ever appears in an answer.
- Times are RFC 3339 with an offset. IDs are UUIDs unless shown otherwise.
- The handler needs `PUT` next to `GET`, `POST` and `DELETE`, these paths in `workspacePath`, and
  the [details below](#errors) passed through as they are.

## What the browser does with Firebase directly

No API involved:

- Sign-up (`createUserWithEmailAndPassword`), sign-in (password or `signInWithPopup` with
  Google), `sendEmailVerification`, `sendPasswordResetEmail`, sign-out.
- Persistence: `browserSessionPersistence` by default (survives reload, ends with the tab),
  `browserLocalPersistence` when "Keep me signed in on this device" is ticked. Set it before
  sign-in. Never `inMemoryPersistence` for the platform.
- After the citizen verifies their e-mail: `user.reload()` then `getIdToken(true)`.
- Before `POST /me/close` and when an admin route answers `Recent sign-in required`:
  `reauthenticateWithCredential` or `reauthenticateWithPopup`.
- After a successful close: `user.delete()`, then sign-out.
- Never call `linkWithCredential` or `linkWithPopup`. On
  `auth/account-exists-with-different-credential`, ask the citizen to use the method they signed
  up with.
- The password reset form always says "If an account exists for this address, we sent a link".
- `/account/action` handles `mode=verifyEmail` (`applyActionCode`) and `mode=resetPassword`
  (`verifyPasswordResetCode`, `confirmPasswordReset`). `Referrer-Policy: no-referrer`, no
  third-party script, and `history.replaceState` to drop `oobCode` once used.

## Account

### `POST /me/registration`

```json
{"terms_version": "2026-12-01", "locale": "fr"}
```

`201` new account, `200` already registered (same body):

```json
{"principal_id": "...", "handle": "citizen-7k2m9qxa"}
```

`terms_version` must be the current one, otherwise `409 Terms changed`. `locale` is `fr` or
`en`.

### `GET /me`

```json
{
  "principal_id": "...",
  "handle": "citizen-7k2m9qxa",
  "account_type": "citizen",
  "admin_permissions": [],
  "status": "active",
  "restriction": null,
  "trust": "new",
  "access_mode": "read_write",
  "stage": "rehearsal",
  "work": "synthetic",
  "controls": {"registration": true, "investigations": true, "contributions": true,
               "corrections": true, "comments": true},
  "limits": {
    "investigations": {"used": 0, "limit": 1, "resets_at": "..."},
    "contributions": {"used": 0, "limit": 3, "resets_at": "..."},
    "corrections": {"used": 0, "limit": 2, "resets_at": "..."},
    "comments": {"used": 0, "limit": 10, "resets_at": "..."},
    "moderation_requests": {"used": 0, "limit": 5, "resets_at": "..."}
  },
  "collections": [{"collection_id": "rehearsal-fixture", "work": "synthetic"}]
}
```

- `account_type`: `citizen` or `administrator` (at least one admin permission).
- `admin_permissions`: any of `admin:accounts`, `admin:moderation`, `admin:investigations`,
  `admin:audit`, `admin:config`.
- `status`: `active`, `restricted` or `suspended`. `restriction`:
  `{"kind": "restricted" | "suspended", "reason_code": "...", "ends_at": "..." | null}`.
  A suspended account gets this answer and `403 Account suspended` everywhere else.
- `trust`: `new` for the first 24 hours, then `standard`. Only changes the limits.
- `controls`: `false` means administrators paused it. Hide or disable the action.
- `collections`: where the citizen can start investigations.

### Profile, sessions, closing

| Route | Body | Answer |
|---|---|---|
| `GET /me/profile` | | `{"handle", "locale", "terms_version", "notifications_seen_at"}` |
| `PUT /me/profile` | `{"locale": "fr" \| "en"}` | The profile |
| `POST /me/sessions/revoke` | | `204`. Every session signed in before now gets `401` afterwards, this one too |
| `POST /me/close` | `{"confirm": "close"}` | `204`. Needs a sign-in in the last 10 minutes |

### Follows

| Route | Answer |
|---|---|
| `GET /me/follows` | `{"items": [{"investigation_id", "title", "created_at"}], "next_before"}` |
| `PUT /me/follows/{investigation_id}` | `204`, idempotent. `422 Follow limit reached` over 200 |
| `DELETE /me/follows/{investigation_id}` | `204`, idempotent |

### Receipts (unchanged)

`GET /me/receipts` and `GET /receipts/{receipt_id}` keep their current shapes
([hosted contract](hosted-backend-contract.md#shapes-that-differ-from-the-local-demo)), owner
only. `kind` is `report` or `contribution` (open contributions are `contribution` too).

### Activity and notifications

`GET /me/activity`: the citizen's own actions.

```json
{"items": [{"kind": "investigation | contribution | correction | comment | moderation_request",
            "id": "...", "investigation_id": "...", "title": "...", "created_at": "...",
            "receipt_id": "..." | null, "state": "..." | null}],
 "next_before": null}
```

`GET /me/notifications`: computed from stored events, newest first.

```json
{"items": [{"kind": "receipt_finished | version_published | request_opened | request_resolved | reply | correction_on_your_input | dispute_resolved | content_moderated | account",
            "investigation_id": "..." | null, "object_id": "..." | null,
            "created_at": "...", "unread": true}],
 "next_before": null}
```

`POST /me/notifications/seen` with `{"up_to": "<created_at>"}` answers `204`.

In-app only. E-mail notifications are **later**.

## Investigations

### `GET /investigations`

Query: `before`, `limit`, `following=true`, `open_requests=true`.

```json
{"items": [{
   "investigation_id": "...",
   "title": "Claims about blue sludge in a river",
   "collection_id": "rehearsal-fixture",
   "work": "synthetic",
   "created_at": "...",
   "created_by": {"handle": "citizen-7k2m9qxa"},
   "current_version": {"version_record_id": "...", "sequence": 3, "created_at": "..."} ,
   "open_requests": 2,
   "locked": false,
   "following": true
 }],
 "next_before": "..."}
```

Sorted by creation time, newest first. Never by number of contributions or comments. Hidden
investigations are left out.

### `POST /investigations`

```json
{"collection_id": "rehearsal-fixture", "submitted_url": "https://...",
 "title": "Claims about blue sludge in a river", "note": "optional, private",
 "idempotency_key": "..."}
```

`202`:

```json
{"receipt_id": "...", "investigation_id": "...", "created": true}
```

`created` is `false` when the URL already has an investigation in that collection: the report
joins it, and the title sent is ignored. `title`: 8 to 160 characters, plain text. `note`: up to
2,000 characters, private (owner and moderators only). `422` for a URL outside the collection's
sources.

### Reading

Same routes and shapes as today, readable by every active citizen in open mode, with authors as
handles:

| Route |
|---|
| `GET /investigations/{id}`, adds `title`, `created_by`, `locked`, `following` |
| `GET /investigations/{id}/versions`, `/versions/{version_record_id}` |
| `GET /investigations/{id}/versions/{version_record_id}/artifacts/{artifact_version_id}` |
| `GET /investigations/{id}/evidence-requests`, `/versions/{version_record_id}/evidence-requests` |
| `GET /investigations/{id}/corrections`, `/corrections/{correction_id}`: `author_id` is replaced by `author: {"handle"}` |

A hidden or unknown investigation is `404 Resource not found`, same body.

### `POST /investigations/{id}/contributions`

No `Civiscope-Invitation` header in open mode.

```json
{"submitted_url": "https://...", "evidence_request_id": "erq_..." | null,
 "note": "optional, private", "idempotency_key": "..."}
```

`202 {"contribution_id", "investigation_id", "receipt_id", "accepted_revision"}`. `409 Evidence
request is not open` if the request isn't open in the current version. `409 Investigation is
locked`.

### `POST /investigations/{id}/corrections`

Today's body and answer. Open mode rules: `reject` only on a `machine_inferred` relationship
(`422` otherwise), not on a relationship your own inputs support (`403 Operation permission
required`). `withdraw` and `supersede` only on your own correction (administrators: any).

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

`201`:

```json
{"comment_id": "...", "author": {"handle": "..."}, "target": {...}, "reply_to": null,
 "stance": "disputes", "body": "...", "created_at": "...", "state": "visible"}
```

`POST /comments/{comment_id}/retract` (author only): `204`. The comment stays in the database
and shows as retracted. `state` is `visible`, `retracted` or `hidden` (hidden ones are left out
for citizens).

### Flags and disputes

`POST /moderation-requests`:

```json
{"kind": "flag | dispute",
 "target": {"kind": "investigation | contribution | correction | comment | moderation_action", "id": "..."},
 "reason_code": "spam | abuse | personal_data | misleading | wrong_correction | other",
 "note": "optional, up to 1,000 characters"}
```

`201 {"request_id", "state": "open"}`. A dispute targets a correction or a moderation action.

`GET /me/moderation-requests`: the citizen's own requests with `state` (`open`, `actioned`,
`dismissed`, `upheld`, `overturned`) and the resolution note.

## Admin

All `/admin/...` routes need the listed permission and a sign-in in the last 12 hours (account
actions: 10 minutes). Without the permission: `403 Administrator access required`. No route
here returns an e-mail address. There is no route to give or remove admin permissions: the
infrastructure operator does that.

| Route | Permission | Body / answer |
|---|---|---|
| `GET /admin/accounts?status=&handle=&before=` | `admin:accounts` | `{"principal_id", "handle", "account_type", "enrollment", "status", "created_at", "open_requests"}` |
| `GET /admin/accounts/{principal_id}` | `admin:accounts` | Above plus restriction history and activity counts |
| `POST /admin/accounts/{principal_id}/restrictions` | `admin:accounts` | `{"kind": "suspended" \| "restricted", "reason_code", "note", "ends_at": null}` -> `201 {"restriction_id"}` |
| `POST /admin/restrictions/{restriction_id}/lift` | `admin:accounts` | `{"note"}` -> `204` |
| `POST /admin/accounts/{principal_id}/sessions/revoke` | `admin:accounts` | `204` |
| `GET /admin/moderation-requests?state=open&kind=&before=` | `admin:moderation` | Request, target summary, reporter handle |
| `POST /admin/moderation-requests/{request_id}/resolve` | `admin:moderation` | `{"outcome": "actioned" \| "dismissed" \| "upheld" \| "overturned", "note"}` -> `204` |
| `POST /admin/moderation-actions` | `admin:moderation` (lock: `admin:investigations`) | `{"target": {"kind", "id"}, "action": "hide" \| "restore" \| "lock" \| "unlock", "reason_code", "note"}` -> `201 {"action_id"}` |
| `POST /investigations/{id}/corrections` with `withdraw` | `admin:moderation` | Today's body, any correction |
| `GET /admin/audit?actor=&action=&investigation_id=&before=` | `admin:audit` | Audit rows, actors as handles or `operator` |
| `GET /admin/controls` | `admin:config` | `{"registration": true, ..., "limits": {...}, "ceilings": {...}}` |
| `PUT /admin/controls/{key}` | `admin:config` | `{"value": ...}`. Limits can't go above `ceilings` (`422`) |

Archiving investigations is **later**.

## Errors

New `detail` values, on top of the current ones. The handler passes them through unchanged.

| Status | `detail` | Web app |
|---|---|---|
| 401 | `Valid sign-in required` | Sign in again (also after the maximum session age) |
| 403 | `Email verification required` | "Check your mail", resend, then reload and refresh the token |
| 403 | `Registration required` | Registration step |
| 403 | `Registration is closed` | Paused by administrators |
| 403 | `Registration refused` | This address can't register. Contact form |
| 403 | `Sign-in methods need review` | Contact form. Never link or unlink automatically |
| 403 | `Account suspended` | Show the restriction from `GET /me` |
| 403 | `Account restricted` | Writes only. Show the restriction |
| 403 | `Recent sign-in required` | Reauthenticate, then retry |
| 403 | `Administrator access required` | Hide admin pages |
| 403 | `Paused by administrators` | Hide the action, `controls` in `GET /me` says which |
| 403 | `Operation permission required` | Not allowed for this item (own inputs, someone else's correction) |
| 404 | `Resource not found` | Unknown, hidden or not yours, one message |
| 409 | `Account already exists for this e-mail` | Registration only: sign in with the first account |
| 409 | `Terms changed` | Show the current terms again |
| 409 | `Investigation is locked` | Read only |
| 409 | `Evidence request is not open` | Reload the requests |
| 409 | `Idempotency key payload conflict`, `Stale investigation version` | Today's meaning |
| 422 | `Follow limit reached`, validation details | Show it |
| 429 | `Limit reached`, with `Retry-After` | Show the time; `limits` in `GET /me` |
| 503 | `Workspace temporarily unavailable` | Today's meaning |

## MVP or later, per route

Everything above is MVP except: e-mail notifications, archiving, anonymous access to any of these
routes, chosen display names, linking providers in settings, two-person admin grants. The
`restricted` account kind is P1: the shape is final, the first build may only offer `suspended`.
