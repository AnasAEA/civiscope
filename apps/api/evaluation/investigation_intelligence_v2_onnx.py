"""BGE-v2-m3 on ONNX Runtime vs PyTorch: score parity, page-order parity, latency and memory.

BGE is most of the ranking-only cost, so this swaps only that stage. The pairs are exactly what
``ClaimEvidenceAssessor`` sends to BGE for each family's own pages (claims x conservative_dom
chunks, top 20 by E5). The model is exported once to ``--workdir`` (about 2.2 GB, never
committed), plus a dynamic INT8 copy made by ONNX Runtime. Each backend and thread count is
timed in a fresh process, so the memory numbers are per configuration.

Development data only (train_9, and bench_20 with ``--upstream``); ``ville_a`` is refused.

    PYTHONPATH=. uv run --offline --with-requirements evaluation/requirements-onnx-bench.txt \
        python evaluation/investigation_intelligence_v2_onnx.py --workdir "$SCRATCH/onnx" \
        --out onnx.json
"""

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BACKENDS = ("torch_fp32", "ort_fp32", "ort_int8")
THREADS = (8, 4, 2)


def _rss_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(rss / 1024 / 1024 if platform.system() == "Darwin" else rss / 1024, 1)


def pools(upstream: str | None) -> dict[str, list[tuple[str, str, str]]]:
    """Per family: the (claim, chunk text, chunk page) pairs BGE scores, in pool order."""
    sys.path.insert(0, str(HERE))
    from investigation_intelligence_v2 import content_chunks, load_bench20, load_train9

    from civiscope_api.assessment.claims import extract_claims
    from civiscope_api.retrieval import load_sentence_transformer_backend

    e5 = load_sentence_transformer_backend(local_files_only=True)
    families = load_train9()
    if upstream:
        families += load_bench20(Path(upstream), HERE.parents[2])
    out = {}
    for fam in families:
        if "ville_a" in fam.family_id:
            raise RuntimeError(f"Refusing to access reserved holdout: {fam.family_id}")
        claims = extract_claims(fam.seed.artifact, [fam.seed.structure])
        chunks = content_chunks(fam.candidates)
        sim = (
            e5([f"query: {c.text}" for c in claims]) @ e5([f"passage: {c.text}" for c in chunks]).T
        )
        best = sim.argmax(axis=0)
        order = [int(k) for k in np.argsort(-sim.max(axis=0), kind="stable")[:20]]
        out[f"{fam.corpus}/{fam.family_id}"] = [
            (claims[best[k]].text, chunks[k].text, chunks[k].version_id) for k in order
        ]
    return out


def export(workdir: Path) -> None:
    """ONNX fp32 (external data) and a dynamic INT8 copy, from the pinned revision."""
    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    from civiscope_api.assessment.reranker import BGE_RERANKER_ID, BGE_RERANKER_REVISION

    fp32 = workdir / "bge-fp32" / "model.onnx"
    int8 = workdir / "bge-int8" / "model.onnx"
    if not fp32.exists():
        fp32.parent.mkdir(parents=True, exist_ok=True)
        tok = AutoTokenizer.from_pretrained(
            BGE_RERANKER_ID, revision=BGE_RERANKER_REVISION, local_files_only=True
        )
        model = AutoModelForSequenceClassification.from_pretrained(
            BGE_RERANKER_ID, revision=BGE_RERANKER_REVISION, local_files_only=True
        ).eval()
        sample = tok([("a claim", "a passage")] * 2, padding=True, return_tensors="pt")
        batch, seq = torch.export.Dim("batch"), torch.export.Dim("sequence", max=512)
        with torch.no_grad():
            program = torch.onnx.export(
                model,
                (),
                kwargs={
                    "input_ids": sample["input_ids"],
                    "attention_mask": sample["attention_mask"],
                },
                input_names=["input_ids", "attention_mask"],
                output_names=["logits"],
                dynamic_shapes={
                    "input_ids": {0: batch, 1: seq},
                    "attention_mask": {0: batch, 1: seq},
                },
                dynamo=True,
            )
        program.save(str(fp32), external_data=True)
        tok.save_pretrained(fp32.parent)
    if not int8.exists():
        int8.parent.mkdir(parents=True, exist_ok=True)
        quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8)
        for name in ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"):
            source = fp32.parent / name
            if source.exists():
                (int8.parent / name).write_bytes(source.read_bytes())


