"""Verify the frozen analyzer image using native, fresh offline processes."""

import argparse
import collections
import hashlib
import json
import os
import platform
import subprocess
import tempfile
import time
from pathlib import Path

HEAD = "dc1b69ce6d71a89d3d214ebe96dcc0e5aae94069"
TREE = "450a30163d789e0ba5526ef06504e6401e997cd1"
FINGERPRINT = "b192bccea7b4abacf5eb46e2c7b22e692648cda1bbb428bbc81196b46504559a"
SEMANTIC = {"name": "civiscope-semantic-claim-comparison", "version": "4-38a667055cea"}
DETERMINISTIC = {"name": "civiscope-bounded-claim-comparison", "version": "2"}
FROZEN = Path("apps/api/evaluation/semantic_pipeline/frozen/public-investigations.json")
REPETITION_CASES = {
    "k155": {"said", "told", "posted", "possessive"},
    "k153r": {
        "said", "told", "posted_that", "possessive", "pronoun", "office_quoted", "stat_told",
        "amp_edit", "same_site_edit", "syndicated", "wrote_quote", "shared", "highlighted",
        "accused", "her_post", "colon_headline", "per_whitfield",
    },
}


def load(path):
    return json.loads(path.read_bytes())


def hashed(data):
    return hashlib.sha256(data).hexdigest()


def read_capture(root, ref):
    raw = (root / ref["file"]).read_bytes()
    if hashed(raw) != ref["sha256"]:
        raise ValueError(f"frozen capture checksum differs for {ref['file']}")
    item = json.loads(raw)
    return item.get("run_result", item)


class Replay:
    def __init__(self, image, report):
        self.image = image
        self.report = report
        self.cpus = min(4, os.cpu_count() or 1)
        self.report["runner_cpu_limit"] = self.cpus

    def execute(self, label, command, payload, mode="semantic", extra=()):
        invocation = [
            "docker", "run", "--rm", "-i", "--network", "none", "--memory", "8g",
            "--cpus", str(self.cpus), "--env", f"CLAIM_COMPARISON_PROFILE={mode}",
            *extra,
            "--entrypoint", "python", self.image, "/srv/public_web_demo.py",
            "--max-input-bytes", "24000000", command,
        ]
        started = time.monotonic()
        result = subprocess.run(
            invocation, input=json.dumps(payload).encode(), capture_output=True, timeout=100
        )
        seconds = round(time.monotonic() - started, 3)
        if result.returncode:
            raise RuntimeError(f"{label}: analyzer exit {result.returncode}")
        bundle = json.loads(result.stdout)
        manifest = self.validate(bundle)
        manifest["wall_seconds"] = seconds
        manifest["analysis_seconds"] = bundle["analysis_seconds"]
        self.report["cases"][label] = manifest
        print(label, f"{seconds:.3f}s", manifest["method"]["name"],
              manifest["reason_counts"], flush=True)
        return bundle

    @staticmethod
    def validate(bundle):
        assert bundle["format"] == 1
        comparison = bundle["claim_comparisons"]
        requests = bundle["evidence_requests"]
        machine = bundle["machine_version"]
        record_id = bundle["version_record_id"]
        assert comparison["contract"] == "claim-comparison-1"
        assert requests["contract"] == "evidence-request-1"
        assert (comparison["version_record_id"], requests["version_record_id"]) == (record_id,) * 2
        assert requests["machine_version_id"] == machine["machine_version_id"]
        assert requests["rules"]["version"] == "4"

        published = {entry["version_id"] for entry in machine["artifacts"]}
        artifacts = {entry["version_id"]: entry for entry in bundle["run_result"]["artifacts"]}
        request_anchors = {}
        for request in requests["requests"]:
            if request["kind"] != "claim_primary_evidence":
                continue
            (anchor,) = [ref for ref in request["references"] if ref["role"] == "claim_passage"]
            request_anchors[request["request_id"]] = (anchor["artifact_version_id"], anchor["span"])

        def exact(span):
            identifier, start, end = span["artifact_version_id"], span["start"], span["end"]
            assert identifier in published
            assert 0 <= start < end <= len(artifacts[identifier]["text"])
            assert artifacts[identifier]["text"][start:end] == span["quote"]
            return {
                "artifact_version_id": identifier,
                "start": start, "end": end, "quote_sha256": hashed(span["quote"].encode()),
            }

        seen = set()
        rows = []
        reasons = collections.Counter()
        statuses = collections.Counter()
        for row in comparison["comparisons"]:
            claim, evidence = row["claim"], row["evidence"]
            span = exact(claim["span"])
            assert claim["text"] == claim["span"]["quote"]
            request_id = claim["request_id"]
            if request_id:
                assert request_id not in seen and request_id in request_anchors
                seen.add(request_id)
                identifier, offsets = request_anchors[request_id]
                assert span["artifact_version_id"] == identifier
                assert (span["start"], span["end"]) == (offsets["start"], offsets["end"])
            seed = artifacts[span["artifact_version_id"]]["artifact_id"]
            for item in evidence:
                assert artifacts[item["span"]["artifact_version_id"]]["artifact_id"] != seed
            statuses[row["status"]] += 1
            reasons[row["reason"]] += 1
            reasons.update(item["reason"] for item in evidence)
            rows.append({
                "claim_id": claim["claim_id"], "request_id": request_id, "claim_span": span,
                "status": row["status"], "reason": row["reason"],
                "evidence": [
                    {
                        "relationship": item["relationship"], "reason": item["reason"],
                        "source_independence": item["source_independence"], "span": exact(item["span"]),
                    } for item in evidence
                ],
            })
        assert seen == request_anchors.keys()
        return {
            "method": comparison["method"],
            "comparison_profile": bundle.get("comparison_profile"),
            "version_record_id": record_id,
            "machine_version_id": machine["machine_version_id"],
            "previous_version_id": (machine["changes"] or {}).get("previous_version_id"),
            "previous_request_machine_version_id": (requests["comparison"] or {}).get(
                "previous_machine_version_id"
            ),
            "applied_revision": requests["applied_revision"],
            "request_ids": sorted(seen),
            "published_artifacts": sorted(published),
            "reason_counts": dict(sorted(reasons.items())),
            "status_counts": dict(sorted(statuses.items())),
            "comparisons": rows,
        }


