#!/usr/bin/env bash
set -euo pipefail

work="$RUNNER_TEMP/citizen-source"
export_dir="$RUNNER_TEMP/citizen-export"
evidence="$RUNNER_TEMP/citizen-evidence"
archive="$export_dir/civiscope-citizen-web.tar"
dockerfile=deploy/google-cloud/reader.Dockerfile
mkdir -p "$work" "$export_dir" "$evidence"
test "$(uname -m)" = x86_64
test "$(git rev-parse "$SOURCE_COMMIT^{tree}")" = "$SOURCE_TREE"
git merge-base --is-ancestor "$SOURCE_COMMIT" HEAD
git diff --exit-code "$SOURCE_COMMIT" HEAD -- . \
  ':(exclude).github/workflows/native-citizen-web.yml' ':(exclude)verification/citizen-web'
{
  uname -a
  docker version
  docker buildx version
} > "$evidence/runner.txt"
git archive "$SOURCE_COMMIT" .dockerignore apps/web "$dockerfile" > "$RUNNER_TEMP/citizen-source.tar"
tar -xf "$RUNNER_TEMP/citizen-source.tar" -C "$work"
grep -qx 'FROM node:22-bookworm-slim AS build' "$work/$dockerfile"
grep -qx 'FROM node:22-bookworm-slim' "$work/$dockerfile"
source_sha=$(sha256sum "$RUNNER_TEMP/citizen-source.tar" | cut -d' ' -f1)
app_tree=$(git rev-parse "$SOURCE_COMMIT:apps/web")
lock_sha=$(sha256sum "$work/apps/web/pnpm-lock.yaml" | cut -d' ' -f1)
recipe_sha=$(sha256sum "$work/$dockerfile" | cut -d' ' -f1)
package_manager=$(jq -er .packageManager "$work/apps/web/package.json")

docker buildx imagetools inspect --raw "$NODE_BASE" > "$evidence/base-index.json"
printf '%s  %s\n' "${NODE_BASE##*:}" "$evidence/base-index.json" | sha256sum --check
base_manifest=$(jq -er '
  [.manifests[] | select(.platform.os == "linux" and .platform.architecture == "amd64")] |
  select(length == 1) | .[0].digest
' "$evidence/base-index.json")
docker buildx imagetools inspect --raw "${NODE_BASE%@*}@$base_manifest" > "$evidence/base-manifest.json"
printf '%s  %s\n' "${base_manifest#sha256:}" "$evidence/base-manifest.json" | sha256sum --check
docker buildx create --name citizen-native --driver docker-container --use
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --progress=plain \
  --label "org.opencontainers.image.revision=$SOURCE_COMMIT" \
  --label "org.civiscope.source.tree=$SOURCE_TREE" \
  --label "org.civiscope.hosted.build-profile=$HOSTED_PROFILE" \
  --build-context "node:22-bookworm-slim=docker-image://$NODE_BASE" \
  --build-arg "HOSTED_READER_BUILD_PROFILE=$HOSTED_PROFILE" \
  --file "$work/$dockerfile" --tag civiscope-citizen-web:latest \
  --output "type=oci,dest=$archive" "$work" 2>&1 | tee "$evidence/build.log"

python3 verification/citizen-web/verify_archive.py "$archive" "$work" "$evidence/archive-integrity.json"
manifest=$(jq -er .manifest_digest "$evidence/archive-integrity.json")
config=$(jq -er .config_digest "$evidence/archive-integrity.json")
archive_sha=$(sha256sum "$archive" | cut -d' ' -f1)
archive_size=$(stat -c %s "$archive")
jq -n --arg commit "$SOURCE_COMMIT" --arg tree "$SOURCE_TREE" --arg workflow_commit "$GITHUB_SHA" \
  --arg run "$GITHUB_RUN_ID" --arg attempt "$GITHUB_RUN_ATTEMPT" --arg node "$NODE_BASE" \
  --arg node_manifest "$base_manifest" \
  --arg profile "$HOSTED_PROFILE" --arg dockerfile "$dockerfile" --arg source_sha "$source_sha" \
  --arg recipe_sha "$recipe_sha" --arg lock_sha "$lock_sha" --arg pm "$package_manager" \
  --arg app_tree "$app_tree" --arg manifest "$manifest" --arg config "$config" \
  --arg archive_sha "$archive_sha" --argjson bytes "$archive_size" \
  '{source_commit:$commit, source_tree:$tree, app_tree:$app_tree, context_archive_sha256:$source_sha,
    workflow_commit:$workflow_commit, run:$run, attempt:$attempt, platform:"linux/amd64",
    bases:{node:$node, node_linux_amd64_manifest:$node_manifest},
    dependencies:{package_manager:$pm, lockfile_sha256:$lock_sha},
    images:{"civiscope-citizen-web":{manifest_digest:$manifest, config_digest:$config,
      archive:"civiscope-citizen-web.tar", archive_sha256:$archive_sha, archive_bytes:$bytes,
      dockerfile:$dockerfile, dockerfile_sha256:$recipe_sha, build_profile:$profile}}}' > "$export_dir/release.json"

docker load --input "$archive" | tee "$evidence/docker-load.txt"
docker tag civiscope-citizen-web:latest "$PACKAGED_IMAGE"
docker image inspect "$PACKAGED_IMAGE" | jq '.[0] | {Id,Descriptor,Os,Architecture,RootFS,Config}' \
  > "$evidence/loaded-image.json"
jq -e --arg manifest "$manifest" --slurpfile checked "$evidence/archive-integrity.json" '
  .Descriptor.digest == $manifest and .Os == "linux" and .Architecture == "amd64" and
  .RootFS.Layers == [$checked[0].layers[].diff_id] and (.Config as $loaded |
    $checked[0].runtime_config | to_entries | all(.[]; . as $entry | $loaded[$entry.key] == $entry.value))
' "$evidence/loaded-image.json"
docker image save --platform linux/amd64 --output "$RUNNER_TEMP/citizen-loaded.tar" "$PACKAGED_IMAGE"
for digest in "$manifest" "$config"; do
  actual=$(tar -xOf "$RUNNER_TEMP/citizen-loaded.tar" "blobs/sha256/${digest#sha256:}" | sha256sum | cut -d' ' -f1)
  test "sha256:$actual" = "$digest"
  printf '%s verified after direct OCI load\n' "$digest" | tee -a "$evidence/imported-digests.txt"
done

docker run --rm --network none \
  --mount "type=bind,src=$work/apps/web/hosted/tests/assert-isolated-build.mjs,dst=/tmp/assert-isolated-build.mjs,readonly" \
  --entrypoint sh "$PACKAGED_IMAGE" -ceu '
    test "$(uname -m)" = x86_64
    test "$(id -u)" = 1000
    test -f /srv/hosted/server.js
    node --version
    id
    node /tmp/assert-isolated-build.mjs /srv/hosted/.next
  ' | tee "$evidence/runtime-isolation.txt"
