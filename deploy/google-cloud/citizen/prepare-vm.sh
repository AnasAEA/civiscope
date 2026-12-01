#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 3 || ! "$1" =~ ^civiscope-citizen-[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
  echo "Usage: bash $0 <citizen-project-id> <new-output-directory> <integration-commit>" >&2
  exit 64
fi

project=$1
out=$2
commit=$(git rev-parse --verify "$3^{commit}")
integration=deploy/google-cloud/integration
auth=deploy/google-cloud/hosted-auth
mkdir "$out"
git show "$commit:$integration/postgres-startup.sh" > "$out/postgres-startup-citizen.sh"
git show "$commit:$integration/backup.sh" > "$out/backup-citizen.sh"
git show "$commit:$integration/install-identity.sh" > "$out/install-identity.sh"
git show "$commit:$integration/issue-private-tls.sh" > "$out/issue-private-tls.sh"
git show "$commit:$auth/project-lookup-token.sh" > "$out/project-lookup-token.sh"

python3 - "$project" "$out" <<'PY'
import re
import sys
from pathlib import Path

project, directory = sys.argv[1:]
out = Path(directory)


def edit(name, replacements):
    path = out / name
    contents = path.read_text()
    for pattern, replacement in replacements:
        contents, matches = re.subn(pattern, lambda _: replacement, contents, flags=re.M)
        if matches != 1:
            raise SystemExit(f"{name} changed upstream: expected one match for {pattern!r}")
    path.write_text(contents)


bucket_check = f'[[ "$bucket" = "{project}-backups" ]]'
edit(
    "postgres-startup-citizen.sh",
    [
        (
            r'^image=\$\(metadata civiscope-postgres-image\)$',
            'mode=$(metadata civiscope-boot-mode)\n'
            '[[ "$mode" = serve || "$mode" = restore ]]\n'
            'image=$(metadata civiscope-postgres-image)',
        ),
        (r'^\[\[ "\$bucket" =~ .+integration-backups\$\ \]\]$', bucket_check),
        (
            r'^\[\[ "\$registry" = europe-west9-docker\.pkg\.dev && .+\]\]$',
            rf'[[ "$image" =~ ^europe-west9-docker\.pkg\.dev/{project}/citizen/postgres@sha256:[a-f0-9]{{64}}$ ]]',
        ),
        (
            r'^install -d -m 0700 "\$data/pgdata" "\$data/operations"$',
            'operations=/var/lib/civiscope/operations\n'
            'install -d -m 0700 "$data/pgdata" "$operations"\n'
            'hba="$operations/pg_hba.conf"\n'
            'metadata civiscope-pg-hba > "$hba.new"\n'
            'test -s "$hba.new"\n'
            'chmod 0644 "$hba.new"\n'
            'mv -f "$hba.new" "$hba"',
        ),
        (r'^password="\$data/operations/postgres-password"$', 'password="$operations/postgres-password"'),
        # The initialization password file is read at startup, but existing PGDATA keeps its roles.
        (r'^  \[\[ ! -f "\$data/pgdata/PG_VERSION" \]\]\n', ""),
        (
            r'^if docker container inspect civiscope-postgres >/dev/null 2>&1 &&[\s\S]*?^fi\n',
            "",
        ),
        (
            r'^    -e POSTGRES_PASSWORD_FILE=',
            '    --mount "type=bind,source=$hba,target=/etc/civiscope-pg_hba.conf,readonly" \\\n'
            '    -e POSTGRES_PASSWORD_FILE=',
        ),
        (
            r'^    "\$image" -c "listen_addresses=" -c max_connections=24$',
            '    "$image" -c "listen_addresses=" -c hba_file=/etc/civiscope-pg_hba.conf \\\n'
            '    -c max_connections=24 -c reserved_connections=2 -c superuser_reserved_connections=3',
        ),
        (
            r'^docker exec -i --user postgres civiscope-postgres psql -d civiscope',
            'if [[ "$mode" = restore ]]; then\n'
            "  printf 'Civiscope recovery PostgreSQL is ready. Services and timers are held.\\n'\n"
            '  exit 0\n'
            'fi\n'
            'docker exec -i --user postgres civiscope-postgres psql -d civiscope',
        ),
        (
            r"^timeout 90 bash -c 'until docker exec --user postgres ",
            "timeout 90 bash -c 'until docker exec civiscope-postgres grep -qx postgres /proc/1/comm && docker exec --user postgres ",
        ),
        (r'^backup_file="\$data/operations/backup\.sh"$', 'backup_file="$operations/backup.sh"'),
        (r' > "\$data/operations/backup\.env"$', ' > "$operations/backup.env"'),
        (
            r'^EnvironmentFile=/mnt/disks/civiscope/operations/backup\.env$',
            'EnvironmentFile=/var/lib/civiscope/operations/backup.env',
        ),
        (
            r'^ExecStart=/bin/bash /mnt/disks/civiscope/operations/backup\.sh$',
            'ExecStart=/bin/bash /var/lib/civiscope/operations/backup.sh',
        ),
        (r'^ExecStart=.*candidate/active[^\n]*\n', ""),
        (
            r'^systemctl enable --now civiscope-backup.timer$',
            'if [[ -f "$operations/backup.active" ]]; then\n'
            '  systemctl enable --now civiscope-backup.timer\n'
            'fi',
        ),
        (r'\nif \[\[ -s "\$data/operations/identity/install-identity\.sh" \]\]; then[\s\S]*\Z', ""),
    ],
)

