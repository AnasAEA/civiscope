"""Time the analyzer the way the hosted service calls it: one fresh process per request.

Each capture is piped to ``public_web_demo.py analyze`` with the same input cap as the live
analyzer. Wall time, peak RSS of that process and the comparison profile it used are recorded,
once with the deterministic default and once with the semantic profile.

With ``--v2-gold`` the investigations of a frozen gold file that have contributions are also
reassembled into V2 the way the hosted runner does it: the V1 bundle comes from ``analyze``, then
``reassemble`` reads a manifest with every run, the previous version and its requests.

    python evaluation/semantic_pipeline/cold_runs.py --models DIR CAPTURE.json ... > cold.json
    python evaluation/semantic_pipeline/cold_runs.py --models DIR \
        --v2-gold gold.json --v2-captures DIR > cold-v2.json

Linux only: ru_maxrss is read as KiB.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1] / "public_web_demo.py"
MAX_INPUT = "24000000"  # MAX_ANALYSIS_INPUT in public_web_live.py
HOSTED_DEADLINE = 45.0  # ANALYSIS_TIMEOUT in public_web_live.py


def _run_result(path: Path) -> dict:
    stored = json.loads(path.read_bytes())
    # Older research files hold a whole bundle; the analyzer reads its run result.
    return stored.get("run_result", stored)


def v2_manifests(gold_path: Path, captures: Path, env: dict):
    """(name, manifest) for every investigation with contributions, as the hosted runner sends
    it after a citizen contribution."""
    gold = json.loads(gold_path.read_text())
    for name, case in gold["investigations"].items():
        if not case["contributions"]:
            continue
        initial = _run_result(captures / Path(case["capture"]["file"]).name)
        runs = [initial]
        for entry in case["contributions"]:
            run = _run_result(captures / "contrib" / Path(entry["file"]).name)
            # Collected without --investigation-id; the live flow passes the report's ID.
            run["request"]["investigation_id"] = initial["request"]["investigation_id"]
            runs.append(run)
        v1 = _call("analyze", json.dumps(initial).encode(), env)
        manifest = {
            "runs": runs,
            "previous_version": v1["machine_version"],
            "previous_evidence_requests": v1["evidence_requests"],
            "previous_version_record_id": v1["version_record_id"],
            "version_number": 2,
        }
        yield name, json.dumps(manifest).encode()


def _call(command: str, data: bytes, env: dict) -> dict:
    process = subprocess.run(
        [sys.executable, str(DEMO), "--max-input-bytes", MAX_INPUT, command],
        input=data,
        capture_output=True,
        env=env,
        check=True,
    )
    return json.loads(process.stdout)


def run_once(capture: Path | None, env: dict, *, command="analyze", data=None) -> dict:
    if data is None:
        data = json.dumps(_run_result(capture)).encode()
    # stderr goes to a file so a chatty child cannot block on a full pipe.
    with tempfile.TemporaryFile() as log:
        started = time.perf_counter()
        process = subprocess.Popen(
            [sys.executable, str(DEMO), "--max-input-bytes", MAX_INPUT, command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            env=env,
        )
        process.stdin.write(data)  # the analyzer reads all of stdin before writing anything
        process.stdin.close()
        output = process.stdout.read()
        # wait4 gives the rusage of this child alone (RUSAGE_CHILDREN keeps the maximum).
        _, status, usage = os.wait4(process.pid, 0)
        seconds = time.perf_counter() - started
        process.returncode = os.waitstatus_to_exitcode(status)
        log.seek(0)
        errors = log.read().decode(errors="replace")
    entry = {
        "seconds": round(seconds, 3),
        "within_hosted_deadline": seconds < HOSTED_DEADLINE,
        "peak_rss_mib": round(usage.ru_maxrss / 1024, 1),
        "exit": process.returncode,
    }
    if process.returncode:
        entry["error"] = errors[-300:]
        return entry
    bundle = json.loads(output)
    comparisons = (bundle.get("claim_comparisons") or {}).get("comparisons", [])
    entry |= {
        "comparison_profile": bundle.get("comparison_profile", {"used": "deterministic"}),
        "comparisons": len(comparisons),
        "decisions": sum(c["status"] in ("supports", "contradicts") for c in comparisons),
        "time_budget_exhausted": sum(
            e["reason"] == "time_budget_exhausted" for c in comparisons for e in c["evidence"]
        ),
        "artifacts": len(bundle["run_result"]["artifacts"]),
        "bundle_bytes": len(output),
    }
    return entry


def summarize(runs: list[dict]) -> dict:
    out = {}
    for command, profile in sorted({(run["command"], run["profile"]) for run in runs}):
        chosen = [run for run in runs if run["profile"] == profile and run["command"] == command]
        ok = [run for run in chosen if run["exit"] == 0]
        seconds = sorted(run["seconds"] for run in ok)
        fallbacks = sorted(
            {
                run["comparison_profile"].get("fallback", "")[:80]
                for run in ok
                if run["comparison_profile"].get("fallback")
            }
        )
        out[f"{command}/{profile}"] = {
            "runs": len(chosen),
            # The analyzer rejects some older research captures before any comparison runs.
            "rejected_inputs": sorted({run["capture"] for run in chosen if run["exit"] != 0}),
            "used": sorted({run["comparison_profile"]["used"] for run in ok}),
            "seconds_p50": statistics.median(seconds) if seconds else None,
            "seconds_max": seconds[-1] if seconds else None,
            "within_hosted_deadline": sum(run["within_hosted_deadline"] for run in ok),
            "peak_rss_mib_max": max((run["peak_rss_mib"] for run in chosen), default=None),
            "time_budget_exhausted": sum(run["time_budget_exhausted"] for run in ok),
            "windows_dropped_max": max(
                (run["comparison_profile"].get("pool", {}).get("windows_dropped", 0) for run in ok),
                default=None,
            ),
            "fallbacks": fallbacks,
        }
    return out


def runtime() -> dict:
    cpu = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    return {"machine": os.uname().machine, "cpu": cpu, "cpus_visible": os.cpu_count()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--verifier", default="verifier-deberta-base-fever")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument(
        "--deadline", type=float, help="SEMANTIC_DEADLINE_SECONDS for the semantic runs"
    )
    parser.add_argument("--v2-gold", type=Path)
    parser.add_argument("--v2-captures", type=Path)
    parser.add_argument("captures", type=Path, nargs="*")
    args = parser.parse_args()

    base = {k: v for k, v in os.environ.items() if not k.startswith(("SEMANTIC_", "CLAIM_"))}
    base |= {"PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1", "HF_HUB_OFFLINE": "1"}
    semantic = base | {
        "CLAIM_COMPARISON_PROFILE": "semantic",
        "SEMANTIC_MODEL_DIR": str(args.models),
        "SEMANTIC_VERIFIER": args.verifier,
    }
    if args.deadline is not None:
        semantic["SEMANTIC_DEADLINE_SECONDS"] = str(args.deadline)
    report = {
        "verifier": args.verifier,
        "hosted_deadline_seconds": HOSTED_DEADLINE,
        "semantic_deadline_seconds": args.deadline,
        "runtime": runtime(),
        "runs": [],
    }
    jobs = [(c.name, "analyze", json.dumps(_run_result(c)).encode()) for c in args.captures]
    if args.v2_gold:
        jobs += [
            (name, "reassemble", manifest)
            for name, manifest in v2_manifests(args.v2_gold, args.v2_captures, base)
        ]
    for name, command, data in jobs:
        for profile, env in (("deterministic", base), ("semantic", semantic)):
            for attempt in range(args.repeat):
                entry = run_once(None, env, command=command, data=data)
                report["runs"].append(
                    {"capture": name, "command": command, "profile": profile, "attempt": attempt}
                    | entry
                )
                print(f"{name} {command} {profile} {entry['seconds']} s", file=sys.stderr)
    report["summary"] = summarize(report["runs"])
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
