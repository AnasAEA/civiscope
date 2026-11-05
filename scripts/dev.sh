#!/usr/bin/env bash
# Starts Postgres in Docker, then the API and web app with hot reload.
# Both servers listen on 127.0.0.1 only. Ctrl-C stops them; `make down` stops Postgres.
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

(cd apps/api && exec .venv/bin/uvicorn civiscope_api.main:create_app \
  --factory --reload --host 127.0.0.1 --port "$API_PORT") &
api_pid=$!

(cd apps/web && exec node_modules/.bin/next dev --hostname 127.0.0.1 --port "$WEB_PORT") &
web_pid=$!

stop_servers() {
  kill "$api_pid" "$web_pid" 2>/dev/null || true
  wait "$api_pid" "$web_pid" 2>/dev/null || true
}
trap stop_servers EXIT
trap 'exit 130' INT TERM

echo
echo "  Web   http://127.0.0.1:$WEB_PORT"
echo "  API   http://127.0.0.1:$API_PORT/health and /ready (docs at /docs)"
echo

# Portable replacement for `wait -n`, which macOS's bash 3.2 does not have.
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$web_pid" 2>/dev/null; do
  sleep 1
done
echo "A server exited, stopping the other one." >&2
exit 1
