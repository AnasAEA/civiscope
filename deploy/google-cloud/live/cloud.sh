#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
command="${1:-plan}"
project="${LIVE_PROJECT:?Set LIVE_PROJECT to the dedicated live project ID}"
region=europe-west9
bucket="${project}-live-state"
network=civiscope-analysis
subnet=civiscope-analysis-paris
registry="${region}-docker.pkg.dev/${project}/live"
collection=civiscope-live-collect
gateway=civiscope-live-gateway
analysis=civiscope-live-analyzer
web=civiscope-live-web
cap="${LIVE_MAX_OPERATIONS:-32}"
stop="${LIVE_STOP_EPOCH:-0}"

if [[ ! "$project" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ || "$project" == civiscope-citizen-2026-anas ]]; then
  echo "Use a dedicated project ID. The Gate D project is excluded." >&2
  exit 2
fi
if [[ ! "$cap" =~ ^[1-9][0-9]?$ ]] || (( cap > 32 )); then
  echo "LIVE_MAX_OPERATIONS must be 1–32." >&2
  exit 2
fi

g() { gcloud --quiet --project "$project" "$@"; }
run() { g run "$@" --region "$region"; }
account() { printf '%s@%s.iam.gserviceaccount.com' "live-$1" "$project"; }
service_url() { run services describe "$1" --format='value(status.url)'; }
private_service() {
  local name="$1" identity="$2" image="$3"
  shift 3
  run deploy "$name" --image "$image" --service-account "$(account "$identity")" \
    --no-allow-unauthenticated --invoker-iam-check --ingress=all \
    --min=0 --max=1 --min-instances=0 --max-instances=1 --cpu=1 --cpu-throttling --no-cpu-boost \
    --memory=512Mi --port=8080 "$@"
}
allow_invocation() {
  run services add-iam-policy-binding "$1" --role=roles/run.servicesInvoker \
    --member="serviceAccount:$(account "$2")"
}
require_window() {
  local now
  now="$(date -u +%s)"
  if [[ ! "$stop" =~ ^[0-9]{10}$ ]] || (( stop <= now || stop > now + 345600 )); then
    echo "Set LIVE_STOP_EPOCH to a UTC Unix timestamp in the next 96 hours." >&2
    exit 2
  fi
}
require_images() {
  for image in "${LIVE_API_IMAGE:-}" "${LIVE_WEB_IMAGE:-}"; do
    if [[ "$image" != "$registry/"* || ! "${image##*@sha256:}" =~ ^[a-f0-9]{64}$ || "$image" != *@sha256:* ]]; then
      echo "Provide both images by immutable sha256 digest from $registry." >&2
      exit 2
    fi
  done
}

