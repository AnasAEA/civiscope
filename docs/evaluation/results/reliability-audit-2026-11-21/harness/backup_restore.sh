#!/usr/bin/env bash
# Dump the audit database, restore it into a separate disposable Postgres, serve it with a second
# API and compare. Only the two audit Compose projects are touched.
set -euo pipefail
HARNESS="$(cd "$(dirname "$0")" && pwd)"
REPO="$(git -C "$HARNESS" rev-parse --show-toplevel)"
S="${AUDIT_DIR:-${TMPDIR:-/tmp}/civiscope-audit}"
OUT=$S/backup; mkdir -p "$OUT"
cd "$REPO"; set -a; . ./.env; set +a
case "${COMPOSE_PROJECT_NAME:-civiscope}" in civiscope) echo "refusing: disposable COMPOSE_PROJECT_NAME required" >&2; exit 2 ;; esac
RESTORE_PROJECT="${COMPOSE_PROJECT_NAME}-restore"
RESTORE_PORT="${RESTORE_PORT:-$((POSTGRES_PORT + 1))}"
ts() { python3 -c 'import time; print(f"{time.time():.3f}")'; }
el() { python3 -c "print(round($2-$1,2))"; }

t0=$(ts)
docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom \
  > "$OUT/civiscope.dump"
t1=$(ts)
shasum -a 256 "$OUT/civiscope.dump" > "$OUT/civiscope.dump.sha256"
echo "dump: $(el "$t0" "$t1")s, $(wc -c <"$OUT/civiscope.dump") bytes, $(cut -c1-16 "$OUT/civiscope.dump.sha256")"
docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
  "select 'reports', count(*) from reports union all select 'jobs', count(*) from investigation_jobs
   union all select 'receipts', count(*) from receipts union all select 'artifact_versions', count(*) from artifact_versions
   union all select 'run_artifacts', count(*) from run_artifacts union all select 'alembic', count(*) from alembic_version" \
  > "$OUT/source-counts.txt"

# A second, separate instance: own project name, own volume, own port.
t2=$(ts)
COMPOSE_PROJECT_NAME=$RESTORE_PROJECT POSTGRES_PORT=$RESTORE_PORT docker compose up --detach --wait db >/dev/null 2>&1
t3=$(ts)
shasum -a 256 -c "$OUT/civiscope.dump.sha256" >/dev/null
COMPOSE_PROJECT_NAME=$RESTORE_PROJECT POSTGRES_PORT=$RESTORE_PORT docker compose exec -T db \
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error < "$OUT/civiscope.dump"
t4=$(ts)
echo "restore instance up: $(el "$t2" "$t3")s, pg_restore: $(el "$t3" "$t4")s"
COMPOSE_PROJECT_NAME=$RESTORE_PROJECT POSTGRES_PORT=$RESTORE_PORT docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
  "select 'reports', count(*) from reports union all select 'jobs', count(*) from investigation_jobs
   union all select 'receipts', count(*) from receipts union all select 'artifact_versions', count(*) from artifact_versions
   union all select 'run_artifacts', count(*) from run_artifacts union all select 'alembic', count(*) from alembic_version" \
  > "$OUT/restore-counts.txt"
diff "$OUT/source-counts.txt" "$OUT/restore-counts.txt" && echo "row counts identical: $(tr '\n' ' ' < "$OUT/source-counts.txt")"
docker volume ls --format '{{.Name}}' | grep -E 'civiscope' | tr '\n' ' '; echo
