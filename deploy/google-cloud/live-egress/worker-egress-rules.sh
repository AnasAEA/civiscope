#!/bin/bash
# Host rules for the live worker's bridge. live-egress.sh enable installs this next to its range
# list in /var/lib/civiscope/operations/live-egress/, and the worker's drop-in runs `apply` before
# each start:
#
#   worker-egress-rules.sh render [open|fenced]  print the iptables-restore input, change nothing
#   worker-egress-rules.sh apply                 bridge, then the rules in one commit, then verify
#   worker-egress-rules.sh verify [open|fenced]  compare the rules in the kernel with render
#   worker-egress-rules.sh fence                 reject everything from and to the bridge
#
# Open, the worker's traffic may leave only as TCP 443 to the CDN ranges in fastly-ipv4.txt, and
# only replies to those connections come back. Everything else is rejected: the metadata server
# (its DNS included), the Google VIP, the VPC, the API's bridge and published port, the host.
# Fenced, nothing goes either way, established connections included.
#
# Each change is one iptables-restore commit, all or nothing: a chain is never empty or half
# built while its jump is in place. apply also refuses while any container is attached to the
# bridge (rules are never replaced under a running worker), after LIVE_EGRESS_UNTIL, and while
# live-egress.sh holds the worker (its marker sits next to the installed directory, on the
# stateful disk, and only live-egress.sh release removes it). A refusal fails the worker's start,
# so it never starts unchecked.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
ranges_file=${CIVISCOPE_CDN_RANGES:-$here/fastly-ipv4.txt}
env_file=$here/live-egress.env
hold=${here%/*}/live-egress-hold
network=civiscope-citizen-worker
subnet=172.30.86.0/28
bridge=br-cvs-worker
# iptables chain names stop at 28 characters.
out_chain=CIVISCOPE-CITIZEN-WORKER
reply_chain=CIVISCOPE-CITIZEN-WORKER-RX
input_chain=CIVISCOPE-CITIZEN-WORKER-IN
reject="-j REJECT --reject-with icmp-port-unreachable"

ranges=()
load_ranges() {
  mapfile -t ranges < <(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$ranges_file" | grep -v '^$')
  if ((${#ranges[@]} == 0)); then
    echo "no CDN ranges in $ranges_file, refusing to open anything" >&2
    exit 1
  fi
  local range
  for range in "${ranges[@]}"; do
    if [[ ! "$range" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/([89]|1[0-9]|2[0-9]|3[0-2])$ ]]; then
      echo "not an IPv4 range of /8 or narrower: $range" >&2
      exit 1
    fi
  done
}

ip_number() {
  local IFS=.
  local -a part
  read -r -a part <<<"$1"
  echo $(((part[0] << 24) | (part[1] << 16) | (part[2] << 8) | part[3]))
}

# True if the CIDR $2 lies inside the CIDR $1.
cidr_inside() {
  local outer=$1 inner=$2 outer_bits=${1#*/} inner_bits=${2#*/} mask
  ((inner_bits >= outer_bits)) || return 1
  mask=$(((0xffffffff << (32 - outer_bits)) & 0xffffffff))
  (($(($(ip_number "${inner%/*}") & mask)) == $(($(ip_number "${outer%/*}") & mask))))
}

# The bodies of the three chains, under the names given. Only these lines differ between open
# and fenced.
chain_bodies() {
  local state=$1 out=$2 reply=$3 input=$4 range
  if [[ "$state" == open ]]; then
    echo "-A $out -d 169.254.169.254/32 $reject"
    for range in "${ranges[@]}"; do
      echo "-A $out -d $range -p tcp -m tcp --dport 443 -j RETURN"
    done
    echo "-A $reply -p tcp -m tcp --sport 443 -m conntrack --ctstate ESTABLISHED -j RETURN"
    echo "-A $reply -p icmp -m conntrack --ctstate RELATED -j RETURN"
  fi
  echo "-A $out $reject"
  echo "-A $reply -j DROP"
  echo "-A $input $reject"
}

jumps=(
  "DOCKER-USER -s $subnet -j $out_chain"
  "DOCKER-USER -d $subnet -j $reply_chain"
  "INPUT -i $bridge -j $input_chain"
)

render() {
  local state=$1 jump
  echo "*filter"
  # In --noflush mode, declaring an existing user chain empties it inside the same commit.
  echo ":$out_chain - [0:0]"
  echo ":$reply_chain - [0:0]"
  echo ":$input_chain - [0:0]"
  chain_bodies "$state" "$out_chain" "$reply_chain" "$input_chain"
  for jump in "${jumps[@]}"; do
    # -C needs the chain to exist; a missing chain means a missing jump too.
    # shellcheck disable=SC2086
    if ! iptables -w -C $jump 2>/dev/null; then
      echo "-I ${jump%% *} 1 ${jump#* }"
    fi
  done
  echo "COMMIT"
}

commit() {
  render "$1" | iptables-restore -w --noflush
}

is_our_jump() {
  local jump
  for jump in "${jumps[@]}"; do
    [[ "$1" == "-A $jump" ]] && return 0
  done
  return 1
}

