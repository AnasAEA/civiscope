#!/bin/bash
set -euo pipefail
umask 077

postgres_image=${1:?Pass the pinned PostgreSQL image}
rehearsal_image=${2:?Pass the pinned rehearsal image}
[[ "$postgres_image" =~ @sha256:[a-f0-9]{64}$ && "$rehearsal_image" =~ @sha256:[a-f0-9]{64}$ ]]
export DOCKER_CONFIG=/var/lib/civiscope/docker
docker pull "$rehearsal_image"
network=civiscope-synthetic-$$
database="$network-db"
work=$(mktemp -d)
cleanup() {
  docker stop --time 10 "$network-app" >/dev/null 2>&1 || true
  docker stop --time 10 "$database" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  unlink "$work/postgres.env"
  unlink "$work/rehearsal.env"
  rmdir "$work"
}
trap cleanup EXIT

secret=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
receipt_key=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
printf 'POSTGRES_PASSWORD=%s\nPOSTGRES_DB=synthetic\n' "$secret" > "$work/postgres.env"
printf '%s\n' "DATABASE_URL=postgresql://postgres:$secret@$database/synthetic" \
  "RECEIPT_SIGNING_KEY=$receipt_key" CHECKPOINT_ENABLED=true CHECKPOINT_ENVIRONMENT=test \
  DEVELOPMENT_IDENTITY_ENABLED=false LIVE_PILOT_ENABLED=false RETRIEVAL_MODE=bm25 > "$work/rehearsal.env"

docker network create --internal "$network" >/dev/null
docker run --rm --detach --name "$database" --network "$network" --memory=512m --cpus=0.5 \
  --pids-limit=96 --tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=200m \
  --env-file "$work/postgres.env" "$postgres_image" >/dev/null
# shellcheck disable=SC2016
timeout 75 bash -c 'until docker exec --user postgres "$1" pg_isready -h 127.0.0.1 -d synthetic >/dev/null 2>&1; do sleep 2; done' _ "$database"
timeout 210 docker run --rm --name "$network-app" --network "$network" --memory=768m --cpus=1 \
  --pids-limit=128 --env-file "$work/rehearsal.env" "$rehearsal_image"
