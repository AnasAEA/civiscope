#!/usr/bin/env bash
set -euo pipefail

# Unified hackathon rehearsal driving:
# 1. Production hosted build isolation (excludes /live, /live-demo, /api/live, Docker).
# 2. Real API + PostgreSQL 17.11 + worker claim-evidence-requests (rules v4) & runner tests.
# 3. J's loopback public_web_runner.py + redesigned /live interface (offline replay,
#    genuine live WMO acquisition, cancellation, 429 capacity, partial & failure states,
#    A's bounded claim-comparison-1 panel, desktop/mobile + axe + screenshots).
#
# Usage:
#   ./scripts/hackathon-demo/run.sh [wmo-analysis-json] [screenshot-dir] [--live]

root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
bundle="${1:-/tmp/civiscope-demo-wmo-final-analysis.json}"
screenshots="${2:-}"
run_live="false"
if [ "${3:-}" = "--live" ] || [ "${1:-}" = "--live" ]; then
  run_live="true"
  if [ "${1:-}" = "--live" ]; then
    bundle="/tmp/civiscope-demo-wmo-final-analysis.json"
    screenshots="${2:-}"
  fi
fi

if [ ! -f "$bundle" ]; then
  echo "Provide an existing format-1 WMO analysis bundle path (missing: $bundle)" >&2
  exit 2
fi

if [ -n "$screenshots" ]; then
  mkdir -p "$screenshots"
  screenshots="$(cd "$screenshots" && pwd)"
fi

echo "=== 1. Hosted build isolation check ==="
(
  cd "$root/apps/web"
  HOSTED_READER_BUILD_PROFILE=synthetic corepack pnpm build:hosted
  node hosted/tests/assert-isolated-build.mjs hosted/.next
  CIVISCOPE_SCREENSHOT_DIR="$screenshots" node hosted/tests/claim-and-live-browser.mjs
)

echo "=== 2. Real API + PostgreSQL 17.11 + worker claim contribution (rules v4) & runner tests ==="
pg_pass="$(openssl rand -hex 16)"
pg_container="$(docker run --rm -d -e POSTGRES_PASSWORD="$pg_pass" -e POSTGRES_DB=civiscope_test -p 127.0.0.1::5432 postgres:17.11-alpine)"
runner_pid=""
web_pid=""
cleanup() {
  if [ -n "$web_pid" ]; then kill "$web_pid" 2>/dev/null || true; fi
  if [ -n "$runner_pid" ]; then kill "$runner_pid" 2>/dev/null || true; fi
  docker rm -f "$pg_container" >/dev/null 2>&1 || true
}
trap cleanup EXIT

pg_port="$(docker port "$pg_container" 5432/tcp | head -n 1 | awk -F: '{print $NF}')"
for _ in $(seq 1 40); do
  if docker exec "$pg_container" pg_isready -U postgres >/dev/null 2>&1; then break; fi
  sleep 0.25
done
export CIVISCOPE_TEST_DATABASE_URL="postgresql://postgres:${pg_pass}@127.0.0.1:${pg_port}/civiscope_test"

(
  cd "$root/apps/api"
  uv run --locked --extra hosted pytest -q \
    tests/citizen/test_claim_evidence_requests.py \
    tests/gaps/test_claim_requests.py \
    tests/test_public_web_runner.py
)

echo "=== 3. Genuine live browser-to-dossier rehearsal via J's public_web_runner.py ==="
runner_port="${DEMO_RUNNER_PORT:-18765}"
web_port="${DEMO_WEB_PORT:-13018}"
runner_origin="http://127.0.0.1:${runner_port}"
web_origin="http://127.0.0.1:${web_port}"

(
  cd "$root/apps/api"
  uv run --locked --offline python evaluation/public_web_runner.py \
    --port "$runner_port" \
    --reader-origin "$web_origin" \
    --replay "wmo=$bundle" &
  echo $! > /tmp/civiscope-rehearsal-runner.pid
)
runner_pid="$(cat /tmp/civiscope-rehearsal-runner.pid)"
rm -f /tmp/civiscope-rehearsal-runner.pid

runner_ready="false"
for _ in $(seq 1 40); do
  if curl -fsS "${runner_origin}/v1/demo/replays" >/dev/null 2>&1; then
    runner_ready="true"
    break
  fi
  sleep 0.25
done
if [ "$runner_ready" != "true" ]; then
  echo "Runner failed to become ready at ${runner_origin}" >&2
  exit 1
fi

(
  cd "$root/apps/web"
  NEXT_PUBLIC_DEMO_RUNNER_ORIGIN="$runner_origin" corepack pnpm build
  npx next start -H 127.0.0.1 -p "$web_port" >/dev/null 2>&1 &
  echo $! > /tmp/civiscope-rehearsal-web.pid
)
web_pid="$(cat /tmp/civiscope-rehearsal-web.pid)"
rm -f /tmp/civiscope-rehearsal-web.pid

for _ in $(seq 1 40); do
  if curl -fsS "${web_origin}/live-demo" >/dev/null 2>&1; then break; fi
  sleep 0.25
done

(
  cd "$root/apps/web"
  DEMO_READER_ORIGIN="$web_origin" \
  DEMO_RUNNER_ORIGIN="$runner_origin" \
  DEMO_RUN_LIVE="$run_live" \
  CIVISCOPE_SCREENSHOT_DIR="$screenshots" \
    node tests/live-runner-browser.mjs
  DEMO_READER_URL="${web_origin}/live-demo" node tests/live-public-web-demo.mjs
)

echo "Unified hackathon rehearsal PASSED."
