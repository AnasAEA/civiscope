#!/bin/bash
# Network acceptance on the VM, as root: runs civiscope_api.acquisition.egress_check in a
# throwaway container with the worker's image and hardening, on the network being checked and
# with the same DNS and hosts entries as the container it stands in for. It touches nothing else.
#
#   bash verify-worker-egress.sh closed   before enable, or after contain/disable/close: nothing out
#   bash verify-worker-egress.sh open     host and cloud sides enabled: the CDN on 443 only
#   bash verify-worker-egress.sh api      the API's bridge still reaches only the Google VIP
#
# Extra arguments go to egress_check, for example --private 10.82.13.2:8443 (repeatable) to
# replace the worker-side private targets.
#
# The image must contain egress_check (any API image built from this change or later).
# Exit 0 only if every probe of the mode ran and matched; the JSON lines go to stdout for the
# record. In open, the line for net_other_site_on_cdn says "residual": that's the shared CDN.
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
edge_flags=()
if [[ -r "$installed/live-egress.env" ]]; then
  # shellcheck source=/dev/null
  source "$installed/live-egress.env"
  ranges=$installed/fastly-ipv4.txt
  edge_flags=(--govuk-edge "$GOVUK_EDGE")
fi

if [[ "$expect" == api ]]; then
  # The running API container's own bridge, hosts entries and resolvers. Without --dns, Docker's
  # embedded resolver forwards to the host's resolvers from the host itself, past every
  # DOCKER-USER chain, so the probe must see exactly what the API sees.
  if ! docker inspect --type container civiscope-citizen-api >/dev/null 2>&1; then
    echo "the API container isn't running: nothing to compare with" >&2
    exit 1
  fi
  read -r -a api_flags <<<"$(docker inspect --type container civiscope-citizen-api --format \
    '{{range .HostConfig.ExtraHosts}}--add-host={{.}} {{end}}{{range .HostConfig.Dns}}--dns={{.}} {{end}}')"
  network_flags=(--network="$api_network" "${api_flags[@]}")
elif docker network inspect "$worker_network" >/dev/null 2>&1; then
  # The worker's bridge exists (live-egress.sh enable): the drop-in's flags.
  network_flags=(--network="$worker_network" --add-host="www.gov.uk:$GOVUK_EDGE" --dns="$no_dns")
elif [[ "$expect" == open ]]; then
  echo "no $worker_network bridge: run live-egress.sh enable first" >&2
  exit 1
else
  # The base worker unit.
  network_flags=(--network=none)
fi

exec docker run --rm --pull=never --name="civiscope-egress-check-$$" \
  "${network_flags[@]}" \
  --memory=256m --cpus=0.5 --pids-limit=64 --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m \
  --mount="type=bind,src=$ranges,dst=/etc/civiscope/fastly-ipv4.txt,readonly" \
  "$API_IMAGE" -m civiscope_api.acquisition.egress_check \
  --expect "$expect" --cdn-ranges /etc/civiscope/fastly-ipv4.txt "${edge_flags[@]}" "${@:2}"
