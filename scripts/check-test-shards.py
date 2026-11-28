#!/usr/bin/env python3
"""Checks the manifests the backend test shards wrote (see apps/api/tests/shard_report.py).

Passes only if every shard wrote a manifest and pytest exited 0 in each. All of them must have
collected the same tests, and each collected test must have been selected by exactly one shard.
Each selected test must have run there exactly once, with a setup, a call and a teardown report,
and ended passed, xfailed or xpassed. A test only counts as run from its own reports, never
from being selected. A strict xfail that passes is a failed call report, so it fails here too.
Usage: check-test-shards.py <directory with one *.json per shard>
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

PHASES = ("setup", "call", "teardown")
REPORT_OUTCOMES = ("passed", "failed", "skipped")
ACCEPTED = ("passed", "xfailed", "xpassed")  # what a single pytest run exits 0 with


def outcome_of(phases):
    """The outcome of one test from its {phase: (outcome, wasxfail)} reports, the way pytest's
    summary counts it, or None if the reports don't make a complete run."""
    if "setup" not in phases or "teardown" not in phases:
        return None
    setup, setup_xfail = phases["setup"]
    if setup == "passed":
        if "call" not in phases:
            return None
        call, call_xfail = phases["call"]
        if call == "failed":
            outcome = "failed"
        elif call == "skipped":
            outcome = "xfailed" if call_xfail else "skipped"
        else:
            outcome = "xpassed" if call_xfail else "passed"
    elif "call" in phases:
        return None  # pytest never calls a test whose setup failed or skipped
    elif setup == "failed":
        outcome = "error"
    else:
        outcome = "xfailed" if setup_xfail else "skipped"  # xfail(run=False) ends in setup
    teardown, _ = phases["teardown"]
    if teardown == "failed":
        return "error"
    if teardown == "skipped":
        return "skipped"
    return outcome


def read_manifest(path, problems):
    try:
        manifest = json.loads(path.read_text())
        index, total = (int(part) for part in manifest["shard"].split("/"))
        lists = [manifest[key] for key in ("collected", "selected", "reports")]
        if not all(isinstance(value, list) for value in lists):
            raise TypeError("collected, selected and reports must be lists")
        ids = manifest["collected"] + manifest["selected"]
        if not all(isinstance(nodeid, str) for nodeid in ids):
            raise TypeError("collected and selected must hold test ids")
        if not isinstance(manifest["exitstatus"], int):
            raise TypeError("exitstatus must be an integer")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        problems.append(f"{path}: not a complete shard manifest ({type(error).__name__}: {error})")
        return None
    manifest["position"] = (index, total)
    return manifest


def report_problem(problems, label, nodeids):
    if nodeids:
        problems.append(f"{len(nodeids)} test(s) {label}, first: {nodeids[0]}")


def main(directory):
    problems = []
    paths = sorted(Path(directory).rglob("*.json"))
    if not paths:
        return [f"no shard manifest found under {directory}"]
    manifests = [m for m in (read_manifest(path, problems) for path in paths) if m is not None]
    if not manifests:
        return problems

    totals = {m["position"][1] for m in manifests}
    indexes = sorted(m["position"][0] for m in manifests)
    if len(totals) != 1 or indexes != list(range(1, max(totals) + 1)):
        problems.append(f"expected one manifest per shard, got {[m['shard'] for m in manifests]}")
    collected = manifests[0]["collected"]
    if not collected:
        problems.append("shard collected no tests")
    for m in manifests:
        if m["collected"] != collected:
            problems.append(f"shard {m['shard']} collected a different list of tests")
        if m["exitstatus"] != 0:
            problems.append(f"shard {m['shard']}: pytest exited with {m['exitstatus']}")

    selected_by = defaultdict(list)
    for m in manifests:
        for nodeid in m["selected"]:
            selected_by[nodeid].append(m["shard"])
    report_problem(problems, "selected by no shard", [n for n in collected if n not in selected_by])
    report_problem(problems, "selected twice", [n for n, s in selected_by.items() if len(s) > 1])
    unknown = sorted(set(selected_by) - set(collected))
    report_problem(problems, "selected but not collected", unknown)

    phases_of = defaultdict(dict)
    seen = set()
    invalid, repeated, elsewhere = [], [], []
    for m in manifests:
        for report in m["reports"]:
            if not (isinstance(report, list) and len(report) == 4):
                invalid.append(f"{m['shard']}: {report!r}")
                continue
            nodeid, when, outcome, wasxfail = report
            valid = isinstance(nodeid, str) and isinstance(wasxfail, bool)
            if not valid or when not in PHASES or outcome not in REPORT_OUTCOMES:
                invalid.append(f"{nodeid} {when} {outcome!r}")
                continue
            if m["shard"] not in selected_by.get(nodeid, []):
                elsewhere.append(f"{nodeid} in shard {m['shard']}")
            if (nodeid, when) in seen:
                repeated.append(f"{nodeid} ({when})")
            seen.add((nodeid, when))
            phases_of[nodeid][when] = (outcome, wasxfail)
    report_problem(problems, "with an invalid report", invalid)
    report_problem(problems, "ran in a shard that did not select them", elsewhere)
    report_problem(problems, "ran more than once", repeated)

    outcomes = Counter()
    never_ran, incomplete = [], []
    by_outcome = defaultdict(list)
    for m in manifests:
        shard_outcomes = Counter()
        for nodeid in m["selected"]:
            phases = phases_of.get(nodeid, {})
            if not phases:
                never_ran.append(nodeid)
                continue
            outcome = outcome_of(phases)
            if outcome is None:
                incomplete.append(f"{nodeid} (reports: {', '.join(sorted(phases))})")
                continue
            shard_outcomes[outcome] += 1
            by_outcome[outcome].append(nodeid)
        outcomes.update(shard_outcomes)
        ran = sum(shard_outcomes.values())
        print(
            f"shard {m['shard']}: exit {m['exitstatus']}, {len(m['selected'])} selected, "
            f"{ran} ran to the end, {dict(shard_outcomes)}"
        )
    report_problem(problems, "selected but never ran", never_ran)
    report_problem(problems, "stopped before their reports were complete", incomplete)
    for outcome in sorted(set(by_outcome) - set(ACCEPTED)):
        report_problem(problems, outcome, by_outcome[outcome])
    print(
        f"all shards: {len(collected)} collected, {sum(outcomes.values())} ran to the end, "
        f"{dict(outcomes)}"
    )
    return problems


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    problems = main(sys.argv[1])
    for problem in problems:
        print(f"FAIL  {problem}", file=sys.stderr)
    sys.exit(1 if problems else 0)
