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
        (r'^\[\[ "\$bucket" =~ .+integration-backups\$\ \]\]$', bucket_check),
        (
            r'^\[\[ "\$registry" = europe-west9-docker\.pkg\.dev && .+\]\]$',
            rf'[[ "$image" =~ ^europe-west9-docker\.pkg\.dev/{project}/citizen/postgres@sha256:[a-f0-9]{{64}}$ ]]',
        ),
        (r'storage\.googleapis\.com"', 'storage.googleapis.com secretmanager.googleapis.com"'),
        (r'^ExecStart=.*candidate/active[^\n]*\n', ""),
        (r'\nif \[\[ -s "\$data/operations/identity/install-identity\.sh" \]\]; then[\s\S]*\Z', ""),
    ],
)

edit(
    "backup-citizen.sh",
    [
        (r'^ulimit -f 131072$', "ulimit -f 262144"),
        (r'^database=.*\ncase "\$database" in[\s\S]*?^esac$', f'[[ $# = 0 ]]\n{bucket_check}\ndatabase=civiscope'),
        (r'^name=.*$', 'name="citizen%2F$stamp"'),
        (r'--data-binary "@\$1" --output /dev/null', '--data-binary "@$1"'),
        (
            r'^upload "\$work/archive" dump$',
            r'''upload "$work/archive" dump > "$work/upload.json"
generation=$(sed -nE 's/.*"generation"[[:space:]]*:[[:space:]]*"([0-9]+)".*/\1/p' "$work/upload.json")
[[ "$generation" =~ ^[0-9]+$ ]]''',
        ),
        (r'\?alt=media"', '?alt=media&generation=$generation"'),
        (r'--memory=384m', "--memory=768m"),
        (r'size=200m', "size=512m"),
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
        (r'^After=network-online\.target$', "After=network-online.target google-startup-scripts.service"),
    ],
)
edit(
    "issue-private-tls.sh",
    [
        address,
        ("Civiscope integration staging CA", "Civiscope citizen API CA"),
        ("-days 35", "-days 90"),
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

# COS recreates /etc on boot. The data disk holds the authorized service configuration.
operations="$data/operations"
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
  if [[ -f "$operations/worker.active" ]]; then
    services+=(civiscope-citizen-worker.service)
  fi
  for service in "${services[@]}"; do
    install -m 0644 "$operations/$service" /etc/systemd/system/
  done
  systemctl daemon-reload
  systemctl start --no-block "${services[@]}"
fi
BASH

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
EnvironmentFile=/mnt/disks/civiscope/operations/images.env
ExecStartPre=/usr/bin/docker exec --user postgres civiscope-postgres pg_isready -d civiscope
ExecStartPre=/bin/bash /mnt/disks/civiscope/operations/citizen-api-network.sh
ExecStartPre=/usr/bin/test -s /run/civiscope-credentials/firebase.json
ExecStart=/usr/bin/docker run --rm --pull=never --name=civiscope-citizen-api \
  --network=civiscope-citizen-api --publish=10.82.13.2:8443:8443 \
  --memory=768m --cpus=1 --pids-limit=96 --read-only \
  --cap-drop=ALL --security-opt=no-new-privileges --log-opt=max-size=2m --log-opt=max-file=2 \
  --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 \
  --add-host=www.googleapis.com:199.36.153.8 --add-host=identitytoolkit.googleapis.com:199.36.153.8 \
  --mount=type=bind,src=/run/civiscope-postgres,dst=/var/run/postgresql,readonly \
  --mount=type=bind,src=/run/civiscope-credentials,dst=/run/civiscope-credentials,readonly \
  --mount=type=bind,src=/mnt/disks/civiscope/operations/identity/tls/current,dst=/tls/current,readonly \
  --env-file=/mnt/disks/civiscope/operations/api.env \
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
EnvironmentFile=/mnt/disks/civiscope/operations/images.env
ExecStartPre=/usr/bin/docker exec --user postgres civiscope-postgres pg_isready -d civiscope
ExecStart=/usr/bin/docker run --rm --pull=never --name=civiscope-citizen-worker \
  --network=none --memory=2g --cpus=1.5 --pids-limit=128 --read-only \
  --cap-drop=ALL --security-opt=no-new-privileges --log-opt=max-size=2m --log-opt=max-file=2 \
  --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777 \
  --mount=type=bind,src=/run/civiscope-postgres,dst=/var/run/postgresql,readonly \
  --env-file=/mnt/disks/civiscope/operations/worker.env \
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