edit(
    "backup-citizen.sh",
    [
        (r'^ulimit -f 131072\n', ""),
        (r'^database=.*\ncase "\$database" in[\s\S]*?^esac$', f'[[ $# = 0 ]]\n{bucket_check}\ndatabase=civiscope'),
        (r'^name=.*$', 'name="citizen%2F$stamp"'),
        (
            r'^work=\$\(mktemp -d /mnt/disks/civiscope/operations/verify\.XXXXXXXX\)$',
            'data=/mnt/disks/civiscope\n'
            'mountpoint -q "$data"\n'
            'available_kib=$(df -Pk "$data" | awk \'NR == 2 {print $4}\')\n'
            'database_bytes=$(docker exec --user postgres civiscope-postgres psql -At -d "$database" \\\n'
            '  -c "SELECT pg_database_size(current_database())")\n'
            '[[ "$available_kib" =~ ^[0-9]+$ && "$database_bytes" =~ ^[0-9]+$ ]]\n'
            'if (( available_kib * 1024 < database_bytes * 4 + 536870912 )); then\n'
            '  echo "Insufficient disk space to dump, download and verify the backup." >&2\n'
            '  exit 1\n'
            'fi\n'
            'work=$(mktemp -d "$data/verify.XXXXXXXX")\n'
            'mkdir "$work/pgdata"',
        ),
        (
            r'^  for file in "\$work"/\*; do[\s\S]*?^  rmdir "\$work"$',
            '  rm -rf -- "$work"',
        ),
        (r'--data-binary "@\$1" --output /dev/null', '--data-binary "@$1"'),
        (
            r'^upload "\$work/archive" dump$',
            r'''upload "$work/archive" dump > "$work/upload.json"
generation=$(sed -nE 's/.*"generation"[[:space:]]*:[[:space:]]*"([0-9]+)".*/\1/p' "$work/upload.json")
[[ "$generation" =~ ^[0-9]+$ ]]''',
        ),
        (r'\?alt=media"', '?alt=media&generation=$generation"'),
        (r'--memory=384m', "--memory=768m"),
        (
            r'^  --tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=200m',
            '  --mount "type=bind,src=$work/pgdata,dst=/var/lib/postgresql/data"',
        ),
        (
            r'^if \[\[ "\$database" = civiscope_candidate \]\]; then[\s\S]*\Z',
            r'''query_restored() {
  docker exec --user postgres "$verifier" psql -At -v ON_ERROR_STOP=1 -d verified -c "$1"
}
revision=unmigrated
revision_table=$(query_restored "SELECT coalesce(to_regclass('public.alembic_version')::text, '')")
if [[ -n "$revision_table" ]]; then
  revision=$(query_restored "SELECT version_num FROM public.alembic_version")
  [[ "$revision" =~ ^[A-Za-z0-9_]+$ ]]
  [[ "$(query_restored "SELECT environment FROM public.database_environment")" = hosted ]]
  [[ "$(query_restored "SELECT mode FROM public.platform_mode")" = open ]]
fi
pg_version=$(query_restored "SHOW server_version_num")
printf '{"sha256":"%s","generation":"%s","revision":"%s","postgres_version":"%s","database":"%s","verified_at":"%s"}\n' \
  "$digest" "$generation" "$revision" "$pg_version" "$database" "$(date -u +%FT%TZ)" > "$work/marker"
upload "$work/marker" verified.json > /dev/null
printf 'Verified Civiscope backup citizen/%s.dump#%s (%s)\n' "$stamp" "$generation" "$digest"
''',
        ),
    ],
)

