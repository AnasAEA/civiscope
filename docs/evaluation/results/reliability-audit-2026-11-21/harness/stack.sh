#!/usr/bin/env bash
# Disposable audit stack controller. Only touches the Compose project named in the worktree .env
# and processes it started itself (PID files under $RUN).
set -euo pipefail
HARNESS="$(cd "$(dirname "$0")" && pwd)"
REPO="$(git -C "$HARNESS" rev-parse --show-toplevel)"
S="${AUDIT_DIR:-${TMPDIR:-/tmp}/civiscope-audit}"
RUN=$S/run
LOGS=$S/logs
mkdir -p "$RUN" "$LOGS"
cd "$REPO"
set -a; . ./.env; set +a
# Never the shared default project or its volume.
case "${COMPOSE_PROJECT_NAME:-civiscope}" in civiscope) echo "refusing: set COMPOSE_PROJECT_NAME in .env to a disposable name" >&2; exit 2 ;; esac

# OFFLINE=1 runs the application processes in a sandbox that denies every non-loopback
# connection and DNS lookups.
PREFIX=""
[ "${OFFLINE:-0}" = 1 ] && PREFIX="sandbox-exec -f $HARNESS/offline.sb"

now() { python3 -c 'import time; print(f"{time.time():.3f}")'; }

start_bg() { # name, logfile, command...
  local name="$1" log="$2"; shift 2
  nohup "$@" >>"$log" 2>&1 </dev/null &
  echo $! >"$RUN/$name.pid"
  echo "$name pid $(cat "$RUN/$name.pid") log $log"
}

kill_named() { # name, signal
  local name="$1" sig="${2:-TERM}"
  if [ -f "$RUN/$name.pid" ]; then
    local pid; pid=$(cat "$RUN/$name.pid")
    # Children first (uvicorn/next spawn workers), then the process itself.
    pkill "-$sig" -P "$pid" 2>/dev/null || true
    kill "-$sig" "$pid" 2>/dev/null || true
    rm -f "$RUN/$name.pid"
    echo "$name ($pid) sent SIG$sig"
  else
    echo "$name not running (no pid file)"
  fi
}

cmd="${1:-}"; shift || true
case "$cmd" in
  db-up) docker compose up --detach --wait db ;;
  db-stop) docker compose stop db ;;
  db-start) docker compose start db && docker compose up --detach --wait db ;;
  db-pause) docker compose pause db ;;
  db-unpause) docker compose unpause db ;;
  migrate) (cd apps/api && $PREFIX .venv/bin/alembic upgrade head) ;;
  worker)
    mode="${1:-$RETRIEVAL_MODE}"
    start_bg worker "$LOGS/worker.log" env -C apps/api RETRIEVAL_MODE="$mode" PYTHONUNBUFFERED=1 \
      $PREFIX .venv/bin/python "$HARNESS/worker_ts.py" ;;
  api)
    start_bg api "$LOGS/api.log" env -C apps/api $PREFIX .venv/bin/uvicorn \
      civiscope_api.main:create_app --factory --host 127.0.0.1 --port "$API_PORT" ;;
  web-build) (cd apps/web && $PREFIX node_modules/.bin/next build) ;;
  web)
    start_bg web "$LOGS/web.log" env -C apps/web API_BASE_URL="$API_BASE_URL" \
      $PREFIX node_modules/.bin/next start --hostname 127.0.0.1 --port "$WEB_PORT" ;;
  web-dev)
    start_bg web "$LOGS/web.log" env -C apps/web API_BASE_URL="$API_BASE_URL" \
      $PREFIX node_modules/.bin/next dev --hostname 127.0.0.1 --port "$WEB_PORT" ;;
  kill) kill_named "$1" "${2:-TERM}" ;;
  stop-apps) for n in worker api web; do kill_named "$n" TERM; done ;;
  destroy)
    for n in worker api web; do kill_named "$n" TERM; done
    docker compose down --volumes --remove-orphans ;;
  ps)
    for n in worker api web; do
      if [ -f "$RUN/$n.pid" ] && kill -0 "$(cat "$RUN/$n.pid")" 2>/dev/null; then
        echo "$n up $(cat "$RUN/$n.pid")"; else echo "$n down"; fi
    done
    docker compose ps --format '{{.Service}} {{.State}} {{.Status}}' ;;
  now) now ;;
  *) echo "usage: stack.sh db-up|db-stop|db-start|db-pause|db-unpause|migrate|worker [mode]|api|web-build|web|web-dev|kill NAME [SIG]|stop-apps|destroy|ps" >&2; exit 2 ;;
esac
