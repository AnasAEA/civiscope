"""The backend check in CI (scripts/check-test-shards.py) must fail unless every shard ran all its
tests to an accepted end. Real pytest runs through shard_report.py cover the ways a session can
end, and handmade manifests cover the ways a manifest can be wrong or missing."""

import importlib.util
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
CHECKER = TESTS.parents[2] / "scripts" / "check-test-shards.py"
_spec = importlib.util.spec_from_file_location("check_test_shards", CHECKER)
check_test_shards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_test_shards)


def run_shards(tmp_path, source, total):
    """Runs `source` as a small suite split over `total` shards, one pytest each, like CI."""
    (tmp_path / "suite").mkdir()
    (tmp_path / "suite" / "test_suite.py").write_text(source)
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    manifests = tmp_path / "manifests"
    manifests.mkdir()
    exit_codes = []
    for index in range(1, total + 1):
        # The outer run's CIVISCOPE_TEST_SHARD* must not leak in: this run writes its own manifest.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CIVISCOPE_", "PYTEST_"))}
        env["CIVISCOPE_TEST_SHARD"] = f"{index}/{total}"
        env["CIVISCOPE_TEST_SHARD_MANIFEST"] = str(manifests / f"shard-{index}.json")
        env["PYTHONPATH"] = str(TESTS)
        command = [sys.executable, "-m", "pytest", "-p", "shard_report", "-p", "no:cacheprovider"]
        command += ["-c", str(tmp_path / "pytest.ini"), "--rootdir", str(tmp_path), "suite"]
        result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, timeout=120)
        exit_codes.append(result.returncode)
    return manifests, exit_codes


def test_the_suite_loads_the_shard_plugin(pytestconfig):
    assert pytestconfig.pluginmanager.has_plugin("shard_report")


def test_complete_shards_pass(tmp_path):
    source = """
import pytest

def test_one(): pass
def test_two(): pass
def test_three(): pass

@pytest.mark.xfail(strict=True, reason="known gap")
def test_known_gap(): assert False

@pytest.mark.xfail(run=False, strict=True, reason="would hang")
def test_not_run(): pass
"""
    manifests, exit_codes = run_shards(tmp_path, source, total=2)
    assert exit_codes == [0, 0]
    assert check_test_shards.main(manifests) == []


def test_early_exit_with_status_0_fails(tmp_path):
    """The case from D's review of d108666: pytest stops early, exits 0, and the tests after the
    stop never run. The old checker counted them as run because the shard had selected them."""
    source = """
import pytest

def test_before(): pass
def test_stops_the_session(): pytest.exit("stopped early", returncode=0)
def test_after(): assert False
"""
    manifests, exit_codes = run_shards(tmp_path, source, total=1)
    assert exit_codes == [0]
    problems = check_test_shards.main(manifests)
    assert "1 test(s) selected but never ran, first: suite/test_suite.py::test_after" in problems
    assert any("stopped before their reports were complete" in p for p in problems), problems


def test_interrupted_shard_fails(tmp_path):
    source = """
def test_before(): pass
def test_interrupted(): raise KeyboardInterrupt
def test_after(): pass
"""
    manifests, exit_codes = run_shards(tmp_path, source, total=1)
    assert exit_codes == [2]
    problems = check_test_shards.main(manifests)
    assert "shard 1/1: pytest exited with 2" in problems
    assert any("selected but never ran" in p for p in problems), problems


def test_each_phase_outcome_is_counted_like_pytest(tmp_path):
    source = """
import pytest

@pytest.fixture
def broken_setup(): raise RuntimeError("setup")

@pytest.fixture
def broken_teardown():
    yield
    raise RuntimeError("teardown")

def test_passes(): pass
def test_fails(): assert False
def test_setup_error(broken_setup): pass
def test_teardown_error(broken_teardown): pass
def test_skips(): pytest.skip("no database")

@pytest.mark.skip(reason="marker")
def test_skip_marker(): pass

@pytest.mark.xfail(strict=True, reason="known gap")
def test_xfails(): assert False

@pytest.mark.xfail(strict=True, reason="fixed without removing the marker")
def test_strict_xpass(): pass

@pytest.mark.xfail(strict=False, reason="loose")
def test_loose_xpass(): pass
"""
    manifests, exit_codes = run_shards(tmp_path, source, total=1)
    assert exit_codes == [1]
    manifest = json.loads((manifests / "shard-1.json").read_text())
    phases_of = defaultdict(dict)
    for nodeid, when, outcome, wasxfail in manifest["reports"]:
        phases_of[nodeid.rpartition("::")[2]][when] = (outcome, wasxfail)
    outcomes = {name: check_test_shards.outcome_of(phases) for name, phases in phases_of.items()}
    assert outcomes == {
        "test_passes": "passed",
        "test_fails": "failed",
        "test_setup_error": "error",
        "test_teardown_error": "error",
        "test_skips": "skipped",
        "test_skip_marker": "skipped",
        "test_xfails": "xfailed",
        "test_strict_xpass": "failed",
        "test_loose_xpass": "xpassed",
    }
    problems = check_test_shards.main(manifests)
    assert "shard 1/1: pytest exited with 1" in problems
    for outcome in ("error", "failed", "skipped"):
        assert any(p.startswith(f"2 test(s) {outcome},") for p in problems), (outcome, problems)


TESTS_IDS = [f"tests/test_x.py::test_{number}" for number in range(4)]
PHASES = ("setup", "call", "teardown")


