# Open Citizen Participation — Backend & Proxy Contract

## Visibility model (Firestore live plane)

Every investigation keeps `"visibility": "private"` by default. Existing private jobs without a `visibility` field stay private.

| Visibility | Anonymous `GET` | Citizen `POST /contribute` | Owner `POST /access` & `/visibility` | Listed in `/public/investigations` |
| --- | --- | --- | --- | --- |
| `private` | `404 unknown_job` | Owner or granted contributor | Owner only | Never |
| `public_read` | `200` (sanitized) | `403 contributions_closed` for non-members | Owner only | Yes (once V1 exists) |
| `public_open` | `200` (sanitized) | Any signed-in citizen (`202`, no owner grant) | Owner only | Yes (once V1 exists) |

## Endpoints (through `/api/live/...` → gateway `/v1/demo/...`)

- `GET /v1/demo/public/investigations[?open_only=true]` *(anonymous allowed)*
  - Returns `{"investigations": [...]}` sorted by `updated_at` desc.
  - Each item: `id`, `visibility`, `title`, `question`, `seed_url`, `publisher`, `status`, `latest_version`, `open_request_count`, `claim_request_count`, `stored_articles`, `updated_at`, `published_at`.
  - Never exposes `owner`, `contributors`, or private jobs.
- `GET /v1/demo/jobs/{id}`, `/result`, `/versions`, `/versions/{ref}` *(anonymous allowed for `public_read` / `public_open`; `404` for `private`)*
  - Summary adds `visibility`, `can_contribute`, `can_manage_visibility`, and `directory`.
  - Version entries expose per-investigation pseudonymous `contributed_by` (`"owner"` or `"contributor_<12hex>"`, unlinkable across investigations) and `created_at`. Internal fields (`owner`, `contributors`, `nonce`, `operation`, `execution`, `object`) are never exposed to anonymous callers.
- `POST /v1/demo/jobs` *(authenticated)*
  - Accepts optional `visibility` (`private` default), `title` (<= 160 chars), `question` (<= 280 chars).
- `POST /v1/demo/jobs/{id}/visibility` *(owner only; `403 owner_required`, `409 job_not_ready` before V1)*
  - Body: `{"visibility": "private" | "public_read" | "public_open", "title"?: str, "question"?: str}`.
- `POST /v1/demo/jobs/{id}/contribute` *(authenticated; open on `public_open`, grant-gated on `private`, `403 contributions_closed` on `public_read`)*
- `GET /v1/demo/me/investigations` *(authenticated; `401` anonymous at proxy)*
  - Returns `{"investigations": [...]}` started or contributed to by the caller, with `role` (`owner` | `contributor`) and `can_contribute`. Revoked private jobs are filtered out.
- `GET /v1/demo/me/contributions` *(authenticated; `401` anonymous at proxy)*
  - Returns `{"contributions": [...]}` with `job_id`, `evidence_request_id`, `submitted_url`, `outcome`, `version`, `submitted_at`, `updated_at`, and `accessible`.

## Unified Google/Firebase sign-in & logout (opt-in)

When `LIVE_FIREBASE_PROJECT_ID` is set on `civiscope-live-web`:
- `POST /api/live/session` with `Content-Type: application/json` and `{"id_token": "<firebase-jwt>"}` verifies the RS256 signature against Google's public Firebase JWKS (with single forced-refresh retry on unknown `kid` for key rotation, zero PostgreSQL or Gate D secret access), validates `iss`, `aud`, `exp`, `iat`, `auth_time`, and `email_verified: true`, derives deterministic `actor = sha256("firebase:" + sub)[:32]`, and sets `__Host-civiscope-live` capped to `min(config.stop, token.exp, now + 3600)`.
- `DELETE /api/live/session` (strict same-origin) clears `__Host-civiscope-live` (`Max-Age=0`) and returns `200 {"signed_out": true}`.
- Invitation-code sign-in remains supported in parallel.
- Firestore updates (`job-{id}`, `control.json`, `public-index.json`, `actor-{id}`) commit atomically in a single `commit()` transaction with bounded document caps (`MAX_PUBLIC_INDEX = 250`, `MAX_ACTOR_JOBS = 100`, `MAX_ACTOR_CONTRIBUTIONS = 200`).
