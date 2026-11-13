#!/usr/bin/env bash
# Migrates Postgres, then starts the API, local fixture worker and web app.
# Servers listen on 127.0.0.1 only. Ctrl-C stops processes; `make down` stops Postgres.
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

docker compose up --detach --wait db
(cd apps/api && .venv/bin/alembic upgrade head)

(cd apps/api && exec .venv/bin/python -m civiscope_api.worker) &
worker_pid=$!

(cd apps/api && exec .venv/bin/uvicorn civiscope_api.main:create_app \
  --factory --reload --host 127.0.0.1 --port "$API_PORT") &
api_pid=$!

(cd apps/web && exec node_modules/.bin/next dev --hostname 127.0.0.1 --port "$WEB_PORT") &
web_pid=$!

stop_servers() {
  kill "$api_pid" "$web_pid" "$worker_pid" 2>/dev/null || true
  wait "$api_pid" "$web_pid" "$worker_pid" 2>/dev/null || true
}
trap stop_servers EXIT
trap 'exit 130' INT TERM

echo
echo "  Web   http://127.0.0.1:$WEB_PORT"
echo "  API   http://127.0.0.1:$API_PORT/health and /ready (docs at /docs)"
echo "  Worker   local synthetic checkpoint queue (see docs/architecture/checkpoint.md)"
echo

# Portable replacement for `wait -n`, which macOS's bash 3.2 does not have.
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$web_pid" 2>/dev/null \
  && kill -0 "$worker_pid" 2>/dev/null; do
  sleep 1
done
echo "A development process exited, stopping the others." >&2
exit 1