def require_semantic(bundle):
    profile = bundle["comparison_profile"]
    assert profile["used"] == profile["requested"] == "semantic", profile
    assert profile["runtime"]["machine"] == "x86_64", profile["runtime"]
    assert profile["bundle_fingerprint"] == FINGERPRINT
    assert bundle["claim_comparisons"]["method"] == SEMANTIC
    assert len(profile["models"]) == 3


def selected_claims(bundle):
    return {
        item["claim"]["request_id"]: item["claim"]["span"]
        for item in bundle["claim_comparisons"]["comparisons"] if item["claim"]["request_id"]
    }


def chain(replay, root, name, case):
    initial = read_capture(root, case["capture"])
    seed_id = initial["request"]["investigation_id"]
    contributions = []
    for ref in case["contributions"]:
        result = read_capture(root, ref)
        result["request"]["investigation_id"] = seed_id
        contributions.append(result)

    v1 = replay.execute(f"{name}-v1", "analyze", initial)
    require_semantic(v1)
    assert v1["evidence_requests"]["applied_revision"] == 1
    v1_machine_id = v1["machine_version"]["machine_version_id"]
    if name == "cpi-abc":
        assert selected_claims(v1)
    for label, additions in (("v2", contributions), ("v2-single-contribution", contributions[:1])):
        v2 = replay.execute(f"{name}-{label}", "reassemble", {
            "runs": [initial, *additions], "previous_version": v1["machine_version"],
            "previous_evidence_requests": v1["evidence_requests"],
            "previous_version_record_id": v1["version_record_id"], "version_number": 2,
        })
        require_semantic(v2)
        assert v2["evidence_requests"]["applied_revision"] == 2
        assert v2["machine_version"]["changes"]["previous_version_id"] == v1_machine_id
        assert v2["evidence_requests"]["comparison"]["previous_machine_version_id"] == v1_machine_id
        assert v2["version_record_id"] != v1["version_record_id"]
        assert selected_claims(v1) == selected_claims(v2)


def f1(replay, path):
    suite, case = path.parent.name, path.stem
    bundle = replay.execute(f"{suite}-{case}", "analyze", load(path))
    require_semantic(bundle)
    if case in REPETITION_CASES[suite]:
        support = [
            item for item in bundle["claim_comparisons"]["comparisons"]
            if item["status"] == "supports"
        ]
        identifiers = [item["claim"]["claim_id"] for item in support]
        assert not identifiers, f"{suite}/{case}: repeated evidence supported {identifiers}"


