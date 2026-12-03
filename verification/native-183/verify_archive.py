"""Check the #183 OCI archive blob by blob before it is loaded.

Every blob (manifest, config, layers) is hashed and compared with its descriptor, the config
must be linux/amd64 with the expected labels, and the image must start in semantic mode with
digest verification on. Writes one JSON record.

Run: python3 verify_archive.py <archive.tar> <release.json> <expected manifest digest> <output.json>
"""

import gzip
import hashlib
import io
import json
import subprocess
import sys
import tarfile

HEAD = "d0f10bc65e4a7c9ad5cf2e3496772946599935e4"
TREE = "de6b848bcade2a1c2b86141f219555c44580ac78"

archive, release_path, expected, output = sys.argv[1:5]
if len(sys.argv) not in (5, 6):
    raise SystemExit("usage: verify_archive.py archive.tar release.json manifest output.json [source checkout]")
checkout = sys.argv[5] if len(sys.argv) == 6 else "."
source_paths = {
    "srv/" + name: name for name in subprocess.check_output(
        ["git", "-C", checkout, "ls-tree", "-r", "--name-only", HEAD, "apps/api/src"], text=True
    ).splitlines()
}
for name in ("pilot_dns", "public_web_cloud", "public_web_demo", "public_web_live"):
    source_paths[f"srv/{name}.py"] = f"apps/api/evaluation/{name}.py"
source_bytes = subprocess.check_output(
    ["git", "-C", checkout, "archive", HEAD, *source_paths.values()]
)
with tarfile.open(fileobj=io.BytesIO(source_bytes)) as source_tar:
    expected_files = {
        file.name: hashlib.file_digest(source_tar.extractfile(file), "sha256").hexdigest()
        for file in source_tar if file.isfile()
    }
found_files = {}
release = json.load(open(release_path))
problems = []

with tarfile.open(archive) as tar:
    def member(name):
        for candidate in (name, f"./{name}"):
            try:
                return tar.extractfile(candidate)
            except KeyError:
                continue
        raise KeyError(name)

    def blob(digest):
        algorithm, _, value = digest.partition(":")
        assert algorithm == "sha256", digest
        return member(f"blobs/sha256/{value}")

    def hashed(digest):
        sha, size = hashlib.sha256(), 0
        with blob(digest) as handle:
            while chunk := handle.read(1 << 20):
                sha.update(chunk)
                size += len(chunk)
        return f"sha256:{sha.hexdigest()}", size

    index = json.load(member("index.json"))
    (descriptor,) = index["manifests"]
    if descriptor["digest"] != expected:
        problems.append(f"index points at {descriptor['digest']}, expected {expected}")
    with blob(descriptor["digest"]) as file:
        manifest_bytes = file.read()
    if len(manifest_bytes) != descriptor["size"]:
        problems.append("manifest size differs from the index")
    if descriptor.get("platform") != {"architecture": "amd64", "os": "linux"}:
        problems.append(f"index platform is {descriptor.get('platform')}")
    if f"sha256:{hashlib.sha256(manifest_bytes).hexdigest()}" != descriptor["digest"]:
        problems.append("manifest bytes do not hash to the index digest")
    manifest = json.loads(manifest_bytes)
    blobs = []
    for item in [manifest["config"], *manifest["layers"]]:
        digest, size = hashed(item["digest"])
        ok = digest == item["digest"] and size == item["size"]
        blobs.append({"digest": item["digest"], "size": item["size"], "ok": ok})
        if not ok:
            problems.append(f"blob {item['digest']} hashes to {digest} ({size} bytes, expected {item['size']})")
    with blob(manifest["config"]["digest"]) as file:
        config = json.load(file)
    diff_ids = config["rootfs"]["diff_ids"]
    layers = []
    for layer, expected_diff_id in zip(manifest["layers"], diff_ids, strict=True):
        if layer["mediaType"] != "application/vnd.oci.image.layer.v1.tar+gzip":
            raise ValueError(f"unexpected layer media type {layer['mediaType']}")
        with blob(layer["digest"]) as compressed, gzip.GzipFile(fileobj=compressed) as uncompressed:
            actual_diff_id = "sha256:" + hashlib.file_digest(uncompressed, "sha256").hexdigest()
        layers.append({
            "compressed_digest": layer["digest"],
            "expected_diff_id": expected_diff_id,
            "actual_diff_id": actual_diff_id,
        })
        if actual_diff_id != expected_diff_id:
            problems.append(f"uncompressed layer {layer['digest']} hashes to {actual_diff_id}")
        with blob(layer["digest"]) as compressed, tarfile.open(fileobj=compressed, mode="r|gz") as rootfs:
            for file in rootfs:
                name = file.name.removeprefix("./")
                if name in source_paths or (name.startswith("srv/apps/api/src/") and not file.isdir()):
                    if file.isfile():
                        source = rootfs.extractfile(file)
                        # Streaming tar readers expose read() only on older runner Pythons.
                        found_files[name] = hashlib.sha256(source.read()).hexdigest()
                    else:
                        found_files[name] = None

    for name in sorted(found_files.keys() | source_paths.keys()):
        if name not in source_paths or found_files.get(name) != expected_files[source_paths[name]]:
            problems.append(f"unexpected, missing or different packaged source file: {name}")

labels = config["config"].get("Labels") or {}
env = config["config"].get("Env") or []
checks = {
    "user": config["config"].get("User"),
    "offline_env": "HF_HUB_OFFLINE=1" in env,
    "platform": f"{config['os']}/{config['architecture']}",
    "revision_label": labels.get("org.opencontainers.image.revision"),
    "tree_label": labels.get("org.civiscope.source.tree"),
    "semantic_profile_env": "CLAIM_COMPARISON_PROFILE=semantic" in env,
    "verify_digests_env": "SEMANTIC_VERIFY_DIGESTS=1" in env,
}
if checks["user"] != "65532:65532" or not checks["offline_env"]:
    problems.append("expected non-root UID/GID and HF_HUB_OFFLINE=1")
if (release["source_commit"], release["source_tree"], release["platform"]) != (HEAD, TREE, "linux/amd64"):
    problems.append("release source or platform differs")
if checks["platform"] != "linux/amd64":
    problems.append(f"platform {checks['platform']}")
if (checks["revision_label"], checks["tree_label"]) != (HEAD, TREE):
    problems.append(f"labels {checks['revision_label']} / {checks['tree_label']}")
if not (checks["semantic_profile_env"] and checks["verify_digests_env"]):
    problems.append("image does not default to semantic with digest verification")
if release["images"]["civiscope-semantic-analyzer"]["manifest_digest"] != expected:
    problems.append("release.json names another manifest")

record = {
    "manifest_digest": descriptor["digest"],
    "layers": len(manifest["layers"]),
    "blobs_checked": len(blobs),
    "config_digest": manifest["config"]["digest"],
    "runtime_config": config["config"],
    "layer_diff_ids": layers,
    "source_tree": TREE,
    "source_files_checked": len(found_files),
    "source_file_sha256": found_files,
    "bytes": sum(item["size"] for item in blobs),
    "checks": checks,
    # Inherited from the #162 build recipe. Kept as evidence; the operational manifest overrides it.
    "release_rollback_field": release.get("rollback"),
    "problems": problems,
    "blobs": blobs,
}
json.dump(record, open(output, "w"), indent=2)
print(json.dumps({k: v for k, v in record.items() if k not in ("blobs", "source_file_sha256")}, indent=2))
raise SystemExit(1 if problems else 0)
