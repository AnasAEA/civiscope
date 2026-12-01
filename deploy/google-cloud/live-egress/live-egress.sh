#!/bin/bash
# Host side of live collection for the citizen worker, on the VM as root. Changes nothing
# unless asked:
#
#   bash live-egress.sh [plan]                           what each command does
#   bash live-egress.sh status                           hold, drop-ins, cutoff, bridge, rules
#   bash live-egress.sh enable <address> --until <time>  bridge, rules, cutoff timer, drop-in
#   bash live-egress.sh contain                          cut the worker off now and hold it
#   bash live-egress.sh disable                          remove live egress, never starts anything
#   bash live-egress.sh release                          end a hold, after the settings are back
#   bash live-egress.sh boot                             after a reboot: fence what is left
#
# The worker's drop-in runs `preflight` before each live start, and the cutoff timer runs
# `cutoff` (a contain) at <time>.
#
# <address> is the CDN address www.gov.uk is pinned to in the worker, resolved on the VM at
# enable time and inside fastly-ipv4.txt. The worker has no DNS. <time> is when live egress ends,
# in UTC, at most 7 days ahead (for example 2026-12-05T17:00:00Z, before the VM's termination).
#
# Nothing here starts the worker. enable leaves a running worker on --network=none until the
# operator restarts it with the live worker.env; contain, cutoff and disable leave it stopped and
# held (worker.active moved aside, so a reboot doesn't start it either) until `release`.
#
# On Container-Optimized OS /etc is rebuilt at boot, so the drop-ins and the timer go with a
# reboot and the worker comes back on --network=none, or not at all while held. What lasts is on
# the stateful disk: the hold, the installed state, and the worker's own HOSTED_LIVE_UNTIL.
# Docker keeps the worker bridge and puts its own rules back, ours don't come back: `boot` fences
# the bridge again (one line in the startup script, or by hand after a reboot).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# Tests run this against a fake host under a directory of their own.
root=${CIVISCOPE_HOST_ROOT:-}
systemd_dir=$root/etc/systemd/system
unit=$systemd_dir/civiscope-citizen-worker.service
dropin_dir=$unit.d
dropin=$dropin_dir/live-egress.conf
hold_dropin=$dropin_dir/00-live-egress-hold.conf
operations=$root/var/lib/civiscope/operations
installed=$operations/live-egress
hold=$operations/live-egress-hold
active=$operations/worker.active
held_active=$operations/worker.active.held
cutoff_unit=civiscope-live-egress-cutoff
timer_file=$systemd_dir/$cutoff_unit.timer
timer_service_file=$systemd_dir/$cutoff_unit.service
network=civiscope-citizen-worker
bridge=br-cvs-worker
subnet=172.30.86.0/28
out_chain=CIVISCOPE-CITIZEN-WORKER
reply_chain=CIVISCOPE-CITIZEN-WORKER-RX
input_chain=CIVISCOPE-CITIZEN-WORKER-IN
container=civiscope-citizen-worker
service=civiscope-citizen-worker
# Documentation address (RFC 5737): no resolver answers there, and the rules reject it anyway.
no_dns=192.0.2.53
max_days=7
time_format='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'

require_root() {
  if [[ -z "$root" && $EUID != 0 ]]; then
    echo "run as root" >&2
    exit 1
  fi
}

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

# Seconds since the epoch for a UTC time like 2026-12-05T17:00:00Z.
epoch_of() {
  [[ "$1" =~ $time_format ]] || return 1
  date -u -d "${1/T/ }" +%s
}

# The same, refusing anything in the past or too far ahead.
cutoff_epoch() {
  local when=$1 epoch now
  if ! epoch=$(epoch_of "$when"); then
    echo "--until takes a UTC time like 2026-12-05T17:00:00Z, got: $when" >&2
    return 1
  fi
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
  exec=$(base_exec) || return 1
  matches=$(grep -o -- '--network=none' <<<"$exec" | wc -l)
  if [[ "$matches" != 1 ]]; then
    echo "$unit changed: expected one --network=none in its ExecStart, found $matches" >&2
    return 1
  fi
  local live="--network=$network --add-host=www.gov.uk:\${GOVUK_EDGE} --dns=$no_dns"
  echo "${exec/--network=none/$live}"
}