def fallback(replay, root, case):
    initial = read_capture(root, case["capture"])
    base = replay.execute(
        "deterministic-rollback", "analyze", initial, mode="deterministic",
        extra=("--env", "SEMANTIC_MODEL_DIR=/missing"),
    )
    assert "comparison_profile" not in base
    assert base["claim_comparisons"]["method"] == DETERMINISTIC

    failures = [
        ("missing-models", ("--env", "SEMANTIC_MODEL_DIR=/missing"), "provenance.json is missing"),
        ("deadline", ("--env", "SEMANTIC_DEADLINE_SECONDS=12"), "too little time"),
        ("wrong-fingerprint", ("--env", "SEMANTIC_BUNDLE_FINGERPRINT=" + "0" * 64), "not the expected"),
    ]
    config = "/srv/models/reranker-minilm-l6/config.json"
    original = subprocess.check_output([
        "docker", "run", "--rm", "--network", "none", "--entrypoint", "cat", replay.image, config,
    ])
    modified = original.replace(b"LABEL_0", b"LABEL_9", 1)
    assert modified != original and len(modified) == len(original)
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp, "config.json")
        target.write_bytes(modified)
        target.chmod(0o644)
        failures.append(("altered-label-config", (
            "--mount", f"type=bind,src={target},dst={config},readonly",
        ), "digest differs"))
        for name, options, reason in failures:
            bundle = replay.execute(name, "analyze", initial, extra=options)
            assert bundle["claim_comparisons"] == base["claim_comparisons"]
            profile = bundle["comparison_profile"]
            assert (profile["requested"], profile["used"]) == ("semantic", "deterministic")
            assert reason in profile["fallback"], profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    assert platform.system() == "Linux" and platform.machine() == "x86_64"
    release = load(args.release)
    assert (release["source_commit"], release["source_tree"]) == (HEAD, TREE)
    assert release["semantic_bundle_fingerprint"] == FINGERPRINT
    image = json.loads(subprocess.check_output(["docker", "image", "inspect", args.image]))[0]
    assert (image["Os"], image["Architecture"]) == ("linux", "amd64")
    labels = image["Config"]["Labels"]
    assert (labels["org.opencontainers.image.revision"], labels["org.civiscope.source.tree"]) == (
        HEAD, TREE,
    )
    cpu = next(
        line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    report = {
        "release": release, "runner_machine": platform.machine(), "runner_cpu": cpu,
        "runner_cpus_visible": os.cpu_count(),
        "cases": {}, "problems": [],
    }
    replay = Replay(args.image, report)
    gold = load(FROZEN)["investigations"]
    tasks = []
    for name, case in gold.items():
        if case["contributions"]:
            tasks.append((name, chain, (replay, args.inputs, name, case)))
    cpi = next(case for case in gold.values() if case["capture"]["file"].endswith("cpi-abc.json"))
    tasks.append(("fallback", fallback, (replay, args.inputs, cpi)))
    fixtures = sorted((args.inputs / "f1").glob("*/*.json"))
    assert collections.Counter(path.parent.name for path in fixtures) == {"k155": 5, "k153r": 25}
    for path in fixtures:
        tasks.append((f"{path.parent.name}/{path.stem}", f1, (replay, path)))
    for name, function, data in tasks:
        try:
            function(*data)
        except (AssertionError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
            trace = error.__traceback__
            while trace.tb_next is not None:
                trace = trace.tb_next
            report["problems"].append({
                "case": name, "error": f"{type(error).__name__}: {error}",
                "check": f"{trace.tb_frame.f_code.co_name}:{trace.tb_lineno}",
            })
            print(f"failed {name}: {type(error).__name__}", flush=True)
    slow = [label for label, case in report["cases"].items() if case["wall_seconds"] >= 45]
    if slow:
        report["problems"].append({"case": "hosted-deadline", "outside_45_seconds": slow})
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{len(report['cases'])} bundles, {len(report['problems'])} problems", flush=True)
    return int(bool(report["problems"]))


if __name__ == "__main__":
    raise SystemExit(main())
