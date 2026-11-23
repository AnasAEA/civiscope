#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat >&2 <<'HELP'
cloud.sh stage PROJECT --approved-spend
cloud.sh publish PROJECT FILE EXPECTED_GENERATION --approved-publication
cloud.sh release PROJECT EXPECTED_GENERATION --approved-public-release
HELP
  exit 2
}

action=${1:-}
project=${2:-}
region=europe-west9
service=civiscope-reader
bucket="${project}-publications"
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)

# Only a purpose-labelled Civiscope project can reach a write command.
[[ "$project" =~ ^civiscope-[a-z0-9-]+$ && "$project" != *watchtower* ]] || usage
[[ "$(gcloud projects describe "$project" --format='value(labels.app)')" == civiscope ]] || {
  echo "Select a dedicated project labelled app=civiscope." >&2
  exit 1
}

check_bucket() {
  local configuration project_number
  configuration=$(gcloud storage buckets describe "gs://$bucket" --project="$project" --raw \
    --format='csv[no-heading](projectNumber,iamConfiguration.publicAccessPrevention,iamConfiguration.uniformBucketLevelAccess.enabled,versioning.enabled)')
  project_number=$(gcloud projects describe "$project" --format='value(projectNumber)')
  if [[ -z "$project_number" || "$(tr '[:upper:]' '[:lower:]' <<< "$configuration")" != "$project_number,enforced,true,true" ]]; then
    echo "Expected the dedicated project bucket with public access prevention, uniform IAM and versioning." >&2
    exit 1
  fi
}

case "$action" in
  stage)
    [[ $# == 3 && "$3" == --approved-spend ]] || usage
    if ! git -C "$root" diff --quiet HEAD -- apps/web deploy/google-cloud; then
      echo "Commit the reviewed build inputs before staging." >&2
      exit 1
    fi
    sha=$(git -C "$root" rev-parse HEAD)
    build_dir=$(mktemp -d)
    trap 'rm -rf "$build_dir"' EXIT
    git -C "$root" archive "$sha" apps/web deploy/google-cloud/reader.Dockerfile |
      tar -x -C "$build_dir"
    cp "$build_dir/deploy/google-cloud/reader.Dockerfile" "$build_dir/Dockerfile"

    gcloud services enable --project="$project" run.googleapis.com cloudbuild.googleapis.com \
      artifactregistry.googleapis.com storage.googleapis.com iam.googleapis.com secretmanager.googleapis.com

    for identity in civiscope-reader civiscope-builder; do
      email="$identity@$project.iam.gserviceaccount.com"
      if ! gcloud iam service-accounts describe "$email" --project="$project" >/dev/null 2>&1; then
        gcloud iam service-accounts create "$identity" --project="$project"
      fi
    done
    builder="civiscope-builder@$project.iam.gserviceaccount.com"
    reader="civiscope-reader@$project.iam.gserviceaccount.com"
    gcloud projects add-iam-policy-binding "$project" \
      --member="serviceAccount:$builder" --role=roles/run.builder --condition=None >/dev/null

    if ! gcloud storage buckets describe "gs://$bucket" --project="$project" >/dev/null 2>&1; then
      gcloud storage buckets create "gs://$bucket" --project="$project" --location="$region" \
        --uniform-bucket-level-access --public-access-prevention
      gcloud storage buckets update "gs://$bucket" --versioning --project="$project"
    fi
    check_bucket
    gcloud storage buckets add-iam-policy-binding "gs://$bucket" \
      --member="serviceAccount:$reader" --role=roles/storage.objectViewer --project="$project" >/dev/null

    if ! gcloud storage objects describe "gs://$bucket/catalog.json" --project="$project" >/dev/null 2>&1; then
      printf '%s\n' '{"contract":"civiscope-publication-1","investigations":[]}' > "$build_dir/empty.json"
      gcloud storage cp "$build_dir/empty.json" "gs://$bucket/catalog.json" \
        --project="$project" --if-generation-match=0
      rm "$build_dir/empty.json"
    fi
    gcloud run deploy "$service" --project="$project" --region="$region" --source="$build_dir" \
      --service-account="$reader" \
      --build-service-account="projects/$project/serviceAccounts/$builder" \
      --execution-environment=gen2 --port=8080 --cpu=1 --memory=512Mi \
      --min=0 --max=2 --concurrency=16 --timeout=15s --cpu-throttling \
      --invoker-iam-check --no-allow-unauthenticated \
      --liveness-probe=httpGet.path=/healthz,periodSeconds=10,timeoutSeconds=2 \
      --readiness-probe=httpGet.path=/readyz,periodSeconds=5,timeoutSeconds=2 \
      --set-env-vars=CIVISCOPE_PUBLICATION_FILE=/catalog/catalog.json \
      --add-volume="name=catalog,type=cloud-storage,bucket=$bucket,readonly=true,mount-options=metadata-cache-ttl-secs=0" \
      --add-volume-mount=volume=catalog,mount-path=/catalog \
      --labels="app=civiscope,revision=${sha:0:12}"
    ;;
  publish)
    [[ $# == 5 && "$5" == --approved-publication && "$4" =~ ^[0-9]+$ ]] || usage
    check_bucket
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    cp "$3" "$work/next.json"
    if [[ "$4" == 0 ]]; then
      node --experimental-strip-types "$root/deploy/google-cloud/validate-catalog.mjs" "$work/next.json"
    else
      gcloud storage cat "gs://$bucket/catalog.json#$4" --project="$project" > "$work/previous.json"
      node --experimental-strip-types "$root/deploy/google-cloud/validate-catalog.mjs" \
        "$work/next.json" "$work/previous.json"
    fi
    gcloud storage cp "$work/next.json" "gs://$bucket/catalog.json" \
      --project="$project" --if-generation-match="$4"
    ;;
  release)
    [[ $# == 4 && "$4" == --approved-public-release && "$3" =~ ^[1-9][0-9]*$ ]] || usage
    check_bucket
    generation=$(gcloud storage objects describe "gs://$bucket/catalog.json" --project="$project" \
      --format='value(generation)')
    [[ "$generation" == "$3" ]] || {
      echo "The catalog generation has changed since review." >&2
      exit 1
    }
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    gcloud storage cat "gs://$bucket/catalog.json#$3" --project="$project" > "$work/catalog.json"
    node --experimental-strip-types "$root/deploy/google-cloud/validate-catalog.mjs" \
      "$work/catalog.json" --require-publication
    gcloud run services add-iam-policy-binding "$service" --project="$project" --region="$region" \
      --member=allUsers --role=roles/run.invoker
    ;;
  *)
    usage
    ;;
esac