# worker.env as the base unit passes it to the container, under the test root if any.
worker_env() {
  local path
  path=$(base_exec | grep -o -- '--env-file=[^ ]*' | head -n 1)
  path=${path#--env-file=}
  if [[ -z "$path" ]]; then
    echo "$unit has no --env-file" >&2
    return 1
  fi
  echo "$root$path"
}

# The last value docker would take for a key in an env file, nothing if absent.
env_value() {
  sed -n "s/^$2=//p" "$1" | tail -n 1
}

rules() {
  # The installed copy once enable ran, so the rules and the range list stay together.
  if [[ -r "$installed/worker-egress-rules.sh" ]]; then
    bash "$installed/worker-egress-rules.sh" "$@"
  else
    bash "$here/worker-egress-rules.sh" "$@"
  fi
}

# The worker's processes in the host's process table (the container's processes are host
# processes), whatever Docker says. Also the `docker run` client while its unit runs.
worker_processes() {
  local file
  for file in "$root"/proc/[0-9]*/cmdline; do
    [[ -r "$file" ]] || continue
    if tr '\0' ' ' <"$file" 2>/dev/null | grep -q -- '-m civiscope_api\.worker'; then
      file=${file%/cmdline}
      echo "${file##*/}"
    fi
  done
}

# What is on the worker's side of the host, from Docker and from the kernel. Prints "gone", or
# "present: ..." with what is there. Returns 1 when it can't tell: Docker or ip failing or timing
# out, an answer it can't read, or the two disagreeing about the bridge. Nothing here takes a
# failed or unclear answer for "gone", and every decision about the worker goes through this.
worker_inventory() {
  local named attached ports pids id state name
  local -a present=()
  # Every container called like the worker, whatever its state.
  named=$(timeout 30 docker ps --all --no-trunc --filter "name=^/${container}\$" \
    --format '{{.ID}} {{.State}}') || return 1
  # Running containers on the worker network, whatever they are called.
  attached=$(timeout 30 docker ps --no-trunc --filter "network=$network" \
    --format '{{.ID}} {{.Names}}') || return 1
  # The bridge's ports as the kernel sees them: one per container attached to it.
  if ! ports=$(timeout 30 ip -o link show master "$bridge" 2>&1); then
    [[ "$ports" == *"does not exist"* ]] || return 1
    ports=""
  fi
  while read -r id state; do
    [[ -z "$id" ]] && continue
    [[ "$id" =~ ^[0-9a-f]{64}$ && "$state" =~ ^[a-z]+$ ]] || return 1
    case "$state" in
      exited | dead | created) ;;
      *) present+=("$container $state") ;;
    esac
  done <<<"$named"
  while read -r id name; do
    [[ -z "$id" ]] && continue
    [[ "$id" =~ ^[0-9a-f]{64}$ && -n "$name" ]] || return 1
    present+=("$name on $network")
  done <<<"$attached"
  pids=$(worker_processes | tr '\n' ' ')
  [[ -n "${pids// /}" ]] && present+=("worker process ${pids% }")
  ports=$(grep -c "master $bridge" <<<"$ports" || true)
  if [[ -z "${attached//[[:space:]]/}" && "$ports" != 0 ]]; then
    echo "Docker shows nothing on $network but the kernel shows $ports port(s) on $bridge" >&2
    return 1
  fi
  if ((${#present[@]})); then
    echo "present: $(IFS=,; echo "${present[*]}")"
  else
    echo "gone"
  fi
}

# For enable and disable: is the worker (or anything) on the bridge? Can't tell counts as yes.
worker_maybe_attached() {
  local inventory
  inventory=$(worker_inventory) || return 0
  [[ "$inventory" == *" on $network"* ]]
}

# The worker network: prints present or absent, returns 1 when Docker can't tell.
network_state() {
  local out
  if out=$(timeout 30 docker network inspect --format '{{.Name}}' "$network" 2>&1); then
    echo present
  elif [[ "$out" == *"No such network"* || "$out" == *"$network not found"* ]]; then
    echo absent
  else
    return 1
  fi
}

unit_state() {
  systemctl is-active "$service" 2>/dev/null || true
}

held() {
  [[ -e "$hold" || -e "$hold_dropin" || -e "$held_active" ]]
}

chains_present() {
  local name
  for name in "$out_chain" "$reply_chain" "$input_chain"; do
    iptables -w -S "$name" >/dev/null 2>&1 && return 0
  done
  return 1
}

# Can't tell counts as installed, so the fence goes up.
anything_installed() {
  local net
  [[ -e "$dropin" || -d "$installed" || -e "$timer_file" || -e "$timer_service_file" ]] &&
    return 0
  net=$(network_state) || return 0
  [[ "$net" == present ]] && return 0
  chains_present && return 0
  emergency_rules_present && return 0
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

# Every function from here on may run inside `if` or `||`, where bash ignores set -e, so each
# one checks its own commands and returns 1 on the first failure.

emergency_rules=(
  "DOCKER-USER -s $subnet -j DROP"
  "DOCKER-USER -d $subnet -j DROP"
  "INPUT -i $bridge -j DROP"
)

emergency_rules_present() {
  local rule
  for rule in "${emergency_rules[@]}"; do
    # shellcheck disable=SC2086
    iptables -w -C $rule 2>/dev/null && return 0
  done
  return 1
}

# When the fence can't be committed or verified: plain DROPs at the top of the parent chains,
# one at a time, without iptables-restore. disable removes them.
emergency_fence() {
  local rule
  for rule in "${emergency_rules[@]}"; do
    # shellcheck disable=SC2086
    if ! iptables -w -C $rule 2>/dev/null; then
      # shellcheck disable=SC2086
      iptables -w -I ${rule%% *} 1 ${rule#* } || return 1
    fi
  done
}

remove_emergency_fence() {
  local rule
  for rule in "${emergency_rules[@]}"; do
    # shellcheck disable=SC2086
    while iptables -w -C $rule 2>/dev/null; do
      # shellcheck disable=SC2086
      iptables -w -D $rule || return 1
    done
  done
}

# The hold, in three parts: a marker on the stateful disk that every apply refuses on, a drop-in
# that fails every start until reboot, and worker.active moved aside so the boot doesn't start the
# worker afterwards.
hold_marker() {
  [[ -e "$hold" ]] && return 0
  install -d -m 0755 "$operations" || return 1
  printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >"$hold.new" || return 1
  mv "$hold.new" "$hold"
}

hold_dropin_loaded() {
  systemctl show -p DropInPaths --value "$service" 2>/dev/null | grep -q -- "$hold_dropin"
}

hold_start() {
  install -d -m 0755 "$dropin_dir" || return 1
  {
    echo "# Written by live-egress.sh while the worker is held. Removed by live-egress.sh release."
    echo "[Service]"
    echo "ExecStartPre=/bin/sh -c 'echo \"held by live-egress.sh: see $hold\" >&2; exit 1'"
  } >"$hold_dropin.new" || return 1
  mv "$hold_dropin.new" "$hold_dropin" || return 1
  systemctl daemon-reload || return 1
  hold_dropin_loaded
}

hold_boot() {
  if [[ -e "$active" ]]; then
    mv "$active" "$held_active" || return 1
  fi
  [[ ! -e "$active" ]]
}

# Stops the worker and checks that its container is gone and its unit is down, whatever
# systemctl said. Docker kill is the fallback.
stop_worker() {
  local state inventory
  if ! timeout 90 systemctl stop "$service"; then
    echo "systemctl stop $service failed, checking the container directly" >&2
  fi
  if ! inventory=$(worker_inventory) || [[ "$inventory" != gone ]]; then
    echo "the worker may still be there (${inventory:-no clear answer}): killing it" >&2
    timeout 30 docker kill "$container" >/dev/null 2>&1 || true
    timeout 30 docker rm -f "$container" >/dev/null 2>&1 || true
  fi
  if ! inventory=$(worker_inventory); then
    echo "no clear answer from Docker or the kernel: can't tell whether the worker is gone" >&2
    return 1
  fi
  if [[ "$inventory" != gone ]]; then
    echo "the worker is STILL THERE: $inventory" >&2
    return 1
  fi
  state=$(unit_state)
  case "$state" in
    inactive | failed) ;;
    *)
      echo "$service is $state, expected inactive or failed" >&2
      return 1
      ;;
  esac
}

# The fence, its verification, and the emergency rules if either fails. Prints what holds.
fence_now() {
  if rules fence >&2; then
    echo "verified"
  elif emergency_fence; then
    echo "emergency"
    return 1
  else
    echo "failed"
    return 1
  fi
}

# What containment needs, checked again from scratch: the hold in place, the worker positively
# gone with its unit down, and the bridge fenced (or gone). Prints one line per gap; an empty
# output is the only "contained". It never relies on what an earlier step reported. $1 is a
# worker_inventory output read just before, or empty when it gave no clear answer.
containment_gaps() {
  local inventory=$1 state net
  [[ -e "$hold" ]] || echo "no hold marker at $hold"
  hold_dropin_loaded || echo "hold drop-in not loaded"
  [[ ! -e "$active" ]] || echo "worker.active is still there"
  if [[ -z "$inventory" ]]; then
    echo "worker: UNKNOWN (no clear answer from Docker or the kernel)"
  elif [[ "$inventory" != gone ]]; then
    echo "worker: $inventory"
  fi
  state=$(unit_state)
  case "$state" in
    inactive | failed) ;;
    *) echo "unit $service is ${state:-UNKNOWN}" ;;
  esac
  if ! net=$(network_state); then
    echo "worker network: UNKNOWN"
  elif [[ "$net" == present ]] || chains_present; then
    rules verify fenced >/dev/null 2>&1 || echo "bridge not verified fenced"
  fi
}

