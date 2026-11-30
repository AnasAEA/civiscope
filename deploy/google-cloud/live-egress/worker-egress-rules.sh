#!/bin/bash
# Host side of the live worker's egress, run before each worker start by the live-egress drop-in
# (live-egress.sh enable), like citizen-api-network.sh for the API. Installed next to its range
# list in /var/lib/civiscope/operations/live-egress/.
#
# The worker gets its own bridge. Its traffic may leave only as TCP 443 to the CDN ranges in
# fastly-ipv4.txt. Everything else is rejected here: the metadata server (including DNS), the
# Google VIP, the VPC, the API's bridge and published port, and the host itself.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
ranges_file=${CIVISCOPE_CDN_RANGES:-$here/fastly-ipv4.txt}
network=civiscope-citizen-worker
subnet=172.30.86.0/28
bridge=br-cvs-worker
chain=CIVISCOPE-CITIZEN-WORKER
input_chain=CIVISCOPE-CITIZEN-WORKER-IN

mapfile -t ranges < <(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$ranges_file" | grep -v '^$')
if ((${#ranges[@]} == 0)); then
  echo "no CDN ranges in $ranges_file, refusing to open anything" >&2
  exit 1
fi
for range in "${ranges[@]}"; do
  if [[ ! "$range" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/([89]|1[0-9]|2[0-9]|3[0-2])$ ]]; then
    echo "not an IPv4 range of /8 or narrower: $range" >&2
    exit 1
  fi
done

if ! docker network inspect "$network" >/dev/null 2>&1; then
  docker network create --driver bridge --subnet "$subnet" \
    --opt com.docker.network.bridge.name="$bridge" \
    --opt com.docker.network.bridge.enable_icc=false "$network" >/dev/null
fi
[[ "$(docker network inspect --format \
  '{{.Driver}} {{.EnableIPv6}} {{.Internal}} {{(index .IPAM.Config 0).Subnet}} {{index .Options "com.docker.network.bridge.name"}}' \
  "$network")" = "bridge false false $subnet $bridge" ]]

# Forwarded traffic from the worker's bridge. Rebuilt on every start, so the list and the rules
# never drift apart.
if ! iptables -w -S "$chain" >/dev/null 2>&1; then
  iptables -w -N "$chain"
fi
iptables -w -F "$chain"
iptables -w -A "$chain" -d 169.254.169.254/32 -j REJECT
iptables -w -A "$chain" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
for range in "${ranges[@]}"; do
  iptables -w -A "$chain" -d "$range" -p tcp --dport 443 -j RETURN
done
iptables -w -A "$chain" -j REJECT
if ! iptables -w -C DOCKER-USER -s "$subnet" -j "$chain" 2>/dev/null; then
  iptables -w -I DOCKER-USER 1 -s "$subnet" -j "$chain"
fi

# Traffic to the host itself (sshd on the bridge gateway, anything else listening) never goes
# through DOCKER-USER, so it has its own chain.
if ! iptables -w -S "$input_chain" >/dev/null 2>&1; then
  iptables -w -N "$input_chain"
fi
iptables -w -F "$input_chain"
iptables -w -A "$input_chain" -j REJECT
if ! iptables -w -C INPUT -i "$bridge" -j "$input_chain" 2>/dev/null; then
  iptables -w -I INPUT 1 -i "$bridge" -j "$input_chain"
fi

# The bridge has no IPv6, and the VM has none either. Refuse anyway if Docker ever adds it.
if ip6tables -w -S >/dev/null 2>&1; then
  if ! ip6tables -w -C FORWARD -i "$bridge" -j REJECT 2>/dev/null; then
    ip6tables -w -I FORWARD 1 -i "$bridge" -j REJECT
  fi
fi
