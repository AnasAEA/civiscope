#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 2 || ! "$1" =~ ^[a-f0-9]{40}$ ]]; then
  echo "Usage: bash $0 <full candidate commit SHA> <new output directory>" >&2
  exit 64
fi

source_sha=$(git rev-parse --verify "$1^{commit}")
source_tree=$(git rev-parse "$source_sha^{tree}")
node_base=node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb
postgres_image=postgres:17.11-alpine@sha256:e4cb93687b062cd25a0e8f672d85a7708235009d70d31f8a7698d9370092a9c4
out=$2

mkdir "$out"
git archive "$source_sha" apps/api apps/web deploy/google-cloud/reader.Dockerfile \
  deploy/google-cloud/integration/private-api.Dockerfile deploy/hosted-api/hosted-runtime-grants.sql \
  | (umask 022; tar -x -C "$out")
reader_dockerfile="$out/deploy/google-cloud/reader.Dockerfile"
if [[ "$(grep -c '^FROM node:22-bookworm-slim\( AS build\)\?$' "$reader_dockerfile" || true)" != 2 ]]; then
  echo "Reader Dockerfile base changed relative to the reviewed pin." >&2
  exit 1
fi
sed "s|^FROM node:22-bookworm-slim|FROM $node_base|" "$reader_dockerfile" \
  > "$out/citizen-web.Dockerfile"
printf 'CIVISCOPE_SOURCE_SHA=%s\nCIVISCOPE_SOURCE_TREE=%s\nCIVISCOPE_POSTGRES_IMAGE=%s\n' \
  "$source_sha" "$source_tree" "$postgres_image" > "$out/source.env"
