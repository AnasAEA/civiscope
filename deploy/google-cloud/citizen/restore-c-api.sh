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
# What a success means: api.active exists again only while the API answers ready in read_only
# mode on C's image with the files checked here, and the worker is positively stopped (no
# worker.active, the unit inactive or not installed, no worker container). The worker is checked
# at the start, right before api.active comes back and right after. The whole run holds
# lifecycle.lock, which the runbook's commands that activate a service also take.
#
# Any failure removes api.active, so the next boot doesn't start the API. It doesn't touch
# worker.active: if that marker is there, the next boot still starts the worker, and the message
# says so.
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
  trap - ERR
  rm -f "$root/api.active" 2>/dev/null || true
  printf 'ROLLBACK FAILED: %s.\n' "$1" >&2
  if [[ -e "$root/api.active" ]]; then
    printf 'api.active could NOT be removed: the next boot starts the API. Remove it by hand.\n' >&2
  else
    printf 'api.active is absent: the next boot leaves the API stopped.\n' >&2
  fi
  if [[ -e "$root/worker.active" ]]; then
    printf 'worker.active is PRESENT: the next boot starts the worker. Containment removes it before stopping the worker.\n' >&2
  else
    printf 'worker.active is absent: the next boot leaves the worker stopped too.\n' >&2
  fi
  exit 1
}

# Any command that fails outside the checks below (a full disk, a permission) is reported the same
# way, never as a bare exit.
trap 'fail "unexpected error at line $LINENO of $0"' ERR

# Hold first.
rm -f "$root/api.active"

command -v flock >/dev/null || fail "flock is missing"
exec 9>>"$root/lifecycle.lock"
flock -n 9 || fail "another lifecycle change holds $root/lifecycle.lock"

# Sets $reason and returns 1 unless the worker is positively stopped. A query that fails or an
# answer that isn't exactly "stopped" counts as running.
worker_stopped() {
  if [[ -e "$root/worker.active" ]]; then
    reason="worker.active is present"
    return 1
  fi

  local output line key value load="" active="" sub="" pid="" lines=0
  if ! output=$(systemctl show civiscope-citizen-worker.service \
    --property=LoadState --property=ActiveState --property=SubState --property=MainPID); then
    reason="systemctl couldn't report the worker unit's state"
    return 1
  fi
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    lines=$((lines + 1))
    key=${line%%=*}
    value=${line#*=}
    case "$key" in
      LoadState) load=$value ;;
      ActiveState) active=$value ;;
      SubState) sub=$value ;;
      MainPID) pid=$value ;;
      *) lines=99 ;;
    esac
  done <<<"$output"
  # Inactive and dead with no process, either installed or not installed at all. activating,
  # deactivating, reloading, active and failed are all refused.
  if ! [[ "$lines" = 4 && ("$load" = loaded || "$load" = not-found) &&
    "$active" = inactive && "$sub" = dead && "$pid" = 0 ]]; then
    reason="the worker unit isn't positively stopped ($(tr '\n' ' ' <<<"$output"))"
    return 1
  fi

  # The unit runs the worker with --rm, so a stopped one leaves no container. Also look for the
  # worker started any other way.
  local containers name state command
  if ! containers=$(docker ps --all --no-trunc --format '{{.Names}}|{{.State}}|{{.Command}}'); then
    reason="docker couldn't list the containers"
    return 1
  fi
  while IFS='|' read -r name state command; do
    [[ -n "$name" ]] || continue
    if [[ "$name" = civiscope-citizen-worker || "$command" == *civiscope_api.worker* ]]; then
      case "$state" in
        exited | dead) ;;
        *)
          reason="worker container $name is $state"
          return 1
          ;;
      esac
    fi
  done <<<"$containers"
}

# Sets $reason and returns 1 unless the two files (names in the operations directory) hold the
# recorded C API digest and C's read-only profile.
c_files() {
  local images=$1 profile=$2 image modes
  if [[ ! -f "$root/$images" || ! -f "$root/$profile" ]]; then
    reason="$images or $profile is missing"
    return 1
  fi
  image=$(sed -n 's/^API_IMAGE=//p' "$root/$images")
  if ! [[ "$image" =~ ^europe-west9-docker\.pkg\.dev/civiscope-citizen-[a-z0-9-]+/citizen/api@sha256:[a-f0-9]{64}$ ]]; then
    reason="$images doesn't hold one API digest"
    return 1
  fi
  if [[ "$image" != "$expected_image" ]]; then
    reason="$images has $image, not the recorded C image $expected_image"
    return 1
  fi
  # Docker keeps the last value of a repeated name, so each one has to be there once.
  modes=$(grep -c '^HOSTED_ACCESS_MODE=' "$root/$profile" || true)
  if [[ "$modes" != 1 ]] || ! grep -qx 'HOSTED_ACCESS_MODE=read_only' "$root/$profile"; then
    reason="$profile doesn't set HOSTED_ACCESS_MODE=read_only exactly once"
    return 1
  fi
  if grep '^HOSTED_REGISTRATION_ENABLED=' "$root/$profile" | grep -qvx 'HOSTED_REGISTRATION_ENABLED=false'; then
    reason="$profile opens registration"
    return 1
  fi
}

reason=
worker_stopped || fail "$reason"
c_files c-images.env c-api-read.env || fail "$reason"
image=$expected_image

if ! docker image inspect "$image" >/dev/null 2>&1; then
  DOCKER_CONFIG=/var/lib/civiscope/docker timeout 120 docker pull "$image" >/dev/null ||
    fail "$image isn't on this host and couldn't be pulled"
fi
install -m 0600 "$root/c-images.env" "$root/images.env"
install -m 0600 "$root/c-api-read.env" "$root/api.env"
# What the unit is about to read, checked again, and kept to compare at the end.
c_files images.env api.env || fail "after installing: $reason"
installed="$(cksum <"$root/images.env")/$(cksum <"$root/api.env")"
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
systemctl is-active --quiet civiscope-citizen-api || fail "civiscope-citizen-api isn't active"
[[ "$(cksum <"$root/images.env")/$(cksum <"$root/api.env")" = "$installed" ]] ||
  fail "images.env or api.env changed during the rollback"

# Last check before the marker, and once more after it: anything that started the worker in
# between takes api.active away again.
worker_stopped || fail "before api.active: $reason"
touch "$root/api.active"
worker_stopped || fail "after api.active: $reason"

printf 'Rolled back: the API runs %s in read_only mode, and api.active is back.\n' "$image"
