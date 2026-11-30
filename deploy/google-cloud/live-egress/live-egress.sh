#!/bin/bash
# Host side of live collection for the citizen worker, on the VM as root. Changes nothing
# unless asked:
#
#   bash live-egress.sh [plan]           what enable and disable would do
#   bash live-egress.sh status           drop-in, bridge, rules and their counters, worker network
#   bash live-egress.sh enable <address> install the bridge, rules and worker drop-in
#   bash live-egress.sh disable          worker back on --network=none, then remove everything
#
# <address> is the CDN address www.gov.uk is pinned to in the worker, resolved on the VM at
# enable time and inside fastly-ipv4.txt. The worker has no DNS.
#
# enable never restarts the worker: it joins the bridge at its next start, which the operator
# does together with the worker.env switch. Nothing leaves the VM until the cloud side
# (cloud-egress.sh) is applied too, and either side alone can be turned off.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
unit=/etc/systemd/system/civiscope-citizen-worker.service
dropin_dir=/etc/systemd/system/civiscope-citizen-worker.service.d
dropin=$dropin_dir/live-egress.conf
installed=/var/lib/civiscope/operations/live-egress
network=civiscope-citizen-worker
bridge=br-cvs-worker
subnet=172.30.86.0/28
chain=CIVISCOPE-CITIZEN-WORKER
input_chain=CIVISCOPE-CITIZEN-WORKER-IN
container=civiscope-citizen-worker
# Documentation address (RFC 5737): no resolver answers there, and the rules reject it anyway.
no_dns=192.0.2.53

ip_number() {
  local IFS=.
  local -a part
  read -r -a part <<<"$1"
  echo $(((part[0] << 24) | (part[1] << 16) | (part[2] << 8) | part[3]))
}

