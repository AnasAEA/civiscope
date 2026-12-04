"""Time the release analyzer image on V1's dev cases, run like Cloud Run runs it.

The container gets the production limits and env (4 CPU, 8 GiB, concurrency 1, semantic profile,
pinned fingerprint) and every case goes through POST /analyze with the gateway's payload
({"capture": ..., "question_context": ...}). Cold samples restart the container after dropping the
page cache; the warm pass reuses one container.
"""

import gzip
import hashlib
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

IMAGE, CASES, CAPTURES, OUT = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
FINGERPRINT = "b192bccea7b4abacf5eb46e2c7b22e692648cda1bbb428bbc81196b46504559a"
PORT = 8080
NAME = "analyzer-latency"
# Retrieval gets min(command start + 19 s, now + 14 s), the gateway gives up at 60 s.
NEAR_BUDGET = 12.0


def start_container():
    subprocess.run(["docker", "rm", "--force", NAME], capture_output=True)
    started = time.monotonic()
    subprocess.run([
        "docker", "run", "--detach", "--rm", "--name", NAME,
        "--cpus", "4", "--memory", "8g",
        "--publish", f"127.0.0.1:{PORT}:8080",
        "--env", "OPENBLAS_NUM_THREADS=4", "--env", "OMP_NUM_THREADS=4",
        "--env", "CLAIM_COMPARISON_PROFILE=semantic",
        "--env", f"SEMANTIC_BUNDLE_FINGERPRINT={FINGERPRINT}",
        "--entrypoint", "uvicorn", IMAGE,
        "public_web_live:analyzer_from_env", "--factory",
        "--host", "0.0.0.0", "--port", "8080", "--no-access-log",
    ], check=True, capture_output=True)
    # No health route on the analyzer: any HTTP answer means uvicorn is serving.
    while time.monotonic() - started < 60:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2)
            break
        except urllib.error.HTTPError:
            break
        except (urllib.error.URLError, ConnectionError, socket.timeout):
            time.sleep(0.1)
    else:
        raise RuntimeError("analyzer did not start within 60 s")
    return time.monotonic() - started


def drop_page_cache():
    subprocess.run(["sudo", "sh", "-c", "sync; echo 3 > /proc/sys/vm/drop_caches"], check=True)


def payload_for(case):
    path = CAPTURES / f"{case['capture_id']}.json.gz"
    capture = json.loads(gzip.decompress(path.read_bytes()))
    capture["request"]["investigation_id"] = f"eval-{case['case_id']}"[:64]
    ref = hashlib.sha256(f"civiscope-eval-v1:{case['case_id']}".encode()).hexdigest()[:32]
    return {"capture": capture, "question_context": {"question": case["question"], "question_ref": ref}}


def analyze(case):
    data = json.dumps(payload_for(case)).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/analyze", data=data, headers={"Content-Type": "application/json"}
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=70) as response:
            status, body = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, body = error.code, b""
    seconds = time.monotonic() - started
    row = {"case_id": case["case_id"], "lang": case["question_lang"], "http": status,
           "seconds": round(seconds, 3)}
    if status == 200:
        bundle = json.loads(body)
        findings = bundle.get("question_findings") or {}
        profile = bundle.get("comparison_profile") or {}
        row.update(
            findings_status=findings.get("status"),
            findings_reason=findings.get("reason"),
            passages=len(findings.get("passages") or ()),
            comparison_profile_used=profile.get("used"),
            retrieval_fingerprint=(bundle.get("question_retrieval") or {}).get("model_fingerprint"),
        )
    return row


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def main():
    cases = json.loads(CASES.read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    cold = []
    # One English, one French and the largest capture, each on a fresh container and empty cache.
    sizes = {c["case_id"]: (CAPTURES / f"{c['capture_id']}.json.gz").stat().st_size for c in cases}
    picks = [
        next(c for c in cases if c["question_lang"] == "en"),
        next(c for c in cases if c["question_lang"] == "fr"),
        max(cases, key=lambda c: sizes[c["case_id"]]),
    ]
    for case in picks:
        subprocess.run(["docker", "rm", "--force", NAME], capture_output=True)
        drop_page_cache()
        ready = start_container()
        row = analyze(case)
        row["container_ready_seconds"] = round(ready, 3)
        cold.append(row)
        print("cold", json.dumps(row), flush=True)

    warm = []
    for case in cases:
        row = analyze(case)
        warm.append(row)
        print("warm", json.dumps(row), flush=True)
    subprocess.run(["docker", "rm", "--force", NAME], capture_output=True)

    ok = [r["seconds"] for r in warm if r["http"] == 200]
    summary = {
        "cases": len(cases),
        "warm_http_200": len(ok),
        "warm_p50": percentile(ok, 0.5) if ok else None,
        "warm_p95": percentile(ok, 0.95) if ok else None,
        "warm_max": max(ok) if ok else None,
        "warm_at_or_over_12s": [r["case_id"] for r in warm if r["seconds"] >= NEAR_BUDGET],
        "cold": [{k: r[k] for k in ("case_id", "http", "seconds", "container_ready_seconds")} for r in cold],
        "warm_not_semantic": [r["case_id"] for r in warm if r.get("comparison_profile_used") != "semantic"],
        "warm_fingerprint_mismatch": [
            r["case_id"] for r in warm if r["http"] == 200 and r.get("retrieval_fingerprint") != FINGERPRINT
        ],
        "warm_status": {s: sum(1 for r in warm if str(r.get("findings_status")) == s)
                        for s in sorted({str(r.get("findings_status")) for r in warm})},
        "warm_reason": {s: sum(1 for r in warm if str(r.get("findings_reason")) == s)
                        for s in sorted({str(r.get("findings_reason")) for r in warm})},
    }
    (OUT / "latency.json").write_text(json.dumps({"summary": summary, "cold": cold, "warm": warm}, indent=2))
    print(json.dumps(summary, indent=2))


main()
