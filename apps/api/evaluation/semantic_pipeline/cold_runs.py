"""Time the analyzer the way the hosted service calls it: one fresh process per request.

Each capture is piped to ``public_web_demo.py analyze`` with the same input cap as the live
analyzer. Wall time, peak RSS of that process and the comparison profile it used are recorded,
once with the deterministic default and once with the semantic profile.

    python evaluation/semantic_pipeline/cold_runs.py --models DIR CAPTURE.json ... > cold.json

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


def run_once(capture: Path, env: dict) -> dict:
    stored = json.loads(capture.read_bytes())
    # Older research files hold a whole bundle; the analyzer reads its run result.
    data = json.dumps(stored.get("run_result", stored)).encode()
    # stderr goes to a file so a chatty child cannot block on a full pipe.
    with tempfile.TemporaryFile() as log:
        started = time.perf_counter()
        process = subprocess.Popen(
            [sys.executable, str(DEMO), "--max-input-bytes", MAX_INPUT, "analyze"],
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
        "bundle_bytes": len(output),
    }
    return entry


def summarize(runs: list[dict]) -> dict:
    out = {}
    for profile in ("deterministic", "semantic"):
        chosen = [run for run in runs if run["profile"] == profile]
        ok = [run for run in chosen if run["exit"] == 0]
        seconds = sorted(run["seconds"] for run in ok)
        out[profile] = {
            "runs": len(chosen),
            # The analyzer rejects some older research captures before any comparison runs.
            "rejected_inputs": sorted({run["capture"] for run in chosen if run["exit"] != 0}),
            "used": sorted({run["comparison_profile"]["used"] for run in ok}),
            "seconds_p50": statistics.median(seconds) if seconds else None,
            "seconds_max": seconds[-1] if seconds else None,
            "within_hosted_deadline": sum(run["within_hosted_deadline"] for run in ok),
            "peak_rss_mib_max": max((run["peak_rss_mib"] for run in chosen), default=None),
            "time_budget_exhausted": sum(run["time_budget_exhausted"] for run in ok),
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--verifier", default="verifier-deberta-base-fever")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("captures", type=Path, nargs="+")
    args = parser.parse_args()

    base = {k: v for k, v in os.environ.items() if not k.startswith(("SEMANTIC_", "CLAIM_"))}
    base |= {"PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1", "HF_HUB_OFFLINE": "1"}
    semantic = base | {
        "CLAIM_COMPARISON_PROFILE": "semantic",
        "SEMANTIC_MODEL_DIR": str(args.models),
        "SEMANTIC_VERIFIER": args.verifier,
    }
    report = {"verifier": args.verifier, "hosted_deadline_seconds": HOSTED_DEADLINE, "runs": []}
    for capture in args.captures:
        for profile, env in (("deterministic", base), ("semantic", semantic)):
            for attempt in range(args.repeat):
                entry = run_once(capture, env)
                report["runs"].append(
                    {"capture": capture.name, "profile": profile, "attempt": attempt} | entry
                )
                print(f"{capture.name} {profile} {entry['seconds']} s", file=sys.stderr)
    report["summary"] = summarize(report["runs"])
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
