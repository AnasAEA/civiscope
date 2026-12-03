"""Exercise the API image with network isolation and already published synthetic histories."""

import hashlib
import json
import os
import platform
import runpy
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager, contextmanager
from copy import deepcopy
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import aiohttp
from fastapi import HTTPException

sys.path.insert(0, "/srv")
import public_web_cloud as cloud  # noqa: E402
import public_web_demo as demo  # noqa: E402
import public_web_live as live  # noqa: E402

PUBLISHED = Path("/published")
FIXTURES = Path(__file__).parent / "fixtures"
ORIGIN = "https://stage-165---civiscope-live-gateway-a6wf35d3da-od.a.run.app"
DETERMINISTIC = {"name": "civiscope-bounded-claim-comparison", "version": "2"}
SEMANTIC = {"name": "civiscope-semantic-claim-comparison", "version": "4-41e331db858b"}
FINGERPRINT = "b192bccea7b4abacf5eb46e2c7b22e692648cda1bbb428bbc81196b46504559a"


def bundle(name):
    return json.loads((PUBLISHED / f"search__{name}.bundle.json").read_bytes())


def http(port, method, path, payload=None):
    client = HTTPConnection("127.0.0.1", port, timeout=50)
    body = json.dumps(payload).encode() if payload is not None else None
    try:
        client.request(method, path, body=body, headers={"Content-Type": "application/json"})
        response = client.getresponse()
        return response.status, json.loads(response.read())
    finally:
        client.close()


@contextmanager
def server(application, port, env):
    process = subprocess.Popen(
        [
            "uvicorn",
            application,
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
        ],
        env={**os.environ, **env},
        stdout=sys.stderr,
    )
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError(f"{application} exited with {process.returncode}")
            try:
                if http(port, "GET", "/")[0] == 404:
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError(f"{application} did not start")
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def normalized_hash(item):
    item = deepcopy(item)
    item.pop("analysis_seconds", None)
    item["machine_version"].pop("created_at", None)
    item["machine_version"].pop("run_id", None)
    item["run_result"]["request"].pop("run_id", None)
    return hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()


def check_bundle(result):
    assert result["format"] == 1 and "comparison_profile" not in result
    comparisons, requests = result["claim_comparisons"], result["evidence_requests"]
    machine, record = result["machine_version"], result["version_record_id"]
    assert comparisons["method"] == DETERMINISTIC
    assert comparisons["version_record_id"] == requests["version_record_id"] == record
    assert requests["machine_version_id"] == machine["machine_version_id"]
    published = {entry["version_id"] for entry in machine["artifacts"]}
    texts = {entry["version_id"]: entry["text"] for entry in result["run_result"]["artifacts"]}
    bindings = {
        item["request_id"]: next(
            ref for ref in item["references"] if ref["role"] == "claim_passage"
        )
        for item in requests["requests"]
        if item["kind"] == "claim_primary_evidence"
    }
    seen, quotes = set(), 0
    for row in comparisons["comparisons"]:
        claim = row["claim"]
        if request := claim["request_id"]:
            anchor = bindings[request]
            assert claim["span"] == {
                **anchor["span"],
                "quote": anchor["quote"],
                "artifact_version_id": anchor["artifact_version_id"],
            }
            seen.add(request)
        for span in (claim["span"], *(evidence["span"] for evidence in row["evidence"])):
            assert span["artifact_version_id"] in published
            assert texts[span["artifact_version_id"]][span["start"] : span["end"]] == span["quote"]
            quotes += 1
    assert seen == bindings.keys()
    return {
        "method": DETERMINISTIC,
        "version_record_id": record,
        "machine_version_id": machine["machine_version_id"],
        "revision": requests["applied_revision"],
        "citations_verified": quotes,
        "request_bindings_verified": len(seen),
        "analysis_seconds": result["analysis_seconds"],
        "normalized_sha256": normalized_hash(result),
    }


def analyze(port, payload):
    code, result = http(port, "POST", "/analyze", payload)
    assert code == 200, (code, result)
    return result


