#!/bin/bash
# Early D1 rollback, on the VM: puts the API back on C's image with C's read-only profile.
# Only for a failed D1 step 1, while Firebase and the web are still as in C. Any later rollback
# keeps the D1 API image (see "Backup, recovery and rollback" in citizen-deployment.md).
#
# Usage: sudo bash /var/lib/civiscope/operations/restore-c-api.sh <recorded C API image>
#
# D1 step 1 installs this script in the operations directory and saves C's images.env and api.env
# there as c-images.env and c-api-read.env. It works on the directory it is installed in.
#
# The API's activation marker goes first and only comes back once the restarted API answers ready
# in read_only mode on C's image. A reboot in the middle, or a rollback that fails, leaves the
# marker absent, so the startup script doesn't start the API. Both files the unit reads are on the
# boot disk, so the next boot starts the same image and profile the check passed.
set -euo pipefail

if [[ $# != 1 ]]; then
  echo "Usage: sudo bash $0 <recorded C API image>" >&2
  exit 64
fi
expected_image=$1
root=$(cd "$(dirname "$0")" && pwd -P)
api_host=api.citizen.internal
vm_ip=10.82.13.2

fail() {
  printf 'ROLLBACK FAILED: %s.\napi.active stays absent: the next boot leaves the API stopped.\n' "$1" >&2
  exit 1
}

# Hold first.
rm -f "$root/api.active"

# The worker is off in D1 and has to stay off.
[[ ! -e "$root/worker.active" ]] || fail "worker.active is present"
if systemctl is-active --quiet civiscope-citizen-worker; then
  fail "the worker is running"
fi

[[ -f "$root/c-images.env" && -f "$root/c-api-read.env" ]] ||
  fail "c-images.env or c-api-read.env is missing from $root"
image=$(sed -n 's/^API_IMAGE=//p' "$root/c-images.env")
[[ "$image" =~ ^europe-west9-docker\.pkg\.dev/civiscope-citizen-[a-z0-9-]+/citizen/api@sha256:[a-f0-9]{64}$ ]] ||
  fail "c-images.env doesn't hold one API digest"
[[ "$image" = "$expected_image" ]] || fail "c-images.env has $image, not the recorded C image $expected_image"

# Docker keeps the last value of a repeated name, so each one has to be there once.
modes=$(grep -c '^HOSTED_ACCESS_MODE=' "$root/c-api-read.env" || true)
if [[ "$modes" != 1 ]] || ! grep -qx 'HOSTED_ACCESS_MODE=read_only' "$root/c-api-read.env"; then
  fail "c-api-read.env doesn't set HOSTED_ACCESS_MODE=read_only exactly once"
fi
if grep '^HOSTED_REGISTRATION_ENABLED=' "$root/c-api-read.env" | grep -qvx 'HOSTED_REGISTRATION_ENABLED=false'; then
  fail "c-api-read.env opens registration"
fi

if ! docker image inspect "$image" >/dev/null 2>&1; then
  DOCKER_CONFIG=/var/lib/civiscope/docker timeout 120 docker pull "$image" >/dev/null ||
    fail "$image isn't on this host and couldn't be pulled"
fi
install -m 0600 "$root/c-images.env" "$root/images.env"
install -m 0600 "$root/c-api-read.env" "$root/api.env"
systemctl restart civiscope-citizen-api || fail "civiscope-citizen-api didn't restart"

# A read_only API is only ready when its database login can't write. Read-only also serves no
# route but GET ones, so registration and every write stay closed.
body=
for _ in {1..30}; do
  if body=$(curl --fail --silent --show-error --max-time 5 --cacert "$root/identity/ca/cert.pem" \
    --resolve "$api_host:8443:$vm_ip" "https://$api_host:8443/ready"); then
    break
  fi
  body=
  sleep 2
done
[[ -n "$body" ]] || fail "/ready didn't answer 200 within a minute"
for pair in '"status":"ready"' '"access_mode":"read_only"' '"collection":"none"'; do
  [[ "$body" == *"$pair"* ]] || fail "/ready answered $body, without $pair"
done
running=$(docker inspect --format '{{.Config.Image}}' civiscope-citizen-api) ||
  fail "no civiscope-citizen-api container"
[[ "$running" = "$image" ]] || fail "the API container runs $running, not $image"
if systemctl is-active --quiet civiscope-citizen-worker; then
  fail "the worker started"
fi

touch "$root/api.active"
printf 'Rolled back: the API runs %s in read_only mode, and api.active is back.\n' "$image"