case "$command" in
  plan)
    printf 'Project %s (%s)\nImages %s\nBucket gs://%s\nServices %s %s %s\nJob %s\nLifetime starts %s\n' \
      "$project" "$region" "$registry" "$bucket" "$web" "$gateway" "$analysis" "$collection" "$cap"
    ;;
  prepare)
    g services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com \
      storage.googleapis.com compute.googleapis.com iam.googleapis.com
    for identity in web gateway collector analyzer; do
      if ! g iam service-accounts describe "$(account "$identity")" >/dev/null 2>&1; then
        g iam service-accounts create "live-$identity"
      fi
    done
    if ! g artifacts repositories describe live --location "$region" >/dev/null 2>&1; then
      g artifacts repositories create live --location "$region" --repository-format=docker
    fi
    if ! g storage buckets describe "gs://$bucket" >/dev/null 2>&1; then
      g storage buckets create "gs://$bucket" --location "$region" \
        --uniform-bucket-level-access --public-access-prevention
    fi
    g storage buckets update "gs://$bucket" --versioning --clear-soft-delete \
      --lifecycle-file "$here/lifecycle.json"
    g storage buckets add-iam-policy-binding "gs://$bucket" --role=roles/storage.objectUser \
      --member="serviceAccount:$(account gateway)"

    if ! g compute networks describe "$network" >/dev/null 2>&1; then
      g compute networks create "$network" --subnet-mode=custom
    fi
    if ! g compute networks subnets describe "$subnet" --region "$region" >/dev/null 2>&1; then
      g compute networks subnets create "$subnet" --network "$network" --region "$region" \
        --range=10.63.0.0/26
    fi
    if [[ "$(g compute networks subnets describe "$subnet" --region "$region" \
      --format='value(privateIpGoogleAccess)')" == True ]]; then
      echo "Disable Private Google Access on the dedicated analysis subnet." >&2
      exit 2
    fi
    # Deny the analyzer ordinary IPv4 egress independent of default routes.
    if ! g compute firewall-rules describe live-analyzer-deny >/dev/null 2>&1; then
      g compute firewall-rules create live-analyzer-deny --network "$network" --direction=EGRESS \
        --action=DENY --rules=all --destination-ranges=0.0.0.0/0 --priority=1
    fi
    for secret in live-proxy live-invite; do
      if ! g secrets describe "$secret" >/dev/null 2>&1; then
        openssl rand -hex 32 | tr -d '\n' |
          g secrets create "$secret" --replication-policy=automatic --data-file=-
      fi
      g secrets add-iam-policy-binding "$secret" --role=roles/secretmanager.secretAccessor \
        --member="serviceAccount:$(account web)"
    done
    g secrets add-iam-policy-binding live-proxy --role=roles/secretmanager.secretAccessor \
      --member="serviceAccount:$(account gateway)"
    if ! g iam roles describe liveJobControl >/dev/null 2>&1; then
      g iam roles create liveJobControl --title='Live job control' --stage=GA \
        --permissions=run.jobs.run,run.jobs.runWithOverrides,run.executions.get,run.executions.cancel
    fi
    ;;
  deploy)
    require_window
    require_images
    common_args="--factory,--host,0.0.0.0,--port,8080,--no-access-log"
    private_service "$analysis" analyzer "$LIVE_API_IMAGE" \
      --command=uvicorn --args="^|^public_web_live:analyzer_from_env|--factory|--host|0.0.0.0|--port|8080|--no-access-log" \
      --timeout=22s --concurrency=1 --network "$network" --subnet "$subnet" --vpc-egress=all-traffic
    allow_invocation "$analysis" gateway
    analysis_url="$(service_url "$analysis")"

    private_service "$gateway" gateway "$LIVE_API_IMAGE" \
      --command=uvicorn --args="public_web_live:gateway_from_env,$common_args" \
      --timeout=45s --concurrency=8 --clear-network \
      --set-env-vars="LIVE_ANALYZER_ORIGIN=$analysis_url,LIVE_BUCKET=$bucket,LIVE_COLLECT_JOB=projects/$project/locations/$region/jobs/$collection,LIVE_MAX_OPERATIONS=$cap,LIVE_STOP_EPOCH=$stop" \
      --set-secrets=LIVE_PROXY_KEY=live-proxy:"${LIVE_PROXY_SECRET_VERSION:-1}"
    allow_invocation "$gateway" collector
    allow_invocation "$gateway" web
    gateway_url="$(service_url "$gateway")"

    run jobs deploy "$collection" --image "$LIVE_API_IMAGE" --service-account "$(account collector)" \
      --cpu=1 --memory=512Mi --tasks=1 --parallelism=1 --max-retries=0 --task-timeout=75s \
      --clear-network --clear-secrets --set-env-vars="LIVE_GATEWAY_ORIGIN=$gateway_url"
    run jobs add-iam-policy-binding "$collection" --role="projects/$project/roles/liveJobControl" \
      --member="serviceAccount:$(account gateway)"

    project_number="$(g projects describe "$project" --format='value(projectNumber)')"
    web_origin="https://$web-$project_number.$region.run.app"
    private_service "$web" web "$LIVE_WEB_IMAGE" --timeout=30s --concurrency=10 --clear-network \
      --set-env-vars="LIVE_PUBLIC_ORIGIN=$web_origin,LIVE_GATEWAY_ORIGIN=$gateway_url,LIVE_STOP_EPOCH=$stop" \
      --set-secrets="LIVE_INVITE_KEY=live-invite:${LIVE_INVITE_SECRET_VERSION:-1},LIVE_PROXY_KEY=live-proxy:${LIVE_PROXY_SECRET_VERSION:-1}"
    printf 'Private web origin %s\n' "$web_origin"
    ;;
  open)
    require_window
    run services add-iam-policy-binding "$web" --member=allUsers --role=roles/run.invoker
    ;;
  close)
    run services remove-iam-policy-binding "$web" --member=allUsers --role=roles/run.invoker
    ;;
  *)
    echo "usage: $0 plan | prepare | deploy | open | close" >&2
    exit 2
    ;;
esac
