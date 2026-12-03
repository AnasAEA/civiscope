"""Verify the #183 analyzer image using native, fresh offline processes.

Based on K's verification/native-162/replay.py. Added: a deterministic V2 on top of every
semantic V1 (the R1 rollback), a search suite (legacy, 2-search, provider failure, mixed V1/V2),
and --bundles to keep the full bundles for the reader acceptance.
"""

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

HEAD = "d0f10bc65e4a7c9ad5cf2e3496772946599935e4"
TREE = "de6b848bcade2a1c2b86141f219555c44580ac78"
FINGERPRINT = "b192bccea7b4abacf5eb46e2c7b22e692648cda1bbb428bbc81196b46504559a"
SEMANTIC = {"name": "civiscope-semantic-claim-comparison", "version": "4-41e331db858b"}
DETERMINISTIC = {"name": "civiscope-bounded-claim-comparison", "version": "2"}
FROZEN = Path("apps/api/evaluation/semantic_pipeline/frozen/public-investigations.json")
SEARCH = Path("verification/native-183/search-captures")
G2_SEARCH = Path("apps/api/tests/fixtures/search_capture")
SEARCH_REFERENCES = Path("verification/native-183/search-references.json")
CONTRIBUTION = "https://archive.civiscope-demo.org/records/consumer-price-index-table"
# K asked for these two CPI V2 rows: the energy claim (hosted #162 supports, native abstained)
# and the single-contribution shelter row (native #162 AMD64 supports, ARM64 abstains).
FOCUS = ["clm_809427ac7d5a86ba2853931e9555f06b", "erq_ddfac43c6e2dadfe9eab172a79ce3dc9"]
TRACE_SCRIPT = Path("verification/native-183/trace_rows.py").resolve()
REPETITION_CASES = {
    "k155": {"said", "told", "posted", "possessive"},
    "k153f": {"caps_in_prose", "transcript_verbatim", "reverse-whitfield", "reverse-office"},
    "semantic": {"two_letter_bp", "two_letter_ec", "two_letter_gm"},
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
    def __init__(self, image, report, bundles=None):
        self.image = image
        self.report = report
        self.bundles = bundles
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
            raise RuntimeError(f"{label}: analyzer exit {result.returncode} {result.stderr.decode()[-1500:]}")
        bundle = json.loads(result.stdout)
        manifest = self.validate(bundle)
        manifest["wall_seconds"] = seconds
        manifest["analysis_seconds"] = bundle["analysis_seconds"]
        manifest["mode"] = mode
        self.report["cases"][label] = manifest
        if self.bundles is not None:
            (self.bundles / f"{label.replace('/', '__')}.bundle.json").write_text(json.dumps(bundle))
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


def trace_focus(replay, label, command, payload, replayed, output):
    """Same call again with the trace wrapper, to get offsets and verifier scores for FOCUS."""
    invocation = [
        "docker", "run", "--rm", "-i", "--network", "none", "--memory", "8g",
        "--cpus", str(replay.cpus), "--env", "CLAIM_COMPARISON_PROFILE=semantic",
        "--mount", f"type=bind,src={TRACE_SCRIPT.parent},dst=/check,readonly",
        "--entrypoint", "python", replay.image, "/check/trace_rows.py", command, json.dumps(FOCUS),
    ]
    result = subprocess.run(invocation, input=json.dumps(payload).encode(), capture_output=True,
                            timeout=100)
    if result.returncode:
        raise RuntimeError(f"{label} trace: exit {result.returncode} {result.stderr.decode()[-300:]}")
    (output / f"{label}.trace.json").write_bytes(result.stdout)
    traced = json.loads(result.stdout)
    assert traced["profile"]["used"] == "semantic"
    replay.report.setdefault("focus", {})[label] = {
        # The traced run must give the same comparisons as the normal replay of this case.
        "same_comparisons_as_replay": traced["comparisons"] == replayed["claim_comparisons"]["comparisons"],
        "rows": traced["rows"],
    }
    assert replay.report["focus"][label]["same_comparisons_as_replay"]


def require_semantic(bundle):
    profile = bundle["comparison_profile"]
    assert profile["used"] == profile["requested"] == "semantic", profile
    assert profile["runtime"]["machine"] == "x86_64", profile["runtime"]
    assert profile["bundle_fingerprint"] == FINGERPRINT
    assert bundle["claim_comparisons"]["method"] == SEMANTIC
    assert len(profile["models"]) == 3


def require_deterministic(bundle):
    assert "comparison_profile" not in bundle, bundle.get("comparison_profile")
    assert bundle["claim_comparisons"]["method"] == DETERMINISTIC


def normalized_sha(bundle):
    data = json.loads(json.dumps(bundle))
    data.pop("analysis_seconds", None)
    data.pop("comparison_profile", None)
    data["machine_version"].pop("created_at", None)
    data["machine_version"].pop("run_id", None)
    data["run_result"]["request"].pop("run_id", None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def search_chain(replay, name, capture):
    """Legacy, 2-search and provider-failure V1s, mixed V2s, and the R1 deterministic V2."""
    references = load(SEARCH_REFERENCES)["deterministic"]
    initial = load(SEARCH / f"{capture}.json")
    contribution = load(SEARCH / f"contribution-for-{capture}.json")
    deterministic_v1 = replay.execute(f"search/{name}-v1-deterministic", "analyze", initial,
                                      mode="deterministic")
    require_deterministic(deterministic_v1)
    assert normalized_sha(deterministic_v1) == references[f"v1-{name}"]
    v1 = replay.execute(f"search/{name}-v1", "analyze", initial)
    require_semantic(v1)
    assert v1["machine_version"]["machine_version_id"] == deterministic_v1["machine_version"]["machine_version_id"]
    requests = v1["evidence_requests"]["requests"]
    target = ([r for r in requests if r["kind"] == "claim_primary_evidence"] or requests)[0]
    # Same shape as the gateway's reassemble payload.
    manifest = {
        "runs": [initial, contribution],
        "addressed": [{"request_id": target["request_id"], "submitted_url": CONTRIBUTION}],
        "previous_version": v1["machine_version"], "previous_evidence_requests": v1["evidence_requests"],
        "previous_version_record_id": v1["version_record_id"], "version_number": 2,
    }
    v2 = replay.execute(f"search/{name}-v2", "reassemble", manifest)
    require_semantic(v2)
    deterministic_v2 = replay.execute(f"search/{name}-v2-deterministic-after-semantic-v1",
                                      "reassemble", manifest, mode="deterministic")
    require_deterministic(deterministic_v2)
    v2_reference = {"legacy": "v2-legacy", "search": "v2-search-mixed", "search-503": "v2-503-mixed"}[name]
    assert normalized_sha(deterministic_v2) == references[v2_reference]
    for bundle in (v2, deterministic_v2):
        assert bundle["machine_version"]["changes"]["previous_version_id"] == v1["machine_version"]["machine_version_id"]
        assert bundle["evidence_requests"]["applied_revision"] == 2
        added = set(bundle["machine_version"]["changes"]["added_artifact_versions"])
        assert {item["version_id"] for item in contribution["artifacts"]} <= added
    assert v2["machine_version"]["machine_version_id"] == deterministic_v2["machine_version"]["machine_version_id"]
    policies = {a["provenance"]["source_policy"]["version"] for a in v2["run_result"]["artifacts"]}
    replay.report.setdefault("search_policies", {})[name] = sorted(policies)


def g2_search_chain(replay, name):
    """G2's committed fixtures: search V1 with a legacy contribution, semantic and R1."""
    initial = load(G2_SEARCH / f"{name}.json")
    contribution = load(G2_SEARCH / "legacy-contribution.json")
    v1 = replay.execute(f"search/g2-{name}-v1", "analyze", initial)
    require_semantic(v1)
    manifest = {
        "runs": [initial, contribution], "previous_version": v1["machine_version"],
        "previous_evidence_requests": v1["evidence_requests"],
        "previous_version_record_id": v1["version_record_id"], "version_number": 2,
    }
    v2 = replay.execute(f"search/g2-{name}-v2", "reassemble", manifest)
    require_semantic(v2)
    deterministic_v2 = replay.execute(f"search/g2-{name}-v2-deterministic-after-semantic-v1",
                                      "reassemble", manifest, mode="deterministic")
    require_deterministic(deterministic_v2)
    for bundle in (v2, deterministic_v2):
        assert bundle["machine_version"]["changes"]["previous_version_id"] == v1["machine_version"]["machine_version_id"]
    assert v2["machine_version"]["machine_version_id"] == deterministic_v2["machine_version"]["machine_version_id"]


def g2_single(replay, name):
    bundle = replay.execute(f"search/g2-{name}", "analyze", load(G2_SEARCH / f"{name}.json"))
    require_semantic(bundle)


def selected_claims(bundle):
    return {
        item["claim"]["request_id"]: item["claim"]["span"]
        for item in bundle["claim_comparisons"]["comparisons"] if item["claim"]["request_id"]
    }


def reassembly(initial, additions, v1):
    return {
        "runs": [initial, *additions], "previous_version": v1["machine_version"],
        "previous_evidence_requests": v1["evidence_requests"],
        "previous_version_record_id": v1["version_record_id"], "version_number": 2,
    }


def cpi_diagnostics(replay, root, bundles, output):
    case = load(FROZEN)["investigations"]["cpi-abc"]
    initial = read_capture(root, case["capture"])
    contributions = [read_capture(root, ref) for ref in case["contributions"]]
    for contribution in contributions:
        contribution["request"]["investigation_id"] = initial["request"]["investigation_id"]
    v1 = load(bundles / "cpi-abc-v1.bundle.json")
    for suffix, additions in (("v2", contributions), ("v2-single-contribution", contributions[:1])):
        label = f"cpi-abc-{suffix}"
        replayed = load(bundles / f"{label}.bundle.json")
        trace_focus(replay, label, "reassemble", reassembly(initial, additions, v1), replayed, output)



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
        payload = reassembly(initial, additions, v1)
        v2 = replay.execute(f"{name}-{label}", "reassemble", payload)
        require_semantic(v2)
        assert v2["evidence_requests"]["applied_revision"] == 2
        assert v2["machine_version"]["changes"]["previous_version_id"] == v1_machine_id
        assert v2["evidence_requests"]["comparison"]["previous_machine_version_id"] == v1_machine_id
        assert v2["version_record_id"] != v1["version_record_id"]
        assert selected_claims(v1) == selected_claims(v2)
        if label == "v2":
            semantic_v2 = v2
    deterministic_v2 = replay.execute(f"{name}-v2-deterministic-after-semantic-v1", "reassemble", {
        "runs": [initial, *contributions], "previous_version": v1["machine_version"],
        "previous_evidence_requests": v1["evidence_requests"],
        "previous_version_record_id": v1["version_record_id"], "version_number": 2,
    }, mode="deterministic")
    require_deterministic(deterministic_v2)
    assert deterministic_v2["machine_version"]["changes"]["previous_version_id"] == v1_machine_id
    assert deterministic_v2["evidence_requests"]["applied_revision"] == 2
    # The version record does not depend on the profile, so R1 continues the same history.
    assert (deterministic_v2["machine_version"]["machine_version_id"]
            == semantic_v2["machine_version"]["machine_version_id"])
    assert deterministic_v2["evidence_requests"]["requests"] == semantic_v2["evidence_requests"]["requests"]
    assert deterministic_v2["version_record_id"] == semantic_v2["version_record_id"]
    assert selected_claims(v1) == selected_claims(deterministic_v2)


def contribution_priority(replay, root):
    seed = load(root / "pool/libraries.json")
    contribution = load(root / "pool/libraries-record.json")
    assert seed["request"]["investigation_id"] == contribution["request"]["investigation_id"]
    assert seed["request"]["run_id"] != contribution["request"]["run_id"]
    (contributed_id,) = [item["version_id"] for item in contribution["artifacts"]]
    linked_ids = {item["version_id"] for item in seed["artifacts"]}
    v1 = replay.execute("contribution-pool-v1", "analyze", seed)
    require_semantic(v1)
    v2 = replay.execute("contribution-pool-v2", "reassemble", {
        "runs": [seed, contribution], "previous_version": v1["machine_version"],
        "previous_evidence_requests": v1["evidence_requests"],
        "previous_version_record_id": v1["version_record_id"], "version_number": 2,
    })
    require_semantic(v2)
    pool_v1 = v1["comparison_profile"]["pool"]
    pool_v2 = v2["comparison_profile"]["pool"]
    assert pool_v1["contributed_artifacts"] == 0 and pool_v1["windows_dropped"] > 0
    assert pool_v2["contributed_artifacts"] == 1 and pool_v2["windows_dropped"] > 0
    assert pool_v2["artifacts_cut"] and set(pool_v2["artifacts_cut"]) <= linked_ids
    assert contributed_id not in pool_v2["artifacts_cut"]
    assert v2["machine_version"]["changes"]["previous_version_id"] == v1["machine_version"]["machine_version_id"]
    assert any(
        item["reason"] == "semantic_entailment" and item["relationship"] == "supports"
        and item["span"]["artifact_version_id"] == contributed_id
        for row in v2["claim_comparisons"]["comparisons"] for item in row["evidence"]
    )
    replay.report["contribution_priority"] = {"cited_artifact": contributed_id, "v1": pool_v1, "v2": pool_v2}


def f1(replay, path):
    suite, case = path.parent.name, path.stem
    bundle = replay.execute(f"{suite}-{case}", "analyze", load(path))
    require_semantic(bundle)
    rows = bundle["claim_comparisons"]["comparisons"]
    if case in REPETITION_CASES[suite]:
        identifiers = [row["claim"]["claim_id"] for row in rows if row["status"] == "supports"]
        assert not identifiers, f"{suite}/{case}: repeated evidence supported {identifiers}"
    attributed_abstentions = {
        ("k153r", "shared"): 2,
        ("k153r", "highlighted"): 2,
        ("k153f", "caps_in_prose"): 2,
        ("k153f", "reverse-whitfield"): 2,
        ("k153f", "reverse-office"): 1,
        ("semantic", "two_letter_bp"): 1,
        ("semantic", "two_letter_ec"): 1,
    }
    if (expected := attributed_abstentions.get((suite, case))) is not None:
        repeated = [row for row in rows if row["reason"] == "no_independent_source"]
        assert len(repeated) == expected
        for row in repeated:
            assert row["status"] == "abstains"
            assert any(
                item["relationship"] == "insufficient" and item["reason"] == "reported_speaker"
                and item["source_independence"] == "reported_claim" for item in row["evidence"]
            )
    if suite == "k153r" and case == "gov_guidance":
        assert any(row["status"] == "supports" and any(
            item["reason"] == "semantic_entailment" for item in row["evidence"]
        ) for row in rows)
    if suite == "k153r" and case == "observer":
        assert rows and all(row["status"] == "abstains" for row in rows)
        assert {item["reason"] for row in rows for item in row["evidence"]} == {"not_addressed"}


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
        weights = "/srv/models/encoder-e5-small/model.int8.onnx"
        altered_weights = Path(temp, "model.int8.onnx")
        with altered_weights.open("wb") as exported:
            subprocess.run([
                "docker", "run", "--rm", "--network", "none", "--entrypoint", "cat", replay.image, weights,
            ], stdout=exported, check=True)
        with altered_weights.open("r+b") as file:
            size = file.seek(0, os.SEEK_END)
            assert size > 64 * 1024 * 1024
            offset = size // 2
            file.seek(offset)
            block = file.read(4096)
            assert len(block) == 4096
            file.seek(offset)
            file.write(bytes(byte ^ 0xFF for byte in block))
            assert file.seek(0, os.SEEK_END) == size
        altered_weights.chmod(0o644)
        failures.append(("same-size-weight-edit", (
            "--mount", f"type=bind,src={altered_weights},dst={weights},readonly",
        ), "model.int8.onnx digest differs"))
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
    parser.add_argument("--suite", required=True, choices=("frozen", "f1", "capitals", "search", "trace"))
    parser.add_argument("--bundles", type=Path)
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
    assert "SEMANTIC_VERIFY_DIGESTS=1" in image["Config"]["Env"]
    cpu = next(
        line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    report = {
        "release": release, "runner_machine": platform.machine(), "runner_cpu": cpu,
        "runner_cpus_visible": os.cpu_count(),
        "runner_kernel": platform.release(), "image_id": image["Id"],
        "container_network": "none",
        "suite": args.suite, "weight_digests_enabled_by_default": True, "cases": {}, "problems": [],
    }
    # int8 kernels pick different code paths with and without VNNI, so keep the ISA on record.
    flags = set()
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("flags"):
            flags.update(line.partition(":")[2].split())
    report["runner_isa"] = sorted(flags & {"avx2", "avx512f", "avx512_vnni", "avx_vnni", "amx_int8"})
    if args.bundles is not None:
        args.bundles.mkdir(parents=True, exist_ok=True)
    replay = Replay(args.image, report, args.bundles)
    tasks = []
    if args.suite == "frozen":
        gold = load(FROZEN)["investigations"]
        for name, case in gold.items():
            if case["contributions"]:
                tasks.append((name, chain, (replay, args.inputs, name, case)))
        tasks.append(("contribution-priority", contribution_priority, (replay, args.inputs)))
        tasks.append(("fallback", fallback, (replay, args.inputs, gold["cpi-abc"])))
    elif args.suite == "search":
        for name, capture in (("legacy", "legacy-seed"), ("search", "search-success"),
                              ("search-503", "search-provider-503")):
            tasks.append((f"search/{name}", search_chain, (replay, name, capture)))
        for name in ("search-success", "search-failed"):
            tasks.append((f"search/g2-{name}", g2_search_chain, (replay, name)))
        for name in ("govuk-index", "legacy-contribution"):
            tasks.append((f"search/g2-{name}", g2_single, (replay, name)))
    elif args.suite == "trace":
        if args.bundles is None:
            parser.error("--suite trace needs the ordinary --bundles directory")
        tasks.append(("cpi-diagnostics", cpi_diagnostics, (
            replay, args.inputs, args.bundles, args.output.parent,
        )))
    else:
        expected = {"k155": 5, "k153r": 25} if args.suite == "f1" else {"k153f": 4}
        fixtures = sorted(path for suite in expected for path in (args.inputs / "f1" / suite).glob("*.json"))
        if args.suite == "capitals":
            expected["semantic"] = 3
            fixtures.extend(sorted(Path("apps/api/tests/fixtures/semantic").glob("two_letter_*.json")))
        assert collections.Counter(path.parent.name for path in fixtures) == expected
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
