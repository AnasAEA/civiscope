"""Benchmark the semantic comparison profile against the deterministic comparison.

Reads frozen captures and gold, publishes each investigation through the demo publication path
(contributions go through V1 to V2 reassembly), runs both comparisons on the published artifacts
and scores claim extraction, evidence retrieval and verification separately.

    python evaluation/semantic_pipeline/bench.py --models DIR --verifier NAME \\
        --gold gold.json --captures DIR [--a2-gold FILE --a2-captures DIR] > result.json
"""

import argparse
import hashlib
import json
import resource
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from civiscope_api.claim_comparison import _summary  # noqa: E402
from civiscope_api.claim_comparison.projection import compare_requests  # noqa: E402
from civiscope_api.claim_comparison.semantic import request_claims  # noqa: E402
from civiscope_api.claim_comparison.semantic.independence import Speakers  # noqa: E402
from civiscope_api.claim_comparison.semantic.models import load_models  # noqa: E402
from civiscope_api.claim_comparison.semantic.pipeline import (  # noqa: E402
    Policy,
    SemanticComparator,
    decide,
)
from civiscope_api.contracts import InvestigationRunResult  # noqa: E402
from civiscope_api.gaps.demo_reassembly import (  # noqa: E402
    DemoContribution,
    publish_initial_version,
    reassemble_version,
)

DECISIVE = ("supports", "contradicts")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_run(path: Path) -> InvestigationRunResult:
    data = json.loads(path.read_bytes())
    return InvestigationRunResult.model_validate(data.get("run_result", data))


def overlaps(a, b) -> bool:
    return a[0] == b[0] and a[1] < b[2] and b[1] < a[2]


def cases(args):
    """Yield (name, domain, publication, gold claims, default label)."""
    if args.gold:
        gold = json.loads(args.gold.read_text())
        for name, case in gold["investigations"].items():
            path = args.captures / Path(case["capture"]["file"]).name
            if sha(path) != case["capture"]["sha256"]:
                raise SystemExit(f"{name}: capture checksum differs from the frozen gold")
            initial = load_run(path)
            contributions = []
            for entry in case["contributions"]:
                cpath = args.captures / "contrib" / Path(entry["file"]).name
                if sha(cpath) != entry["sha256"]:
                    raise SystemExit(f"{name}: contribution checksum differs")
                run = load_run(cpath)
                # These captures were collected without --investigation-id. The live flow passes
                # the report's ID when it collects a contribution, so bind it the same way.
                request = run.request.model_copy(
                    update={"investigation_id": initial.request.investigation_id}
                )
                contributions.append(
                    DemoContribution(run=run.model_copy(update={"request": request}))
                )
            publication = (
                reassemble_version(initial, tuple(contributions))
                if contributions
                else publish_initial_version(initial)
            )
            by_url = {a.source_url: a for a in publication.run.artifacts}
            seed = next(a for a in publication.run.artifacts if a.source_url == case["seed_url"])
            claims = [
                {
                    "span": (seed.version_id, c["start"], c["end"]),
                    "label": c["label"],
                    "evidence": [
                        (by_url[e["source_url"]].version_id, e["start"], e["end"])
                        for e in c["evidence"]
                    ],
                }
                for c in case["claims"]
            ]
            source = gold.get("protocol", "a4-public-investigations-1")
            yield name, case["domain"], publication, claims, case["default_label"], source
    if args.a2_gold:
        gold = json.loads(args.a2_gold.read_text())
        for name, case in gold.items():
            path = args.a2_captures / f"{name}.json"
            if sha(path) != case["sha256"]:
                raise SystemExit(f"{name}: A2 capture checksum differs")
            publication = publish_initial_version(load_run(path))
            claims = [
                {
                    "span": tuple(label["claim"]),
                    "label": label["status"],
                    "evidence": [tuple(e) for e in label["evidence"]],
                }
                for label in case["labels"]
            ]
            yield name, "a2-public", publication, claims, None, "a2-2026-12-02"


def match(span, gold_claims):
    best, best_share = None, 0.0
    for claim in gold_claims:
        g = claim["span"]
        if not overlaps(span, g):
            continue
        shared = min(span[2], g[2]) - max(span[1], g[1])
        share = shared / min(span[2] - span[1], g[2] - g[1])
        if share > best_share:
            best, best_share = claim, share
    return best if best_share >= 0.5 else None


def score(comparisons, gold_claims, default_label):
    rows = []
    for comparison in comparisons:
        span = comparison.claim.span
        key = (span.artifact_version_id, span.start, span.end)
        gold = match(key, gold_claims)
        label = gold["label"] if gold else default_label
        cited = [
            (e.span.artifact_version_id, e.span.start, e.span.end)
            for e in comparison.evidence
            if e.relationship == comparison.status
        ]
        grounded = bool(gold) and any(overlaps(c, g) for c in cited for g in gold["evidence"])
        rows.append(
            {
                "claim": key,
                "request_id": comparison.claim.request_id,
                "text": comparison.claim.text[:160],
                "gold": label,
                "status": comparison.status,
                "reason": comparison.reason,
                "grounded": grounded,
            }
        )
    return rows