def check_histories(port):
    results = {}
    histories = (
        ("legacy", "legacy-seed", "2"),
        ("search", "search-success", "2-search"),
        ("search-503", "search-provider-503", "2-search"),
    )
    for name, capture_name, policy in histories:
        v1 = bundle(f"{name}-v1")
        assert v1["claim_comparisons"]["method"] == SEMANTIC
        assert v1["comparison_profile"]["used"] == "semantic"
        assert v1["comparison_profile"]["bundle_fingerprint"] == FINGERPRINT
        capture = v1["run_result"]
        assert capture["request"]["source_policy"]["version"] == policy
        assert any(
            item["discovery_method"] == "search_index" for item in capture["acquisitions"]
        ) == (name == "search")
        if policy == "2-search":
            assert capture["budget"]["discovery_requests"] > 0
        replay_v1 = analyze(port, {"capture": capture})
        details = check_bundle(replay_v1)
        assert details["version_record_id"] == v1["version_record_id"]
        reference_v1 = bundle(f"{name}-v1-deterministic")
        assert details["normalized_sha256"] == normalized_hash(reference_v1)
        results[f"{name}-v1"] = details

        contribution = json.loads((FIXTURES / f"contribution-for-{capture_name}.json").read_bytes())
        assert contribution["request"]["investigation_id"] == capture["request"]["investigation_id"]
        assert contribution["request"]["source_policy"]["version"] == "2"
        requests = v1["evidence_requests"]["requests"]
        claim_requests = [item for item in requests if item["kind"] == "claim_primary_evidence"]
        target = (claim_requests or requests)[0]["request_id"]
        replay_v2 = analyze(
            port,
            {
                "runs": [capture, contribution],
                "addressed": [
                    {"request_id": target, "submitted_url": contribution["request"]["seed_url"]}
                ],
                "previous_version": v1["machine_version"],
                "previous_evidence_requests": v1["evidence_requests"],
                "previous_version_record_id": v1["version_record_id"],
                "version_number": 2,
            },
        )
        details = check_bundle(replay_v2)
        assert details["revision"] == 2 and details["version_record_id"] != v1["version_record_id"]
        changes = replay_v2["machine_version"]["changes"]
        assert changes["previous_version_id"] == v1["machine_version"]["machine_version_id"]
        assert {item["version_id"] for item in contribution["artifacts"]} <= set(
            changes["added_artifact_versions"]
        )
        assert {
            item["provenance"]["source_policy"]["version"]
            for item in replay_v2["run_result"]["artifacts"]
        } == {policy, "2"}
        reference_v2 = bundle(f"{name}-v2-deterministic-after-semantic-v1")
        assert details["normalized_sha256"] == normalized_hash(reference_v2)
        assert check_bundle(analyze(port, {"capture": capture}))[
            "normalized_sha256"
        ] == normalized_hash(reference_v1)
        results[f"{name}-v2-after-semantic-v1"] = {
            **details,
            "previous_version_id": changes["previous_version_id"],
            "v1_replay_matched": True,
        }

    index = bundle("g2-govuk-index")
    assert index["run_result"]["request"]["source_policy"]["version"] == "2-govuk-index"
    details = check_bundle(analyze(port, {"capture": index["run_result"]}))
    assert details["version_record_id"] == index["version_record_id"]
    results["govuk-index-v1"] = details
    return results


def check_gateway():
    env = {
        "LIVE_ANALYZER_ORIGIN": "https://offline-analyzer.a.run.app",
        "LIVE_COLLECT_JOB": "projects/fixture/locations/europe-west9/jobs/collector",
        "LIVE_BUCKET": "fixture-live-state",
        "LIVE_PROXY_KEY": "1" * 64,
        "LIVE_MAX_OPERATIONS": "600",
        "LIVE_MAX_CONCURRENT": "5",
        "LIVE_STOP_EPOCH": "2000000000",
    }
    with server("public_web_live:gateway_from_env", 8081, env):
        status, response = http(8081, "GET", "/v1/demo/public/investigations")
        assert status == 403 and response == {"detail": "invalid_caller"}
    job = {"visibility": "private", "owner": "owner", "contributors": []}
    assert live.LiveJobs.can_read(job, "owner") == job
    try:
        live.LiveJobs.can_read(job, "unrelated")
    except HTTPException as error:
        assert error.status_code == 404
    else:
        raise AssertionError("private job accepted an unrelated actor")
    return {
        "factory_started": True,
        "missing_proxy_key_status": status,
        "private_cross_actor_status": 404,
    }