def complete_shards():
    """Two manifests for TESTS_IDS split 2/2, every test passed."""
    manifests = []
    for index in (1, 2):
        selected = TESTS_IDS[index - 1 :: 2]
        manifests.append(
            {
                "shard": f"{index}/2",
                "collected": list(TESTS_IDS),
                "selected": selected,
                "exitstatus": 0,
                "reports": [
                    [nodeid, when, "passed", False] for nodeid in selected for when in PHASES
                ],
            }
        )
    return manifests


def check(tmp_path, manifests):
    directory = tmp_path / "manifests"
    directory.mkdir()
    for number, manifest in enumerate(manifests, start=1):
        text = manifest if isinstance(manifest, str) else json.dumps(manifest)
        (directory / f"shard-{number}.json").write_text(text)
    return check_test_shards.main(directory)


def drop_reports(manifest, nodeid, *phases):
    manifest["reports"] = [
        r for r in manifest["reports"] if not (r[0] == nodeid and (not phases or r[1] in phases))
    ]


def old_format(manifests):
    """What d108666 wrote: counts from the terminal summary instead of reports."""
    del manifests[0]["reports"], manifests[0]["exitstatus"]
    manifests[0]["outcomes"] = {"passed": len(manifests[0]["selected"])}


def missing_shard(manifests):
    del manifests[1]


def no_manifest(manifests):
    manifests.clear()


def selected_but_not_run(manifests):
    drop_reports(manifests[0], TESTS_IDS[0])


def call_report_missing(manifests):
    drop_reports(manifests[0], TESTS_IDS[0], "call")


def teardown_report_missing(manifests):
    drop_reports(manifests[1], TESTS_IDS[1], "teardown")


def call_after_failed_setup(manifests):
    manifests[0]["reports"][0][2] = "failed"


def same_phase_twice(manifests):
    manifests[0]["reports"].append(list(manifests[0]["reports"][1]))


def ran_in_both_shards(manifests):
    manifests[1]["reports"] += [[TESTS_IDS[0], when, "passed", False] for when in PHASES]


def selected_by_both_shards(manifests):
    manifests[1]["selected"].append(TESTS_IDS[0])


def selected_by_no_shard(manifests):
    manifests[0]["selected"].remove(TESTS_IDS[0])
    drop_reports(manifests[0], TESTS_IDS[0])


def rerun_outcome(manifests):
    manifests[0]["reports"][1][2] = "rerun"


def unknown_phase(manifests):
    manifests[0]["reports"][1][1] = "collect"


def wasxfail_not_boolean(manifests):
    manifests[0]["reports"][1][3] = "reason"


def short_report(manifests):
    manifests[0]["reports"][1] = manifests[0]["reports"][1][:3]


def report_for_unknown_test(manifests):
    manifests[0]["reports"].append(["tests/test_y.py::test_other", "setup", "passed", False])


def nonzero_exit(manifests):
    manifests[1]["exitstatus"] = 1


def different_collection(manifests):
    manifests[1]["collected"] = manifests[1]["collected"][:-1]


def empty_collection(manifests):
    for manifest in manifests:
        manifest.update(collected=[], selected=[], reports=[])


def truncated_file(manifests):
    manifests[1] = json.dumps(manifests[1])[:40]


BROKEN = [
    (missing_shard, "expected one manifest per shard, got ['1/2']"),
    (no_manifest, "no shard manifest found"),
    (old_format, "not a complete shard manifest (KeyError: 'reports')"),
    (selected_but_not_run, "1 test(s) selected but never ran"),
    (call_report_missing, "1 test(s) stopped before their reports were complete"),
    (teardown_report_missing, "1 test(s) stopped before their reports were complete"),
    (call_after_failed_setup, "1 test(s) stopped before their reports were complete"),
    (same_phase_twice, "1 test(s) ran more than once"),
    (ran_in_both_shards, "3 test(s) ran more than once"),
    (ran_in_both_shards, "3 test(s) ran in a shard that did not select them"),
    (selected_by_both_shards, "1 test(s) selected twice"),
    (selected_by_no_shard, "1 test(s) selected by no shard"),
    (rerun_outcome, "1 test(s) with an invalid report"),
    (unknown_phase, "1 test(s) with an invalid report"),
    (wasxfail_not_boolean, "1 test(s) with an invalid report"),
    (short_report, "1 test(s) with an invalid report"),
    (report_for_unknown_test, "1 test(s) ran in a shard that did not select them"),
    (nonzero_exit, "shard 2/2: pytest exited with 1"),
    (different_collection, "shard 2/2 collected a different list of tests"),
    (empty_collection, "shard collected no tests"),
    (truncated_file, "not a complete shard manifest (JSONDecodeError"),
]


@pytest.mark.parametrize(
    ("break_shards", "expected"),
    BROKEN,
    ids=[f"{number}-{fn.__name__}" for number, (fn, _) in enumerate(BROKEN, start=1)],
)
def test_broken_manifests_fail(tmp_path, break_shards, expected):
    manifests = complete_shards()
    break_shards(manifests)
    problems = check(tmp_path, manifests)
    assert any(expected in problem for problem in problems), problems


def test_complete_manifests_pass(tmp_path):
    assert check(tmp_path, complete_shards()) == []


def test_command_line_exit_status(tmp_path):
    def run(directory):
        command = [sys.executable, str(CHECKER), str(directory)]
        return subprocess.run(command, capture_output=True, text=True, timeout=60)

    check(tmp_path, complete_shards())
    assert run(tmp_path / "manifests").returncode == 0
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "shard-1.json").write_text(json.dumps(complete_shards()[0]))
    result = run(broken)
    assert result.returncode == 1
    assert "FAIL  expected one manifest per shard" in result.stderr
    assert run(tmp_path / "does-not-exist").returncode == 1
