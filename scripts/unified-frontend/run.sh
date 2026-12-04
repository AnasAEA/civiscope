#!/usr/bin/env bash
set -euo pipefail
umask 077

root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
harness="$root/scripts/unified-frontend"
mode=${1:?Use closed, read-only or synthetic-write}
catalog=${2:?Pass the approved public catalog file}
output=${3:?Pass the screenshot directory}
mkdir -p "$output"
output="$(cd "$output" && pwd)"
catalog="$(cd "$(dirname "$catalog")" && pwd)/$(basename "$catalog")"

if [ "$mode" = closed ]; then
  image="civiscope-reader:unified-local"
  "$root/deploy/google-cloud/local-image.sh" "$image"
  cd "$root/apps/web"
  corepack pnpm test:hosted:browser "$catalog" "$output" "$image"
  exit
fi
if [ "$mode" != read-only ] && [ "$mode" != synthetic-write ]; then
  printf 'Unknown rehearsal mode %s\n' "$mode" >&2
  exit 2
fi
backend=${4:?Pass the local worktree containing the frozen backend stack}
backend="$(cd "$backend" && pwd)"

export REHEARSAL_SCRATCH=$(mktemp -d)
database_password=$(openssl rand -hex 24)
database_container=$(docker run --rm -d -e POSTGRES_PASSWORD="$database_password" -p 127.0.0.1::5432 postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b)
cleanup() {
  for process in "${api_pid:-}" "${web_pid:-}" "${edge_pid:-}"; do
    if [ -n "$process" ]; then kill "$process" 2>/dev/null || true; fi
  done
  if [ -n "${api_pid:-}" ]; then wait "$api_pid" 2>/dev/null || true; fi
  docker stop "$database_container" >/dev/null
  rm -rf "$REHEARSAL_SCRATCH"
}
trap cleanup EXIT

export DATABASE_URL="postgresql://postgres:$database_password@$(docker port "$database_container" 5432/tcp)/postgres"
port() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
api_port=$(port)
export PORT=$(port)
export REHEARSAL_EDGE_PORT=$(port)
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$REHEARSAL_SCRATCH/key.pem"   -out "$REHEARSAL_SCRATCH/cert.pem" -days 1 -subj "/CN=localhost"   -addext "subjectAltName=IP:127.0.0.1" >/dev/null 2>&1
for attempt in $(seq 1 40); do
  if docker exec "$database_container" pg_isready -U postgres >/dev/null; then break; fi
  sleep .25
done
(cd "$backend/apps/api" && uv sync --locked --extra hosted)
(cd "$backend/apps/api" && PYTHONPATH=tests exec .venv/bin/python "$harness/api.py" "$REHEARSAL_SCRATCH" "$api_port" "$mode") &
api_pid=$!

export HOSTED_WORKSPACE_ENABLED=true HOSTED_WORKSPACE_WRITES_ENABLED=false
if [ "$mode" = synthetic-write ]; then export HOSTED_WORKSPACE_WRITES_ENABLED=true; fi
export HOSTED_PRIVATE_API_ORIGIN="https://127.0.0.1:$api_port"
export HOSTED_WEB_ORIGIN="https://127.0.0.1:$REHEARSAL_EDGE_PORT"
export HOSTED_WORKLOAD_AUDIENCE="https://api.civiscope.test"
export HOSTED_FIREBASE_WEB_API_KEY="local-rehearsal-app" HOSTED_FIREBASE_AUTH_DOMAIN="firebase.invalid" HOSTED_FIREBASE_PROJECT_ID="civiscope-test"
export HOSTED_SYNTHETIC_ORIGIN="$HOSTED_WEB_ORIGIN" HOSTED_READ_ONLY_ORIGIN="https://read-only.invalid"
export HOSTED_SYNTHETIC_AUTH_ORIGINS='{"connect":[],"script":[],"frame":"https://firebase.invalid"}'
export CIVISCOPE_PUBLICATION_FILE="$catalog"
export NODE_EXTRA_CA_CERTS="$REHEARSAL_SCRATCH/cert.pem"
export HOSTNAME=127.0.0.1
export NEXT_TELEMETRY_DISABLED=1

# This app copy and its identity provider exist only in the disposable directory.
web="$REHEARSAL_SCRATCH/web"
mkdir -p "$web"
rsync -a --exclude=.next --exclude=node_modules --exclude='*.tsbuildinfo' \
  --exclude=next-env.d.ts --exclude='.env*' "$root/apps/web/" "$web/"
cp "$harness/provider.ts" "$web/hosted/app/workspace/rehearsal-provider.ts"
python3 - "$web/hosted/app/workspace/workspace.tsx" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
code = path.read_text()
assert 'from "firebase/auth";' in code
path.write_text(code.replace('from "firebase/auth";', 'from "./rehearsal-provider";'))
PY

(cd "$web" && corepack pnpm install --frozen-lockfile && HOSTED_READER_BUILD_PROFILE=synthetic corepack pnpm build:hosted)
cp -R "$web/hosted/.next/static" "$web/hosted/.next/standalone/hosted/.next/static"
cp -R "$web/hosted/public" "$web/hosted/.next/standalone/hosted/public"
node --require "$harness/metadata.cjs" "$web/hosted/.next/standalone/hosted/server.js" &
web_pid=$!
node "$harness/edge.cjs" &
edge_pid=$!
for attempt in $(seq 1 80); do
  if curl -fsS --cacert "$NODE_EXTRA_CA_CERTS" "$HOSTED_WEB_ORIGIN/readyz" >/dev/null 2>&1; then break; fi
  sleep .25
done
curl -fsS --cacert "$NODE_EXTRA_CA_CERTS" "$HOSTED_WEB_ORIGIN/readyz" >/dev/null
test -s "$REHEARSAL_SCRATCH/tokens.json"
node "$root/apps/web/hosted/tests/unified-browser.mjs" "$mode" "$output"
