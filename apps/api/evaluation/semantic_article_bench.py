"""Calibrate and measure the opt-in semantic article analyzer on saved captures."""

import argparse
import hashlib
import json
import platform
import resource
import sys
from dataclasses import asdict
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

from civiscope_api.claim_comparison.semantic_article import (
    METHOD,
    NLI_CHECKPOINTS,
    ArticleModels,
    analyze_article,
    decide,
    extract_atoms,
    seed_artifact,
)
from civiscope_api.claim_comparison.semantic_scope import Calibration
from civiscope_api.contracts import InvestigationRunResult

_MAX_CAPTURE_BYTES = 8_000_000
_THRESHOLDS = (0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.93, 0.95, 0.97, 0.99)


def load_capture(path: Path) -> InvestigationRunResult:
    with path.open("rb") as source:
        payload = source.read(_MAX_CAPTURE_BYTES + 1)
    if len(payload) > _MAX_CAPTURE_BYTES:
        raise ValueError(f"capture exceeds the input limit: {path.name}")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError(f"expected an object: {path.name}")
    return InvestigationRunResult.model_validate(data.get("run_result", data))


def archive_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metrics(rows: list[tuple[str, str, bool]]) -> dict:
    decisions = [row for row in rows if row[1] in ("supports", "contradicts")]
    correct = sum(gold == result and grounded for gold, result, grounded in decisions)
    return {
        "cases": len(rows),
        "decisions": len(decisions),
        "correct_decisions": correct,
        "coverage": len(decisions) / len(rows) if rows else None,
        "selective_accuracy": correct / len(decisions) if decisions else None,
        "false_supports": sum(
            result == "supports" and gold != "supports" for gold, result, _ in rows
        ),
        "false_contradictions": sum(
            result == "contradicts" and gold != "contradicts" for gold, result, _ in rows
        ),
        "wrong_citation": sum(
            result == gold and not grounded for gold, result, grounded in decisions
        ),
        "non_support_cases": sum(gold != "supports" for gold, _, _ in rows),
        "abstained_decisive_gold": sum(
            result not in ("supports", "contradicts") and gold in ("supports", "contradicts")
            for gold, result, _ in rows
        ),
    }


def point(observations, policy):
    rows = [
        (row["gold"], decide(score, row["claim"], row["passage"], policy), True)
        for row, score in observations
    ]
    return metrics(rows)


def calibrate(data, models):
    samples = {}
    for split in ("train", "dev"):
        started = perf_counter()
        rows = data[split]
        scores = models.score([(row["passage"], row["claim"]) for row in rows])
        samples[split] = list(zip(rows, scores, strict=True))
        print(f"Scored {split} in {perf_counter() - started:.2f} s", file=sys.stderr, flush=True)
    selected = {}
    for label, field in (("supports", "support"), ("contradicts", "contradiction")):
        selected[field] = 1.0
        for threshold in _THRESHOLDS:
            policy = Calibration(**{field: threshold})
            labeled = [
                row["gold"]
                for row, score in samples["train"]
                if decide(score, row["claim"], row["passage"], policy) == label
            ]
            if len(labeled) >= 5 and labeled.count(label) / len(labeled) >= 0.90:
                selected[field] = threshold
                break
    policy = Calibration(**selected)
    return policy, {
        "thresholds": selected,
        "selection_rule": "at least five train decisions and empirical precision >= 0.90 per label",
        "train": point(samples["train"], policy),
        "dev": point(samples["dev"], policy),
        "dev_raw_argmax": metrics(
            [
                (row["gold"], score.label if score else "insufficient", True)
                for row, score in samples["dev"]
            ]
        ),
        "dev_frontier": [
            {"threshold": threshold, **point(samples["dev"], Calibration(threshold, threshold))}
            for threshold in _THRESHOLDS
        ],
    }


def anchor(span):
    return [span.artifact_version_id, span.start, span.end]


def contains(span, gold):
    artifact_id, start, end = gold
    return span.artifact_version_id == artifact_id and span.start <= start and span.end >= end


def dossier(result, run):
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    for comparison in result:
        claim = comparison.claim.span
        assert claim is not None and artifacts[claim.artifact_version_id].supports(claim)
        assert all(
            artifacts[item.span.artifact_version_id].supports(item.span)
            for item in comparison.evidence
        )
    return [item.model_dump(mode="json") for item in result]


