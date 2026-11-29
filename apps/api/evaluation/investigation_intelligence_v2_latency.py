"""CPU latency and memory of the V2 assessor, one fresh process per configuration.

Times ``ClaimEvidenceAssessor.related`` on each train family's own pages (what one investigation
analyses), split by stage, and records the resident memory after loading. Run it alone: anything
else on the machine changes the numbers.

    PYTHONPATH=. uv run --offline --with torch --with sentence-transformers --with transformers \
        python evaluation/investigation_intelligence_v2_latency.py --out latency.json
"""

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

CONFIGS = [
    {"stance": False, "quantization": "fp32", "threads": 8, "pool_size": 20, "pairs_per_page": 2},
    {"stance": False, "quantization": "fp32", "threads": 2, "pool_size": 20, "pairs_per_page": 2},
    {"stance": True, "quantization": "fp32", "threads": 8, "pool_size": 20, "pairs_per_page": 2},
    {"stance": True, "quantization": "fp32", "threads": 2, "pool_size": 20, "pairs_per_page": 2},
    {"stance": True, "quantization": "int8", "threads": 8, "pool_size": 20, "pairs_per_page": 2},
    {"stance": True, "quantization": "int8", "threads": 2, "pool_size": 20, "pairs_per_page": 2},
    {"stance": True, "quantization": "fp32", "threads": 2, "pool_size": 10, "pairs_per_page": 1},
]


def _rss_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / 1024 / 1024 if platform.system() == "Darwin" else rss / 1024, 1)


def child(config: dict) -> dict:
    import torch

    torch.set_num_threads(config["threads"])
    sys.path.insert(0, str(HERE))
    from conservative_retrieval_validation import _load_train_families

    from civiscope_api.assessment import assessor as mod
    from civiscope_api.retrieval import BM25Baseline

    families, _ = _load_train_families()
    rss_before = _rss_mb()
    t0 = time.perf_counter()
    from civiscope_api.assessment.reranker import load_bge_reranker
    from civiscope_api.assessment.stance import load_nli_batch
    from civiscope_api.retrieval import load_sentence_transformer_backend

    e5 = load_sentence_transformer_backend(local_files_only=True)
    bge = load_bge_reranker(quantization=config["quantization"])
    nli = load_nli_batch() if config["stance"] else None
    load_s = time.perf_counter() - t0
    stage: dict[str, float] = {"e5": 0.0, "bge": 0.0, "nli": 0.0}
    counts: dict[str, int] = {"e5": 0, "bge": 0, "nli": 0}

    def timed(name, fn):
        def wrapper(items):
            t = time.perf_counter()
            out = fn(items)
            stage[name] += time.perf_counter() - t
            counts[name] += len(items)
            return out

        return wrapper

    timed_models = (timed("e5", e5), timed("bge", bge), nli and timed("nli", nli))
    mod._models = lambda quantization, device, with_nli: timed_models  # noqa: SLF001

    # S9, the stance design proposed in the report.
    options = mod.StanceOptions(
        pairs_per_page=config["pairs_per_page"],
        relevance_gate=0.5,
        relevance_gate_scope="support",
        gate_contradictions=True,
    )
    assessor = mod.ClaimEvidenceAssessor(
        options=options,
        quantization=config["quantization"],
        pool_size=config["pool_size"],
        stance="research" if config["stance"] else "off",
    )
    t = time.perf_counter()
    assessor.prepare()
    warmup_s = time.perf_counter() - t
    rows = []
    for fam in families:
        if "ville_a" in fam.family_id:
            raise RuntimeError("Refusing to access reserved holdout")
        arts = [d.artifact for d in fam.docs]
        structs = [d.structure for d in fam.docs]
        for key in stage:
            stage[key], counts[key] = 0.0, 0
        t = time.perf_counter()
        BM25Baseline().related(arts, seed_version_id=fam.seed.artifact.version_id)
        bm25_ms = (time.perf_counter() - t) * 1000
        t = time.perf_counter()
        rels = assessor.related(arts, passage_structure=structs)
        total = time.perf_counter() - t
        rows.append(
            {
                "family_id": fam.family_id,
                "pages": len(arts),
                "relationships": len(rels),
                "total_s": round(total, 3),
                "bm25_baseline_ms": round(bm25_ms, 2),
                **{f"{k}_s": round(v, 3) for k, v in stage.items()},
                **{f"{k}_items": n for k, n in counts.items()},
            }
        )
    totals = sorted(r["total_s"] for r in rows)
    return {
        "config": config,
        "load_s": round(load_s, 2),
        "warmup_s": round(warmup_s, 2),
        "rss_mb_before_models": rss_before,
        "peak_rss_mb": _rss_mb(),
        "p50_s": totals[len(totals) // 2],
        "max_s": totals[-1],
        "over_10s": sum(1 for x in totals if x > 10.0),
        "per_family": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out")
    parser.add_argument("--child")
    args = parser.parse_args()
    if args.child:
        print(json.dumps(child(json.loads(args.child))))
        return
    results = []
    for config in CONFIGS:
        out = subprocess.run(
            [sys.executable, __file__, "--child", json.dumps(config)],
            capture_output=True,
            text=True,
            check=True,
        )
        result = json.loads(out.stdout.strip().splitlines()[-1])
        results.append(result)
        print(
            config,
            f"load {result['load_s']} s, p50 {result['p50_s']} s, max {result['max_s']} s, "
            f"rss {result['peak_rss_mb']} MB",
            flush=True,
        )
    import torch

    Path(args.out).write_text(
        json.dumps(
            {
                "machine": f"{platform.system()} {platform.machine()}",
                "python": platform.python_version(),
                "torch": torch.__version__,
                "analysis_timeout_s": 10.0,
                "results": results,
            },
            indent=1,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
