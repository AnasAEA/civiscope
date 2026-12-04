#!/usr/bin/env bash
# Decides which CI jobs a run needs and prints backend=, frontend= and smoke= (true or false) for
# $GITHUB_OUTPUT. The repository safety checks always run, and aren't decided here.
#
# Inputs, from the workflow: EVENT (github.event_name), ACTION (github.event.action) and DRAFT
# (the pull request's draft flag). Tests can set CHANGED_FILES (one path per line) instead of the
# git diff, or DIFF_BASE to diff against another commit.
#
# - push (main only), workflow_dispatch, and a pull request opened, reopened or marked ready for
#   review: every job.
# - draft pull request: no job.
# - any other pull request push: the jobs its changed files can affect, below. A file no rule
#   knows runs every job, so a new folder is never skipped by mistake.
set -euo pipefail
cd "$(dirname "$0")/../.."

summary=${GITHUB_STEP_SUMMARY:-/dev/null}

decide() { # mode backend frontend smoke reason
  printf 'backend=%s\nfrontend=%s\nsmoke=%s\n' "$2" "$3" "$4"
  {
    printf '### Change detection\n\nMode: **%s**. %s\n\n' "$1" "$5"
    printf '| Job | Runs |\n|---|---|\n| Backend | %s |\n| Frontend | %s |\n| Smoke | %s |\n' \
      "$2" "$3" "$4"
  } >> "$summary"
  echo "mode=$1 backend=$2 frontend=$3 smoke=$4. $5" >&2
  exit 0
}

case "${EVENT:?Pass EVENT, the GitHub event name}" in
  push | workflow_dispatch) decide full true true true "Every job runs on $EVENT." ;;
  pull_request) ;;
  *) decide full true true true "Unexpected event $EVENT: every job runs." ;;
esac

if [ "${DRAFT:-false}" = true ]; then
  decide draft false false false \
    "Draft pull request: only the repository safety checks run. Mark it ready for review to run everything."
fi

case "${ACTION:-}" in
  opened | reopened)
    decide full true true true "Pull request $ACTION for review: every job runs." ;;
  ready_for_review)
    decide full true true true "Pull request marked ready for review: every job runs." ;;
esac

if [ -n "${CHANGED_FILES+set}" ]; then
  files=$CHANGED_FILES
elif ! files=$(git diff --name-only "${DIFF_BASE:-HEAD^1}" HEAD 2>/dev/null); then
  decide full true true true "Couldn't list the changed files: every job runs."
fi
if [ -z "${files//[[:space:]]/}" ]; then
  decide full true true true "No changed file found: every job runs."
fi

# Paths in a `case` pattern: `*` also matches `/`, so `apps/api/*` is the whole folder.
every_job() {
  case "$1" in
    .github/workflows/* | scripts/ci/* | Makefile | compose.yaml | .nvmrc | .env.example \
      | scripts/check-prereqs.sh) return 0 ;;
  esac
  return 1
}

# The backend tests also read the grants SQL, the corpus, two evidence-request examples, two
# web files, and the shard and local-config scripts they test.
needs_backend() {
  every_job "$1" && return 0
  case "$1" in
    apps/api/* | deploy/hosted-api/* | data/* | docs/architecture/evidence-request-examples/* \
      | apps/web/hosted/tests/live-integration/* | apps/web/hosted/lib/analysis-transparency.ts \
      | scripts/check-test-shards.py | scripts/configure-local.py) return 0 ;;
  esac
  return 1
}

# The frontend job reads nothing outside apps/web.
needs_frontend() {
  every_job "$1" && return 0
  case "$1" in
    apps/web/*) return 0 ;;
  esac
  return 1
}

# The smoke test installs, migrates and starts the API, the worker and the web app with the
# scripts and the synthetic corpus.
needs_smoke() {
  every_job "$1" && return 0
  case "$1" in
    apps/api/* | apps/web/* | data/* | scripts/*) return 0 ;;
  esac
  return 1
}

# Read by no CI job. The repository safety checks still run on them.
read_by_no_job() {
  case "$1" in
    docs/* | *.md | .vscode/* | .editorconfig | .gitignore | deploy/google-cloud/* \
      | .github/CODEOWNERS | .github/ISSUE_TEMPLATE/* | .github/dependabot.yml) return 0 ;;
  esac
  return 1
}

backend=false frontend=false smoke=false
backend_why="" frontend_why="" smoke_why="" unknown=""
while IFS= read -r file; do
  [ -n "$file" ] || continue
  known=false
  if needs_backend "$file"; then backend=true known=true; backend_why=${backend_why:-$file}; fi
  if needs_frontend "$file"; then frontend=true known=true; frontend_why=${frontend_why:-$file}; fi
  if needs_smoke "$file"; then smoke=true known=true; smoke_why=${smoke_why:-$file}; fi
  if [ "$known" = false ] && ! read_by_no_job "$file"; then
    unknown=$file
    break
  fi
done <<< "$files"

if [ -n "$unknown" ]; then
  decide full true true true "\`$unknown\` matches no rule in scripts/ci/select-jobs.sh: every job runs."
fi

reason="Jobs for the changed files only."
[ -z "$backend_why" ] || reason+=" Backend: \`$backend_why\`."
[ -z "$frontend_why" ] || reason+=" Frontend: \`$frontend_why\`."
[ -z "$smoke_why" ] || reason+=" Smoke: \`$smoke_why\`."
[ "$backend$frontend$smoke" != falsefalsefalse ] \
  || reason="Only files no CI job reads changed: only the repository safety checks run."
decide filtered "$backend" "$frontend" "$smoke" "$reason"
