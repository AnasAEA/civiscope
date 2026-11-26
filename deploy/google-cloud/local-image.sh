#!/usr/bin/env bash
set -euo pipefail

root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
context=$(mktemp -d)
trap 'rm -rf "$context"' EXIT
mkdir -p "$context/apps/web"
rsync -a --exclude=.next --exclude=node_modules --exclude='*.tsbuildinfo' \
  --exclude=next-env.d.ts --exclude='.env*' "$root/apps/web/" "$context/apps/web/"
docker build -f "$root/deploy/google-cloud/reader.Dockerfile" \
  --build-arg "HOSTED_READER_BUILD_PROFILE=${HOSTED_READER_BUILD_PROFILE:-reader}" \
  -t "${1:-civiscope-reader:local}" "$context"