def benchmark(paths, models, calibration, repeats, gold):
    output = []
    labels = []
    supported = []
    for path in paths:
        run = load_capture(path)
        capture_hash = archive_hash(path)
        start = perf_counter()
        comparisons, rankings, pairs = analyze_article(run, models, calibration)
        elapsed = [perf_counter() - start]
        for _ in range(repeats - 1):
            start = perf_counter()
            analyze_article(run, models, calibration)
            elapsed.append(perf_counter() - start)
        case = gold.get(path.stem)
        if case is not None:
            if capture_hash != case["sha256"]:
                raise ValueError(f"capture changed: {path.name}")
            key = {tuple(anchor(result.claim.span)): result for result in comparisons}
            if set(key) != {tuple(label["claim"]) for label in case["labels"]}:
                raise ValueError(f"frozen extraction changed: {path.name}")
            for label in case["labels"]:
                result = key[tuple(label["claim"])]
                gold_spans = label["evidence"]
                did_cite = any(
                    item.relationship == result.status and contains(item.span, expected)
                    for item in result.evidence
                    for expected in gold_spans
                )
                labels.append((label["status"], result.status, did_cite))
                if gold_spans:
                    supported.append(
                        {
                            method: any(contains(span, ref) for span in ranks for ref in gold_spans)
                            for method, ranks in rankings[result.claim.claim_id].items()
                        }
                    )
        output.append(
            {
                "capture": path.stem,
                "sha256": capture_hash,
                "seconds": [round(x, 4) for x in elapsed],
                "artifacts": len(run.artifacts),
                "run_id": run.run_id,
                "seed_url": run.request.seed_url,
                "artifact_urls": {
                    artifact.version_id: artifact.source_url for artifact in run.artifacts
                },
                "nli_pairs": pairs,
                "comparisons": dossier(comparisons, run),
            }
        )
        print(
            f"{path.stem}: {len(comparisons)} claims, {pairs} model pairs, {elapsed[0]:.2f} s",
            file=sys.stderr,
            flush=True,
        )
    all_times = [x for item in output for x in item["seconds"]]
    evidence_cases = len(supported)
    return {
        "dossiers": output,
        "warm_latency_seconds": {
            "p50": median(all_times),
            "p95": quantiles(all_times, n=20, method="inclusive")[-1]
            if len(all_times) > 1
            else all_times[0],
            "max": max(all_times),
        },
        "claim_metrics": metrics(labels),
        "retrieval_at_four": {
            "evidence_cases": evidence_cases,
            **{
                method: sum(row.get(method, False) for row in supported)
                for method in ("bm25", "e5", "hybrid")
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+", type=Path)
    parser.add_argument(
        "--extract-only", action="store_true", help="list claim anchors before labeling"
    )
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--nli", choices=tuple(NLI_CHECKPOINTS), default="mdeberta")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--calibration", type=Path, help="frozen train and dev pairs")
    parser.add_argument("--thresholds", type=Path, help="previously fitted threshold object")
    parser.add_argument(
        "--gold", type=Path, help="frozen label and evidence anchors for each capture"
    )
    args = parser.parse_args()
    if args.extract_only:
        import spacy

        dependency_parser = spacy.load("en_core_web_sm", disable=["ner", "lemmatizer"])
        anchors = {}
        for path in args.captures:
            run = load_capture(path)
            seed = seed_artifact(run)
            atoms = extract_atoms(run, seed, dependency_parser) if seed else ()
            anchors[path.stem] = {
                "sha256": archive_hash(path),
                "claims": [{"anchor": anchor(atom.span), "quote": atom.text} for atom in atoms],
            }
        print(json.dumps(anchors, ensure_ascii=False, indent=2))
        return
    if bool(args.calibration) == bool(args.thresholds) or args.repeat < 1:
        parser.error("supply one calibration or threshold file and a positive repeat count")
    start = perf_counter()
    models = ArticleModels(args.threads, args.nli)
    load_seconds = perf_counter() - start
    start = perf_counter()
    models.embed(["query: warmup", "passage: warmup"])
    models.score([("The event took place on Thursday.", "The event took place on Thursday.")])
    warmup_seconds = perf_counter() - start
    if args.calibration:
        thresholds, quality = calibrate(json.loads(args.calibration.read_bytes()), models)
    else:
        fitted = json.loads(args.thresholds.read_bytes())
        if fitted["verifier"] != {"name": models.nli_id, "revision": models.nli_revision}:
            parser.error("calibration belongs to a different verifier checkpoint")
        thresholds = Calibration(**fitted["thresholds"])
        quality = None
    gold = json.loads(args.gold.read_bytes()) if args.gold else {}
    result = benchmark(args.captures, models, thresholds, args.repeat, gold)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result.update(
        {
            "method": METHOD,
            "verifier": {"name": models.nli_id, "revision": models.nli_revision},
            "host": {
                "system": platform.system(),
                "architecture": platform.machine(),
                "threads": args.threads,
            },
            "peak_rss_mib": rss / (2**20 if sys.platform == "darwin" else 1024),
            "model_weight_bytes": models.weight_bytes(),
            "cold_model_load_seconds": load_seconds,
            "first_warmup_seconds": warmup_seconds,
            "thresholds": asdict(thresholds),
            "calibration": quality,
        }
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
