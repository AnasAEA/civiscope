"""Record the CPI verifier traces from the normal offline CLI in the canonical image."""

import contextlib
import dataclasses
import io
import json
import sys

sys.path.insert(0, "/srv")

import civiscope_api.claim_comparison.semantic as semantic  # noqa: E402
import public_web_demo as demo  # noqa: E402

captured = []
relevance = []
original_compare = semantic.semantic_compare_requests
original_relevance = semantic.SemanticComparator._relevance


def recording_compare(*args, **kwargs):
    outcome = original_compare(*args, **kwargs)
    captured.append(outcome)
    return outcome


def recording_relevance(comparator, queries, passages, deadline):
    scores = original_relevance(comparator, queries, passages, deadline)
    relevance.extend(zip(passages, scores, strict=True))
    return scores


semantic.semantic_compare_requests = recording_compare
semantic.SemanticComparator._relevance = recording_relevance

command, wanted = sys.argv[1], set(json.loads(sys.argv[2]))
sys.argv[1:] = ["--max-input-bytes", "24000000", command]
with contextlib.redirect_stdout(io.StringIO()) as stdout:
    demo.main()
bundle = json.loads(stdout.getvalue())
if len(captured) != 1:
    raise SystemExit(f"expected one semantic comparison, got {len(captured)}")

texts = {artifact["version_id"]: artifact["text"] for artifact in bundle["run_result"]["artifacts"]}
traces = {trace.claim_id: dataclasses.asdict(trace) for trace in captured[0].traces}
windows = [(trace.claim_id, *window) for trace in captured[0].traces for window in trace.fused]
if relevance:
    for (claim_id, artifact_id, start, end), (passage, score) in zip(windows, relevance, strict=True):
        assert texts[artifact_id][start:end] == passage
        traces[claim_id].setdefault("reranker_scores", []).append({
            "window": [artifact_id, start, end],
            "passage": passage,
            "score": float(score),
        })

comparisons = bundle["claim_comparisons"]["comparisons"]
rows = [
    {"row": row, "trace": traces.get(row["claim"]["claim_id"])}
    for row in comparisons
    if row["claim"]["claim_id"] in wanted or row["claim"]["request_id"] in wanted
]
print(json.dumps({"comparisons": comparisons, "profile": bundle["comparison_profile"], "rows": rows}))
