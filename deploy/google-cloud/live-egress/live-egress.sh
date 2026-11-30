#!/bin/bash
# Host side of live collection for the citizen worker, on the VM as root. Changes nothing
# unless asked:
#
#   bash live-egress.sh [plan]                           what enable, contain and disable do
#   bash live-egress.sh status                           drop-in, bridge, rules, counters, cutoff
#   bash live-egress.sh enable <address> --until <time>  bridge, rules, worker drop-in, cutoff
#   bash live-egress.sh contain                          cut the worker off now, keep the state
#   bash live-egress.sh disable                          worker back on --network=none, clean up
#
# <address> is the CDN address www.gov.uk is pinned to in the worker, resolved on the VM at
# enable time and inside fastly-ipv4.txt. The worker has no DNS. <time> is when live egress ends
# on its own, in UTC, at most 7 days ahead (for example 2026-12-05T17:00:00Z, before the VM's
# termination).
#
# enable doesn't restart a worker that is on --network=none: it joins the bridge at its next
# start, which the operator does together with the worker.env switch. Nothing leaves the VM
# until the cloud side (cloud-egress.sh) is applied too, and either side alone can be turned off.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
unit=/etc/systemd/system/civiscope-citizen-worker.service
dropin_dir=/etc/systemd/system/civiscope-citizen-worker.service.d
dropin=$dropin_dir/live-egress.conf
installed=/var/lib/civiscope/operations/live-egress
network=civiscope-citizen-worker
bridge=br-cvs-worker
subnet=172.30.86.0/28
out_chain=CIVISCOPE-CITIZEN-WORKER
reply_chain=CIVISCOPE-CITIZEN-WORKER-RX
input_chain=CIVISCOPE-CITIZEN-WORKER-IN
container=civiscope-citizen-worker
service=civiscope-citizen-worker
cutoff_unit=civiscope-live-egress-cutoff
# Documentation address (RFC 5737): no resolver answers there, and the rules reject it anyway.
no_dns=192.0.2.53
max_days=7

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

