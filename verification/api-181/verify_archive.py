"""Verify the OCI descriptors and the packaged source before publishing the archive."""

import gzip
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

checkout, archive_path, output = map(Path, sys.argv[1:])
commit, tree = os.environ["SOURCE_COMMIT"], os.environ["SOURCE_TREE"]
collector_pin = "8833b68c85842208a85a6ef464eac1dda4d54d43"
entrypoint = ["python", "/srv/public_web_live.py"]


def digest(stream):
    checksum = hashlib.sha256()
    while chunk := stream.read(1024 * 1024):
        checksum.update(chunk)
    return f"sha256:{checksum.hexdigest()}"


def archive_blob(archive, descriptor):
    algorithm, value = descriptor["digest"].split(":", 1)
    assert algorithm == "sha256"
    member = archive.getmember(f"blobs/sha256/{value}")
    assert member.size == descriptor["size"], descriptor
    return archive.extractfile(member)


def checked_blob(archive, descriptor, *, read_json=False):
    with archive_blob(archive, descriptor) as stream:
        assert digest(stream) == descriptor["digest"], descriptor
        if read_json:
            stream.seek(0)
            return json.load(stream)


tracked = subprocess.check_output(
    ["git", "-C", checkout, "ls-tree", "-r", "--name-only", commit, "apps/api/src"],
    text=True,
).splitlines()
source = {f"srv/{path}": checkout / path for path in tracked}
for name in ("public_web_live", "public_web_demo", "public_web_cloud", "pilot_dns"):
    source[f"srv/{name}.py"] = checkout / "apps/api/evaluation" / f"{name}.py"

verified = {}
with tarfile.open(archive_path) as archive:
    (descriptor,) = json.load(archive.extractfile("index.json"))["manifests"]
    assert descriptor["platform"] == {"architecture": "amd64", "os": "linux"}
    manifest = checked_blob(archive, descriptor, read_json=True)
    config = checked_blob(archive, manifest["config"], read_json=True)
    diff_ids = config["rootfs"]["diff_ids"]
    for layer, diff_id in zip(manifest["layers"], diff_ids, strict=True):
        checked_blob(archive, layer)
        assert layer["mediaType"] == "application/vnd.oci.image.layer.v1.tar+gzip"
        with archive_blob(archive, layer) as blob, gzip.GzipFile(fileobj=blob) as raw:
            assert digest(raw) == diff_id, layer
        with archive_blob(archive, layer) as blob, tarfile.open(fileobj=blob, mode="r|gz") as fs:
            for file in fs:
                name = file.name.removeprefix("./")
                if name in source or (name.startswith("srv/apps/api/src/") and not file.isdir()):
                    assert file.isfile() and name in source and name not in verified, name
                    with fs.extractfile(file) as packaged, source[name].open("rb") as original:
                        verified[name] = digest(packaged)
                        assert verified[name] == digest(original), name
assert verified.keys() == source.keys()

assert (config["os"], config["architecture"]) == ("linux", "amd64")
runtime = config["config"]
assert runtime["Labels"]["org.opencontainers.image.revision"] == commit
assert runtime["Labels"]["org.civiscope.source.tree"] == tree
assert runtime["Entrypoint"] == entrypoint
assert runtime["WorkingDir"] == "/srv"
assert runtime["User"] == "65532:65532"
assert not {"LIVE_SEARCH_PROVIDER", "LIVE_COLLECTOR_OPTIMIZED", "CLAIM_COMPARISON_PROFILE"} & {
    item.partition("=")[0] for item in runtime["Env"]
}

integrity = {
    "manifest_digest": descriptor["digest"],
    "config_digest": manifest["config"]["digest"],
    "layer_digests": [layer["digest"] for layer in manifest["layers"]],
    "layer_diff_ids": diff_ids,
    "runtime_config": runtime,
    "source_files_checked": len(verified),
    "packaged_source": verified,
}
release = {
    "source_commit": commit,
    "source_tree": tree,
    "collector_commit": collector_pin,
    "run": int(os.environ["GITHUB_RUN_ID"]),
    "platform": "linux/amd64",
    "bases": {name: os.environ[f"{name.upper()}_BASE"] for name in ("python", "uv")},
    "images": {
        "api": {
            "archive": archive_path.name,
            "manifest_digest": descriptor["digest"],
            "config_digest": manifest["config"]["digest"],
            "platform": "linux/amd64",
        }
    },
    "roles": {
        "gateway": {"command": "uvicorn", "application": "public_web_live:gateway_from_env"},
        "collector": {"entrypoint": entrypoint, "subcommand": "collect"},
        "R2": {
            "command": "uvicorn",
            "application": "public_web_live:analyzer_from_env",
            "environment": {"CLAIM_COMPARISON_PROFILE": "deterministic"},
        },
    },
}
for name, data in (("archive-integrity", integrity), ("release", release)):
    (output / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")
