"""Pair-level verifier benchmark: calibrate decision thresholds, then measure held-out pairs.

Calibration: half of Climate-FEVER (split by a hash of the claim ID) and SciFact train from the
frozen A2 sample. Evaluation: the other half of Climate-FEVER, SciFact dev and the three EQUATE
splits, where the deterministic comparison abstained on all 1,384 pairs.

    python evaluation/semantic_pipeline/verifier_bench.py --models DIR --verifier NAME \\
        --scifact scifact-frozen.json --equate DIR > verifier.json
"""

import argparse
import hashlib
import json
import math
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from civiscope_api.claim_comparison.semantic.models import PairClassifier, _record  # noqa: E402
from civiscope_api.claim_comparison.semantic.pipeline import Policy, decide  # noqa: E402

CLIMATE_FEVER = ("tdiggelm/climate_fever", "refs/convert/parquet")
LABELS = ("supports", "contradicts", "insufficient")
GRID = [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.95, 0.97, 0.98, 0.99]


def bucket(key: str) -> int:
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % 2


def sampled(key: str, every: int) -> bool:
    # Independent of bucket(): uses the next bits of the same digest.
    return (int(hashlib.sha256(key.encode()).hexdigest(), 16) // 2) % every == 0


def resolve(revision: str) -> str:
    """Pin the parquet branch to the commit it points to, so the run can be repeated."""
    from huggingface_hub import HfApi

    return HfApi().dataset_info(CLIMATE_FEVER[0], revision=revision).sha


def climate_fever(revision: str, every: int):
    import pyarrow.parquet as pq
    from huggingface_hub import hf_hub_download

    path = hf_hub_download(
        CLIMATE_FEVER[0], "default/test/0000.parquet", repo_type="dataset", revision=revision
    )
    table = pq.read_table(path).to_pylist()
    mapping = {0: "supports", 1: "contradicts", 2: "insufficient"}
    for row in table:
        if not sampled(str(row["claim_id"]), every):
            continue
        for evidence in row["evidences"]:
            yield (
                bucket(str(row["claim_id"])),
                {
                    "id": f"cf:{row['claim_id']}:{evidence['evidence_id']}",
                    "claim": row["claim"],
                    "passage": evidence["evidence"],
                    "gold": mapping[evidence["evidence_label"]],
                },
            )


def equate(directory: Path):
    mapping = {"entailment": "supports", "contradiction": "contradicts", "neutral": "insufficient"}
    for path in sorted(p for p in directory.glob("*.jsonl") if not p.name.startswith(".")):
        for i, line in enumerate(path.read_text().splitlines()):
            row = json.loads(line)
            gold = row.get("gold_label")
            if gold not in mapping:
                continue
            yield {
                "id": f"{path.stem}:{i}",
                "split": path.stem,
                "claim": row["sentence2"],
                "passage": row["sentence1"],
                "gold": mapping[gold],
            }


def wilson(hits: int, total: int, z: float = 1.96) -> list[float] | None:
    """95% Wilson score interval for a proportion, which stays sensible for a dozen decisions."""
    if not total:
        return None
    p = hits / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [round(centre - half, 4), round(centre + half, 4)]


def metrics(rows, probs, policy):
    decided = correct = false_s = false_c = raw_correct = 0
    non_s = sum(r["gold"] != "supports" for r in rows)
    non_c = sum(r["gold"] != "contradicts" for r in rows)
    for row, p in zip(rows, probs, strict=True):
        raw = ("supports", "insufficient", "contradicts")[int(max(range(3), key=lambda i: p[i]))]
        raw_correct += raw == row["gold"]
        relation, _ = decide(p, row["claim"], row["claim"], row["passage"], row["passage"], policy)
        if relation in ("supports", "contradicts"):
            decided += 1
            correct += relation == row["gold"]
            false_s += relation == "supports" and row["gold"] != "supports"
            false_c += relation == "contradicts" and row["gold"] != "contradicts"
    return {
        "pairs": len(rows),
        "raw_argmax_accuracy": round(raw_correct / len(rows), 4) if rows else None,
        "decisions": decided,
        "coverage": round(decided / len(rows), 4) if rows else None,
        "selective_accuracy": round(correct / decided, 4) if decided else None,
        "selective_accuracy_wilson95": wilson(correct, decided),
        "false_supports": false_s,
        "false_support_rate": round(false_s / non_s, 4) if non_s else None,
        "false_contradictions": false_c,
        "false_contradiction_rate": round(false_c / non_c, 4) if non_c else None,
    }


def curve(rows, probs):
    """Precision and decisions per threshold, with the gates and with the margin alone."""
    out = []
    for label, column, field in (("supports", 0, "support"), ("contradicts", 2, "contradiction")):
        for threshold in GRID:
            policy = Policy(
                **{field: threshold, ("contradiction" if field == "support" else "support"): 1.01}
            )
            gated = gated_hits = plain = plain_hits = 0
            for row, p in zip(rows, probs, strict=True):
                others = max(p[i] for i in range(3) if i != column)
                if p[column] >= threshold and p[column] - others >= policy.margin:
                    plain += 1
                    plain_hits += row["gold"] == label
                relation, _ = decide(
                    p, row["claim"], row["claim"], row["passage"], row["passage"], policy
                )
                if relation == label:
                    gated += 1
                    gated_hits += row["gold"] == label
            out.append(
                {
                    "label": label,
                    "threshold": threshold,
                    "gated_decisions": gated,
                    "gated_precision": round(gated_hits / gated, 4) if gated else None,
                    "gated_precision_wilson95": wilson(gated_hits, gated),
                    "margin_only_decisions": plain,
                    "margin_only_precision": round(plain_hits / plain, 4) if plain else None,
                }
            )
    return out


def fit(rows, probs, target=0.9, minimum=10):
    """Lowest threshold per label whose calibration precision reaches the target."""
    chosen = {}
    for label, field in (("supports", "support"), ("contradicts", "contradiction")):
        chosen[field] = 1.01
        for threshold in GRID:
            policy = Policy(
                **{field: threshold, ("contradiction" if field == "support" else "support"): 1.01}
            )
            hits = total = 0
            for row, p in zip(rows, probs, strict=True):
                relation, _ = decide(
                    p, row["claim"], row["claim"], row["passage"], row["passage"], policy
                )
                if relation == label:
                    total += 1
                    hits += row["gold"] == label
            if total >= minimum and hits / total >= target:
                chosen[field] = threshold
                break
    return chosen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--verifier", required=True)
    parser.add_argument("--precision", default="fp32", choices=("int8", "fp32"))
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--scifact", type=Path, required=True)
    parser.add_argument("--equate", type=Path, required=True)
    parser.add_argument("--climate-fever-revision", default=CLIMATE_FEVER[1])
    parser.add_argument(
        "--climate-fever-every",
        type=int,
        default=4,
        help="keep one claim in N (all five evidence sentences of a kept claim are used)",
    )
    parser.add_argument("--target", type=float, default=0.9)
    parser.add_argument("--readings", type=Path, help="also write raw probabilities here")
    parser.add_argument(
        "--from-readings",
        type=Path,
        help="score probabilities saved by --readings instead of running the model, for example "
        "after a change to the gates",
    )
    args = parser.parse_args()

    saved = None
    if args.from_readings:
        saved = {
            name: {item[0]: item[1:] for item in items}
            for name, items in json.loads(args.from_readings.read_text()).items()
        }
        record = _record(args.models / args.verifier, "model.onnx", False) if args.models else None
        verifier = SimpleNamespace(record=record)
    else:
        weights = "model.int8.onnx" if args.precision == "int8" else "model.onnx"
        verifier = PairClassifier(
            _record(args.models / args.verifier, weights, False), args.threads
        )
    scifact = json.loads(args.scifact.read_text())
    calibration, evaluation = [], {"climate_fever": [], "scifact_dev": []}
    revision = resolve(args.climate_fever_revision)
    for half, row in climate_fever(revision, args.climate_fever_every):
        (calibration if half == 0 else evaluation["climate_fever"]).append(row)
    calibration.extend(scifact["train"])
    evaluation["scifact_dev"] = scifact["dev"]
    for row in equate(args.equate):
        evaluation.setdefault(f"equate_{row['split']}", []).append(row)

    def read(rows, name):
        if saved is not None:
            return [saved[name][r["id"]] for r in rows], 0.0
        started = time.perf_counter()
        probs = verifier.nli([r["passage"] for r in rows], [r["claim"] for r in rows])
        return probs.tolist(), time.perf_counter() - started

    cal_probs, cal_seconds = read(calibration, "calibration")
    readings = {"calibration": cal_probs}
    thresholds = fit(calibration, cal_probs, args.target)
    policy = Policy(support=thresholds["support"], contradiction=thresholds["contradiction"])
    report = {
        "verifier": verifier.record.short if verifier.record else args.verifier,
        "repository": verifier.record.repository if verifier.record else None,
        "scored_from_saved_readings": bool(saved),
        "precision": args.precision,
        "target_precision": args.target,
        "climate_fever": {
            "repository": CLIMATE_FEVER[0],
            "revision": revision,
            "claims_kept": f"1 in {args.climate_fever_every}",
        },
        "thresholds": thresholds,
        "calibration": metrics(calibration, cal_probs, policy)
        | {"ms_per_pair": round(1000 * cal_seconds / len(calibration), 2)},
        "calibration_curve": curve(calibration, cal_probs),
        "evaluation": {},
    }
    for name, rows in evaluation.items():
        probs, seconds = read(rows, name)
        report["evaluation"][name] = metrics(rows, probs, policy) | {
            "ms_per_pair": round(1000 * seconds / max(len(rows), 1), 2)
        }
        readings[name] = probs
        print(f"{name}: done", file=sys.stderr, flush=True)
    if args.readings:
        # Raw probabilities, so other policies can be checked later without rerunning models.
        ids = {"calibration": [r["id"] for r in calibration]} | {
            name: [r["id"] for r in rows] for name, rows in evaluation.items()
        }
        args.readings.write_text(
            json.dumps(
                {
                    name: [
                        [i, *(round(x, 5) for x in p)]
                        for i, p in zip(ids[name], probs, strict=True)
                    ]
                    for name, probs in readings.items()
                }
            )
        )
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
