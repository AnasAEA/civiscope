#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 1 || ! "$1" =~ ^[a-f0-9]{40}$ ]]; then
  echo "Usage: bash $0 <full candidate commit SHA>" >&2
  exit 64
fi

source_sha=$(git rev-parse --verify "$1^{commit}")
source_tree=$(git rev-parse "$source_sha^{tree}")
repo=$(git rev-parse --show-toplevel)
prepare_vm="$repo/deploy/google-cloud/citizen/prepare-vm.sh"
preflight_project=civiscope-citizen-preflight
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{(index .Endpoints "docker").Host}}')
if [[ "$endpoint" != unix://* ]]; then
  echo "Preflight requires a local Docker Unix socket, got $endpoint." >&2
  exit 1
fi
docker_local=(docker --context "$context")

work=$(mktemp -d)
run_id="${work##*.}"
image="civiscope-citizen-api:preflight-${source_sha:0:7}-$run_id"
web_image="civiscope-citizen-web:preflight-${source_sha:0:7}-$run_id"
web="citizen-preflight-web-$run_id"
api="citizen-preflight-http-api-$run_id"
identity_volume="citizen-preflight-identity-$run_id"

cleanup() {
  "${docker_local[@]}" rm -fv "$web" "$api" >/dev/null 2>&1 || true
  "${docker_local[@]}" volume rm "$identity_volume" >/dev/null 2>&1 || true
  for purpose in source upgrade restore; do
    "${docker_local[@]}" rm -fv "citizen-preflight-$purpose-$run_id" >/dev/null 2>&1 || true
    "${docker_local[@]}" volume rm "citizen-preflight-socket-$purpose-$run_id" >/dev/null 2>&1 || true
  done
  rm -rf -- "$work"
}
trap cleanup EXIT

printf 'Source %s, tree %s\n' "$source_sha" "$source_tree"
(
  cd "$repo"
  bash deploy/google-cloud/citizen/prepare-build.sh "$source_sha" "$work/source"
  bash "$prepare_vm" "$preflight_project" "$work/vm" "$source_sha"
)
if grep -nF '/mnt/disks/civiscope/operations' "$work/vm/"*.sh "$work/vm/"*.service; then
  echo 'A generated citizen VM file still uses the obsolete operations path.' >&2
  exit 1
fi
# Match the literal mode test in the generated startup script.
# shellcheck disable=SC2016
restore_check='if [[ "$mode" = restore ]]; then'
startup="$work/vm/postgres-startup-citizen.sh"
restore_guard=$(awk -v check="$restore_check" '$0 == check { found = 1 } found { print } found && $0 == "fi" { exit }' "$startup")
grep -qxF '  exit 0' <<< "$restore_guard"
restore_line=$(grep -nxF "$restore_check" "$startup" | cut -d: -f1)
for side_effect in 'CREATE SCHEMA IF NOT EXISTS civiscope_ops' 'civiscope-backup.timer' \
  'install-identity.sh' 'systemctl start --no-block'; do
  side_effect_line=$(grep -nFm1 "$side_effect" "$startup" | cut -d: -f1)
  test "$restore_line" -lt "$side_effect_line"
done
printf '%s\n' 'Generated bundle uses boot-disk operations paths. Restore exits before schema creation and service activation.'
# shellcheck source=/dev/null
source "$work/source/source.env"
postgres_base=$CIVISCOPE_POSTGRES_IMAGE
cd "$work/source"
"${docker_local[@]}" build --platform linux/amd64 --build-arg HOSTED_READER_BUILD_PROFILE=synthetic \
  -f citizen-web.Dockerfile -t "$web_image" .
"${docker_local[@]}" build --platform linux/amd64 \
  -f deploy/google-cloud/integration/private-api.Dockerfile -t "$image" apps/api
if ! "${docker_local[@]}" image inspect --platform linux/amd64 "$postgres_base" >/dev/null 2>&1; then
  "${docker_local[@]}" pull --platform linux/amd64 "$postgres_base"
fi
for ref in "$web_image" "$image" "$postgres_base"; do
  printf '%s ' "$ref"
  "${docker_local[@]}" image inspect --platform linux/amd64 --format '{{.Os}}/{{.Architecture}} {{.Id}}' "$ref"
done
start_postgres() {
  local purpose=$1
  pg="citizen-preflight-$purpose-$run_id"
  socket="citizen-preflight-socket-$purpose-$run_id"
  "${docker_local[@]}" volume create "$socket" >/dev/null
  "${docker_local[@]}" run --detach --rm --pull=never --platform linux/amd64 \
    --name "$pg" --network none --memory=1g --cpus=1.25 \
    --mount "type=volume,source=$socket,target=/var/run/postgresql" \
    --mount "type=bind,source=$work/vm/citizen-pg_hba.conf,target=/etc/civiscope-pg_hba.conf,readonly" \
    -e POSTGRES_DB=civiscope -e POSTGRES_PASSWORD=local-only-preflight \
    -e 'POSTGRES_INITDB_ARGS=--auth-local=peer --auth-host=scram-sha-256' \
    "$postgres_base" -c listen_addresses= -c hba_file=/etc/civiscope-pg_hba.conf \
    -c max_connections=24 -c reserved_connections=2 -c superuser_reserved_connections=3 >/dev/null

  local attempt
  # The temporary initdb postmaster may accept socket connections before initialization finishes.
  for ((attempt = 1; attempt <= 40; attempt++)); do
    if "${docker_local[@]}" exec "$pg" grep -qx postgres /proc/1/comm &&
      pgsql -c 'SELECT 1' </dev/null >/dev/null 2>&1; then
      return
    fi
    sleep 1
  done
  echo "PostgreSQL did not become ready for $purpose." >&2
  return 1
}

pgsql() {
  "${docker_local[@]}" exec -i --user postgres "$pg" psql -X -qAt -v ON_ERROR_STOP=1 -d civiscope "$@"
}

bootstrap_roles() {
  pgsql <<'SQL'
CREATE ROLE citizen_migrate LOGIN PASSWORD 'local-migrate';
CREATE ROLE citizen_operator LOGIN PASSWORD 'local-operator';
CREATE ROLE citizen_api LOGIN PASSWORD 'local-api';
CREATE ROLE citizen_read LOGIN PASSWORD 'local-read';
CREATE ROLE citizen_worker LOGIN PASSWORD 'local-worker';
ALTER DATABASE civiscope OWNER TO citizen_migrate;
REVOKE CONNECT, TEMPORARY ON DATABASE civiscope, postgres, template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE civiscope TO citizen_migrate, citizen_operator, citizen_api, citizen_read, citizen_worker;
GRANT pg_use_reserved_connections TO citizen_operator;
SQL
}

apply_grants() {
  pgsql < deploy/hosted-api/hosted-runtime-grants.sql
  pgsql <<'SQL'
GRANT civiscope_runtime TO citizen_api;
GRANT civiscope_read_only TO citizen_read;
GRANT civiscope_operator TO citizen_operator;
SQL
  pgsql < "$repo/deploy/google-cloud/citizen/worker-grants.sql"
}

for role in migrate operator api read worker; do
  printf 'DATABASE_URL=postgresql://citizen_%s:local-%s@localhost/civiscope?host=/var/run/postgresql\n' \
    "$role" "$role" > "civiscope-$role.env"
done
cat > common.env <<'ENV'
CHECKPOINT_ENVIRONMENT=hosted
HOSTED_API_ENABLED=true
HOSTED_PARTICIPATION=open
HOSTED_IDENTITY_PROJECT_ID=civiscope-citizen-preflight
HOSTED_WORKLOAD_AUDIENCE=https://api.citizen.internal
HOSTED_WORKLOAD_SUBJECT=123456789
HOSTED_TERMS_VERSION=local-preflight
ENV
cat > writes.env <<'ENV'
HOSTED_ACCESS_MODE=read_write
HOSTED_RELEASE_STAGE=rehearsal
HOSTED_SOURCE_PROFILES=["citizen-fixture"]
HOSTED_FIXTURE_COLLECTION=true
HOSTED_REGISTRATION_ENABLED=true
RECEIPT_SIGNING_KEY=local-preflight-fixture-key-only-000000
ENV
runtime() {
  local login_file=$1
  shift
  "${docker_local[@]}" run -i --rm --pull=never --platform linux/amd64 --network none --read-only --cap-drop=ALL --security-opt=no-new-privileges \
    --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777 \
    --mount "type=volume,source=$socket,target=/var/run/postgresql,readonly" \
    --env-file "$login_file" --env-file common.env "$@"
}
start_postgres upgrade
bootstrap_roles
runtime civiscope-migrate.env "$image" -m alembic upgrade 0010_public_request_refs
runtime civiscope-migrate.env "$image" -m alembic upgrade 0011_citizen_platform
runtime civiscope-migrate.env "$image" -m alembic downgrade 0010_public_request_refs
runtime civiscope-migrate.env "$image" -m alembic upgrade head
test "$(pgsql -c 'SELECT version_num FROM alembic_version' </dev/null)" = 0011_citizen_platform

start_postgres source
bootstrap_roles
runtime civiscope-migrate.env "$image" -m alembic upgrade head
test "$(pgsql -c 'SELECT version_num FROM alembic_version' </dev/null)" = 0011_citizen_platform
apply_grants
pgsql <<'SQL'
CREATE SCHEMA civiscope_ops;
CREATE TABLE civiscope_ops.backup_probe (id integer PRIMARY KEY);
INSERT INTO civiscope_ops.backup_probe VALUES (1);
SQL
test "$(pgsql -c "SELECT pg_has_role('citizen_operator', 'pg_use_reserved_connections', 'MEMBER'), pg_has_role('citizen_api', 'pg_use_reserved_connections', 'MEMBER'), current_setting('reserved_connections'), current_setting('superuser_reserved_connections')" </dev/null)" = 't|f|2|3'
test "$(pgsql -c "SELECT pg_has_role('citizen_worker', 'civiscope_runtime', 'MEMBER'), has_table_privilege('citizen_worker','receipts','SELECT'), has_table_privilege('citizen_worker','moderation_actions','INSERT'), has_function_privilege('citizen_worker','register_citizen(text,text,text,text)','EXECUTE')" </dev/null)" = 'f|f|f|f'
printf '%s\n' 'DATABASE_URL=postgresql://citizen_api:local-api@localhost/postgres?host=/var/run/postgresql' > other-database.env
if runtime other-database.env "$image" -c \
  'import os, psycopg; psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=2).close()' \
  > other-database.log 2>&1; then
  echo 'The API login could connect to the postgres database.' >&2
  exit 1
fi
grep -Fq 'pg_hba.conf rejects connection' other-database.log
runtime civiscope-operator.env "$image" -m civiscope_api.hosted.operator mark-hosted
runtime civiscope-operator.env "$image" -m civiscope_api.hosted.operator mark-open
runtime civiscope-operator.env "$image" -m civiscope_api.hosted.operator add-issuer \
  --project civiscope-citizen-preflight --label citizen
runtime civiscope-api.env --env-file writes.env "$image" - <<'PY'
from time import time
from unittest.mock import patch

from fastapi.testclient import TestClient

from civiscope_api.checkpoint_corpus import load_corpus
from civiscope_api.hosted.sources import CITIZEN_FIXTURE_FAMILY
from civiscope_api.hosted_identity import HostedIdentity, HostedSubject
from civiscope_api.main import create_app

corpus = load_corpus(CITIZEN_FIXTURE_FAMILY)
seed = corpus.seed_urls[0]
issuer = "https://securetoken.google.com/civiscope-citizen-preflight"
with patch.object(HostedIdentity, "authenticate", lambda self, h: HostedSubject(issuer, h["x-local-subject"], int(time()))):
    with TestClient(create_app()) as client:
        ready = client.get("/ready")
        assert ready.status_code == 200, ready.text
        results = {}
        for subject in ("offline-alice", "offline-bob"):
            h = {"x-local-subject": subject}
            reg = client.post("/me/registration", headers=h, json={"terms_version": "local-preflight", "locale": "en"})
            assert reg.status_code == 201, reg.text
            body = {"collection_id": "citizen-fixture", "submitted_url": seed, "title": "Offline socket preflight", "idempotency_key": f"preflight_{subject}"}
            res = client.post("/investigations", headers=h, json=body)
            assert res.status_code == 202, res.text
            assert client.post("/investigations", headers=h, json=body).json() == res.json()
            results[subject] = res.json()
        assert results["offline-alice"]["created"]
        assert not results["offline-bob"]["created"]
        assert results["offline-alice"]["investigation_id"] == results["offline-bob"]["investigation_id"]
        other_receipt = results["offline-alice"]["receipt_id"]
        assert client.get(f"/receipts/{other_receipt}", headers={"x-local-subject": "offline-bob"}).status_code == 404
print(f"Socket API ready. {len(corpus.seed_urls)} corpus seeds. Created and joined one job group; replay and receipt isolation passed with local test identity.")
PY
for _ in 1 2 3 4; do
  runtime civiscope-worker.env --env-file writes.env --memory=2g --cpus=1.5 "$image" -m civiscope_api.worker --once
done
jobs=$(pgsql -c 'SELECT kind, status, count(*) FROM investigation_jobs GROUP BY kind, status ORDER BY kind, status' </dev/null)
printf '%s\n' "$jobs"
test "$(pgsql -c 'SELECT count(*) FROM investigations WHERE current_version_record_id IS NOT NULL' </dev/null)" = 1
test "$(pgsql -c "SELECT count(*) FROM investigation_jobs WHERE status IN ('queued', 'running', 'failed')" </dev/null)" = 0
if runtime civiscope-migrate.env "$image" -m alembic downgrade 0010_public_request_refs \
  > downgrade.log 2>&1; then
  echo 'Populated open database allowed a downgrade.' >&2
  exit 1
fi
grep -F 'Refusing destructive downgrade of 0011_citizen_platform' downgrade.log
capture_state() {
  pgsql <<'SQL'
SELECT (SELECT version_num FROM alembic_version),
  (SELECT environment FROM database_environment),
  (SELECT mode FROM platform_mode),
  (SELECT id FROM civiscope_ops.backup_probe),
  (SELECT count(*) FROM receipts),
  (SELECT count(*) FROM artifact_versions),
  (SELECT count(*) FROM investigations WHERE current_version_record_id IS NOT NULL),
  has_function_privilege('citizen_read', 'register_citizen(text,text,text,text)', 'EXECUTE'),
  has_function_privilege('citizen_api', 'register_citizen(text,text,text,text)', 'EXECUTE');
SQL
}
capture_state > source-state.txt
"${docker_local[@]}" exec --user postgres "$pg" pg_dump -Fc --no-owner --no-acl -d civiscope > local-fixture.dump
start_postgres restore
bootstrap_roles
test "$(pgsql -c "SELECT to_regnamespace('civiscope_ops') IS NULL" </dev/null)" = t
"${docker_local[@]}" exec -i --user postgres "$pg" pg_restore --exit-on-error --no-owner --no-acl \
  --role=citizen_migrate -d civiscope < local-fixture.dump
apply_grants
capture_state > restored-state.txt
cmp source-state.txt restored-state.txt
printf '%s\n' 'Fresh migration and upgrade/downgrade passed. Separate cluster restore (revision, environment, platform, probe, receipts, artifacts, published cases, read/API callable):'
cat restored-state.txt
runtime civiscope-read.env -e HOSTED_ACCESS_MODE=read_only "$image" - <<'PY'
from fastapi.testclient import TestClient
from civiscope_api.main import create_app
with TestClient(create_app()) as client:
    assert client.get("/ready").status_code == 200
    assert client.get("/admin/accounts").json()["detail"] == "Hosted access is read-only"
    assert client.post("/me/registration").status_code == 403
print("Restored DB starts with actual read-only SQL login; registration and admin reads refused.")
PY

"${docker_local[@]}" volume create "$identity_volume" >/dev/null
"${docker_local[@]}" run -i --rm --pull=never --platform linux/amd64 --network none \
  --user 0:0 --entrypoint /bin/bash --tmpfs /mnt/disks/civiscope \
  --mount "type=bind,source=$work/vm,target=/bundle,readonly" \
  --mount "type=volume,source=$identity_volume,target=/var/lib/civiscope/operations/identity" \
  "$image" -seu -o pipefail -- "$preflight_project" <<'BASH'
identity=/var/lib/civiscope/operations/identity
account="citizen-lookup@${1}.iam.gserviceaccount.com"
install -m 0400 /bundle/{install-identity,issue-private-tls,project-lookup-token}.sh "$identity/"

# Observe the systemd requests without starting the metadata-dependent timer.
mkdir /tmp/preflight-bin
cat > /tmp/preflight-bin/systemctl <<'SH'
#!/bin/sh
printf '%s\n' "$*" >> /tmp/systemctl-calls
SH
chmod 0700 /tmp/preflight-bin/systemctl
export PATH="/tmp/preflight-bin:$PATH"
mkdir -p /etc/systemd/system
bash "$identity/install-identity.sh" "$account" 10.82.13.2
leaf=$(readlink "$identity/tls/current")
bash "$identity/install-identity.sh" "$account" 10.82.13.2
test "$(readlink "$identity/tls/current")" = "$leaf"
test "$(stat -Lc '%a %u %g' "$identity/tls/current/key.pem")" = '440 0 10001'
unit=/etc/systemd/system/civiscope-identity-refresh.service
grep -qxF "RequiresMountsFor=$identity" "$unit"
grep -qxF "ExecStart=/bin/bash $identity/project-lookup-token.sh $account" "$unit"
grep -qxF 'After=network-online.target google-startup-scripts.service' "$unit"
grep -qxF 'OnUnitActiveSec=2m' /etc/systemd/system/civiscope-identity-refresh.timer
printf '%s\n' daemon-reload 'enable --now civiscope-identity-refresh.timer' \
  daemon-reload 'enable --now civiscope-identity-refresh.timer' | cmp - /tmp/systemctl-calls
install -m 0444 "$identity/ca/cert.pem" "$identity/tls/ca.pem"
printf '%s\n' 'Generated identity installer created and reused the private TLS leaf, with correct systemd paths and key permissions.'
BASH
runtime civiscope-read.env --detach --name "$api" -e HOSTED_ACCESS_MODE=read_only \
  --mount "type=volume,source=$identity_volume,target=/tls,volume-subpath=tls,readonly" "$image" >/dev/null
"${docker_local[@]}" exec -i "$api" /srv/civiscope/apps/api/.venv/bin/python - <<'PY'
import http.client
import json
import socket
import ssl
import time


def get_ready(context, hostname):
    with socket.create_connection(("127.0.0.1", 8443), timeout=2) as tcp:
        with context.wrap_socket(tcp, server_hostname=hostname) as connection:
            connection.sendall(b"GET /ready HTTP/1.1\r\nHost: api.citizen.internal\r\nConnection: close\r\n\r\n")
            response = http.client.HTTPResponse(connection)
            response.begin()
            return response.status, json.loads(response.read())


trusted = ssl.create_default_context(cafile="/tls/ca.pem")
for attempt in range(40):
    try:
        status, payload = get_ready(trusted, "api.citizen.internal")
        assert status == 200 and payload["access_mode"] == "read_only", payload
        break
    except ConnectionRefusedError:
        time.sleep(0.25)
else:
    raise RuntimeError("Private API never became ready over TLS")
for context, name in ((trusted, "wrong.citizen.internal"), (ssl.create_default_context(), "api.citizen.internal")):
    try:
        get_ready(context, name)
    except ssl.SSLCertVerificationError:
        continue
    raise AssertionError(f"Private TLS unexpectedly accepted {name}")
print("Private TLS checks passed: correct SAN and CA, wrong hostname and untrusted CA rejected.")
PY

"${docker_local[@]}" run --detach --rm --pull=never --platform linux/amd64 --network none \
  --name "$web" --memory=512m --cpus=1 \
  -e HOSTED_CITIZEN_ENABLED=true -e HOSTED_WORKSPACE_ENABLED=false \
  -e HOSTED_WORKSPACE_WRITES_ENABLED=false -e HOSTED_PUBLIC_REQUESTS_ENABLED=false \
  -e HOSTED_WEB_ORIGIN=https://citizen.example.test \
  -e HOSTED_SYNTHETIC_ORIGIN=https://citizen.example.test \
  -e HOSTED_READ_ONLY_ORIGIN=https://reader.example.test \
  -e HOSTED_PRIVATE_API_ORIGIN=https://api.citizen.internal:8443 \
  -e HOSTED_WORKLOAD_AUDIENCE=https://api.citizen.internal \
  -e HOSTED_FIREBASE_WEB_API_KEY=local-preflight-placeholder \
  -e HOSTED_FIREBASE_AUTH_DOMAIN=citizen-preflight.firebaseapp.com \
  -e HOSTED_FIREBASE_PROJECT_ID=civiscope-citizen-preflight \
  -e HOSTED_CITIZEN_TERMS_VERSION=local-preflight \
  -e 'HOSTED_SYNTHETIC_AUTH_ORIGINS={"connect":["https://identitytoolkit.googleapis.com","https://securetoken.googleapis.com","https://citizen-preflight.firebaseapp.com"],"script":["https://apis.google.com"],"frame":"https://citizen-preflight.firebaseapp.com"}' \
  "$web_image" >/dev/null

"${docker_local[@]}" exec -i "$web" node - <<'JS'
const assert = require("node:assert/strict");
const { request } = require("node:http");
const { setTimeout: delay } = require("node:timers/promises");
const host = "citizen.example.test";

function fetchLocal(path, { method = "GET", headers = {} } = {}) {
  return new Promise((resolve, reject) => {
    const req = request({
      hostname: "127.0.0.1", port: 8080, path, method,
      headers: { Host: host, ...headers },
    }, res => {
      res.resume();
      res.on("end", () => resolve(res));
      res.on("error", reject);
    });
    req.on("error", reject);
    req.end();
  });
}

(async () => {
  for (let attempt = 0; attempt < 30; attempt++) {
    try {
      if ((await fetchLocal("/healthz")).statusCode === 200) break;
    } catch (error) {
      if (error.code !== "ECONNREFUSED") throw error;
    }
    await delay(200);
  }
  assert.equal((await fetchLocal("/healthz")).statusCode, 200);
  const first = await fetchLocal("/account/action");
  const second = await fetchLocal("/account/action");
  assert.equal(first.statusCode, 200);
  assert.equal(second.statusCode, 200);
  assert.equal(first.headers["referrer-policy"], "no-referrer");
  assert.equal(first.headers["cache-control"], "no-store");
  const csp = first.headers["content-security-policy"];
  assert.match(csp, /'nonce-[^']+'/);
  assert.notEqual(csp, second.headers["content-security-policy"]);
  assert.doesNotMatch(csp, /unsafe-inline|unsafe-eval|\*/);
  assert.match(csp, /script-src [^;]+https:\/\/apis\.google\.com/);
  assert.match(csp, /frame-src https:\/\/citizen-preflight\.firebaseapp\.com/);
  assert.match(csp, /connect-src [^;]+https:\/\/identitytoolkit\.googleapis\.com https:\/\/securetoken\.googleapis\.com https:\/\/citizen-preflight\.firebaseapp\.com/);
  assert.equal((await fetchLocal("/login")).statusCode, 200);
  assert.equal((await fetchLocal("/login", { headers: { Host: "other.example.test" } })).statusCode, 404);
  assert.equal((await fetchLocal("/api/workspace/me")).statusCode, 401);
  const registration = await fetchLocal("/api/workspace/me/registration", {
    method: "POST", headers: { Origin: "https://" + host },
  });
  assert.equal(registration.statusCode, 404);
  assert.equal((await fetchLocal("/readyz")).statusCode, 503);
  assert.equal((await fetchLocal("/demo")).statusCode, 404);
  console.log("Standalone web checks passed: Host, CSP, no-store, write-off and demo exclusion.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
JS