def summarize(rows, gold_claims):
    labeled = [r for r in rows if r["gold"] in ("supports", "contradicts", "insufficient")]
    decisions = [r for r in labeled if r["status"] in DECISIVE]
    correct = [r for r in decisions if r["status"] == r["gold"] and r["grounded"]]
    decisive_gold = [c for c in gold_claims if c["label"] in DECISIVE]
    extracted = {tuple(r["claim"]) for r in rows}
    found = [c for c in decisive_gold if any(match(e, [c]) for e in extracted)]
    return {
        "claims_output": len(rows),
        "claims_labeled": len(labeled),
        "claims_unlabeled": len(rows) - len(labeled),
        "decisive_gold": len(decisive_gold),
        "decisive_gold_extracted": len(found),
        "decisions": len(decisions),
        "correct_grounded": len(correct),
        "correct_label_only": sum(r["status"] == r["gold"] for r in decisions),
        "false_supports": sum(
            r["status"] == "supports" and r["gold"] != "supports" for r in decisions
        ),
        "false_contradictions": sum(
            r["status"] == "contradicts" and r["gold"] != "contradicts" for r in decisions
        ),
        "non_support_labeled": sum(r["gold"] != "supports" for r in labeled),
        "non_contradiction_labeled": sum(r["gold"] != "contradicts" for r in labeled),
        "decisions_on_ambiguous_or_unlabeled": [
            {k: r[k] for k in ("text", "gold", "status", "reason")}
            for r in rows
            if r["status"] in DECISIVE and r not in labeled
        ],
    }


def retrieval(traces, comparisons, gold_claims):
    out = []
    for trace, comparison in zip(traces, comparisons, strict=True):
        span = comparison.claim.span
        gold = match((span.artifact_version_id, span.start, span.end), gold_claims)
        if not gold or gold["label"] not in DECISIVE or not gold["evidence"]:
            continue
        entry = {"label": gold["label"]}
        for stage in ("bm25", "dense", "fused", "reranked"):
            ranks = getattr(trace, stage)
            hit = next(
                (i for i, w in enumerate(ranks) if any(overlaps(w, g) for g in gold["evidence"])),
                None,
            )
            entry[stage] = None if hit is None else hit + 1
        out.append(entry)
    return out


