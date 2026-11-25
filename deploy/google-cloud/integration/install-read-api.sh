#!/bin/bash
set -euo pipefail
umask 077

image=${1:?Pass the pinned private API image}
project=${2:?Pass the Firebase project}
subject=${3:?Pass the staging reader service account unique ID}
[[ "$image" =~ @sha256:[a-f0-9]{64}$ && "$project" = civiscope-adopt-2026-anas ]]
[[ "$subject" =~ ^[0-9]{1,32}$ ]]
root=/mnt/disks/civiscope/operations
directory="$root/candidate"
socket=/run/civiscope-postgres
test -S "$socket/.s.PGSQL.5432"
test -s /run/civiscope-credentials/firebase.json
test -s "$root/identity/tls/current/cert.pem"
install -d -m 0700 "$directory"
export DOCKER_CONFIG=/var/lib/civiscope/docker
docker pull "$image"

database=civiscope_candidate
login=civiscope_candidate_read
owner_env="DATABASE_URL=postgresql://postgres@localhost/$database?host=/var/run/postgresql"
owner() {
  docker run --rm --network none --user 70:70 \
    --mount "type=bind,src=$socket,dst=/var/run/postgresql,readonly" \
    --env "$owner_env" "$@"
}
pg() {
  docker exec -i --user postgres civiscope-postgres psql -q -v ON_ERROR_STOP=1 "$@"
}

if [[ "$(pg -At -d postgres -c "SELECT count(*) FROM pg_database WHERE datname = '$database'" </dev/null)" = 0 ]]; then
  pg -d postgres -c "CREATE DATABASE $database TEMPLATE template0" </dev/null
fi
owner "$image" -m alembic upgrade head
pg -d "$database" < "$root/hosted-runtime-grants.sql"

if [[ ! -s "$directory/read-password" ]]; then
  openssl rand -hex 24 > "$directory/read-password"
fi
password=$(cat "$directory/read-password")
[[ "$password" =~ ^[a-f0-9]{48}$ ]]
{
  cat <<'SQL'
BEGIN;
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'civiscope_candidate_read') THEN
    CREATE ROLE civiscope_candidate_read LOGIN IN ROLE civiscope_read_only;
  END IF;
END
$$;
REVOKE CONNECT, TEMPORARY ON DATABASE civiscope_candidate FROM PUBLIC;
GRANT CONNECT ON DATABASE civiscope_candidate TO civiscope_candidate_read;
CREATE SCHEMA IF NOT EXISTS civiscope_ops;
CREATE TABLE IF NOT EXISTS civiscope_ops.backup_probe (id integer PRIMARY KEY CHECK (id = 1));
INSERT INTO civiscope_ops.backup_probe VALUES (1) ON CONFLICT DO NOTHING;
SQL
  printf "ALTER ROLE %s PASSWORD '%s';\n" "$login" "$password"
  printf 'COMMIT;\n'
} | pg -d "$database"

hba=/mnt/disks/civiscope/pgdata/pg_hba.conf
entry="local $database $login scram-sha-256"
deny="local all $login reject"
if ! grep -Fxq "$entry" "$hba"; then
  updated=$(mktemp "$hba.XXXXXXXX")
  { printf '%s\n' "$entry" "$deny"; cat "$hba"; } > "$updated"
  chown 70:70 "$updated"
  chmod 0600 "$updated"
  mv -f "$updated" "$hba"
  pg -d postgres -c 'SELECT pg_reload_conf()' </dev/null >/dev/null
fi

printf '%s\n' \
  "DATABASE_URL=postgresql://$login:$password@localhost/$database?host=/var/run/postgresql" \
  CHECKPOINT_ENVIRONMENT=hosted CHECKPOINT_ENABLED=false DEVELOPMENT_IDENTITY_ENABLED=false \
  LIVE_PILOT_ENABLED=false HOSTED_API_ENABLED=true HOSTED_ACCESS_MODE=read_only HOSTED_RELEASE_STAGE=rehearsal \
  "HOSTED_IDENTITY_PROJECT_ID=$project" \
  HOSTED_WORKLOAD_AUDIENCE=https://civiscope-integration-api.internal \
  "HOSTED_WORKLOAD_SUBJECT=$subject" > "$directory/api.env"
printf '%s\n' "$image" > "$directory/image"
printf '%s\n' "$subject" > "$directory/subject"

if [[ "$(pg -At -d "$database" -c "SELECT count(*) FROM database_environment WHERE environment = 'hosted'" </dev/null)" = 0 ]]; then
  owner --env-file "$directory/api.env" \
    --env "DATABASE_URL=${owner_env#DATABASE_URL=}&options=-crole%3Dciviscope_operator" \
    "$image" -m civiscope_api.hosted.operator mark-hosted
fi

network=civiscope-candidate-api
subnet=172.30.84.0/28
if ! docker network inspect "$network" >/dev/null 2>&1; then
  docker network create --subnet "$subnet" "$network" >/dev/null
fi
[[ "$(docker network inspect --format '{{.EnableIPv6}}' "$network")" = false ]]
if ! iptables -C DOCKER-USER -s "$subnet" -d 169.254.169.254/32 -j REJECT 2>/dev/null; then
  iptables -I DOCKER-USER -s "$subnet" -d 169.254.169.254/32 -j REJECT
fi
cat > /etc/systemd/system/civiscope-candidate-api.service <<UNIT
[Unit]
Description=Civiscope read-only integration API
After=docker.service civiscope-identity-refresh.service
Requires=docker.service
RequiresMountsFor=/mnt/disks/civiscope
StartLimitIntervalSec=120
StartLimitBurst=5

[Service]
Restart=on-failure
RestartSec=3s
ExecStart=/usr/bin/docker run --rm --name=$network --network=$network \\
  --publish=10.81.13.2:8443:8443 --memory=512m --cpus=1 --pids-limit=96 --read-only \\
  --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 --cap-drop=ALL \\
  --security-opt=no-new-privileges --log-opt=max-size=2m --log-opt=max-file=2 \\
  --add-host=www.googleapis.com:199.36.153.8 --add-host=identitytoolkit.googleapis.com:199.36.153.8 \\
  --mount=type=bind,src=$socket,dst=/var/run/postgresql,readonly \\
  --mount=type=bind,src=$root/identity/tls/current,dst=/tls/current,readonly \\
  --mount=type=bind,src=/run/civiscope-credentials,dst=/run/civiscope-credentials,readonly \\
  --env-file=$directory/api.env $image
ExecStop=/usr/bin/docker stop --time 20 $network

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl restart civiscope-candidate-api.service
curl --silent --show-error --fail --retry 5 --retry-connrefused --max-time 5 \
  --cacert "$root/identity/ca/cert.pem" https://10.81.13.2:8443/ready >/dev/null
touch "$directory/active"