# Seconds since the epoch for a UTC time, refusing anything in the past or too far ahead.
cutoff_epoch() {
  local when=$1 epoch now
  if [[ ! "$when" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]]; then
    echo "--until takes a UTC time like 2026-12-05T17:00:00Z, got: $when" >&2
    return 1
  fi
  epoch=$(date -u -d "${when/T/ }" +%s)
  now=$(date -u +%s)
  if ((epoch <= now + 600 || epoch > now + max_days * 86400)); then
    echo "--until must be between 10 minutes and $max_days days from now, got $when" >&2
    return 1
  fi
  echo "$epoch"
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

rules() {
  # The installed copy once enable ran, so the rules and the range list stay together.
  if [[ -r "$installed/worker-egress-rules.sh" ]]; then
    bash "$installed/worker-egress-rules.sh" "$@"
  else
    bash "$here/worker-egress-rules.sh" "$@"
  fi
}

attached_worker() {
  docker network inspect --format '{{range .Containers}}{{.Name}} {{end}}' "$network" \
    2>/dev/null | grep -qw "$container"
}

anything_installed() {
  [[ -e "$dropin" || -d "$installed" ]] && return 0
  docker network inspect "$network" >/dev/null 2>&1 && return 0
  local name
  for name in "$out_chain" "$reply_chain" "$input_chain"; do
    iptables -w -S "$name" >/dev/null 2>&1 && return 0
  done
  return 1
}

# Established connections die with the worker's sockets when it stops, and the fenced chains
# drop anything left in both directions. Deleting the conntrack entries is the last layer.
forget_connections() {
  if command -v conntrack >/dev/null 2>&1; then
    conntrack -D -s "$subnet" >/dev/null 2>&1 || true
    conntrack -D -d "$subnet" >/dev/null 2>&1 || true
    echo "conntrack entries left for $subnet: $(conntrack -L -s "$subnet" 2>/dev/null | wc -l)"
  else
    echo "conntrack not installed: entries for $subnet expire on their own, fenced meanwhile"
  fi
}

plan() {
  cat <<EOF
enable <address> --until <time>:
  check <address> is an IPv4 address inside fastly-ipv4.txt, <time> within $max_days days
  copy live-egress.sh, worker-egress-rules.sh, fastly-ipv4.txt and
    GOVUK_EDGE=<address>, LIVE_EGRESS_UNTIL=<time> to $installed/
  if the worker is attached to $network: stop it first
  worker-egress-rules.sh apply: in one iptables-restore commit, chain $out_chain
    (TCP 443 to the CDN ranges, the rest rejected), $reply_chain (replies to those only) and
    $input_chain (nothing to the host), with their jumps; then the bridge $network ($subnet,
    $bridge, no ICC, no IPv6); then compare the rules in the kernel with the expected ones
  write $dropin:
    EnvironmentFile=$installed/live-egress.env
    ExecStartPre=-/usr/bin/docker rm -f $container
    ExecStartPre=/bin/bash $installed/worker-egress-rules.sh apply
    ExecStart= (cleared) then the base unit's ExecStart with --network=none replaced by
      --network=$network --add-host=www.gov.uk:\${GOVUK_EDGE} --dns=$no_dns
  systemctl daemon-reload
  systemd-run timer $cutoff_unit: live-egress.sh disable at <time>
  start the worker again only if enable stopped it

contain (fastest, keeps the state for a look):
  worker-egress-rules.sh fence: every chain rejects or drops, in one commit
  stop the worker, delete the bridge's conntrack entries
  mark $installed/contained: apply refuses, so the worker can't start live again

disable:
  fence, stop the worker if it is on the bridge, delete conntrack entries
  stop the cutoff timer, remove $dropin, systemctl daemon-reload
  remove the bridge, then the jumps, the chains and the IPv6 rules, then $installed/
  start the worker again (on --network=none) if disable stopped it
EOF
  if [[ -r "$unit" ]]; then
    echo
    echo "ExecStart enable would write:"
    live_exec || true
  fi
}

status() {
  local name
  echo "drop-in: $([[ -e "$dropin" ]] && echo present || echo absent)"
  if [[ -r "$installed/live-egress.env" ]]; then
    echo "settings: $(tr '\n' ' ' <"$installed/live-egress.env")"
  fi
  if [[ -e "$installed/contained" ]]; then
    echo "CONTAINED since $(cat "$installed/contained")"
  fi
  echo "cutoff timer: $(systemctl is-active "$cutoff_unit.timer" 2>/dev/null || true)"
  echo "tools: iptables-restore $(command -v iptables-restore >/dev/null && echo yes || echo NO)," \
    "conntrack $(command -v conntrack >/dev/null && echo yes || echo no)"
  if docker network inspect "$network" >/dev/null 2>&1; then
    echo "bridge: $(docker network inspect --format \
      '{{(index .IPAM.Config 0).Subnet}} ipv6={{.EnableIPv6}} containers={{len .Containers}}' \
      "$network")"
  else
    echo "bridge: absent"
  fi
  for name in "$out_chain" "$reply_chain" "$input_chain"; do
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
  local address=$1 until=$2 epoch exec stopped=0
  [[ $EUID == 0 ]] || { echo "run as root" >&2; exit 1; }
  [[ -r "$unit" ]] || { echo "missing $unit" >&2; exit 1; }
  if [[ -e "$installed/contained" ]]; then
    echo "contained since $(cat "$installed/contained"): run disable first" >&2
    exit 1
  fi
  check_address "$address"
  epoch=$(cutoff_epoch "$until")
  exec=$(live_exec)
  install -d -m 0755 "$installed"
  install -m 0755 "$here/live-egress.sh" "$installed/live-egress.sh"
  install -m 0755 "$here/worker-egress-rules.sh" "$installed/worker-egress-rules.sh"
  install -m 0644 "$here/fastly-ipv4.txt" "$installed/fastly-ipv4.txt"
  printf 'GOVUK_EDGE=%s\nLIVE_EGRESS_UNTIL=%s\nLIVE_EGRESS_UNTIL_UTC=%s\n' \
    "$address" "$epoch" "$until" >"$installed/live-egress.env.new"
  chmod 0644 "$installed/live-egress.env.new"
  mv "$installed/live-egress.env.new" "$installed/live-egress.env"
  if attached_worker; then
    # A new pin or range list: never replace the rules under a running worker.
    echo "stopping the worker before replacing its rules"
    systemctl stop "$service"
    stopped=1
  fi
  bash "$installed/worker-egress-rules.sh" apply
  install -d -m 0755 "$dropin_dir"
  {
    echo "# Written by live-egress.sh enable. Remove with live-egress.sh disable."
    echo "[Service]"
    echo "EnvironmentFile=$installed/live-egress.env"
    echo "ExecStartPre=-/usr/bin/docker rm -f $container"
    echo "ExecStartPre=/bin/bash $installed/worker-egress-rules.sh apply"
    echo "ExecStart="
    echo "$exec"
  } >"$dropin.new"
  chmod 0644 "$dropin.new"
  mv "$dropin.new" "$dropin"
  systemctl daemon-reload
  systemctl stop "$cutoff_unit.timer" >/dev/null 2>&1 || true
  systemctl reset-failed "$cutoff_unit.timer" "$cutoff_unit.service" >/dev/null 2>&1 || true
  systemd-run --unit="$cutoff_unit" --timer-property=AccuracySec=1s \
    --on-calendar="$(date -u -d "@$epoch" '+%Y-%m-%d %H:%M:%S') UTC" \
    /bin/bash "$installed/live-egress.sh" disable
  if ((stopped)); then
    systemctl start "$service"
  fi
  status
  if ((stopped)); then
    echo "enabled on the host until $until. The worker was restarted on $network."
  else
    echo "enabled on the host until $until. The worker joins $network at its next start."
  fi
}

contain() {
  [[ $EUID == 0 ]] || { echo "run as root" >&2; exit 1; }
  if anything_installed; then
    install -d -m 0755 "$installed"
    date -u +%Y-%m-%dT%H:%M:%SZ >"$installed/contained"
    rules fence
  fi
  systemctl stop "$service"
  forget_connections
  status
  echo "contained: the worker is stopped and its bridge passes nothing." \
    "Next: cloud-egress.sh close, then live-egress.sh disable."
}

disable() {
  local stopped=0 name
  [[ $EUID == 0 ]] || { echo "run as root" >&2; exit 1; }
  if anything_installed; then
    rules fence
  fi
  if attached_worker; then
    echo "stopping the worker"
    systemctl stop "$service"
    stopped=1
  fi
  forget_connections
  systemctl stop "$cutoff_unit.timer" >/dev/null 2>&1 || true
  rm -f "$dropin"
  systemctl daemon-reload
  # The bridge goes first, while every chain still rejects: once it's gone, nothing is left
  # for the rules to protect.
  if docker network inspect "$network" >/dev/null 2>&1; then
    docker network rm "$network" >/dev/null
  fi
  while iptables -w -C DOCKER-USER -s "$subnet" -j "$out_chain" 2>/dev/null; do
    iptables -w -D DOCKER-USER -s "$subnet" -j "$out_chain"
  done
  while iptables -w -C DOCKER-USER -d "$subnet" -j "$reply_chain" 2>/dev/null; do
    iptables -w -D DOCKER-USER -d "$subnet" -j "$reply_chain"
  done
  while iptables -w -C INPUT -i "$bridge" -j "$input_chain" 2>/dev/null; do
    iptables -w -D INPUT -i "$bridge" -j "$input_chain"
  done
  for name in FORWARD INPUT; do
    while ip6tables -w -C "$name" -i "$bridge" -j REJECT 2>/dev/null; do
      ip6tables -w -D "$name" -i "$bridge" -j REJECT
    done
  done
  for name in "$out_chain" "$reply_chain" "$input_chain"; do
    if iptables -w -S "$name" >/dev/null 2>&1; then
      iptables -w -F "$name"
      iptables -w -X "$name"
    fi
  done
  rm -rf "$installed"
  if ((stopped)); then
    echo "starting the worker on --network=none"
    systemctl start "$service"
  fi
  status
  if anything_installed; then
    echo "disable left something behind, see above" >&2
    exit 1
  fi
  echo "disabled on the host."
}

case "${1:-plan}" in
  plan) plan ;;
  status) status ;;
  enable)
    if [[ $# != 4 || "$3" != --until ]]; then
      echo "usage: bash $0 enable <address> --until <UTC time>" >&2
      exit 64
    fi
    enable "$2" "$4"
    ;;
  contain) contain ;;
  disable) disable ;;
  *)
    echo "usage: bash $0 [plan|status|enable <address> --until <time>|contain|disable]" >&2
    exit 64
    ;;
esac
