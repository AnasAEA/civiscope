#!/bin/bash
set -euo pipefail
umask 077

account=${1:?Pass the dedicated API service account email}
[[ "$account" =~ ^civiscope-stage-api@civiscope-[a-z0-9-]+\.iam\.gserviceaccount\.com$ ]]
runtime=/run/civiscope-credentials
install -d -o 0 -g 10001 -m 0750 "$runtime"
output=$(mktemp "$runtime/.firebase.XXXXXXXX")
trap 'if [[ -e "$output" ]]; then unlink "$output"; fi' EXIT

# Only the host has metadata access. The API sees the scoped projection.
token=$(curl -fsS --max-time 5 -H 'Metadata-Flavor: Google' \
  'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token' |
  sed -nE 's/.*"access_token"[[:space:]]*:[[:space:]]*"([A-Za-z0-9._~-]+)".*/\1/p')
[[ -n "$token" ]]
printf 'header = "Authorization: Bearer %s"\n' "$token" |
  curl --config - --fail --silent --show-error --max-time 10 \
    --resolve iamcredentials.googleapis.com:443:199.36.153.8 \
    -H 'Content-Type: application/json' \
    -d '{"scope":["https://www.googleapis.com/auth/identitytoolkit"],"lifetime":"600s"}' \
    --output "$output" \
    "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/$account:generateAccessToken"
test -s "$output"
chgrp 10001 "$output"
chmod 0440 "$output"
mv -f "$output" "$runtime/firebase.json"