account = (
    r'^\[\[ "\$account" =~ .+\]\]$',
    f'[[ "$account" = "citizen-lookup@{project}.iam.gserviceaccount.com" ]]',
)
address = (r'10\.81\.13\.2', "10.82.13.2")
edit("project-lookup-token.sh", [account])
edit(
    "install-identity.sh",
    [
        account,
        address,
        (r'^directory=/mnt/disks/civiscope/operations/identity$', 'directory=/var/lib/civiscope/operations/identity'),
        (r'^After=network-online\.target$', "After=network-online.target google-startup-scripts.service"),
    ],
)
edit(
    "issue-private-tls.sh",
    [
        address,
        ("Civiscope integration staging CA", "Civiscope citizen API CA"),
        ("-days 35", "-days 90"),
        (
            r"-addext 'keyUsage=critical,keyCertSign,cRLSign'",
            "-addext 'keyUsage=critical,keyCertSign,cRLSign' -addext 'subjectKeyIdentifier=hash'",
        ),
        (r'^extendedKeyUsage=serverAuth$', 'extendedKeyUsage=serverAuth\nauthorityKeyIdentifier=keyid,issuer'),
        ("/CN=civiscope-integration-api.internal", "/CN=api.citizen.internal"),
        ("DNS:civiscope-integration-api.internal", "DNS:api.citizen.internal"),
    ],
)

(out / "citizen-backup-lifecycle.json").write_text(
    """{
  "rule": [
    {
      "action": {"type": "Delete"},
      "condition": {"age": 30, "isLive": true, "matchesPrefix": ["citizen/"]}
    },
    {
      "action": {"type": "Delete"},
      "condition": {"daysSinceNoncurrentTime": 1, "isLive": false, "matchesPrefix": ["citizen/"]}
    }
  ]
}
"""
)
PY

sed "s/@PROJECT@/$project/g" >> "$out/postgres-startup-citizen.sh" <<'BASH'

# COS recreates /etc on boot. The stateful boot disk holds service configuration.
# Live egress for the worker (deploy/google-cloud/live-egress) comes first, before any service
# starts: its boot step fences the worker bridge Docker brought back, and puts back a hold or an
# open live window (cutoff timer and drop-in), or contains the worker if the window ended. A hold
# keeps the worker stopped, whatever worker.active says, and so does a boot step that failed.
worker_held=false
if [[ -e "$operations/live-egress-hold" || -e "$operations/worker.active.held" ]]; then
  worker_held=true
fi
if [[ -r "$operations/live-egress/live-egress.sh" ]]; then
  # The drop-ins boot writes belong to this unit. Any failure here holds the worker, and never
  # stops the API from starting.
  if ! {
    install -m 0644 "$operations/civiscope-citizen-worker.service" /etc/systemd/system/ &&
      systemctl daemon-reload &&
      bash "$operations/live-egress/live-egress.sh" boot
  }; then
    worker_held=true
  fi
  if [[ -e "$operations/live-egress-hold" ]]; then
    worker_held=true
  fi
