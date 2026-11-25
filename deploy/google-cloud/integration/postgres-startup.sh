#!/bin/bash
set -euo pipefail
umask 077

metadata() {
  curl --fail --silent --show-error --retry 4 --max-time 10 \
    -H 'Metadata-Flavor: Google' \
    "http://metadata.google.internal/computeMetadata/v1/instance/attributes/$1"
}

image=$(metadata civiscope-postgres-image)
bucket=$(metadata civiscope-backup-bucket)
registry=${image%%/*}
[[ "$registry" = europe-west9-docker.pkg.dev && "$image" =~ @sha256:[a-f0-9]{64}$ ]]
[[ "$bucket" =~ ^civiscope-[a-z0-9-]+-integration-backups$ ]]

# Route the two Google services through Private Google Access without NAT.
entry="199.36.153.8 $registry storage.googleapis.com"
if ! grep -Fxq "$entry" /etc/hosts; then
  printf '\n%s\n' "$entry" >> /etc/hosts
fi

device=/dev/disk/by-id/google-civiscope-data
data=/mnt/disks/civiscope
# shellcheck disable=SC2016
timeout 60 bash -c 'until test -b "$1"; do sleep 2; done' _ "$device"
mkdir -p "$data"
if ! mountpoint -q "$data"; then
  disk_type=$(blkid -p -s TYPE -o value "$device" || true)
  if [[ -z "$disk_type" ]]; then
    [[ -z "$(wipefs --noheadings --output TYPE "$device")" ]]
    mkfs.ext4 "$device"
  else
    [[ "$disk_type" = ext4 ]]
  fi
  mount -o nodev,nosuid,noexec "$device" "$data"
fi
install -d -m 0700 "$data/pgdata" "$data/operations"
socket=/run/civiscope-postgres
install -d -o 70 -g 10001 -m 0770 "$socket"

password="$data/operations/postgres-password"
if [[ ! -s "$password" ]]; then
  [[ ! -f "$data/pgdata/PG_VERSION" ]]
  head -c 32 /dev/urandom | base64 > "$password"
fi
# The Docker entrypoint reads this file again after switching to the postgres user.
chown 70:70 "$password"
chmod 0400 "$password"

export DOCKER_CONFIG=/var/lib/civiscope/docker
mkdir -p "$DOCKER_CONFIG"
docker-credential-gcr configure-docker --registries "$registry"
if ! docker image inspect "$image" >/dev/null 2>&1; then
  for attempt in 1 2 3; do
    if timeout 90 docker pull "$image"; then break; fi
    sleep "$((attempt * 10))"
  done
  docker image inspect "$image" >/dev/null
fi
if docker container inspect civiscope-postgres >/dev/null 2>&1 &&
  ! docker inspect --format '{{range .Mounts}}{{println .Destination}}{{end}}' civiscope-postgres |
    grep -Fxq /var/run/postgresql; then
  docker stop --time 90 civiscope-postgres
  docker rename civiscope-postgres civiscope-postgres-baseline
fi
if ! docker container inspect civiscope-postgres >/dev/null 2>&1; then
  docker run --detach --name civiscope-postgres --network none \
    --memory=1g --cpus=1.25 --pids-limit=128 --log-opt max-size=5m --log-opt max-file=2 \
    --mount "type=bind,source=$data/pgdata,target=/var/lib/postgresql/data" \
    --mount "type=bind,source=$socket,target=/var/run/postgresql" \
    --mount "type=bind,source=$password,target=/run/secrets/postgres,readonly" \
    -e POSTGRES_PASSWORD_FILE=/run/secrets/postgres -e POSTGRES_DB=civiscope \
    -e 'POSTGRES_INITDB_ARGS=--auth-local=peer --auth-host=scram-sha-256' \
    "$image" -c "listen_addresses=" -c max_connections=24
else
  [[ "$(docker inspect --format '{{.Config.Image}}' civiscope-postgres)" = "$image" ]]
  docker start civiscope-postgres
fi
timeout 90 bash -c 'until docker exec --user postgres civiscope-postgres psql -qAt -d civiscope -c "select 1" >/dev/null 2>&1; do sleep 2; done'
chown 70:10001 "$socket"
chmod 0770 "$socket"
docker exec -i --user postgres civiscope-postgres psql -d civiscope -v ON_ERROR_STOP=1 <<'SQL'
CREATE SCHEMA IF NOT EXISTS civiscope_ops;
CREATE TABLE IF NOT EXISTS civiscope_ops.backup_probe (id integer PRIMARY KEY CHECK (id = 1));
INSERT INTO civiscope_ops.backup_probe VALUES (1) ON CONFLICT DO NOTHING;
SQL

backup_file="$data/operations/backup.sh"
metadata civiscope-backup-script > "$backup_file"
chmod 0400 "$backup_file"
printf 'CIVISCOPE_BACKUP_BUCKET=%s\nCIVISCOPE_POSTGRES_IMAGE=%s\n' "$bucket" "$image" > "$data/operations/backup.env"
cat > /etc/systemd/system/civiscope-backup.service <<'UNIT'
[Unit]
Description=Back up Civiscope PostgreSQL and verify the uploaded archive
After=docker.service
Requires=docker.service
RequiresMountsFor=/mnt/disks/civiscope

[Service]
Type=oneshot
EnvironmentFile=/mnt/disks/civiscope/operations/backup.env
ExecStart=/bin/bash /mnt/disks/civiscope/operations/backup.sh
ExecStart=/bin/bash -c 'test ! -f /mnt/disks/civiscope/operations/candidate/active || exec /bin/bash /mnt/disks/civiscope/operations/backup.sh civiscope_candidate'
TimeoutStartSec=720
UNIT
cat > /etc/systemd/system/civiscope-backup.timer <<'UNIT'
[Unit]
Description=Verify one Civiscope PostgreSQL backup daily

[Timer]
OnBootSec=120
OnCalendar=*-*-* 03:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now civiscope-backup.timer
printf 'Civiscope PostgreSQL is ready with a private Unix socket.\n'

if [[ -s "$data/operations/identity/install-identity.sh" ]]; then
  account=$(metadata civiscope-api-account)
  address=$(metadata civiscope-api-address)
  bash "$data/operations/identity/install-identity.sh" "$account" "$address"
fi

candidate="$data/operations/candidate"
if [[ -f "$candidate/active" && -s "$data/operations/install-read-api.sh" ]]; then
  timeout 40 bash -c 'until test -s /run/civiscope-credentials/firebase.json; do sleep 1; done'
  project=${account#*@}
  bash "$data/operations/install-read-api.sh" "$(cat "$candidate/image")" \
    "${project%.iam.gserviceaccount.com}" "$(cat "$candidate/subject")"
fi
