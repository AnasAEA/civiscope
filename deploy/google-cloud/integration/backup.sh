#!/bin/bash
set -euo pipefail
umask 077
ulimit -f 131072

bucket=${CIVISCOPE_BACKUP_BUCKET:?}
image=${CIVISCOPE_POSTGRES_IMAGE:?}
database=${1:-civiscope}
case "$database" in
  civiscope) suffix= ;;
  civiscope_candidate) suffix=-candidate ;;
  *) exit 64 ;;
esac
stamp=$(date -u +%Y%m%dT%H%M%SZ)
name="staging%2F${stamp}${suffix}"
work=$(mktemp -d /mnt/disks/civiscope/operations/verify.XXXXXXXX)
verifier="civiscope-restore-$stamp"
cleanup() {
  docker stop --time 10 "$verifier" >/dev/null 2>&1 || true
  for file in "$work"/*; do
    if [[ -f "$file" ]]; then unlink "$file"; fi
  done
  rmdir "$work"
}
trap cleanup EXIT

token=$(curl --fail --silent --show-error --max-time 10 -H 'Metadata-Flavor: Google' \
  'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token' |
  sed -nE 's/.*"access_token"[[:space:]]*:[[:space:]]*"([A-Za-z0-9._-]+)".*/\1/p')
[[ -n "$token" ]]
storage() {
  printf 'header = "Authorization: Bearer %s"\n' "$token" |
    curl --config - --fail --silent --show-error --max-time 90 "$@"
}
upload() {
  storage -H 'Content-Type: application/octet-stream' --data-binary "@$1" --output /dev/null \
    "https://storage.googleapis.com/upload/storage/v1/b/$bucket/o?uploadType=media&ifGenerationMatch=0&name=$name.$2"
}

docker exec --user postgres civiscope-postgres pg_dump -Fc --no-owner --no-acl -d "$database" > "$work/archive"
digest=$(sha256sum "$work/archive" | cut -d ' ' -f 1)
test -s "$work/archive"
upload "$work/archive" dump
storage --output "$work/retrieved" \
  "https://storage.googleapis.com/storage/v1/b/$bucket/o/$name.dump?alt=media"
[[ "$(sha256sum "$work/retrieved" | cut -d ' ' -f 1)" = "$digest" ]]

docker run --detach --rm --name "$verifier" --network none \
  --memory=384m --cpus=0.5 --pids-limit=96 --log-driver=none \
  --tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=200m \
  -e POSTGRES_DB=verified -e POSTGRES_HOST_AUTH_METHOD=trust \
  -e 'POSTGRES_INITDB_ARGS=--auth-local=peer' "$image" -c "listen_addresses=" >/dev/null
# shellcheck disable=SC2016
timeout 75 bash -c 'until docker exec --user postgres "$1" psql -qAt -d verified -c "select 1" >/dev/null 2>&1; do sleep 2; done' _ "$verifier"
docker exec -i --user postgres "$verifier" pg_restore --exit-on-error --no-owner --no-acl -d verified < "$work/retrieved"
[[ "$(docker exec --user postgres "$verifier" psql -At -d verified -c 'SELECT id FROM civiscope_ops.backup_probe')" = 1 ]]
if [[ "$database" = civiscope_candidate ]]; then
  [[ "$(docker exec --user postgres "$verifier" psql -At -d verified -c 'SELECT environment FROM database_environment')" = hosted ]]
fi
printf '{"sha256":"%s","test":"download-checksum-restore-probe","database":"%s","verified_at":"%s"}\n' \
  "$digest" "$database" "$(date -u +%FT%TZ)" > "$work/marker"
upload "$work/marker" verified.json
printf 'Verified Civiscope backup staging/%s%s.dump (%s)\n' "$stamp" "$suffix" "$digest"