fi
if [[ -f "$operations/api.active" || -f "$operations/worker.active" ]]; then
  api_image=$(sed -n 's/^API_IMAGE=//p' "$operations/images.env")
  expected="europe-west9-docker.pkg.dev/@PROJECT@/citizen/api@sha256:"
  [[ "$api_image" = "$expected"* && "${api_image#"$expected"}" =~ ^[a-f0-9]{64}$ ]]
  if ! docker image inspect "$api_image" >/dev/null 2>&1; then
    timeout 120 docker pull "$api_image"
  fi
  services=()
  if [[ -f "$operations/api.active" ]]; then
    bash "$operations/identity/install-identity.sh" \
      citizen-lookup@@PROJECT@.iam.gserviceaccount.com 10.82.13.2
    services+=(civiscope-citizen-api.service)
  fi
  if [[ -f "$operations/worker.active" && "$worker_held" = false ]]; then
    services+=(civiscope-citizen-worker.service)
  fi
  if ((${#services[@]})); then
    for service in "${services[@]}"; do
      install -m 0644 "$operations/$service" /etc/systemd/system/
    done
    systemctl daemon-reload
    systemctl start --no-block "${services[@]}"
  fi
fi
BASH

cat > "$out/citizen-pg_hba.conf" <<'HBA'
# Only postgres uses peer authentication. Application logins use SCRAM on the citizen database.
local all postgres peer
local civiscope citizen_migrate,citizen_operator,citizen_api,citizen_read,citizen_worker scram-sha-256
local all all reject
HBA
chmod 0644 "$out/citizen-pg_hba.conf"

cat > "$out/citizen-api-network.sh" <<'BASH'
#!/bin/bash
set -euo pipefail

network=civiscope-citizen-api
subnet=172.30.85.0/28
if ! docker network inspect "$network" >/dev/null 2>&1; then
  docker network create --subnet "$subnet" "$network" >/dev/null
fi
[[ "$(docker network inspect --format '{{.Driver}} {{.EnableIPv6}} {{(index .IPAM.Config 0).Subnet}}' "$network")" \
  = "bridge false $subnet" ]]

# Install the egress rules before each container start, including after a host reboot.
chain=CIVISCOPE-CITIZEN-API
if ! iptables -w -S "$chain" >/dev/null 2>&1; then
  iptables -w -N "$chain"
fi
iptables -w -F "$chain"
iptables -w -A "$chain" -d 169.254.169.254/32 -j REJECT
iptables -w -A "$chain" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -w -A "$chain" -d 199.36.153.8/30 -p tcp --dport 443 -j RETURN
iptables -w -A "$chain" -j REJECT
if ! iptables -w -C DOCKER-USER -s "$subnet" -j "$chain" 2>/dev/null; then
  iptables -w -I DOCKER-USER 1 -s "$subnet" -j "$chain"
fi
BASH

cat > "$out/civiscope-citizen-api.service" <<'UNIT'
[Unit]
Description=Civiscope private citizen API
Requires=docker.service civiscope-identity-refresh.service
After=docker.service google-startup-scripts.service civiscope-identity-refresh.service
RequiresMountsFor=/mnt/disks/civiscope
StartLimitIntervalSec=120
StartLimitBurst=5

[Service]
EnvironmentFile=/var/lib/civiscope/operations/images.env
ExecStartPre=/usr/bin/docker exec --user postgres civiscope-postgres pg_isready -d civiscope
ExecStartPre=/bin/bash /var/lib/civiscope/operations/citizen-api-network.sh
ExecStartPre=/usr/bin/test -s /run/civiscope-credentials/firebase.json
ExecStart=/usr/bin/docker run --rm --pull=never --name=civiscope-citizen-api \
  --network=civiscope-citizen-api --publish=10.82.13.2:8443:8443 \
  --memory=768m --cpus=1 --pids-limit=96 --read-only \
  --cap-drop=ALL --security-opt=no-new-privileges --log-opt=max-size=2m --log-opt=max-file=2 \
  --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 \
  --add-host=www.googleapis.com:199.36.153.8 --add-host=identitytoolkit.googleapis.com:199.36.153.8 \
  --mount=type=bind,src=/run/civiscope-postgres,dst=/var/run/postgresql,readonly \
  --mount=type=bind,src=/run/civiscope-credentials,dst=/run/civiscope-credentials,readonly \
  --mount=type=bind,src=/var/lib/civiscope/operations/identity/tls/current,dst=/tls/current,readonly \
  --env-file=/var/lib/civiscope/operations/api.env \
  ${API_IMAGE} -m uvicorn civiscope_api.main:create_app --factory --host 0.0.0.0 --port 8443 \
  --ssl-certfile /tls/current/cert.pem --ssl-keyfile /tls/current/key.pem --limit-concurrency 24 --no-access-log
ExecStop=/usr/bin/docker stop --time 45 civiscope-citizen-api
TimeoutStopSec=60
Restart=always
RestartSec=3s

[Install]
WantedBy=multi-user.target
UNIT

cat > "$out/civiscope-citizen-worker.service" <<'UNIT'
[Unit]
Description=Civiscope citizen investigation worker
Requires=docker.service
After=docker.service google-startup-scripts.service
RequiresMountsFor=/mnt/disks/civiscope
StartLimitIntervalSec=120
StartLimitBurst=5

[Service]
EnvironmentFile=/var/lib/civiscope/operations/images.env
ExecStartPre=/usr/bin/docker exec --user postgres civiscope-postgres pg_isready -d civiscope
ExecStart=/usr/bin/docker run --rm --pull=never --name=civiscope-citizen-worker \
  --network=none --memory=2g --cpus=1.5 --pids-limit=128 --read-only \
  --cap-drop=ALL --security-opt=no-new-privileges --log-opt=max-size=2m --log-opt=max-file=2 \
  --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777 \
  --mount=type=bind,src=/run/civiscope-postgres,dst=/var/run/postgresql,readonly \
  --env-file=/var/lib/civiscope/operations/worker.env \
  ${API_IMAGE} -m civiscope_api.worker
ExecStop=/usr/bin/docker stop --time 45 civiscope-citizen-worker
TimeoutStopSec=60
Restart=always
RestartSec=3s

[Install]
WantedBy=multi-user.target
UNIT

for script in "$out"/*.sh; do
  bash -n "$script"
done
printf 'Prepared local citizen VM files in %s from %s.\n' "$out" "$commit"
