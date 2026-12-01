# Live Citizen & Admin Browser Acceptance Harness

Local integration harness that exercises the real hosted Next.js app (`next start hosted`), same-origin `/api/workspace/*` proxy, integrated open-mode FastAPI backend (`civiscope_api.main:create_app`), disposable PostgreSQL 17, and the official Firebase Auth Emulator in Playwright Chromium.

## Prerequisites

- Docker (for disposable `postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b`)
- `uv` (with `apps/api` dependencies synced via `uv sync --locked --extra hosted`)
- Node.js 22+, `corepack pnpm`, Playwright Chromium, and `npx firebase-tools@15.37.0`
- Built hosted frontend (`cd apps/web && corepack pnpm build:hosted`)

## Fail-closed database guard

Use a dedicated, empty PostgreSQL container. `run_api.py` requires `CIVISCOPE_ALLOW_DISPOSABLE_DB=1`, set automatically by `citizen-live-acceptance.mjs`. Supply one PostgreSQL URL with credentials, a loopback host and a database named `civiscope_int*`, `civiscope_test*`, `*_int` or `*_test`. `localhost` is pinned to `127.0.0.1`. Use `[::1]` for IPv6. Query parameters, fragments, multiple hosts, conflicting `DATABASE_URL` and libpq target overrides such as `PGHOSTADDR` or `PGSERVICE` are refused.

The guard, Alembic, fixtures, worker and API all use the selected database with `search_path=public` set at connection startup. Before migration, the guard confirms the effective schema and refuses populated application schemas anywhere in the database. Leave role and database `search_path` settings unset or set them to `public` only.

The backend pytest suite discovers the guard regressions with the standard locked dependencies. To run just those checks, start the disposable PostgreSQL container below and run this from `apps/api`. The PostgreSQL cases use `CIVISCOPE_TEST_DATABASE_URL` as an administrator connection to the local test service. They create and remove a fresh child database and login for each case and apply the live harness guard to the child.

```bash
CIVISCOPE_TEST_DATABASE_URL=postgresql://civiscope:int-placeholder@127.0.0.1:55119/civiscope_int \
  uv run --locked pytest tests/test_live_integration_guard.py
```

## Setup & run

Start a disposable PostgreSQL 17 container on localhost:

```bash
docker run -d --rm --name civiscope-int100-pg \
  -e POSTGRES_USER=civiscope \
  -e POSTGRES_PASSWORD=int-placeholder \
  -e POSTGRES_DB=civiscope_int \
  -p 127.0.0.1:55119:5432 \
  postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b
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
