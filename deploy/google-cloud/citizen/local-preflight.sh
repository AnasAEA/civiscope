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
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{(index .Endpoints "docker").Host}}')
if [[ "$endpoint" != unix://* ]]; then
  echo "Preflight requires a local Docker Unix socket, got $endpoint." >&2
  exit 1
fi
docker_local=(docker --context "$context")

node_base=node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb
postgres_base=postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b
work=$(mktemp -d)
run_id="${work##*.}"
image="civiscope-citizen-api:preflight-${source_sha:0:7}-$run_id"
web_image="civiscope-citizen-web:preflight-${source_sha:0:7}-$run_id"
pg="citizen-preflight-pg-$run_id"
web="citizen-preflight-web-$run_id"
socket="citizen-preflight-socket-$run_id"

cleanup() {
  "${docker_local[@]}" rm -fv "$web" "$pg" >/dev/null 2>&1 || true
  "${docker_local[@]}" volume rm "$socket" >/dev/null 2>&1 || true
  rm -rf -- "$work"
}
trap cleanup EXIT

printf 'Source %s, tree %s\n' "$source_sha" "$source_tree"
git -C "$repo" archive "$source_sha" apps/api apps/web deploy/google-cloud/reader.Dockerfile \
  deploy/google-cloud/integration/private-api.Dockerfile deploy/hosted-api/hosted-runtime-grants.sql \
  | (umask 022; tar -x -C "$work")
(
  cd "$repo"
  bash "$prepare_vm" civiscope-citizen-preflight "$work/vm" "$source_sha"
)
cd "$work"
sed "s|^FROM node:22-bookworm-slim|FROM $node_base|" deploy/google-cloud/reader.Dockerfile \
  > citizen-web.Dockerfile
"${docker_local[@]}" build --platform linux/amd64 --build-arg HOSTED_READER_BUILD_PROFILE=synthetic \
  -f citizen-web.Dockerfile -t "$web_image" .
"${docker_local[@]}" build --platform linux/amd64 \
  -f deploy/google-cloud/integration/private-api.Dockerfile -t "$image" apps/api
"${docker_local[@]}" pull --platform linux/amd64 "$postgres_base"
for ref in "$web_image" "$image" "$postgres_base"; do
  printf '%s ' "$ref"
  "${docker_local[@]}" image inspect --platform linux/amd64 --format '{{.Os}}/{{.Architecture}} {{.Id}}' "$ref"
done
"${docker_local[@]}" volume create "$socket" >/dev/null
"${docker_local[@]}" run --detach --rm --pull=never --platform linux/amd64 --name "$pg" --network none --memory=1g --cpus=1.25 \
  --mount "type=volume,source=$socket,target=/var/run/postgresql" \
  -e POSTGRES_DB=civiscope -e POSTGRES_PASSWORD=local-only-preflight \
  -e 'POSTGRES_INITDB_ARGS=--auth-local=peer --auth-host=scram-sha-256' \
  "$postgres_base" -c listen_addresses= -c max_connections=24 >/dev/null

pgsql() {
  local database=$1
  shift
  "${docker_local[@]}" exec -i --user postgres "$pg" psql -X -qAt -v ON_ERROR_STOP=1 -d "$database" "$@"
}
for ((attempt = 1; attempt <= 40; attempt++)); do
  if pgsql civiscope -c 'SELECT 1' </dev/null >/dev/null 2>&1; then break; fi
  sleep 1
done
pgsql civiscope <<'SQL'
CREATE ROLE citizen_migrate LOGIN PASSWORD 'local-migrate';
CREATE ROLE citizen_operator LOGIN PASSWORD 'local-operator';
CREATE ROLE citizen_api LOGIN PASSWORD 'local-api';
CREATE ROLE citizen_read LOGIN PASSWORD 'local-read';
CREATE ROLE citizen_worker LOGIN PASSWORD 'local-worker';
ALTER DATABASE civiscope OWNER TO citizen_migrate;
REVOKE CONNECT, TEMPORARY ON DATABASE civiscope FROM PUBLIC;
GRANT CONNECT ON DATABASE civiscope TO citizen_migrate, citizen_operator, citizen_api, citizen_read, citizen_worker;
CREATE DATABASE upgradecheck OWNER citizen_migrate;
SQL
"${docker_local[@]}" exec -i --user postgres "$pg" sh -s <<'SH'
  pg_hba="$PGDATA/pg_hba.conf"
  { printf "local all postgres peer\nlocal civiscope all scram-sha-256\nlocal upgradecheck citizen_migrate scram-sha-256\nlocal recovered all scram-sha-256\n"; cat "$pg_hba"; } > "$pg_hba.new"
  mv "$pg_hba.new" "$pg_hba"
  pg_ctl reload -D "$PGDATA" >/dev/null
SH
for role in operator api worker; do
  printf 'DATABASE_URL=postgresql://citizen_%s:local-%s@localhost/civiscope?host=/var/run/postgresql\n' \
    "$role" "$role" > "civiscope-$role.env"
done
printf '%s\n' 'DATABASE_URL=postgresql://citizen_read:local-read@localhost/recovered?host=/var/run/postgresql' \
  > recovered-read.env
for database in civiscope upgradecheck; do
  printf 'DATABASE_URL=postgresql://citizen_migrate:local-migrate@localhost/%s?host=/var/run/postgresql\n' "$database" > "$database-migrate.env"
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
runtime civiscope-migrate.env "$image" -m alembic upgrade head
runtime upgradecheck-migrate.env "$image" -m alembic upgrade 0010_public_request_refs
runtime upgradecheck-migrate.env "$image" -m alembic upgrade 0011_citizen_platform
runtime upgradecheck-migrate.env "$image" -m alembic downgrade 0010_public_request_refs
runtime upgradecheck-migrate.env "$image" -m alembic upgrade head
test "$(pgsql civiscope -c 'SELECT version_num FROM alembic_version' </dev/null)" = 0011_citizen_platform
test "$(pgsql upgradecheck -c 'SELECT version_num FROM alembic_version' </dev/null)" = 0011_citizen_platform
pgsql civiscope < deploy/hosted-api/hosted-runtime-grants.sql
pgsql civiscope <<'SQL'
GRANT civiscope_runtime TO citizen_api, citizen_worker;
GRANT civiscope_read_only TO citizen_read;
GRANT civiscope_operator TO citizen_operator;
SQL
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
jobs=$(pgsql civiscope -c 'SELECT kind, status, count(*) FROM investigation_jobs GROUP BY kind, status ORDER BY kind, status' </dev/null)
printf '%s\n' "$jobs"
test "$(pgsql civiscope -c 'SELECT count(*) FROM investigations WHERE current_version_record_id IS NOT NULL' </dev/null)" = 1
test "$(pgsql civiscope -c "SELECT count(*) FROM investigation_jobs WHERE status IN ('queued', 'running', 'failed')" </dev/null)" = 0
if runtime civiscope-migrate.env "$image" -m alembic downgrade 0010_public_request_refs \
  > downgrade.log 2>&1; then
  echo 'Populated open database allowed a downgrade.' >&2
  exit 1
fi
grep -F 'Refusing destructive downgrade of 0011_citizen_platform' downgrade.log
pgsql civiscope -c 'CREATE DATABASE recovered OWNER citizen_migrate' </dev/null
pgsql recovered -c 'REVOKE CONNECT, TEMPORARY ON DATABASE recovered FROM PUBLIC; GRANT CONNECT ON DATABASE recovered TO citizen_migrate, citizen_operator, citizen_api, citizen_read, citizen_worker;' </dev/null
"${docker_local[@]}" exec --user postgres "$pg" pg_dump -Fc --no-owner --no-acl -d civiscope > local-fixture.dump
"${docker_local[@]}" exec -i --user postgres "$pg" pg_restore --exit-on-error --no-owner --no-acl --role=citizen_migrate -d recovered < local-fixture.dump
pgsql recovered < deploy/hosted-api/hosted-runtime-grants.sql
for database in civiscope recovered; do
  pgsql "$database" -c '
  SELECT (SELECT version_num FROM alembic_version),
    (SELECT environment FROM database_environment),
    (SELECT mode FROM platform_mode),
    (SELECT count(*) FROM receipts),
    (SELECT count(*) FROM artifact_versions),
    (SELECT count(*) FROM investigations WHERE current_version_record_id IS NOT NULL),
    has_function_privilege('"'"'citizen_read'"'"', '"'"'register_citizen(text,text,text,text)'"'"', '"'"'EXECUTE'"'"'),
    has_function_privilege('"'"'citizen_api'"'"', '"'"'register_citizen(text,text,text,text)'"'"', '"'"'EXECUTE'"'"')
  ' </dev/null > "$database-state.txt"
done
cmp civiscope-state.txt recovered-state.txt
printf 'Fresh and upgrade/downgrade-chain migration passed. Restored state (revision, environment, platform, receipts, artifacts, published cases, read/API callable): '
cat recovered-state.txt
runtime recovered-read.env -e HOSTED_ACCESS_MODE=read_only "$image" - <<'PY'
from fastapi.testclient import TestClient
from civiscope_api.main import create_app
with TestClient(create_app()) as client:
    assert client.get("/ready").status_code == 200
    assert client.get("/admin/accounts").json()["detail"] == "Hosted access is read-only"
    assert client.post("/me/registration").status_code == 403
print("Restored DB starts with actual read-only SQL login; registration and admin reads refused.")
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
  -e 'HOSTED_SYNTHETIC_AUTH_ORIGINS={"connect":["https://identitytoolkit.googleapis.com","https://securetoken.googleapis.com"],"script":[],"frame":"https://citizen-preflight.firebaseapp.com"}' \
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
  assert.match(first.headers["content-security-policy"], /'nonce-[^']+'/);
  assert.notEqual(first.headers["content-security-policy"], second.headers["content-security-policy"]);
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
