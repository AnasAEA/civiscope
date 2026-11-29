"""Full worker pipeline per retrieval mode: latency, memory, timeouts and output parity.

Same path as ``worker.run_once`` minus the database: fixture collection of each train family, the
spawned ``AnalysisProcess`` (``prepare`` under ``PREPARE_TIMEOUT_SECONDS``, ``investigate`` under
the analysis budget), then the fallback version on a timeout, assembly and evidence requests.
After a timeout the worker kills the child, so the next job starts a new one and loads the models
again; that re-prepare is timed too. Each mode runs in its own process, so memory is per mode.

Development data only (the nine train families); ``ville_a`` is refused.

    PYTHONPATH=. uv run --offline --with torch --with sentence-transformers --with transformers \
        python evaluation/investigation_intelligence_v2_pipeline.py --out pipeline.json \
        --environment-note "linux/amd64 docker --cpus=2 --memory=4g"

``--reference`` compares relationships and requests with another run of this script (another
platform, CPU count or library build) and reports any difference.
"""

import argparse
import asyncio
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODES = {"bm25": "none", "claims": "conservative_dom"}  # production default, then the candidate


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def host() -> dict:
    info = {
        "platform": f"{platform.system()} {platform.machine()}",
        "python": platform.python_version(),
        "os_cpu_count": os.cpu_count(),
        "cgroup_cpu_max": _read("/sys/fs/cgroup/cpu.max"),
        "cgroup_memory_max": _read("/sys/fs/cgroup/memory.max"),
        "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
    }
    if hasattr(os, "sched_getaffinity"):
        info["usable_cpus"] = len(os.sched_getaffinity(0))
    try:
        import torch

        # The worker never sets this: in a CPU-limited container it is the host's count.
        info["torch"] = torch.__version__
        info["torch_threads_default"] = torch.get_num_threads()
    except ImportError:
        pass
    return info


def rss_mb(pid: int) -> dict:
    """Peak (Linux VmHWM) or current (elsewhere) resident memory of the analysis child."""
    status = _read(f"/proc/{pid}/status")
    if status:
        fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
        return {
            "peak_mb": round(int(fields["VmHWM"].split()[0]) / 1024, 1),
            "current_mb": round(int(fields["VmRSS"].split()[0]) / 1024, 1),
        }
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True)
    current = round(int(out.stdout.strip() or 0) / 1024, 1)
    return {"peak_mb": None, "current_mb": current}


