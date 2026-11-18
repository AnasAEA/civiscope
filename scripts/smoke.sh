#!/usr/bin/env bash
# End-to-end check of the development stack: Postgres, API, and a production
# build of the web app talking to that API. Uses spare ports, so it can run
# next to `make dev`. Leaves Postgres as it found it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "No .env found. Run: make setup" >&2
  exit 1
fi
set -a
# shellcheck disable=SC1091
. ./.env
set +a

api_port="${SMOKE_API_PORT:-18000}"
web_port="${SMOKE_WEB_PORT:-13000}"
api_url="http://127.0.0.1:$api_port"
web_url="http://127.0.0.1:$web_port"
logs="$(mktemp -d)"
api_pid=""
web_pid=""
worker_pid=""
db_was_running=false

if docker compose ps --status running --services 2>/dev/null | grep -qx db; then
  db_was_running=true
fi

cleanup() {
  [ -z "$api_pid" ] || kill "$api_pid" 2>/dev/null || true
  [ -z "$web_pid" ] || kill "$web_pid" 2>/dev/null || true
  [ -z "$worker_pid" ] || kill "$worker_pid" 2>/dev/null || true
  wait 2>/dev/null || true
  if [ "$db_was_running" = false ]; then
    docker compose stop db >/dev/null 2>&1 || true
  fi
  rm -rf "$logs"
}
trap cleanup EXIT

fail() {
  echo "FAIL  $1" >&2
  for log in "$logs"/*.log; do
    [ -f "$log" ] || continue
    echo "--- $(basename "$log") ---" >&2
    tail -n 30 "$log" >&2
  done
  exit 1
}

pass() {
  echo "ok    $1"
}

wait_for() {
  local url="$1" label="$2" attempts="$3"
  for _ in $(seq 1 "$attempts"); do
    if curl --silent --fail --output /dev/null --max-time 2 "$url"; then
      return 0
    fi
    sleep 1
  done
  fail "$label did not respond at $url"
}

expect() {
  local haystack="$1" needle="$2" label="$3"
  if printf '%s' "$haystack" | grep -qF -- "$needle"; then
    pass "$label"
  else
    fail "$label (expected to find: $needle)"
  fi
}

docker compose up --detach --wait db >/dev/null 2>"$logs/compose.log" \
  || fail "Postgres did not become healthy"
pass "Postgres container is healthy"

(cd apps/api && CIVISCOPE_TEST_DATABASE_URL="$DATABASE_URL" .venv/bin/pytest -m integration -q) \
  >"$logs/integration.log" 2>&1 || fail "Postgres checkpoint integration tests failed"
pass "Postgres checkpoint integration tests passed"

(cd apps/api && .venv/bin/alembic upgrade head) >"$logs/migration.log" 2>&1 \
  || fail "Checkpoint migration failed"
pass "Postgres checkpoint migration applied"

# The smoke checks the default retrieval mode, whatever a local .env sets.
(cd apps/api && RETRIEVAL_MODE=bm25 exec .venv/bin/python -m civiscope_api.worker) \
  >"$logs/worker.log" 2>&1 &
worker_pid=$!

(cd apps/api && exec .venv/bin/uvicorn civiscope_api.main:create_app \
  --factory --host 127.0.0.1 --port "$api_port") >"$logs/api.log" 2>&1 &
api_pid=$!
wait_for "$api_url/health" "API" 30

expect "$(curl --silent --fail "$api_url/health")" '"check":"liveness"' "API /health reports liveness"
expect "$(curl --silent --fail "$api_url/ready")" '"database":"ok"' "API /ready reached Postgres"

apps/api/.venv/bin/python scripts/checkpoint-smoke.py --api-url "$api_url" \
  >"$logs/checkpoint.log" 2>&1 || fail "Report -> worker -> private receipt failed"
pass "Reports persisted, pages discovered, BM25 suggestions and resolvable spans on the receipts"

(cd apps/web && node_modules/.bin/next build) >"$logs/web-build.log" 2>&1 \
  || fail "Web production build failed"
pass "Web production build succeeded"

(cd apps/web && API_BASE_URL="$api_url" exec node_modules/.bin/next start \
  --hostname 127.0.0.1 --port "$web_port") >"$logs/web.log" 2>&1 &
web_pid=$!
wait_for "$web_url/" "Web app" 60

page="$(curl --silent --fail "$web_url/")"
expect "$page" 'Civiscope' "Web page renders"
expect "$page" 'data-form="report"' "Web page includes the report submission form"
expect "$page" 'data-check="api" data-state="ok"' "Web app reached the API"
expect "$page" 'data-check="database" data-state="ok"' "Web app sees the database as ready"

echo "Smoke test passed."
