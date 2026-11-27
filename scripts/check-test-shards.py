#!/usr/bin/env python3
"""Checks the manifests the backend test shards wrote (see apps/api/tests/conftest.py).

Passes only if every shard reported, all of them collected the same tests, each collected test
ran in exactly one shard, and nothing failed, errored or was skipped. Expected failures keep
their own markers: a strict xfail that passes is already counted as failed by pytest.
Usage: check-test-shards.py <directory with one *.json per shard>
"""

import json
import sys
from collections import Counter
from pathlib import Path


def main(directory):
    manifests = [json.loads(path.read_text()) for path in sorted(Path(directory).rglob("*.json"))]
    if not manifests:
        return [f"no shard manifest found under {directory}"]
    problems = []
    totals = {int(m["shard"].split("/")[1]) for m in manifests}
    indexes = sorted(int(m["shard"].split("/")[0]) for m in manifests)
    if len(totals) != 1 or indexes != list(range(1, totals.pop() + 1)):
        problems.append(f"expected one manifest per shard, got {[m['shard'] for m in manifests]}")
    collected = manifests[0]["collected"]
    if not collected:
        problems.append("shard collected no tests")
    for m in manifests:
        if m["collected"] != collected:
            problems.append(f"shard {m['shard']} collected a different list of tests")
    ran = Counter(nodeid for m in manifests for nodeid in m["selected"])
    missing = [nodeid for nodeid in collected if ran[nodeid] == 0]
    repeated = [nodeid for nodeid, count in ran.items() if count > 1]
    unknown = sorted(set(ran) - set(collected))
    for label, nodeids in (("never ran", missing), ("ran twice", repeated), ("unknown", unknown)):
        if nodeids:
            problems.append(f"{len(nodeids)} test(s) {label}, first: {nodeids[0]}")
    outcomes = Counter()
    for m in manifests:
        outcomes.update(m["outcomes"])
        print(f"shard {m['shard']}: {len(m['selected'])} tests, {m['outcomes']}")
    for outcome in ("failed", "error", "skipped"):
        if outcomes[outcome]:
            problems.append(f"{outcomes[outcome]} {outcome}")
    print(f"all shards: {len(collected)} collected, {sum(ran.values())} ran, {dict(outcomes)}")
    return problems


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    problems = main(sys.argv[1])
    for problem in problems:
        print(f"FAIL  {problem}", file=sys.stderr)
    sys.exit(1 if problems else 0)
