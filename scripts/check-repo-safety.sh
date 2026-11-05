#!/usr/bin/env bash
# Catches restricted material before it reaches GitHub. Checks every tracked or
# staged file, plus untracked files that are not ignored. It is a safety net,
# not a substitute for keeping restricted files in the workspace's private/ folder.
set -euo pipefail
cd "$(dirname "$0")/.."

failed=0

report() {
  echo "FAIL  $1" >&2
  printf '%s\n' "$2" | sed 's/^/      /' >&2
  failed=1
}

files="$(git ls-files --cached --others --exclude-standard)"

env_files="$(printf '%s\n' "$files" | grep -E '(^|/)\.env(\..+)?$' | grep -vE '(^|/)\.env\.example$' || true)"
[ -z "$env_files" ] || report "Environment files must not be committed" "$env_files"

documents="$(printf '%s\n' "$files" \
  | grep -iE '\.(pdf|docx?|pptx?|xlsx?|csv|sqlite3?|db|pem|key|p12)$' \
  | grep -v '^data/synthetic/' || true)"
[ -z "$documents" ] || report "Documents and data files belong outside the repository" "$documents"

tokens="$(git grep --untracked -I -n -E \
  'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY' \
  -- . ':!scripts/check-repo-safety.sh' || true)"
[ -z "$tokens" ] || report "Possible credentials found" "$tokens"

# The only addresses allowed in the repository are public, non-personal ones.
emails="$(git grep --untracked -I -n -E -o '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}' \
  -- . ':!*.lock' ':!*pnpm-lock.yaml' \
  | grep -vE ':(hackathon-adoptai@artefact\.com|git@github\.com)$' || true)"
[ -z "$emails" ] || report "Personal contact details belong in private/, not in the repository" "$emails"

if [ "$failed" -ne 0 ]; then
  exit 1
fi
echo "Repository safety check passed."