in_ranges() {
  local address=$1 range base bits mask
  local number
  number=$(ip_number "$address")
  while read -r range; do
    base=${range%/*}
    bits=${range#*/}
    mask=$(((0xffffffff << (32 - bits)) & 0xffffffff))
    if (((number & mask) == ($(ip_number "$base") & mask))); then
      return 0
    fi
  done < <(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$here/fastly-ipv4.txt" | grep -v '^$')
  return 1
}

check_address() {
  local address=$1 octet
  if [[ ! "$address" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]]; then
    echo "not an IPv4 address: $address" >&2
    return 1
  fi
  for octet in "${BASH_REMATCH[@]:1}"; do
    if ((10#$octet > 255)); then
      echo "not an IPv4 address: $address" >&2
      return 1
    fi
  done
  if ! in_ranges "$address"; then
    echo "$address is outside the CDN ranges in fastly-ipv4.txt" >&2
    return 1
  fi
}

# The base unit's ExecStart, continuation lines included.
base_exec() {
  awk '/^ExecStart=/ { on = 1 } on { print } on && !/\\$/ { exit }' "$unit"
}

live_exec() {
  local exec matches
  exec=$(base_exec)
  matches=$(grep -o -- '--network=none' <<<"$exec" | wc -l)
  if [[ "$matches" != 1 ]]; then
    echo "$unit changed: expected one --network=none in its ExecStart, found $matches" >&2
    return 1
  fi
  local live="--network=$network --add-host=www.gov.uk:\${GOVUK_EDGE} --dns=$no_dns"
  echo "${exec/--network=none/$live}"
}

plan() {
  cat <<EOF
enable <address>:
  check <address> is an IPv4 address inside fastly-ipv4.txt
  copy worker-egress-rules.sh, fastly-ipv4.txt and GOVUK_EDGE=<address> to $installed/
  write $dropin:
    EnvironmentFile=$installed/live-egress.env
    ExecStartPre=/bin/bash $installed/worker-egress-rules.sh
    ExecStart= (cleared) then the base unit's ExecStart with --network=none replaced by
      --network=$network --add-host=www.gov.uk:\${GOVUK_EDGE} --dns=$no_dns
  systemctl daemon-reload
  run worker-egress-rules.sh once: bridge $network ($subnet, $bridge, no ICC, no IPv6),
    chain $chain in DOCKER-USER (metadata rejected, TCP 443 to the CDN ranges, rest rejected),
    chain $input_chain in INPUT (everything from the bridge to the host rejected)
  the worker is NOT restarted

disable:
  remove $dropin, systemctl daemon-reload
  restart the worker if it is attached to $network (it comes back on --network=none)
  remove the INPUT and DOCKER-USER jumps, both chains, the IPv6 rule and the bridge
  remove $installed/
EOF
  if [[ -r "$unit" ]]; then
    echo
    echo "ExecStart enable would write:"
    live_exec || true
  fi
}

status() {
  echo "drop-in: $([[ -e "$dropin" ]] && echo present || echo absent)"
  if [[ -r "$installed/live-egress.env" ]]; then
    echo "pin: $(cat "$installed/live-egress.env")"
  fi
  if docker network inspect "$network" >/dev/null 2>&1; then
    echo "bridge: $(docker network inspect --format \
      '{{(index .IPAM.Config 0).Subnet}} ipv6={{.EnableIPv6}} containers={{len .Containers}}' \
      "$network")"
  else
    echo "bridge: absent"
  fi
  for name in "$chain" "$input_chain"; do
    if iptables -w -S "$name" >/dev/null 2>&1; then
      echo "chain $name (packets bytes target ... destination):"
      iptables -w -L "$name" -v -n -x | tail -n +3 | awk '{ print "  " $0 }'
    else
      echo "chain $name: absent"
    fi
  done
  # --type: the worker's container and its bridge share a name.
  if docker inspect --type container "$container" >/dev/null 2>&1; then
    echo "worker networks: $(docker inspect --type container --format \
      '{{.HostConfig.NetworkMode}} {{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}' \
      "$container")"
  else
    echo "worker: not running"
  fi
}

enable() {
  local address=$1
  [[ $EUID == 0 ]] || { echo "run as root" >&2; exit 1; }
  [[ -r "$unit" ]] || { echo "missing $unit" >&2; exit 1; }
  check_address "$address"
  local exec
  exec=$(live_exec)
  install -d -m 0755 "$installed"
  install -m 0755 "$here/worker-egress-rules.sh" "$installed/worker-egress-rules.sh"
  install -m 0644 "$here/fastly-ipv4.txt" "$installed/fastly-ipv4.txt"
  printf 'GOVUK_EDGE=%s\n' "$address" >"$installed/live-egress.env.new"
  chmod 0644 "$installed/live-egress.env.new"
  mv "$installed/live-egress.env.new" "$installed/live-egress.env"
  install -d -m 0755 "$dropin_dir"
  {
    echo "# Written by live-egress.sh enable. Remove with live-egress.sh disable."
    echo "[Service]"
    echo "EnvironmentFile=$installed/live-egress.env"
    echo "ExecStartPre=/bin/bash $installed/worker-egress-rules.sh"
    echo "ExecStart="
    echo "$exec"
  } >"$dropin.new"
  chmod 0644 "$dropin.new"
  mv "$dropin.new" "$dropin"
  systemctl daemon-reload
  bash "$installed/worker-egress-rules.sh"
  status
  echo "enabled on the host. The worker joins $network at its next start."
}

disable() {
  [[ $EUID == 0 ]] || { echo "run as root" >&2; exit 1; }
  rm -f "$dropin"
  systemctl daemon-reload
  if docker network inspect --format '{{range .Containers}}{{.Name}} {{end}}' "$network" \
    2>/dev/null | grep -qw "$container"; then
    echo "restarting the worker on --network=none"
    systemctl restart "$container"
  fi
  local subnet_jump=(-s "$subnet" -j "$chain")
  while iptables -w -C DOCKER-USER "${subnet_jump[@]}" 2>/dev/null; do
    iptables -w -D DOCKER-USER "${subnet_jump[@]}"
  done
  while iptables -w -C INPUT -i "$bridge" -j "$input_chain" 2>/dev/null; do
    iptables -w -D INPUT -i "$bridge" -j "$input_chain"
  done
  while ip6tables -w -C FORWARD -i "$bridge" -j REJECT 2>/dev/null; do
    ip6tables -w -D FORWARD -i "$bridge" -j REJECT
  done
  for name in "$chain" "$input_chain"; do
    if iptables -w -S "$name" >/dev/null 2>&1; then
      iptables -w -F "$name"
      iptables -w -X "$name"
    fi
  done
  if docker network inspect "$network" >/dev/null 2>&1; then
    docker network rm "$network" >/dev/null
  fi
  rm -rf "$installed"
  status
  echo "disabled on the host."
}

case "${1:-plan}" in
  plan) plan ;;
  status) status ;;
  enable)
    [[ $# == 2 ]] || { echo "usage: bash $0 enable <address>" >&2; exit 64; }
    enable "$2"
    ;;
  disable) disable ;;
  *)
    echo "usage: bash $0 [plan|status|enable <address>|disable]" >&2
    exit 64
    ;;
esac
