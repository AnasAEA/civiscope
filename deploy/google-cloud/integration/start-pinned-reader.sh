#!/bin/sh
set -eu

pins=/usr/local/share/civiscope/reader-pins.sha256
showcase=/opt/civiscope/pinned/fictional-showcase.json

if [ "${NODE_TLS_REJECT_UNAUTHORIZED:-}" = 0 ]; then
  printf '%s\n' 'The pinned reader requires TLS verification.' >&2
  exit 1
fi
if [ -n "${CIVISCOPE_FICTIONAL_SHOWCASE_FILE:-}" ]; then
  printf '%s\n' 'The pinned reader takes the fictional showcase only from its own reviewed pin.' >&2
  exit 1
fi
sha256sum --check --status "$pins" || {
  printf '%s\n' 'The pinned catalog, private API CA or showcase failed its SHA-256 check.' >&2
  exit 1
}

# Ignore paths inherited from the old Cloud Storage mount.
export CIVISCOPE_PUBLICATION_FILE=/opt/civiscope/pinned/catalog.json
export NODE_EXTRA_CA_CERTS=/opt/civiscope/pinned/private-api-ca.pem
# The showcase is served only when the image pinned it. A file at that path without a pin is ignored.
if grep -Eq "^[0-9a-f]{64}  $showcase\$" "$pins"; then
  export CIVISCOPE_FICTIONAL_SHOWCASE_FILE="$showcase"
fi
exec /usr/local/bin/docker-entrypoint.sh "$@"