async def run_mode(mode: str, timeout: float) -> dict:
    from investigation_intelligence_v2_e2e import families

    from civiscope_api.checkpoint_corpus import (
        DATA_DIR,
        FixtureFamily,
        acquisition_request,
        collect_corpus,
        load_corpus,
    )
    from civiscope_api.gaps import Publication, derive_requests
    from civiscope_api.investigation.isolation import (
        AnalysisFailed,
        AnalysisProcess,
        AnalysisTimeout,
    )
    from civiscope_api.investigation.retrieval import provider_for_mode, with_anchor
    from civiscope_api.worker import (
        PREPARE_TIMEOUT_SECONDS,
        RETRIEVAL_PROCESS_LIMITATION,
        RETRIEVAL_TIMEOUT_LIMITATION,
        _fallback_investigation,
    )

    provider = provider_for_mode(mode, passage_filter=MODES[mode])
    analysis = AnalysisProcess()
    out = {"mode": mode, "passage_filter": MODES[mode], "methods": [], "families": {}}
    memory = []

    async def prepare() -> float:
        started = time.perf_counter()
        await analysis.prepare(provider, timeout=PREPARE_TIMEOUT_SECONDS)
        memory.append(rss_mb(analysis.process.pid))
        return round(time.perf_counter() - started, 3)

    try:
        out["prepare_s"] = await prepare()
        for family_id in families():
            if "ville_a" in family_id:
                raise RuntimeError(f"Refusing to access reserved holdout: {family_id}")
            family = FixtureFamily(DATA_DIR / family_id, DATA_DIR / f"dataset_{family_id}.json")
            manifest = json.loads(family.manifest.read_text())
            roles = {
                d["fictional_source_url"]: d["intended_evidence_role"]
                for d in manifest["documents"]
            }
            started = time.perf_counter()
            seed_url = load_corpus(family).seed_urls[0]
            request = acquisition_request(
                "job-v2", "0b5e7a3c-41a1-4e41-9e41-b00eb1e00041", seed_url, family
            )
            run = await collect_corpus(request, "test", family=family)
            collect_s = time.perf_counter() - started
            role = {a.version_id: roles.get(a.source_url, "?") for a in run.artifacts}
            seed = next(v for v, r in role.items() if r == "seed")
            row = {"pages": len(run.artifacts), "collect_s": round(collect_s, 3)}
            started = time.perf_counter()
            try:
                version = await analysis.investigate(
                    run, with_anchor(provider, seed), timeout=timeout
                )
                row["outcome"] = "ok"
                memory.append(rss_mb(analysis.process.pid))
            except (AnalysisTimeout, AnalysisFailed) as error:
                # What the worker publishes, then the cost the next job pays for a new child.
                row["outcome"] = "timeout" if isinstance(error, AnalysisTimeout) else "failed"
                reason = (
                    RETRIEVAL_TIMEOUT_LIMITATION
                    if isinstance(error, AnalysisTimeout)
                    else RETRIEVAL_PROCESS_LIMITATION
                )
                version = _fallback_investigation(run, provider, reason, None)
                # The published fallback must say why and carry observed relationships only.
                row["fallback_says_why"] = reason in version.analysis_limitations
                row["fallback_inferred"] = sum(
                    r.basis == "machine_inferred" for r in version.relationships
                )
            row["analysis_s"] = round(time.perf_counter() - started, 3)
            if row["outcome"] != "ok":
                row["reprepare_s"] = await prepare()
            requests = derive_requests(Publication(version=version, run=run, included_runs=(run,)))
            inferred = sorted(
                (r for r in version.relationships if r.basis == "machine_inferred"),
                key=lambda r: (-r.score, r.target_version_id),
            )
            out["methods"] = sorted(
                set(out["methods"]) | {f"{m.name} {m.version}" for m in version.methods}
            )
            row["relationships"] = [
                {
                    "target": r.target_version_id,
                    "role": role.get(r.target_version_id, "?"),
                    "type": r.relationship_type.value,
                    "score": round(float(r.score), 4),
                }
                for r in inferred
            ]
            row["requests"] = sorted(
                [q.kind.value, sorted(ref.artifact_version_id for ref in q.references)]
                for q in requests.requests
            )
            out["families"][family_id] = row
    finally:
        if analysis.process is not None:
            memory.append(rss_mb(analysis.process.pid))
        analysis.stop()
    peaks = [m["peak_mb"] for m in memory if m["peak_mb"] is not None]
    out["child_rss_peak_mb"] = max(peaks) if peaks else None
    out["child_rss_max_sampled_mb"] = max(m["current_mb"] for m in memory)
    times = sorted(r["analysis_s"] for r in out["families"].values())
    out["analysis_p50_s"] = times[len(times) // 2]
    out["analysis_max_s"] = times[-1]
    out["timeouts"] = sum(r["outcome"] == "timeout" for r in out["families"].values())
    out["failures"] = sum(r["outcome"] == "failed" for r in out["families"].values())
    return out


def parity(result: dict, reference: dict) -> dict:
    """Differences against another run: order, types, scores and requests per family."""
    report = {}
    for mode, current in result["modes"].items():
        other = reference["modes"].get(mode)
        if other is None:
            continue
        rows = {}
        for family_id, row in current["families"].items():
            ref = other["families"].get(family_id)
            if ref is None or row["outcome"] != "ok" or ref["outcome"] != "ok":
                rows[family_id] = {"comparable": False}
                continue
            a = [(r["target"], r["type"]) for r in row["relationships"]]
            b = [(r["target"], r["type"]) for r in ref["relationships"]]
            scores = {r["target"]: r["score"] for r in ref["relationships"]}
            diffs = [
                abs(r["score"] - scores[r["target"]])
                for r in row["relationships"]
                if r["target"] in scores
            ]
            rows[family_id] = {
                "comparable": True,
                "same_order_and_types": a == b,
                "same_top5": a[:5] == b[:5],
                "max_score_diff": round(max(diffs), 6) if diffs else 0.0,
                "same_requests": row["requests"] == ref["requests"],
            }
        comparable = [r for r in rows.values() if r["comparable"]]
        report[mode] = {
            "families_compared": len(comparable),
            "same_order_and_types": sum(r["same_order_and_types"] for r in comparable),
            "same_requests": sum(r["same_requests"] for r in comparable),
            "max_score_diff": max((r["max_score_diff"] for r in comparable), default=None),
            "per_family": rows,
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out")
    parser.add_argument("--modes", default="bm25,claims")
    parser.add_argument(
        "--timeout", type=float, default=None, help="analysis budget (default: the worker's)"
    )
    parser.add_argument("--environment-note", default="")
    parser.add_argument("--reference", help="another run of this script to compare with")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    args = parser.parse_args()
    sys.path.insert(0, str(HERE))
    if args.timeout is None:
        from civiscope_api.worker import ANALYSIS_TIMEOUT_SECONDS

        args.timeout = ANALYSIS_TIMEOUT_SECONDS
    if args.child:
        print(json.dumps(asyncio.run(run_mode(args.child, args.timeout))))
        return
    result = {
        "environment_note": args.environment_note,
        "host": host(),
        "analysis_timeout_s": args.timeout,
        "modes": {},
    }
    for mode in args.modes.split(","):
        if mode not in MODES:
            raise SystemExit(f"unknown mode {mode!r}; expected one of {sorted(MODES)}")
        command = [sys.executable, __file__, "--child", mode, "--timeout", str(args.timeout)]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise SystemExit(f"{mode} failed:\n{done.stderr[-4000:]}")
        mode_result = json.loads(done.stdout.strip().splitlines()[-1])
        result["modes"][mode] = mode_result
        print(
            f"{mode}: prepare {mode_result['prepare_s']} s, analysis p50 "
            f"{mode_result['analysis_p50_s']} s, max {mode_result['analysis_max_s']} s, "
            f"timeouts {mode_result['timeouts']}/9, child RSS peak "
            f"{mode_result['child_rss_peak_mb']} MB, "
            f"sampled {mode_result['child_rss_max_sampled_mb']} MB",
            flush=True,
        )
    if args.reference:
        result["parity"] = parity(result, json.loads(Path(args.reference).read_text()))
        for mode, p in result["parity"].items():
            print(f"parity {mode}: {p['same_order_and_types']}/{p['families_compared']} same order")
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