def sweep(all_traces, all_rows, grid):
    """Selective accuracy and coverage for other thresholds, from recorded verifier readings."""
    curve = []
    for support, contradiction in grid:
        policy = Policy(support=support, contradiction=contradiction)
        decisions = correct = false_s = false_c = total = 0
        for traces, rows in zip(all_traces, all_rows, strict=True):
            for trace, row in zip(traces, rows, strict=True):
                if row["gold"] not in ("supports", "contradicts", "insufficient"):
                    continue
                total += 1
                relationships = list(trace.fixed)
                for r in trace.readings:
                    rel, _ = decide(
                        [r["entailment"], r["neutral"], r["contradiction"]],
                        r["claim"],
                        r["hypothesis"],
                        r["premise"],
                        r["passage"],
                        policy,
                        Speakers.from_json(trace.speakers),
                    )
                    relationships.append(rel)

                class E:  # minimal stand-in for _summary
                    def __init__(self, rel):
                        self.relationship, self.reason = rel, ""

                status, _ = _summary([E(x) for x in relationships])
                if status in DECISIVE:
                    decisions += 1
                    correct += status == row["gold"]
                    false_s += status == "supports" and row["gold"] != "supports"
                    false_c += status == "contradicts" and row["gold"] != "contradicts"
        curve.append(
            {
                "support": support,
                "contradiction": contradiction,
                "coverage": round(decisions / total, 4) if total else 0,
                "selective_accuracy_label_only": round(correct / decisions, 4)
                if decisions
                else None,
                "decisions": decisions,
                "false_supports": false_s,
                "false_contradictions": false_c,
            }
        )
    return curve


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--verifier", required=True)
    parser.add_argument("--reranker", default="reranker-minilm-l6")
    parser.add_argument("--encoder", default="encoder-e5-small")
    parser.add_argument("--verifier-precision", default="fp32", choices=("int8", "fp32"))
    parser.add_argument("--retrieval-precision", default="int8", choices=("int8", "fp32"))
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--support", type=float, default=Policy().support)
    parser.add_argument("--contradiction", type=float, default=Policy().contradiction)
    parser.add_argument("--gold", type=Path)
    parser.add_argument("--captures", type=Path)
    parser.add_argument("--a2-gold", type=Path)
    parser.add_argument("--a2-captures", type=Path)
    args = parser.parse_args()

    started = time.perf_counter()
    models = load_models(
        args.models,
        verifier=args.verifier,
        reranker=args.reranker or None,
        encoder=args.encoder or None,
        verifier_precision=args.verifier_precision,
        retrieval_precision=args.retrieval_precision,
        threads=args.threads,
    )
    load_seconds = time.perf_counter() - started
    comparator = SemanticComparator(
        models, Policy(support=args.support, contradiction=args.contradiction)
    )
    report = {
        "method_version": comparator.method.version,
        "bundle_fingerprint": models.fingerprint,
        "models": [
            {
                "name": r.name,
                "repository": r.repository,
                "revision": r.revision,
                "weights": r.weights,
            }
            for r in models.records
        ],
        "precision": {"verifier": args.verifier_precision, "retrieval": args.retrieval_precision},
        "threads": args.threads,
        "policy": {"support": args.support, "contradiction": args.contradiction},
        "load_seconds": round(load_seconds, 3),
        "investigations": [],
    }
    all_traces, all_rows, first_call = [], [], None
    for name, domain, publication, gold_claims, default_label, source in cases(args):
        version = publication.machine_version
        artifacts = {a.version_id: a for a in publication.run.artifacts}
        published = {ref.version_id: artifacts[ref.version_id] for ref in version.artifacts}
        requests = publication.evidence_requests.model_dump(mode="json")
        baseline = compare_requests(
            requests,
            version_record_id=publication.version_record_id,
            machine_version_id=version.machine_version_id,
            artifacts=published,
        )
        timings = []
        for _ in range(args.repeat):
            t0 = time.perf_counter()
            outcome = comparator.compare(
                publication.run,
                published,
                version_record_id=publication.version_record_id,
                requests=request_claims(requests, published),
            )
            timings.append(time.perf_counter() - t0)
        semantic, traces, info = outcome
        first_call = first_call if first_call is not None else timings[0]
        base_rows = score(baseline.comparisons, gold_claims, default_label)
        sem_rows = score(semantic.comparisons, gold_claims, default_label)
        all_traces.append(traces)
        all_rows.append(sem_rows)
        report["investigations"].append(
            {
                "name": name,
                "domain": domain,
                "gold_source": source,
                "artifacts_published": len(published),
                "claim_requests": len(request_claims(requests, published)),
                "baseline": {"summary": summarize(base_rows, gold_claims), "rows": base_rows},
                "semantic": {
                    "summary": summarize(sem_rows, gold_claims),
                    "rows": sem_rows,
                    "retrieval": retrieval(traces, semantic.comparisons, gold_claims),
                    "seconds": [round(t, 3) for t in timings],
                    "pool": info["pool"],
                    "page_speakers": info.get("speakers", []),
                    "claim_speakers": {t.claim_id: t.speakers for t in traces if t.speakers},
                    "story_copies": [published[v].source_url for v in info.get("story_copies", [])],
                    "not_independent": [
                        {
                            "claim": c.claim.text[:120],
                            "reason": e.reason,
                            "source_independence": e.source_independence,
                            "url": published[e.span.artifact_version_id].source_url,
                            "quote": e.span.quote[:200],
                        }
                        for c in semantic.comparisons
                        for e in c.evidence
                        if e.source_independence in ("same_story", "reported_claim")
                    ],
                    "readings": [
                        {
                            k: r[k]
                            for k in (
                                "entailment",
                                "neutral",
                                "contradiction",
                                "decision",
                                "reason",
                            )
                        }
                        | {"claim": r["claim"][:120], "premise": r["premise"][:200]}
                        for t in traces
                        for r in t.readings
                    ],
                },
            }
        )
        print(f"{name}: done", file=sys.stderr, flush=True)
    grid = [
        (s, c)
        for s in (0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.98)
        for c in (0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 1.01)
    ]
    report["sweep"] = sweep(all_traces, all_rows, grid)
    warm = [t for inv in report["investigations"] for t in inv["semantic"]["seconds"][1:]]
    report["latency"] = {
        "first_call_seconds": round(first_call or 0, 3),
        "warm_p50": round(statistics.median(warm), 3) if warm else None,
        "warm_p95": round(sorted(warm)[int(0.95 * (len(warm) - 1))], 3) if warm else None,
        "peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
    }
    for arm in ("baseline", "semantic"):
        totals = {}
        for inv in report["investigations"]:
            for k, v in inv[arm]["summary"].items():
                if isinstance(v, int):
                    totals[k] = totals.get(k, 0) + v
        report[f"{arm}_totals"] = totals
    print(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
