#!/bin/bash
# Network acceptance on the VM, as root: runs civiscope_api.acquisition.egress_check in a
# throwaway container with the worker's image and hardening, on the network being checked.
# It touches nothing else and the worker keeps running.
#
#   bash verify-worker-egress.sh closed        before enable, or after disable/close: nothing out
#   bash verify-worker-egress.sh open          host and cloud sides enabled: GOV.UK only
#   bash verify-worker-egress.sh api           the API's bridge still reaches only the Google VIP
#
# Extra arguments go to egress_check, for example --private 10.82.13.2:8443 (repeatable) to
# replace the default private targets.
#
# The image must contain egress_check (any API image built from this change or later).
# Exit 0 only if every probe matched; the JSON lines go to stdout for the record.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
expect=${1:-}
images=/var/lib/civiscope/operations/images.env
installed=/var/lib/civiscope/operations/live-egress
worker_network=civiscope-citizen-worker
api_network=civiscope-citizen-api
no_dns=192.0.2.53

case "$expect" in
  open | closed | api) ;;
  *)
    echo "usage: bash $0 open|closed|api" >&2
    exit 64
    ;;
esac
[[ $EUID == 0 ]] || { echo "run as root" >&2; exit 1; }
# shellcheck source=/dev/null
source "$images"
[[ -n "${API_IMAGE:-}" ]] || { echo "API_IMAGE missing from $images" >&2; exit 1; }

ranges=$here/fastly-ipv4.txt
network_flags=(--network=none)
if [[ "$expect" == api ]]; then
  network_flags=(--network="$api_network")
elif docker network inspect "$worker_network" >/dev/null 2>&1; then
  # The worker's bridge exists (live-egress.sh enable): check it, with the pin the worker uses.
  # shellcheck source=/dev/null
  source "$installed/live-egress.env"
  ranges=$installed/fastly-ipv4.txt
  network_flags=(--network="$worker_network" --add-host="www.gov.uk:$GOVUK_EDGE")
elif [[ "$expect" == open ]]; then
  echo "no $worker_network bridge: run live-egress.sh enable first" >&2
  exit 1
fi

exec docker run --rm --pull=never --name="civiscope-egress-check-$$" \
  "${network_flags[@]}" --dns="$no_dns" \
  --memory=256m --cpus=0.5 --pids-limit=64 --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m \
  --mount="type=bind,src=$ranges,dst=/etc/civiscope/fastly-ipv4.txt,readonly" \
  "$API_IMAGE" -m civiscope_api.acquisition.egress_check \
  --expect "$expect" --cdn-ranges /etc/civiscope/fastly-ipv4.txt "${@:2}"