def scorer(backend: str, threads: int, workdir: Path):
    """The same batching as reranker.load_bge_reranker: sorted by length, 16 per batch."""
    if backend == "torch_fp32":
        import torch

        torch.set_num_threads(threads)
        from civiscope_api.assessment.reranker import load_bge_reranker

        return load_bge_reranker(quantization="fp32")
    import onnxruntime as ort
    from transformers import AutoTokenizer

    path = workdir / ("bge-fp32" if backend == "ort_fp32" else "bge-int8") / "model.onnx"
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    tok = AutoTokenizer.from_pretrained(str(workdir / "bge-fp32"))

    def score(pairs):
        order = sorted(range(len(pairs)), key=lambda i: len(pairs[i][0]) + len(pairs[i][1]))
        out = np.zeros(len(pairs), dtype=np.float32)
        for start in range(0, len(order), 16):
            idx = order[start : start + 16]
            enc = tok(
                [pairs[i] for i in idx],
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="np",
            )
            (logits,) = session.run(
                ["logits"],
                {
                    "input_ids": enc["input_ids"].astype(np.int64),
                    "attention_mask": enc["attention_mask"].astype(np.int64),
                },
            )
            out[idx] = 1 / (1 + np.exp(-logits.reshape(-1)))
        return out

    return score


def child(backend: str, threads: int, workdir: Path, pairs_file: Path) -> dict:
    families = json.loads(pairs_file.read_text())
    rss_before = _rss_mb()
    started = time.perf_counter()
    score = scorer(backend, threads, workdir)
    score([("warmup", "warmup")])
    load_s = time.perf_counter() - started
    scores, times = {}, {}
    for name, rows in families.items():
        pairs = [(claim, text) for claim, text, _ in rows]
        started = time.perf_counter()
        scores[name] = [float(x) for x in score(pairs)]
        times[name] = round(time.perf_counter() - started, 4)
    ordered = sorted(times.values())
    return {
        "backend": backend,
        "threads": threads,
        "load_and_warmup_s": round(load_s, 2),
        "rss_mb_before_model": rss_before,
        "peak_rss_mb": _rss_mb(),
        "p50_s_per_investigation": ordered[len(ordered) // 2],
        "max_s_per_investigation": ordered[-1],
        "per_family_s": times,
        "scores": scores,
    }


def page_order(rows, scores) -> list[str]:
    best: dict[str, float] = {}
    for (_, _, vid), s in zip(rows, scores, strict=True):
        best[vid] = max(best.get(vid, -1.0), s)
    return [v for v, _ in sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))]


def compare(families, reference: dict, other: dict) -> dict:
    diffs, same5, same_all, flips = [], 0, 0, 0
    for name, rows in families.items():
        a, b = np.array(reference["scores"][name]), np.array(other["scores"][name])
        diffs.append(float(np.max(np.abs(a - b))))
        oa, ob = page_order(rows, a), page_order(rows, b)
        same5 += oa[:5] == ob[:5]
        same_all += oa == ob
        # Pages on the other side of the stance relevance gate (0.5) after the swap.
        flips += int(np.sum((a >= 0.5) != (b >= 0.5)))
    return {
        "families": len(families),
        "max_abs_score_diff": round(max(diffs), 6),
        "median_max_abs_score_diff": round(float(np.median(diffs)), 6),
        "same_page_top5": same5,
        "same_page_order": same_all,
        "pairs_crossing_0.5": flips,
    }


