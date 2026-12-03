"""Check an exported model bundle against the one that was evaluated.

Every file of the three shipped models is hashed and compared with its ``provenance.json``; the
label mapping and the recorded fp32 parity are checked by the same loader the analyzer uses.
With ``--expect`` the digests must also equal the committed manifest of the evaluated bundle,
file by file, and the command exits with status 1 on any difference. ``--write`` records the
bundle as a manifest instead.

    python evaluation/semantic_pipeline/verify_bundle.py MODELS --expect model-bundle.json
    python evaluation/semantic_pipeline/verify_bundle.py MODELS --write model-bundle.json
"""

import argparse
import json
import sys
from pathlib import Path

from civiscope_api.claim_comparison.semantic.models import _record, bundle_fingerprint

RETRIEVAL = (("encoder-e5-small", "model.int8.onnx"), ("reranker-minilm-l6", "model.int8.onnx"))


def manifest(root: Path, verifier: str) -> dict:
    shipped = (*RETRIEVAL, (verifier, "model.onnx"))
    records = [_record(root / name, weights, verify=True) for name, weights in shipped]
    models = []
    for record in records:
        provenance = json.loads((record.path / "provenance.json").read_text())
        models.append(
            {
                "name": record.name,
                "repository": record.repository,
                "revision": record.revision,
                "weights": record.weights,
                "labels": provenance.get("labels"),
                "export": provenance.get("export"),
                "parity": provenance.get("parity"),
                "files": {name: {"sha256": sha, "bytes": size} for name, sha, size in record.files},
            }
        )
    return {"fingerprint": bundle_fingerprint(records), "models": models}


def differences(found: dict, expected: dict) -> list[str]:
    problems = []
    wanted = {m["name"]: m for m in expected["models"]}
    for model in found["models"]:
        other = wanted.get(model["name"])
        if other is None:
            problems.append(f"{model['name']}: not in the expected bundle")
            continue
        for field in ("repository", "revision", "weights", "labels"):
            if model[field] != other[field]:
                problems.append(f"{model['name']}: {field} {model[field]!r} != {other[field]!r}")
        for name in sorted(set(model["files"]) | set(other["files"])):
            if model["files"].get(name) != other["files"].get(name):
                problems.append(f"{model['name']}/{name}: digest or size differs")
    if found["fingerprint"] != expected["fingerprint"]:
        problems.append(f"fingerprint {found['fingerprint']} != {expected['fingerprint']}")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("--verifier", default="verifier-deberta-base-fever")
    parser.add_argument("--expect", type=Path)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    found = manifest(args.models, args.verifier)
    if args.write:
        args.write.write_text(json.dumps(found, indent=1) + "\n")
    if args.expect:
        problems = differences(found, json.loads(args.expect.read_text()))
        if problems:
            sys.exit("bundle differs from the evaluated one:\n" + "\n".join(problems))
    print(
        json.dumps(
            {"fingerprint": found["fingerprint"], "checked": [m["name"] for m in found["models"]]}
        )
    )


if __name__ == "__main__":
    main()
