"""Compare a #183 native replay report with K's accepted #162 native replay, case by case.

Rows are compared on claim id, status, reason and every evidence item (relationship, reason,
source independence, artifact, offsets and quote hash). Cases only one side has are listed.

Run: python3 compare_162.py <#162 native-replay.json> <#183 native-replay.json> <output.json>
"""

import json
import sys

old_path, new_path, output = sys.argv[1:4]
old, new = json.load(open(old_path)), json.load(open(new_path))


def rows(case):
    return {
        row["claim_id"]: (
            row["status"], row["reason"],
            tuple(
                (e["relationship"], e["reason"], e["source_independence"], e["span"]["artifact_version_id"],
                 e["span"]["start"], e["span"]["end"], e["span"]["quote_sha256"])
                for e in row["evidence"]
            ),
        )
        for row in case["comparisons"]
    }


summary = {"cases_compared": 0, "identical": 0, "differences": {}}
for label in sorted(old["cases"].keys() & new["cases"].keys()):
    a, b = old["cases"][label], new["cases"][label]
    summary["cases_compared"] += 1
    diff = {}
    for key in ("method", "machine_version_id", "published_artifacts", "status_counts", "reason_counts"):
        if a.get(key) != b.get(key):
            diff[key] = {"162": a.get(key), "183": b.get(key)}
    ra, rb = rows(a), rows(b)
    changed = sorted(claim for claim in ra.keys() | rb.keys() if ra.get(claim) != rb.get(claim))
    if changed:
        diff["rows"] = {claim: {"162": ra.get(claim), "183": rb.get(claim)} for claim in changed}
    if diff:
        summary["differences"][label] = diff
    else:
        summary["identical"] += 1
summary["only_162"] = sorted(old["cases"].keys() - new["cases"].keys())
summary["only_183"] = sorted(new["cases"].keys() - old["cases"].keys())
summary["runners"] = {"162": old.get("runner_cpu"), "183": new.get("runner_cpu"),
                      "183_isa": new.get("runner_isa")}
json.dump(summary, open(output, "w"), indent=2)
print(json.dumps({k: v for k, v in summary.items() if k != "differences"}, indent=2))
print("cases with differences:", sorted(summary["differences"]))
