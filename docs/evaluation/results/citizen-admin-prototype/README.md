# Citizen & Administrator Frontend Archive (Prototype Notes & Current Gate)

> Historical note: the screenshots in this directory (`01-*.png` through `09-*.png`) were captured on 26 November during the initial fixture-only prototype pass. On `feat/citizen-accounts-dashboard` (PR #100 -> `feat/citizen-platform`), the citizen and administrator routes are now wired to real Firebase Auth and the same-origin `/api/workspace/*` proxy against the integrated P0 backend.

## Isolation and environment variables

All citizen and administrator routes (`/register`, `/login`, `/recover`, `/account/action`, `/dashboard`, `/admin`) are gated behind `HOSTED_CITIZEN_ENABLED=true` in `apps/web/hosted/lib/citizen-config.ts`.

- **Default (unset or `false`)**: all six routes return `404` and the public reader keeps the exact `main` navigation.
- **Removed prototype variable**: `HOSTED_CITIZEN_PROTOTYPE_ENABLED` is no longer read anywhere in runtime code and does not activate any route (verified by `apps/web/hosted/tests/prototype-isolation.test.ts`).
- **Mutual exclusion**: citizen mode refuses to activate alongside `HOSTED_WORKSPACE_ENABLED=true` (invited rehearsal).
- **Hosted citizen mode (`mode: "hosted"`)**: requires `HOSTED_CITIZEN_ENABLED=true`, `HOSTED_NONCE_BUILD=true`, HTTPS `HOSTED_SYNTHETIC_ORIGIN`, `HOSTED_WEB_ORIGIN`, `HOSTED_READ_ONLY_ORIGIN`, `HOSTED_PRIVATE_API_ORIGIN`, `HOSTED_WORKLOAD_AUDIENCE`, `HOSTED_FIREBASE_WEB_API_KEY`, `HOSTED_FIREBASE_AUTH_DOMAIN`, `HOSTED_FIREBASE_PROJECT_ID`, and `HOSTED_SYNTHETIC_AUTH_ORIGINS`, and refuses emulator or local dev API overrides.
- **Local emulator mode (`mode: "emulator"`)**: requires `HOSTED_CITIZEN_ENABLED=true` with loopback-only `HOSTED_FIREBASE_AUTH_EMULATOR_URL` and `HOSTED_CITIZEN_DEV_API_ORIGIN`, and refuses HTTPS hosted origins.

## Verification

- **Unit and contract tests (CI)**: `corepack pnpm test:hosted` (`apps/web/hosted/tests/*.test.ts`), `corepack pnpm lint`, `corepack pnpm typecheck`, `corepack pnpm build:hosted`, and `node hosted/tests/assert-isolated-build.mjs hosted/.next`.
- **Stubbed browser regression (local)**: `corepack pnpm test:hosted:citizen-browser` (`apps/web/hosted/tests/citizen-dashboard-browser.mjs`).
- **Live browser acceptance against the integrated API + disposable PostgreSQL 17 + official Firebase Auth Emulator (local)**: see `apps/web/hosted/tests/live-integration/README.md`.

## Historical prototype screenshots (26 November)

- `01-register-desktop.png`, `01-register-mobile.png`
- `02-login-desktop.png`, `02-login-mobile.png`
- `03-dashboard-overview-desktop.png`, `03-dashboard-overview-mobile.png`
- `04-dashboard-explore-desktop.png`
- `05-dashboard-reviews-desktop.png`
- `06-dashboard-receipts-desktop.png`
- `07-admin-stats-desktop.png`, `07-admin-stats-mobile.png`
- `08-admin-moderation-desktop.png`
- `09-admin-costs-desktop.png`
