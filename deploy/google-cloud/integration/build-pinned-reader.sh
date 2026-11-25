#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ "$#" != 6 && "$#" != 8 ]]; then
  printf '%s\n' \
    'Usage: build-pinned-reader.sh READER_IMAGE@sha256:DIGEST CATALOG CATALOG_SHA256 CA_BUNDLE CA_SHA256 OUTPUT_IMAGE [SHOWCASE SHOWCASE_SHA256]' >&2
  exit 2
fi

reader_image=$1
catalog=$2
catalog_sha=$3
ca_bundle=$4
ca_sha=$5
image=$6
showcase=${7:-}
showcase_sha=${8:-}
if [[ ! "$reader_image" =~ ^[^[:space:]]+@sha256:[0-9a-f]{64}$ ||
      ! "$catalog_sha" =~ ^[0-9a-f]{64}$ || ! "$ca_sha" =~ ^[0-9a-f]{64}$ ||
      ( "$#" == 8 && ( -z "$showcase" || ! "$showcase_sha" =~ ^[0-9a-f]{64}$ ) ) ]]; then
  printf '%s\n' 'Pass the accepted reader by digest and the independently approved SHA-256 values.' >&2
  exit 2
fi

directory=$(cd "$(dirname "$0")" && pwd)
context=$(mktemp -d)
cleanup() {
  local file
  for file in catalog.json private-api-ca.pem fictional-showcase.json reader-pins.sha256 \
    start-pinned-reader.sh; do
    if [[ -f "$context/$file" ]]; then
      unlink "$context/$file"
    fi
  done
  rmdir "$context"
}
trap cleanup EXIT

cat < "$catalog" > "$context/catalog.json"
cat < "$ca_bundle" > "$context/private-api-ca.pem"
if [[ "$(shasum -a 256 < "$context/catalog.json" | cut -d ' ' -f 1)" != "$catalog_sha" ||
      "$(shasum -a 256 < "$context/private-api-ca.pem" | cut -d ' ' -f 1)" != "$ca_sha" ]]; then
  printf '%s\n' 'The catalog or CA bundle does not match the approved SHA-256.' >&2
  exit 1
fi
if ! grep -q '^-----BEGIN CERTIFICATE-----$' "$context/private-api-ca.pem" ||
  grep -q 'PRIVATE KEY' "$context/private-api-ca.pem" ||
  ! openssl crl2pkcs7 -nocrl -certfile "$context/private-api-ca.pem" -out /dev/null; then
  printf '%s\n' 'Pass a public CA certificate bundle without key material.' >&2
  exit 1
fi

printf '%s  %s\n' "$catalog_sha" /opt/civiscope/pinned/catalog.json \
  "$ca_sha" /opt/civiscope/pinned/private-api-ca.pem > "$context/reader-pins.sha256"
if [[ -n "$showcase" ]]; then
  cat < "$showcase" > "$context/fictional-showcase.json"
  if [[ "$(shasum -a 256 < "$context/fictional-showcase.json" | cut -d ' ' -f 1)" != "$showcase_sha" ]]; then
    printf '%s\n' 'The fictional showcase does not match the approved SHA-256.' >&2
    exit 1
  fi
  printf '%s  %s\n' "$showcase_sha" /opt/civiscope/pinned/fictional-showcase.json >> "$context/reader-pins.sha256"
fi
cp "$directory/start-pinned-reader.sh" "$context/"

docker build --platform linux/amd64 --file "$directory/pinned-reader.Dockerfile" \
  --build-arg "READER_IMAGE=$reader_image" --build-arg "CATALOG_SHA256=$catalog_sha" \
  --build-arg "CA_SHA256=$ca_sha" --build-arg "SHOWCASE_SHA256=$showcase_sha" \
  --tag "$image" "$context"
