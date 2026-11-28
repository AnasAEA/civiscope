"""Splits the suite for CI and records what each shard actually ran.

CI runs the backend tests as several jobs, each on its own runner with its own PostgreSQL, so no
schema, role or grant is shared between them. CIVISCOPE_TEST_SHARD=2/3 keeps every third test
starting at the second. CIVISCOPE_TEST_SHARD_MANIFEST names a JSON file for
scripts/check-test-shards.py with the full collection, the tests this shard kept, every setup,
call and teardown report pytest made, and the exit status. Locally neither is set and nothing
changes.
"""

import json
import os
from pathlib import Path

import pytest

SHARD = os.environ.get("CIVISCOPE_TEST_SHARD")
SHARD_MANIFEST = os.environ.get("CIVISCOPE_TEST_SHARD_MANIFEST")
selection_key = pytest.StashKey[dict]()
# Filled as tests run. Being selected proves nothing, only these reports show a test ran.
reports = []


def shard_position(value):
    try:
        index, total = (int(part) for part in value.split("/"))
    except ValueError:
        index = total = 0
    if not 1 <= index <= total:
        raise pytest.UsageError(f"CIVISCOPE_TEST_SHARD={value!r}, expected i/n with 1 <= i <= n")
    return index, total


@pytest.hookimpl(trylast=True)  # after -k and -m, so a shard only splits what would run
def pytest_collection_modifyitems(config, items):
    if not SHARD:
        return
    index, total = shard_position(SHARD)
    collected = [item.nodeid for item in items]
    kept = [item for position, item in enumerate(items) if position % total == index - 1]
    dropped = [item for position, item in enumerate(items) if position % total != index - 1]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept
    config.stash[selection_key] = {
        "shard": SHARD,
        "collected": collected,
        "selected": [item.nodeid for item in kept],
    }


def pytest_runtest_logreport(report):
    if SHARD_MANIFEST:
        reports.append([report.nodeid, report.when, report.outcome, hasattr(report, "wasxfail")])


# trylast: conftest's CIVISCOPE_REQUIRE_FULL_SUITE check can still change the exit status.
@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    if not SHARD_MANIFEST:
        return
    empty = {"shard": SHARD, "collected": [], "selected": []}
    manifest = session.config.stash.get(selection_key, empty)
    manifest["exitstatus"] = int(session.exitstatus)
    manifest["reports"] = reports
    Path(SHARD_MANIFEST).write_text(json.dumps(manifest, indent=1))
