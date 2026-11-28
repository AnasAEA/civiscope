# Live Citizen & Admin Browser Acceptance Harness

Local integration harness that exercises the real hosted Next.js app (`next start hosted`), same-origin `/api/workspace/*` proxy, integrated open-mode FastAPI backend (`civiscope_api.main:create_app`), disposable PostgreSQL 17, and the official Firebase Auth Emulator in Playwright Chromium.

## Prerequisites

- Docker (for disposable `postgres:17.11-alpine`)
- `uv` (with `apps/api` dependencies synced via `uv sync --locked --extra hosted`)
- Node.js 22+, `corepack pnpm`, Playwright Chromium, and `npx firebase-tools@15.37.0`
- Built hosted frontend (`cd apps/web && corepack pnpm build:hosted`)

## Fail-closed database guard

`run_api.py` refuses to start unless `CIVISCOPE_ALLOW_DISPOSABLE_DB=1` is set (passed automatically by `citizen-live-acceptance.mjs`), the database host is loopback (`127.0.0.1` / `localhost` / `::1`), the database name matches `civiscope_int*` / `*_test`, and the `public` schema is fresh (not already migrated or marked hosted).

## Setup & run

Start a disposable PostgreSQL 17 container on localhost:

```bash
docker run -d --rm --name civiscope-int100-pg \
  -e POSTGRES_USER=civiscope \
  -e POSTGRES_PASSWORD=int-placeholder \
  -e POSTGRES_DB=civiscope_int \
  -p 127.0.0.1:55119:5432 \
  postgres:17.11-alpine
```

Run the acceptance suite from `apps/web`:

```bash
cd apps/web
node hosted/tests/live-integration/citizen-live-acceptance.mjs
```

Optional overrides: `CIVISCOPE_INT_DB_URL`, `CIVISCOPE_INT_AUTH_PORT`, `CIVISCOPE_INT_API_PORT`, `CIVISCOPE_INT_WEB_PORT`, `CIVISCOPE_INT_PROJECT_ID`.

## Cleanup

Stop and remove the disposable PostgreSQL container (the script itself terminates the emulator, API, Next.js process, browser, and temporary directory in its `finally` block):

```bash
docker rm -f civiscope-int100-pg
```