def quality(workdir: Path, upstream: str | None) -> dict:
    """In-family ranking metrics with PyTorch fp32 vs ONNX INT8 scores (8 threads each)."""
    sys.path.insert(0, str(HERE))
    from investigation_intelligence_v2 import load_bench20, load_train9, paired, ranking_metrics

    families = load_train9() + (load_bench20(Path(upstream), HERE.parents[2]) if upstream else [])
    pairs = json.loads((workdir / "pairs.json").read_text())
    scores = {}
    for backend in ("torch_fp32", "ort_int8"):
        command = [sys.executable, __file__, "--workdir", str(workdir), "--child", backend, "8"]
        done = subprocess.run(command, capture_output=True, text=True, check=True)
        scores[backend] = json.loads(done.stdout.strip().splitlines()[-1])["scores"]
    metrics = {backend: [] for backend in scores}
    for fam in families:
        name = f"{fam.corpus}/{fam.family_id}"
        rest = sorted(d.vid for d in fam.candidates)
        for backend in scores:
            ranked = page_order(pairs[name], scores[backend][name])
            ranked += [v for v in rest if v not in ranked]
            metrics[backend].append(ranking_metrics(ranked, fam))
    out = {}
    for metric in ("ndcg5_pos", "recall5_decision", "contra_at5", "xl_at5"):
        a = [m[metric] for m in metrics["ort_int8"]]
        b = [m[metric] for m in metrics["torch_fp32"]]
        out[f"in_family {metric}: ort_int8 vs torch_fp32"] = paired(a, b)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workdir", required=True, help="scratch folder for the ONNX files")
    parser.add_argument("--out")
    parser.add_argument("--upstream", help="git archive of Salah's 2d6f2bb, adds bench_20")
    parser.add_argument("--child", nargs=2, metavar=("BACKEND", "THREADS"), help=argparse.SUPPRESS)
    parser.add_argument("--quality", action="store_true", help="ranking metrics, INT8 vs fp32")
    args = parser.parse_args()
    workdir = Path(args.workdir)
    pairs_file = workdir / "pairs.json"
    if args.quality:
        result = quality(workdir, args.upstream)
        Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
        for name, test in result.items():
            print(name, test)
        return
    if args.child:
        print(json.dumps(child(args.child[0], int(args.child[1]), workdir, pairs_file)))
        return
    workdir.mkdir(parents=True, exist_ok=True)
    if not pairs_file.exists():
        pairs_file.write_text(json.dumps(pools(args.upstream)))
    started = time.perf_counter()
    export(workdir)
    export_s = time.perf_counter() - started
    families = json.loads(pairs_file.read_text())
    runs = []
    for backend in BACKENDS:
        for threads in THREADS:
            command = [sys.executable, __file__, "--workdir", str(workdir)]
            command += ["--child", backend, str(threads)]
            done = subprocess.run(command, capture_output=True, text=True, check=False)
            if done.returncode != 0:
                raise SystemExit(f"{backend}/{threads} failed:\n{done.stderr[-4000:]}")
            run = json.loads(done.stdout.strip().splitlines()[-1])
            runs.append(run)
            print(
                f"{backend} t{threads}: p50 {run['p50_s_per_investigation']} s, max "
                f"{run['max_s_per_investigation']} s, load {run['load_and_warmup_s']} s, "
                f"rss {run['peak_rss_mb']} MB",
                flush=True,
            )
    reference = next(r for r in runs if r["backend"] == "torch_fp32" and r["threads"] == 8)
    parity = {
        f"{r['backend']}_t{r['threads']}": compare(families, reference, r)
        for r in runs
        if r is not reference
    }
    import onnxruntime
    import torch

    sizes = {
        name: round(sum(f.stat().st_size for f in (workdir / name).iterdir()) / 1024**2, 1)
        for name in ("bge-fp32", "bge-int8")
    }
    result = {
        "machine": f"{platform.system()} {platform.machine()}",
        "python": platform.python_version(),
        "torch": torch.__version__,
        "onnxruntime": onnxruntime.__version__,
        "export_and_quantize_s": round(export_s, 1),
        "model_size_mb": sizes,
        "pairs": {name: len(rows) for name, rows in families.items()},
        "parity_vs_torch_fp32_t8": parity,
        "runs": [{k: v for k, v in r.items() if k != "scores"} for r in runs],
    }
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    for name, p in parity.items():
        print(name, p)


if __name__ == "__main__":
    main()
