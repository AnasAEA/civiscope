#!/usr/bin/env bash
set -euo pipefail

# Executable hackathon demo rehearsal:
# 1. Verifies J's format-1 WMO analysis bundle against the redesigned reader parsers.
# 2. Builds the hosted frontend and checks isolated build boundaries.
# 3. Runs the claim-intelligence (v2 + v3) and isolated /live WMO browser suite
#    with axe WCAG 2.1 AA checks and desktop/mobile screenshot capture.
#
# Usage:
#   ./scripts/hackathon-demo/run.sh [bundle-json-path] [screenshot-output-dir]
#   ./scripts/hackathon-demo/run.sh --live [screenshot-output-dir]

root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
bundle="${1:-/tmp/civiscope-demo-wmo-final-analysis.json}"
screenshots="${2:-}"

if [ "$bundle" = "--live" ]; then
  screenshots="${2:-}"
  seed="https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level"
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  echo "Running live fenced collection + offline analysis for WMO 2024..."
  (cd "$root/apps/api" && sh evaluation/public_web_demo.sh collect "$seed" > "$work/wmo-run.json")
  (cd "$root/apps/api" && sh evaluation/public_web_demo.sh analyze < "$work/wmo-run.json" > "$work/wmo-analysis.json")
  bundle="$work/wmo-analysis.json"
fi

if [ -f "$bundle" ]; then
  echo "Checking format-1 bundle compatibility with redesigned reader parsers..."
  node "$root/apps/api/evaluation/public_web_demo_check_reader.mjs" "$root/apps/web" "$bundle"
else
  echo "No local WMO bundle at $bundle; rehearsal will use the built-in synthetic WMO-shaped format-1 fixture."
  bundle=""
fi

cd "$root/apps/web"
HOSTED_READER_BUILD_PROFILE=synthetic corepack pnpm build:hosted
node hosted/tests/assert-isolated-build.mjs hosted/.next

if [ -n "$screenshots" ]; then
  mkdir -p "$screenshots"
  CIVISCOPE_SCREENSHOT_DIR="$screenshots" node hosted/tests/claim-and-live-browser.mjs "$bundle"
else
  node hosted/tests/claim-and-live-browser.mjs "$bundle"
fi

echo "Hackathon claim-intelligence and live-investigation rehearsal PASSED."
