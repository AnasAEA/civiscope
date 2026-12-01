#!/usr/bin/env bash
# Every PostgreSQL image the repository runs (CI, local development, deployment and recovery) must
# be this one multi-arch digest. It covers linux/amd64, the image deployed so far, and
# linux/arm64. To move to another build, change it here and in every file this check lists, in
# one pull request. A Dependabot bump of compose.yaml alone fails here on purpose.
set -euo pipefail
cd "$(dirname "$0")/.."

pin='postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b'
# The tag the deployment runbook gives the pin's amd64 image in the private registry.
registry_copy='postgres:17.11-alpine-amd64'

# Docker Hub references only: one after a "/" is a private registry copy, such as
# "$REGISTRY/postgres:17.11-alpine-amd64" in the deployment runbook. Not checked: the dated
# evidence under docs/evaluation and docs/research, which records what was used at the time, and
# the integration README, which names a registry copy that is already published.
matches="$(git grep --untracked -I -n -o -E \
  '(^|[^/A-Za-z0-9_.-])postgres(:[0-9][A-Za-z0-9._-]*(@sha256:[0-9a-f]{64})?|@sha256:[0-9a-f]{64})' \
  -- . ':!docs/evaluation/**' ':!docs/research/**' ':!deploy/google-cloud/integration/README.md' \
  ':!scripts/check-postgres-pin.sh' || true)"

wrong=""
found=0
while IFS= read -r match; do
  [ -n "$match" ] || continue
  found=$((found + 1))
  image="postgres${match##*postgres}"
  [ "$image" = "$pin" ] || [ "$image" = "$registry_copy" ] || wrong+="${match%%:*}:$(cut -d: -f2 <<< "$match"): $image"$'\n'
done <<< "$matches"

if [ "$found" -eq 0 ]; then
  echo "FAIL  No PostgreSQL image reference found. Did the pattern or the files change?" >&2
  exit 1
fi
if [ -n "$wrong" ]; then
  echo "FAIL  PostgreSQL images must be $pin" >&2
  printf '%s' "$wrong" | sed 's/^/      /' >&2
  exit 1
fi
echo "PostgreSQL pin check passed: all $found references are $pin or its registry copy."