# Contain and cutoff. Each step runs whatever happened to the one before. The verdict comes from
# containment_gaps afterwards: contained only if every check there passes and no step failed.
contain() {
  local reason=$1 fence="nothing installed" inventory
  local -a failed=() gaps=()
  require_root
  hold_marker "$reason" || failed+=("hold marker $hold")
  hold_start || failed+=("hold drop-in")
  if anything_installed; then
    fence=$(fence_now) || failed+=("fence ($fence)")
  fi
  stop_worker || failed+=("worker stop")
  forget_connections || true
  # A start that passed its checks before the hold existed may have opened the chains again.
  if [[ "$fence" == verified ]] && ! rules verify fenced >/dev/null 2>&1; then
    fence=$(fence_now) || failed+=("fence after stop ($fence)")
  fi
  hold_boot || failed+=("moving worker.active aside")
  status || true
  # One reading for the verdict and the summary, the last one made: they can't disagree.
  inventory=$(worker_inventory) || inventory=""
  mapfile -t gaps < <(containment_gaps "$inventory")
  echo "contain ($reason): hold marker $([[ -e "$hold" ]] && echo yes || echo NO)," \
    "hold drop-in $(hold_dropin_loaded && echo loaded || echo NOT LOADED)," \
    "worker.active $([[ -e "$active" ]] && echo STILL THERE || echo aside)," \
    "fence $fence, worker container $(container_word "$inventory"), unit $(unit_state)"
  if ((${#failed[@]} || ${#gaps[@]})); then
    echo "CONTAINMENT INCOMPLETE ($reason): failed steps: ${failed[*]:-none};" \
      "final check: $(IFS=';'; echo "${gaps[*]:-clean}"). Fix and run contain again." >&2
    exit 1
  fi
  echo "contained: hold in place, worker gone and its unit down, bridge" \
    "$([[ "$fence" == "nothing installed" ]] && echo "gone" || echo "fenced"), each checked" \
    "again just now. Next: cloud-egress.sh close, then live-egress.sh disable."
}

# For the summary line: gone, RUNNING or UNKNOWN, from a worker_inventory output (empty: no clear
# answer).
container_word() {
  local inventory=$1
  if [[ -z "$inventory" ]]; then
    echo UNKNOWN
  elif [[ "$inventory" == gone ]]; then
    echo gone
  else
    echo "RUNNING (${inventory#present: })"
  fi
}

remove_timer() {
  systemctl stop "$cutoff_unit.timer" >/dev/null 2>&1 || true
  rm -f "$timer_file" "$timer_service_file" || return 1
  systemctl reset-failed "$cutoff_unit.timer" "$cutoff_unit.service" >/dev/null 2>&1 || true
}

remove_live_dropin() {
  rm -f "$dropin" || return 1
  systemctl daemon-reload
}

# Bridge, jumps, chains, IPv6 rules and the installed files. Only once nothing is on the bridge.
teardown() {
  local name net inventory
  # Only with clear answers: an unclear one keeps the bridge and the fence.
  if ! net=$(network_state) || ! inventory=$(worker_inventory); then
    echo "no clear answer from Docker or the kernel: keeping the bridge and the fence" >&2
    return 1
  fi
  # The worker may run on --network=none; only something on the bridge keeps it.
  if [[ "$inventory" == *" on $network"* ]]; then
    echo "$inventory, keeping the fence" >&2
    return 1
  fi
  if [[ "$net" == present ]]; then
    timeout 60 docker network rm "$network" >/dev/null || return 1
    net=$(network_state) || return 1
    [[ "$net" == absent ]] || return 1
  fi
  while iptables -w -C DOCKER-USER -s "$subnet" -j "$out_chain" 2>/dev/null; do
    iptables -w -D DOCKER-USER -s "$subnet" -j "$out_chain" || return 1
  done
  while iptables -w -C DOCKER-USER -d "$subnet" -j "$reply_chain" 2>/dev/null; do
    iptables -w -D DOCKER-USER -d "$subnet" -j "$reply_chain" || return 1
  done
  while iptables -w -C INPUT -i "$bridge" -j "$input_chain" 2>/dev/null; do
    iptables -w -D INPUT -i "$bridge" -j "$input_chain" || return 1
  done
  for name in FORWARD INPUT; do
    while ip6tables -w -C "$name" -i "$bridge" -j REJECT 2>/dev/null; do
      ip6tables -w -D "$name" -i "$bridge" -j REJECT || return 1
    done
  done
  for name in "$out_chain" "$reply_chain" "$input_chain"; do
    if iptables -w -S "$name" >/dev/null 2>&1; then
      iptables -w -F "$name" || return 1
      iptables -w -X "$name" || return 1
    fi
  done
  # Last: the bridge is gone, so nothing is left for these to protect.
  remove_emergency_fence || return 1
  rm -rf "$installed"
}

disable() {
  local fence="nothing installed"
  local -a failed=()
  require_root
  # First, so no later start can be live, then the fence for what is running now.
  remove_live_dropin || failed+=("removing $dropin")
  if anything_installed; then
    fence=$(fence_now) || failed+=("fence ($fence)")
  fi
  if worker_maybe_attached || [[ -e "$dropin" ]]; then
    hold_marker "disable stopped the live worker" || failed+=("hold marker")
    hold_start || failed+=("hold drop-in")
    if ! stop_worker; then
      echo "disable stopped before removing anything: the worker may still be on the bridge," \
        "which stays fenced ($fence). Run contain." >&2
      exit 1
    fi
    hold_boot || failed+=("moving worker.active aside")
  fi
  forget_connections || true
  remove_timer || failed+=("cutoff timer")
  systemctl daemon-reload || failed+=("daemon-reload")
  teardown || failed+=("bridge, rules or installed files")
  status || true
  if anything_installed; then
    failed+=("something is left, see above")
  fi
  if ((${#failed[@]})); then
    echo "disable incomplete: $(IFS=,; echo "${failed[*]}")" >&2
    exit 1
  fi
  if held; then
    echo "disabled on the host. The worker is held: switch worker.env back, then release."
  else
    echo "disabled on the host. The worker wasn't on the bridge and was left as it was."
  fi
}

# A worker.env that would run live: HOSTED_LIVE_UNTIL set, or fixture collection not true.
worker_env_is_live() {
  local env fixture
  env=$(worker_env) || return 0
  [[ -r "$env" ]] || return 0
  [[ -n "$(env_value "$env" HOSTED_LIVE_UNTIL)" ]] && return 0
  fixture=$(env_value "$env" HOSTED_FIXTURE_COLLECTION | tr '[:upper:]' '[:lower:]')
  case "$fixture" in
    true | 1 | yes | on | t | y) return 1 ;;
  esac
  return 0
}

release() {
  require_root
  if ! held; then
    echo "not held"
    return 0
  fi
  if anything_installed; then
    echo "live egress is still installed: run disable first" >&2
    exit 1
  fi
  if worker_env_is_live; then
    echo "$(worker_env) still has live settings (HOSTED_LIVE_UNTIL, or fixture collection off):" \
      "switch it back to the fixture first" >&2
    exit 1
  fi
  rm -f "$hold_dropin"
  systemctl daemon-reload
  if [[ -e "$held_active" ]]; then
    mv "$held_active" "$active"
  fi
  rm -f "$hold"
  echo "released. Nothing was started: start the worker with systemctl start $service and check it."
}

# After a reboot, from the startup script before it starts any service (prepare-vm.sh), or by
# hand. COS rebuilt /etc and emptied iptables; Docker put the worker bridge back with its own
# rules. In order:
#   held: the hold again (drop-in, worker.active aside), the bridge fenced, nothing started;
#   nothing installed: nothing;
#   otherwise the bridge fenced first, then: the live window ended while the VM was down, or
#   anything below fails: contain (fenced and held); still open: the cutoff timer and the drop-in
#   back exactly as enable left them, so the worker starts live only through preflight again.
# Exit 0 when the host is as it was (or contained at the cutoff), 1 when it needs a look.
boot() {
  local fence until now
  local -a failed=()
  require_root
  if held; then
    hold_start || failed+=("hold drop-in")
    hold_boot || failed+=("moving worker.active aside")
    if anything_installed; then
      fence=$(fence_now) || failed+=("fence ($fence)")
    fi
    if ((${#failed[@]})); then
      echo "boot: held, but $(IFS=,; echo "${failed[*]}") failed. Run contain." >&2
      exit 1
    fi
    echo "boot: held ($(cat "$hold" 2>/dev/null || echo "marker missing")). Bridge fenced if" \
      "present, the worker stays stopped until release."
    return 0
  fi
  if ! anything_installed; then
    echo "boot: nothing of live egress on this host"
    return 0
  fi
  if ! fence=$(fence_now); then
    contain "boot: the worker bridge couldn't be fenced ($fence)"
    exit 1
  fi
  until=$(sed -n 's/^LIVE_EGRESS_UNTIL=//p' "$installed/live-egress.env" 2>/dev/null || true)
  now=$(date -u +%s)
  if [[ ! "$until" =~ ^[0-9]+$ ]]; then
    contain "boot: no live window recorded in $installed"
    exit 1
  fi
  if ((now >= until)); then
    contain "cutoff at $(date -u -d "@$until" +%FT%TZ), passed while the VM was down"
    exit 0
  fi
  if ! install_timer "$until" || ! install_dropin; then
    # As after a failed enable: no live drop-in left behind, whatever contain finds.
    remove_live_dropin || true
    contain "boot: the live window until $(date -u -d "@$until" +%FT%TZ) couldn't be restored"
    exit 1
  fi
  echo "boot: live window restored until $(date -u -d "@$until" +%FT%TZ): bridge fenced," \
    "cutoff timer armed, drop-in loaded. The worker joins the bridge at its next start," \
    "through preflight."
}

# The cutoff timer for <epoch>, started and checked. For enable and boot.
install_timer() {
  local epoch=$1
  install -d -m 0755 "$systemd_dir" || return 1
  systemctl stop "$cutoff_unit.timer" >/dev/null 2>&1 || true
  systemctl reset-failed "$cutoff_unit.timer" "$cutoff_unit.service" >/dev/null 2>&1 || true
  render_timer "$epoch" >"$timer_file" || return 1
  render_timer_service >"$timer_service_file" || return 1
  systemctl daemon-reload || return 1
  systemctl start "$cutoff_unit.timer" || return 1
  if ! timer_armed "$epoch"; then
    echo "the cutoff timer didn't come up active" >&2
    return 1
  fi
}

# The worker's live drop-in, from the base unit as it is now, loaded and checked. Always after
# install_timer: the worker can never start live without the timer armed.
install_dropin() {
  local exec
  exec=$(live_exec) || return 1
  install -d -m 0755 "$dropin_dir" || return 1
  {
    echo "# Written by live-egress.sh enable. Removed by live-egress.sh disable."
    echo "[Service]"
    echo "EnvironmentFile=$installed/live-egress.env"
    echo "ExecStartPre=-/usr/bin/docker rm -f $container"
    echo "ExecStartPre=/bin/bash $installed/live-egress.sh preflight"
    echo "ExecStart="
    echo "$exec"
  } >"$dropin.new" || return 1
  chmod 0644 "$dropin.new" || return 1
  mv "$dropin.new" "$dropin" || return 1
  systemctl daemon-reload || return 1
  if ! dropin_loaded; then
    echo "systemd didn't load $dropin" >&2
    return 1
  fi
}

render_timer() {
  cat <<EOF
# Written by live-egress.sh enable. Removed by live-egress.sh disable.
[Unit]
Description=End of live egress for the citizen worker

[Timer]
OnCalendar=$(date -u -d "@$1" '+%Y-%m-%d %H:%M:%S') UTC
AccuracySec=1s
Persistent=true
Unit=$cutoff_unit.service
EOF
}

render_timer_service() {
  cat <<EOF
# Written by live-egress.sh enable. Removed by live-egress.sh disable.
[Unit]
Description=End of live egress for the citizen worker: contain and hold it

[Service]
Type=oneshot
ExecStart=/bin/bash $installed/live-egress.sh cutoff
EOF
}

timer_armed() {
  local until=$1
  [[ -r "$timer_file" && -r "$timer_service_file" ]] || return 1
  cmp -s "$timer_file" <(render_timer "$until") || return 1
  cmp -s "$timer_service_file" <(render_timer_service) || return 1
  [[ "$(systemctl is-active "$cutoff_unit.timer" 2>/dev/null || true)" == active ]]
}

dropin_loaded() {
  systemctl show -p DropInPaths --value "$service" 2>/dev/null | grep -q -- "$dropin"
}

# Run by the drop-in before each live start. The start goes ahead only with no hold, before the
# end time, with the cutoff timer armed for that time, a worker.env that stops by then on its
# own, and the rules applied and checked in the kernel.
preflight() {
  local until now env worker_until worker_epoch
  require_root
  if held; then
    echo "held ($(cat "$hold" 2>/dev/null || echo "marker missing")): refusing to start live" >&2
    exit 1
  fi
  until=$(sed -n 's/^LIVE_EGRESS_UNTIL=//p' "$installed/live-egress.env")
  now=$(date -u +%s)
  if [[ ! "$until" =~ ^[0-9]+$ ]] || ((now >= until)); then
    echo "live egress ended (LIVE_EGRESS_UNTIL=$until), refusing to start live" >&2
    exit 1
  fi
  if ! timer_armed "$until"; then
    echo "the cutoff timer isn't armed for $(date -u -d "@$until" +%FT%TZ):" \
      "run enable again, refusing to start live" >&2
    exit 1
  fi
  env=$(worker_env)
  worker_until=$(env_value "$env" HOSTED_LIVE_UNTIL)
  if ! worker_epoch=$(epoch_of "$worker_until"); then
    echo "$env needs HOSTED_LIVE_UNTIL as a UTC time like 2026-12-05T17:00:00Z," \
      "got '$worker_until', refusing to start live" >&2
    exit 1
  fi
  if ((worker_epoch > until || worker_epoch <= now)); then
    echo "HOSTED_LIVE_UNTIL=$worker_until must be in the future and no later than live egress" \
      "($(date -u -d "@$until" +%FT%TZ)), refusing to start live" >&2
    exit 1
  fi
  exec bash "$installed/worker-egress-rules.sh" apply
}

enable() {
  local address=$1 until=$2 epoch stopped=0
  require_root
  [[ -r "$unit" ]] || { echo "missing $unit" >&2; exit 1; }
  if held; then
    echo "held ($(cat "$hold" 2>/dev/null || echo "marker missing")): run release first" >&2
    exit 1
  fi
  check_address "$address"
  epoch=$(cutoff_epoch "$until")
  # Checked before anything changes: install_dropin builds the live ExecStart the same way.
  live_exec >/dev/null
  worker_env >/dev/null
  if worker_maybe_attached; then
    # A new pin or range list: never replace the rules under a running worker. Can't tell
    # counts as attached: the worker is stopped and checked first.
    echo "stopping the worker before replacing its rules"
    stopped=1
  fi
  if ! enable_steps "$address" "$epoch" "$until" "$stopped"; then
    enable_failed "$stopped"
  fi
  status || true
  echo "enabled on the host until $until. Nothing was started: the worker joins $network at" \
    "its next start, which refuses unless worker.env has HOSTED_LIVE_UNTIL no later than $until."
}

# In order: the worker off the bridge, the files, the rules, the cutoff timer, and the drop-in
# last, so the worker can never start live without the timer armed.
enable_steps() {
  local address=$1 epoch=$2 until=$3 stopped=$4
  if ((stopped)); then
    stop_worker || return 1
  fi
  install -d -m 0755 "$installed" || return 1
  install -m 0755 "$here/live-egress.sh" "$installed/live-egress.sh" || return 1
  install -m 0755 "$here/worker-egress-rules.sh" "$installed/worker-egress-rules.sh" || return 1
  install -m 0644 "$here/fastly-ipv4.txt" "$installed/fastly-ipv4.txt" || return 1
  printf 'GOVUK_EDGE=%s\nLIVE_EGRESS_UNTIL=%s\nLIVE_EGRESS_UNTIL_UTC=%s\n' \
    "$address" "$epoch" "$until" >"$installed/live-egress.env.new" || return 1
  chmod 0644 "$installed/live-egress.env.new" || return 1
  mv "$installed/live-egress.env.new" "$installed/live-egress.env" || return 1
  bash "$installed/worker-egress-rules.sh" apply || return 1
  install_timer "$epoch" || return 1
  install_dropin
}

# Back to nothing installed, fail closed. A worker enable stopped stays stopped and held.
enable_failed() {
  local stopped=$1
  local -a failed=()
  echo "enable failed: removing everything it installed" >&2
  if ((stopped)); then
    hold_marker "enable failed after stopping the live worker" || failed+=("hold marker")
    hold_start || failed+=("hold drop-in")
    hold_boot || failed+=("moving worker.active aside")
  fi
  remove_live_dropin || failed+=("removing $dropin")
  if anything_installed; then
    fence_now >/dev/null || failed+=("fence")
  fi
  remove_timer || failed+=("cutoff timer")
  systemctl daemon-reload || failed+=("daemon-reload")
  teardown || failed+=("bridge, rules or installed files")
  if ((${#failed[@]})); then
    echo "and the rollback is incomplete: $(IFS=,; echo "${failed[*]}"). Run contain." >&2
  fi
  exit 1
}

plan() {
  cat <<EOF
enable <address> --until <time>   (refused while held)
  check <address> is an IPv4 address inside fastly-ipv4.txt, <time> within $max_days days
  if the worker is attached to $network: stop it and check it is down
  copy live-egress.sh, worker-egress-rules.sh, fastly-ipv4.txt and
    GOVUK_EDGE=<address>, LIVE_EGRESS_UNTIL=<time> to $installed/
  worker-egress-rules.sh apply: chains $out_chain, $reply_chain and $input_chain in one
    iptables-restore commit, the bridge $network ($subnet, $bridge, no ICC, no IPv6), then a
    comparison of the rules in the kernel with the expected ones
  $timer_file and its service: at <time>, live-egress.sh cutoff; started and checked active
  last, $dropin:
    EnvironmentFile=$installed/live-egress.env
    ExecStartPre=-/usr/bin/docker rm -f $container
    ExecStartPre=/bin/bash $installed/live-egress.sh preflight
    ExecStart= (cleared) then the base unit's ExecStart with --network=none replaced by
      --network=$network --add-host=www.gov.uk:\${GOVUK_EDGE} --dns=$no_dns
  any failure: remove all of it (fail closed); a worker it stopped stays stopped and held
  never starts the worker

preflight (before each live start): no hold, before <time>, the timer armed for <time>,
  worker.env with HOSTED_LIVE_UNTIL in the future and no later than <time>, then apply

contain, and cutoff at <time> (each step runs even if one before failed):
  hold: $hold, then $hold_dropin (every start fails), then worker.active moved aside
  fence: every chain rejects or drops in one commit, checked; plain DROP rules if that fails
  stop the worker, kill its container if it outlives the stop, check both are down
  delete the bridge's conntrack entries, check the fence again
  exit 1 and CONTAINMENT INCOMPLETE unless all of that holds

disable:
  remove $dropin, fence, and if the worker is on the bridge: hold it, stop it, check it
  remove the cutoff timer, the bridge, the chains, the IPv6 rules, the DROPs, $installed/
  never starts the worker and never ends a hold

release (after disable, with worker.env back to the fixture):
  remove the hold drop-in and the marker, move worker.active back; starts nothing

boot (after a reboot, if anything of live egress is left): fence; starts nothing
EOF
  if [[ -r "$unit" ]]; then
    echo
    echo "ExecStart enable would write:"
    live_exec || true
  fi
}

status() {
  local name env
  if held; then
    echo "HELD: $(cat "$hold" 2>/dev/null || echo "marker missing"), hold drop-in" \
      "$([[ -e "$hold_dropin" ]] && echo present || echo absent)," \
      "worker.active $([[ -e "$held_active" ]] && echo aside || echo "not aside")"
  else
    echo "hold: none"
  fi
  echo "worker.active: $([[ -e "$active" ]] && echo present || echo absent)"
  echo "drop-in: $([[ -e "$dropin" ]] && echo present || echo absent)"
  if [[ -r "$installed/live-egress.env" ]]; then
    echo "settings: $(tr '\n' ' ' <"$installed/live-egress.env")"
  fi
  if env=$(worker_env 2>/dev/null) && [[ -r "$env" ]]; then
    echo "worker.env HOSTED_LIVE_UNTIL: $(env_value "$env" HOSTED_LIVE_UNTIL)"
  fi
  echo "cutoff timer: $([[ -e "$timer_file" ]] && echo installed || echo absent)," \
    "$(systemctl is-active "$cutoff_unit.timer" 2>/dev/null || true)"
  echo "tools: iptables-restore $(command -v iptables-restore >/dev/null && echo yes || echo NO)," \
    "conntrack $(command -v conntrack >/dev/null && echo yes || echo no)"
  if emergency_rules_present; then
    echo "emergency DROP rules: present"
  fi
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
  echo "worker unit: $(unit_state)"
  echo "worker inventory: $(worker_inventory 2>&1 || echo "UNKNOWN (no clear answer)")"
  # --type: the worker's container and its bridge share a name.
  if docker inspect --type container "$container" >/dev/null 2>&1; then
    echo "worker networks: $(docker inspect --type container --format \
      '{{.HostConfig.NetworkMode}} {{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}' \
      "$container")"
  else
    echo "worker container: none"
  fi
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
  preflight) preflight ;;
  contain) contain "contained by hand" ;;
  cutoff) contain "cutoff at $(sed -n 's/^LIVE_EGRESS_UNTIL_UTC=//p' \
    "$installed/live-egress.env" 2>/dev/null || true)" ;;
  disable) disable ;;
  release) release ;;
  boot) boot ;;
  *)
    echo "usage: bash $0 [plan|status|enable <address> --until <time>|contain|disable|release|boot]" >&2
    exit 64
    ;;
esac
