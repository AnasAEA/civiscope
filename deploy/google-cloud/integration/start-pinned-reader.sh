#!/bin/sh
set -eu

if [ "${NODE_TLS_REJECT_UNAUTHORIZED:-}" = 0 ]; then
  printf '%s\n' 'The pinned reader requires TLS verification.' >&2
  exit 1
fi
if [ -n "${CIVISCOPE_FICTIONAL_SHOWCASE_FILE:-}" ]; then
  printf '%s\n' 'The pinned staging reader requires a separate reviewed pin for fictional publications.' >&2
  exit 1
fi
sha256sum --check --status /usr/local/share/civiscope/reader-pins.sha256 || {
  printf '%s\n' 'The pinned catalog or private API CA failed its SHA-256 check.' >&2
  exit 1
}

# Ignore paths inherited from the old Cloud Storage mount.
export CIVISCOPE_PUBLICATION_FILE=/opt/civiscope/pinned/catalog.json
export NODE_EXTRA_CA_CERTS=/opt/civiscope/pinned/private-api-ca.pem
exec /usr/local/bin/docker-entrypoint.sh "$@"
