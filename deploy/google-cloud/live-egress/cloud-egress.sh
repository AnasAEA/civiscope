#!/bin/bash
# Cloud side of live collection for the citizen VM, from an operator workstation with gcloud and
# python3. Changes nothing unless asked, and changing anything needs the project id twice:
#
#   bash cloud-egress.sh plan <project>                   the commands apply, close, remove run
#   bash cloud-egress.sh status <project>                 read-only: state and every problem
#   bash cloud-egress.sh apply <project> --confirm <project>
#   bash cloud-egress.sh close <project> --confirm <project>    delete the firewall rule only
#   bash cloud-egress.sh remove <project> --confirm <project>   rule, then NAT, then router
#
# The VM has no external address, so it needs Cloud NAT to reach the internet at all. The deny-all
# egress rule (priority 1000) stays; one allow rule at priority 900 admits TCP 443 to the CDN
# ranges in fastly-ipv4.txt and nothing else. The rule covers the whole VM, so the API container
# stays limited by its own host chain to the Google VIP (citizen-api-network.sh), and the worker
# by its chains (worker-egress-rules.sh).
#
# Every command first reads the project (instances, subnet, firewall rules, the VM's effective
# firewalls and policies, routers) and cloud_state.py compares it with what we expect. apply
# refuses unless the project is in a known state with no problem: a resource of ours that exists
# but differs, another egress allow rule or policy rule reaching the VM, another router on the
# VPC, another instance under the tag or in the subnet. apply only creates what is missing, then
# reads again and must find exactly the applied state, or it deletes the rule again.
#
# close is the fast way back: without the rule, NAT has nothing it may carry. It doesn't end
# connections that are already open (the VPC firewall tracks them): stop the worker or run
# live-egress.sh contain on the VM for that.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
region=europe-west9
vpc=civiscope-citizen
subnet=citizen-vm
tag=citizen-vm
vm=civiscope-citizen-api
router=citizen-egress-router
nat=citizen-egress-nat
rule=citizen-worker-cdn-https

usage() {
  echo "usage: bash $0 plan|status <project> | apply|close|remove <project> --confirm <project>" >&2
  exit 64
}

(($# >= 2)) || usage
action=$1
project=$2
if [[ ! "$project" =~ ^civiscope-citizen-[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
  echo "not a citizen project id: $project" >&2
  exit 64
fi
case "$action" in
  plan | status) (($# == 2)) || usage ;;
  apply | close | remove)
    if [[ $# != 4 || "$3" != --confirm || "$4" != "$project" ]]; then
      usage
    fi
    ;;
  *) usage ;;
esac

ranges=$(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$here/fastly-ipv4.txt" | grep -v '^$' | paste -sd, -)
[[ -n "$ranges" ]] || { echo "no ranges in fastly-ipv4.txt" >&2; exit 1; }

gc() {
  gcloud --project="$project" --quiet "$@"
}

# Each step takes the runner: show prints the exact command, run prints and runs it.
show() {
  printf 'gcloud --project=%s --quiet' "$project"
  printf ' %q' "$@"
  echo
}

run() {
  printf '+ '
  show "$@"
  gc "$@"
}

create_router() {
  "$1" compute routers create "$router" --region="$region" --network="$vpc"
}

create_nat() {
  "$1" compute routers nats create "$nat" --router="$router" --region="$region" \
    --nat-custom-subnet-ip-ranges="$subnet" --auto-allocate-nat-external-ips \
    --min-ports-per-vm=64 --enable-logging --log-filter=ERRORS_ONLY
}

create_rule() {
  "$1" compute firewall-rules create "$rule" --network="$vpc" --direction=EGRESS \
    --priority=900 --action=ALLOW --rules=tcp:443 --target-tags="$tag" \
    --destination-ranges="$ranges" --enable-logging --logging-metadata=exclude-all \
    --description="Live collection worker to the CDN ranges only (live-source-activation.md)"
}

delete_rule() {
  "$1" compute firewall-rules delete "$rule"
}

delete_nat() {
  "$1" compute routers nats delete "$nat" --router="$router" --region="$region"
}

delete_router() {
  "$1" compute routers delete "$router" --region="$region"
}

state_dir=$(mktemp -d)
trap 'rm -rf "$state_dir"' EXIT

# Read-only. A failed read stops everything: no decision on a partial picture.
read_project() {
  local zone
  gc compute instances list --format=json >"$state_dir/instances.json"
  gc compute networks subnets describe "$subnet" --region="$region" --format=json \
    >"$state_dir/subnet.json"
  gc compute firewall-rules list --format=json >"$state_dir/firewalls.json"
  gc compute routers list --format=json >"$state_dir/routers.json"
  zone=$(gc compute instances list --filter="name=$vm" --format='value(zone.basename())')
  if [[ -z "$zone" ]]; then
    echo "instance $vm not found" >&2
    exit 1
  fi
  gc compute instances network-interfaces get-effective-firewalls "$vm" --zone="$zone" \
    --network-interface=nic0 --format=json >"$state_dir/effective.json"
}

check() {
  read_project
  python3 "$here/cloud_state.py" "$state_dir" "$here/fastly-ipv4.txt" "$@"
}

present() {
  grep -q "$1 present" <<<"$2"
}

case "$action" in
  plan)
    echo "# apply (only what is missing, after the checks)"
    create_router show
    create_nat show
    create_rule show
    echo "# close: the rule only"
    delete_rule show
    echo "# remove: the rule, then NAT, then the router"
    delete_rule show
    delete_nat show
    delete_router show
    ;;
  status) check ;;
  apply)
    if ! report=$(check); then
      echo "$report"
      echo "refusing to apply: the project isn't in a known state without problems" >&2
      exit 1
    fi
    echo "$report"
    present "router" "$report" || create_router run
    present "nat" "$report" || create_nat run
    present "rule" "$report" || create_rule run
    if ! check applied; then
      echo "the project isn't exactly in the applied state after apply, deleting the rule" >&2
      delete_rule run || true
      exit 1
    fi
    ;;
  close)
    # Deleting an allow rule only narrows egress, so it never waits for the checks.
    if gc compute firewall-rules describe "$rule" >/dev/null 2>&1; then delete_rule run; fi
    check
    ;;
  remove)
    if gc compute firewall-rules describe "$rule" >/dev/null 2>&1; then delete_rule run; fi
    if gc compute routers nats describe "$nat" --router="$router" --region="$region" \
      >/dev/null 2>&1; then
      delete_nat run
    fi
    if gc compute routers describe "$router" --region="$region" >/dev/null 2>&1; then
      delete_router run
    fi
    check baseline
    ;;
esac
