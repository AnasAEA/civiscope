#!/usr/bin/env bash
set -euo pipefail

work="$RUNNER_TEMP/citizen-source/apps/web"
evidence="$RUNNER_TEMP/citizen-evidence"
verification="$GITHUB_WORKSPACE/verification/citizen-web"
export PACKAGED_CATALOG="$RUNNER_TEMP/empty-citizen-catalog.json"
printf '%s\n' '{"contract":"civiscope-publication-1","investigations":[]}' > "$PACKAGED_CATALOG"
chmod 644 "$PACKAGED_CATALOG"

cd "$work"
corepack pnpm install --frozen-lockfile
corepack pnpm exec playwright install --with-deps --only-shell chromium
cp "$verification/"{packaged-runtime,bundle-browser}.mjs hosted/tests/
python3 "$verification/adapt_tests.py" hosted/tests
export PACKAGED_FIXTURES="$verification/fixtures"
(cd "$PACKAGED_FIXTURES" && sha256sum --check SHA256SUMS) | tee "$evidence/fixture-checksums.txt"

READER_SHOTS_DIR="$evidence/screenshots/reader" \
  node hosted/tests/packaged-investigation-reader-regressions-browser.mjs 2>&1 | tee "$evidence/reader-browser.log"
TWO_CITIZEN_SHOTS_DIR="$evidence/screenshots/citizen" \
  node hosted/tests/packaged-two-citizen-portal-discovery-browser.mjs 2>&1 | tee "$evidence/citizen-browser.log"
PACKAGED_SHOTS="$evidence/screenshots/bundles" \
  node hosted/tests/bundle-browser.mjs 2>&1 | tee "$evidence/bundle-browser.log"
node hosted/tests/packaged-citizen-csp-origin.mjs 2>&1 | tee "$evidence/citizen-csp-origin.log"
FINDINGS_SHOTS_DIR="$evidence/screenshots/findings" \
  node hosted/tests/packaged-findings-dossier-browser.mjs 2>&1 | tee "$evidence/findings-dossier-browser.log"
node hosted/tests/packaged-locale-switch-browser.mjs 2>&1 | tee "$evidence/locale-switch-browser.log"
SUBMISSION_SHOTS="$evidence/screenshots/submission"
CIVISCOPE_SCREENSHOT_DIR="$SUBMISSION_SHOTS" \
  node hosted/tests/packaged-investigation-submission-browser.mjs 2>&1 | tee "$evidence/investigation-submission-browser.log"
UNIFIED_SHOTS_DIR="$evidence/screenshots/unified" \
  node hosted/tests/packaged-unified-citizen-platform-browser.mjs 2>&1 | tee "$evidence/unified-citizen-platform-browser.log"