def check_collector():
    capture = bundle("legacy-v1")["run_result"]
    seen = {}
    seed = capture["request"]["seed_url"]

    async def acquire(url, **kwargs):
        assert url == seed
        seen["acquire"] = kwargs
        return capture

    async def token_text():
        return "test-only-token"

    class Session:
        def __init__(self, *, trust_env):
            assert trust_env is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        @asynccontextmanager
        async def get(self, url, *, params, headers, allow_redirects, **_):
            assert url == f"{cloud.METADATA}/identity" and not allow_redirects
            assert headers == {"Metadata-Flavor": "Google"}
            seen["token_audience"] = params["audience"]
            yield SimpleNamespace(status=200, text=token_text)

        @asynccontextmanager
        async def post(self, url, *, data, headers, allow_redirects, **_):
            assert not allow_redirects
            assert json.loads(data) == capture
            assert headers["Authorization"] == "Bearer test-only-token"
            assert (
                headers["X-Live-Operation"],
                headers["X-Live-Nonce"],
                headers["X-Live-Execution"],
            ) == ("op-fixture", "nonce-fixture", "execution-fixture")
            seen["callback_url"] = url
            yield SimpleNamespace(status=204)

    env = {"LIVE_GATEWAY_ORIGIN": ORIGIN, "CLOUD_RUN_EXECUTION": "execution-fixture"}
    entry = Path(live.__file__)
    command = [str(entry), "collect", "job-fixture", "op-fixture", "nonce-fixture", seed, "seed"]
    with (
        patch.dict(os.environ, env),
        patch.object(sys, "argv", command),
        patch.object(demo, "acquire", acquire),
        patch.object(aiohttp, "ClientSession", Session),
    ):
        runpy.run_path(entry, run_name="__main__")
    assert seen["acquire"] == {
        "investigation_id": "demo-job-fixture",
        "single_page": False,
        "optimized": False,
    }
    assert seen["token_audience"] == ORIGIN
    assert seen["callback_url"] == f"{ORIGIN}/internal/capture/job-fixture"
    return seen


def check_isolation():
    assert platform.machine() == "x86_64"
    assert os.getuid() == os.getgid() == 65532
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    assert live.ANALYSIS_TIMEOUT == 45
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import socket
from public_web_demo import _disable_network_sockets
_disable_network_sockets()
try:
    socket.socket()
except RuntimeError as error:
    assert str(error) == 'network access is disabled during offline analysis'
else:
    raise AssertionError('socket guard failed')
""",
        ],
        check=True,
    )
    return {
        "machine": platform.machine(),
        "python": platform.python_version(),
        "uid": os.getuid(),
        "gid": os.getgid(),
        "interfaces": ["lo"],
        "cgroup_limits": {
            name: path.read_text().strip()
            for name in ("cpu.max", "memory.max")
            if (path := Path("/sys/fs/cgroup") / name).is_file()
        },
        "analyzer_socket_guard": True,
        "analysis_timeout_seconds": 45,
    }


def main():
    assert live._search_config_from_env() == (None, 0, 0, 0)
    assert live._collect_optimized_from_env() is False
    assert live._effective_search_grant("seed", None, "0") == (None, 0)
    assert "CLAIM_COMPARISON_PROFILE" not in os.environ
    report = {
        "isolation": check_isolation(),
        "defaults": {"search": False, "optimized_collection": False, "analyzer": "deterministic"},
        "gateway": check_gateway(),
        "collector": check_collector(),
    }
    with server("public_web_live:analyzer_from_env", 8080, {}):
        report["analyzer"] = check_histories(8080)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
