"""Verify the OCI descriptor chain, layers and hosted files without loading the image."""

import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


archive, source, output = map(Path, sys.argv[1:4])
base = json.loads(output.with_name("base-manifest.json").read_bytes())
release_commit, release_tree = (os.environ[name] for name in ("SOURCE_COMMIT", "SOURCE_TREE"))
public = source / "apps/web/hosted/public"
fonts = source / "apps/web/app/fonts"
expected = {
    f"srv/hosted/public/{path.relative_to(public)}": file_digest(path)
    for path in public.rglob("*") if path.is_file()
}
expected["srv/licenses/fonts-OFL.txt"] = file_digest(fonts / "OFL.txt")
expected_fonts = {path.name: file_digest(path) for path in fonts.glob("*.woff2")}
build = "srv/hosted/.next"
markers = (b"Preparing the investigation form", b"discovery unconfirmed", b"The parent page linked to this URL.")
packaged = {}
packaged_fonts = {}
compiled_markers = {}
routes = None
profile = None
server_present = False
css_count = 0
js_count = 0

with tarfile.open(archive) as image:
    def member(name):
        try:
            return image.extractfile(name)
        except KeyError:
            return image.extractfile("./" + name)

    def blob(descriptor):
        algorithm, value = descriptor["digest"].split(":", 1)
        assert algorithm == "sha256", descriptor
        return member(f"blobs/sha256/{value}")

    def checked_json(descriptor):
        with blob(descriptor) as stream:
            data = stream.read()
        assert len(data) == descriptor["size"] and digest(data) == descriptor["digest"], descriptor
        return json.loads(data)

    assert json.load(member("oci-layout")) == {"imageLayoutVersion": "1.0.0"}
    index = json.load(member("index.json"))
    assert index["schemaVersion"] == 2
    (descriptor,) = index["manifests"]
    assert descriptor["platform"] == {"architecture": "amd64", "os": "linux"}, descriptor
    assert descriptor["mediaType"] == "application/vnd.oci.image.manifest.v1+json"
    manifest = checked_json(descriptor)
    assert manifest["schemaVersion"] == 2
    assert manifest["config"]["mediaType"] == "application/vnd.oci.image.config.v1+json"
    config = checked_json(manifest["config"])
    assert (config["os"], config["architecture"]) == ("linux", "amd64")
    assert config["rootfs"]["type"] == "layers"
    assert manifest["layers"][:len(base["layers"])] == base["layers"], "Pinned Node base layers differ"
    layers = []
    for layer, diff_id in zip(manifest["layers"], config["rootfs"]["diff_ids"], strict=True):
        assert layer["mediaType"] == "application/vnd.oci.image.layer.v1.tar+gzip"
        with blob(layer) as stream:
            sha = hashlib.sha256()
            size = 0
            while chunk := stream.read(1 << 20):
                sha.update(chunk)
                size += len(chunk)
            assert size == layer["size"] and "sha256:" + sha.hexdigest() == layer["digest"], layer
        with blob(layer) as stream, gzip.GzipFile(fileobj=stream) as raw:
            assert "sha256:" + hashlib.file_digest(raw, "sha256").hexdigest() == diff_id, layer
        layers.append({"compressed_digest": layer["digest"], "size": layer["size"], "diff_id": diff_id})

        with blob(layer) as stream, tarfile.open(fileobj=stream, mode="r|gz") as root:
            for entry in root:
                name = entry.name.removeprefix("./")
                if not name.startswith("srv/"):
                    continue
                basename = Path(name).name
                assert basename != ".env" and not basename.startswith(".env."), name
                assert not name.startswith(("srv/apps/api/", "srv/verification/", "srv/hosted/components/")), name
                if not entry.isfile():
                    continue
                if name in expected or name.startswith("srv/hosted/public/"):
                    packaged[name] = digest(root.extractfile(entry).read())
                elif name == "srv/hosted/server.js":
                    server_present = True
                elif name == f"{build}/required-server-files.json":
                    profile = json.loads(root.extractfile(entry).read())["config"]["env"]["HOSTED_NONCE_BUILD"]
                elif name == f"{build}/server/app-paths-manifest.json":
                    routes = json.loads(root.extractfile(entry).read())
                elif name.startswith(f"{build}/static/"):
                    if name.endswith(".woff2"):
                        packaged_fonts[name] = digest(root.extractfile(entry).read())
                    elif name.endswith(".css"):
                        css_count += 1
                    elif name.endswith(".js"):
                        js_count += 1
                        data = root.extractfile(entry).read()
                        for marker in markers:
                            if marker in data:
                                compiled_markers[marker.decode()] = name

settings = config["config"]
labels = settings["Labels"]
assert labels["org.opencontainers.image.revision"] == release_commit
assert labels["org.civiscope.source.tree"] == release_tree
assert labels["org.civiscope.hosted.build-profile"] == os.environ["HOSTED_PROFILE"] == "synthetic"
assert settings["User"] == "node" and settings["WorkingDir"] == "/srv", settings
assert settings["Cmd"] == ["node", "hosted/server.js"] and "8080/tcp" in settings["ExposedPorts"]
assert set(settings["Env"]) >= {"NODE_ENV=production", "HOSTNAME=0.0.0.0", "PORT=8080"}
assert not any(item.startswith("HOSTED_") for item in settings["Env"]), settings["Env"]
assert packaged == expected, "Packaged public assets or font licence differ from Git"
assert sorted(packaged_fonts.values()) == sorted(expected_fonts.values())
assert server_present and profile == "true" and css_count and js_count
assert {"/page", "/investigations/new/page", "/investigations/[id]/page", "/healthz/route"} <= routes.keys()
assert {marker.decode() for marker in markers} == compiled_markers.keys(), compiled_markers

record = {
    "manifest_digest": descriptor["digest"],
    "config_digest": manifest["config"]["digest"],
    "platform": "linux/amd64",
    "base_layers_matched": len(base["layers"]),
    "runtime_config": settings,
    "layers": layers,
    "nonce_build": profile == "true",
    "public_files_and_licence": packaged,
    "font_files": packaged_fonts,
    "compiled_client_proofs": compiled_markers,
    "static_javascript_files": js_count,
    "static_css_files": css_count,
    "routes": sorted(routes),
}
output.write_text(json.dumps(record, indent=2) + "\n")
print(f"Verified {descriptor['digest']}, {len(layers)} layers, {len(packaged)} source assets and licence, {len(packaged_fonts)} fonts")