# The jump must be in its chain exactly once, and every rule before it must belong to another
# bridge: an -i for another interface, or an -s inside private space that doesn't overlap ours.
check_jump() {
  local jump=$1 parent=${1%% *} spec=${1#* } line seen=0 position=0 other
  while read -r line; do
    [[ "$line" == "-A $parent "* ]] || continue
    position=$((position + 1))
    if [[ "$line" == "-A $parent $spec" ]]; then
      seen=$((seen + 1))
      continue
    fi
    ((seen == 0)) || continue
    if is_our_jump "$line"; then
      continue
    elif [[ "$line" =~ \ -i\ ([^ ]+) ]]; then
      other=${BASH_REMATCH[1]}
      [[ "$other" != "$bridge" && "$other" != *+ ]] && continue
    elif [[ "$line" =~ \ -s\ ([0-9.]+/[0-9]+) ]]; then
      other=${BASH_REMATCH[1]}
      if ! cidr_inside "$other" "$subnet" && ! cidr_inside "$subnet" "$other" &&
        { cidr_inside 10.0.0.0/8 "$other" || cidr_inside 172.16.0.0/12 "$other" ||
          cidr_inside 192.168.0.0/16 "$other"; }; then
        continue
      fi
    fi
    echo "rule $position of $parent comes before '$spec' and may match the worker: $line" >&2
    return 1
  done < <(iptables -w -S "$parent")
  if ((seen != 1)); then
    echo "'$spec' is in $parent $seen times, expected once" >&2
    return 1
  fi
}

verify() {
  local state=${1:-open} problems=0 name reference jump
  local -a names=("$out_chain" "$reply_chain" "$input_chain")
  local -a references=(CVS-VERIFY-OUT CVS-VERIFY-RX CVS-VERIFY-IN)
  # The expected chains, built by the same iptables from the same lines, unreferenced. This
  # compares what the kernel holds, whatever the iptables flavour prints.
  {
    echo "*filter"
    for reference in "${references[@]}"; do echo ":$reference - [0:0]"; done
    chain_bodies "$state" "${references[@]}"
    echo "COMMIT"
  } | iptables-restore -w --noflush
  for index in 0 1 2; do
    name=${names[$index]}
    reference=${references[$index]}
    if ! diff -u <(iptables -w -S "$reference" | sed "s/$reference/$name/g") \
      <(iptables -w -S "$name" 2>/dev/null) >&2; then
      echo "$name differs from the $state rules" >&2
      problems=1
    fi
    iptables -w -F "$reference"
    iptables -w -X "$reference"
  done
  for jump in "${jumps[@]}"; do
    check_jump "$jump" || problems=1
  done
  if ip6tables -w -S >/dev/null 2>&1; then
    for name in FORWARD INPUT; do
      if ! ip6tables -w -C "$name" -i "$bridge" -j REJECT 2>/dev/null; then
        echo "IPv6 $name rule for $bridge missing" >&2
        problems=1
      fi
    done
  fi
  if docker network inspect "$network" >/dev/null 2>&1; then
    local config
    config=$(docker network inspect --format \
      '{{.Driver}} {{.EnableIPv6}} {{.Internal}} {{(index .IPAM.Config 0).Subnet}} {{index .Options "com.docker.network.bridge.name"}} {{index .Options "com.docker.network.bridge.enable_icc"}}' \
      "$network")
    if [[ "$config" != "bridge false false $subnet $bridge false" ]]; then
      echo "$network is not the expected bridge: $config" >&2
      problems=1
    fi
  fi
  if ((problems)); then
    echo "verify $state: FAILED" >&2
    return 1
  fi
  echo "verify $state: ok"
}

ipv6_rules() {
  local name
  if ip6tables -w -S >/dev/null 2>&1; then
    for name in FORWARD INPUT; do
      if ! ip6tables -w -C "$name" -i "$bridge" -j REJECT 2>/dev/null; then
        ip6tables -w -I "$name" 1 -i "$bridge" -j REJECT
      fi
    done
  fi
}

# Names of the containers on the bridge, nothing if there is no bridge yet.
attached() {
  docker network inspect --format '{{range .Containers}}{{.Name}} {{end}}' "$network" \
    2>/dev/null || true
}

apply() {
  if [[ -e "$hold" ]]; then
    echo "held ($(cat "$hold")): refusing to open. live-egress.sh release ends a hold" >&2
    exit 1
  fi
  # shellcheck source=/dev/null
  source "$env_file"
  if [[ ! "${LIVE_EGRESS_UNTIL:-}" =~ ^[0-9]+$ ]] || (($(date -u +%s) >= LIVE_EGRESS_UNTIL)); then
    echo "live egress ended at ${LIVE_EGRESS_UNTIL_UTC:-an unknown time}, refusing to open" >&2
    exit 1
  fi
  local busy
  busy=$(attached)
  if [[ -n "${busy// /}" ]]; then
    echo "containers attached to $network: ${busy% }. Stop them first, refusing to replace rules" >&2
    exit 1
  fi
  # The rules go in before the bridge exists, so the bridge is never up without them.
  ipv6_rules
  commit open
  if ! docker network inspect "$network" >/dev/null 2>&1; then
    docker network create --driver bridge --subnet "$subnet" \
      --opt com.docker.network.bridge.name="$bridge" \
      --opt com.docker.network.bridge.enable_icc=false "$network" >/dev/null
  fi
  verify open
}

fence() {
  ipv6_rules
  commit fenced
  verify fenced
}

load_ranges
case "${1:-}" in
  render) render "${2:-open}" ;;
  apply) apply ;;
  verify) verify "${2:-open}" ;;
  fence) fence ;;
  *)
    echo "usage: bash $0 render [open|fenced] | apply | verify [open|fenced] | fence" >&2
    exit 64
    ;;
esac
