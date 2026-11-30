#!/bin/bash
# Cloud side of live collection for the citizen VM, from an operator workstation with gcloud.
# Changes nothing unless asked, and applying needs the project id twice:
#
#   bash cloud-egress.sh plan <project>                   the commands apply and remove would run
#   bash cloud-egress.sh status <project>                 what exists now (read-only)
#   bash cloud-egress.sh apply <project> --confirm <project>
#   bash cloud-egress.sh close <project> --confirm <project>    delete the firewall rule only
#   bash cloud-egress.sh remove <project> --confirm <project>   rule, then NAT, then router
#
# The VM has no external address, so it needs Cloud NAT to reach the internet at all. The deny-all
# egress rule (priority 1000) stays; one allow rule at priority 900 admits TCP 443 to the CDN
# ranges in fastly-ipv4.txt and nothing else. The rule covers the whole VM, so the API container
# stays limited by its own host chain to the Google VIP (citizen-api-network.sh), and the worker
# by its chain (worker-egress-rules.sh).
#
# close is the fast way back: without the rule, NAT has nothing it may carry.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
region=europe-west9
vpc=civiscope-citizen
subnet=citizen-vm
tag=citizen-vm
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

exists() {
  gc "$@" >/dev/null 2>&1
}

present() {
  if exists "$@"; then echo present; else echo absent; fi
}

status() {
  echo "router $router: $(present compute routers describe "$router" --region="$region")"
  echo "nat $nat: $(present compute routers nats describe "$nat" --router="$router" \
    --region="$region")"
  echo "rule $rule: $(present compute firewall-rules describe "$rule")"
  if exists compute firewall-rules describe "$rule"; then
    gc compute firewall-rules describe "$rule" \
      --format='value(direction,priority,disabled,targetTags.list(),destinationRanges.len())'
  fi
  echo "deny-all egress, must stay:"
  gc compute firewall-rules describe citizen-vm-egress-deny \
    --format='value(priority,disabled,destinationRanges.list())'
}

rule_present() {
  exists compute firewall-rules describe "$rule"
}

nat_present() {
  exists compute routers nats describe "$nat" --router="$router" --region="$region"
}

router_present() {
  exists compute routers describe "$router" --region="$region"
}

case "$action" in
  plan)
    echo "# apply"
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
  status) status ;;
  apply)
    if ! exists compute firewall-rules describe citizen-vm-egress-deny; then
      echo "citizen-vm-egress-deny is missing, refusing to add NAT" >&2
      exit 1
    fi
    router_present || create_router run
    nat_present || create_nat run
    rule_present || create_rule run
    status
    ;;
  close)
    if rule_present; then delete_rule run; fi
    status
    ;;
  remove)
    if rule_present; then delete_rule run; fi
    if nat_present; then delete_nat run; fi
    if router_present; then delete_router run; fi
    status
    ;;
esac
