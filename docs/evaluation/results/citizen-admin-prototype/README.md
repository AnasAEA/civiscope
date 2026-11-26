# Citizen & Administrator Platform Prototype

Frontend prototype and contract notes for Civiscope's shift from an operator-enrolled, invitation-only workspace toward an open citizen community platform with a separate administrator console.

This work lives on `feat/citizen-accounts-dashboard` (reconciled with `origin/main` at `4685b81`). It does not implement a competing backend, does not touch the shared rehearsal Firebase project, and keeps all fixture routes off by default in live environments.

## Isolation from live environments and hosted rehearsal

All prototype routes (`/register`, `/login`, `/recover`, `/dashboard`, `/admin`) and their navigation links are gated behind `HOSTED_CITIZEN_PROTOTYPE_ENABLED=true` in `apps/web/hosted/lib/prototype-config.ts`.

- When `HOSTED_CITIZEN_PROTOTYPE_ENABLED` is unset or false (the default), all five routes return `404` and the header/footer render the exact `main` navigation (`Investigations`, `How it works`, `Mission & team`, plus `Workspace` when configured).
- The gate also refuses to activate if `HOSTED_WORKSPACE_ENABLED=true`, so fixture data can never appear on the restricted hosted rehearsal or staging revisions.
- The isolated hosted build check (`node hosted/tests/assert-isolated-build.mjs hosted/.next`) continues to pass with zero `/demo` routes or development credentials.

## Implemented vs. planned capabilities

| Capability | Status on `main` | Prototype status | Target hosted backend requirement |
| --- | --- | --- | --- |
| Public dossier reader (`/`, `/cases/...`) | Implemented | Reused as-is | Keep public catalog read-only |
| Restricted participant workspace (`/workspace`) | Implemented | Preserved untouched | Keep isolated behind `HOSTED_WORKSPACE_ENABLED` |
| Private receipt owner projection & incorporation | Implemented (`GET /me/receipts`, `GET /receipts/{id}`) | Reused shape in `/dashboard` Activity & receipts | Reuse directly for verified citizens |
| Citizen registration (`/register`), email/password login (`/login`), recovery (`/recover`) | Planned | Fixture prototype (strength meter, verification step, neutral recovery) | Separate citizen Firebase project + `password` provider in `FirebaseIdentity.verify` + `POST /me/registration` |
| Open citizen dashboard (`/dashboard`, 9 sections) | Planned | Fixture prototype + live catalog merge where mounted | Wire to `/me`, `/me/profile`, `/me/follows`, `/me/receipts`, and revised open-citizen endpoints below |
| Direct citizen investigation creation, contributions & AI suggestion review | Planned (currently requires operator grants / invitations) | Fixture prototype (enforces self-review conflict check in UI) | Revised backend admission & self-review rules for verified citizens |
| Administrator console (`/admin`, 7 sections) | Planned (currently CLI over IAP) | Fixture prototype | Dedicated server-enforced `admin` role + `/admin/*` API with append-only `audit_events` |

## Frontend contract coordination

The canonical open citizen API contract is tracked in issue #98 (`Citizen platform: API contract and coordination`), superseding the earlier invitation-first draft. This prototype uses local fixtures only and waits on C's revised contract on #98 before wiring any live API calls.

- `POST /me/registration` (`{terms_version, locale}`), `GET /me`, `GET/PUT /me/profile` (`{display_name, locale, terms_version, updated_at}`), `GET/PUT/DELETE /me/follows/{case_slug}`, `POST /me/sessions/revoke`, and `POST /me/close` (`{"confirm": "close"}`).
- Exact error handling for `Email verification required`, `Registration required`, `Terms changed`, `Recent sign-in required`, and neutral anti-enumeration messages on password reset.

To support the updated open-citizen and administrator product direction, the following contract additions need to be coordinated with C before backend implementation:

1. **Remove operator activation & invitation gates for verified citizens**:
   - Email-verified citizens (`email_verified=true` + completed `POST /me/registration`) should be allowed to create investigations (`POST /reports` / `POST /investigations`), contribute evidence directly to open investigations and published `prq_` requests (`POST /investigations/{id}/contributions` without `Civiscope-Invitation`), and review/reject `machine_inferred` suggestions (`POST /investigations/{id}/corrections`) under rate limits and the existing server-side self-review conflict check.
2. **Additional citizen endpoints**:
   - `GET /investigations` (public citizen investigation directory for Explore)
   - `GET /me/investigations` (investigations created by the caller)
   - `GET /me/activity` and `GET/PATCH /me/notifications`
3. **Administrator endpoints (`/admin/*`, server-enforced `admin` role only)**:
   - `GET /admin/stats`, `GET/POST /admin/users`, `GET/POST /admin/moderation`, `GET/POST /admin/investigations`, `GET/POST /admin/disputes`, `GET /admin/health`, `GET /admin/usage`.
4. **Fully hosted target deployment**:
   - The final application (Next.js web app on Cloud Run, private FastAPI + worker + PostgreSQL VM in `europe-west9`, and dedicated citizen Firebase project) must run fully hosted and operate independently of any local developer machine.

## Verification & screenshots

Verified locally with:

- `corepack pnpm lint`
- `corepack pnpm typecheck`
- `corepack pnpm test:hosted` (15/15 passing, including `prototype-isolation.test.ts` and `synthetic-security.test.ts`)
- `corepack pnpm build:hosted` + `node hosted/tests/assert-isolated-build.mjs hosted/.next`
- Playwright verification against `next start hosted`:
  - Default mode (`HOSTED_CITIZEN_PROTOTYPE_ENABLED` unset): confirmed `404` on `/register`, `/login`, `/recover`, `/dashboard`, `/admin`.
  - Prototype mode (`HOSTED_CITIZEN_PROTOTYPE_ENABLED=true`): confirmed zero page errors and zero horizontal overflow at `1280x800` and `390x844`.

Captured screenshots in this directory:

- `01-register-desktop.png`, `01-register-mobile.png`
- `02-login-desktop.png`, `02-login-mobile.png`
- `03-dashboard-overview-desktop.png`, `03-dashboard-overview-mobile.png`
- `04-dashboard-explore-desktop.png`
- `05-dashboard-reviews-desktop.png`
- `06-dashboard-receipts-desktop.png`
- `07-admin-stats-desktop.png`, `07-admin-stats-mobile.png`
- `08-admin-moderation-desktop.png`
- `09-admin-costs-desktop.png`
