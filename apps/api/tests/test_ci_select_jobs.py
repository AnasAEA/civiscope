"""CI's change detection (scripts/ci/select-jobs.sh) decides which required jobs run. A wrong
"false" would let a pull request merge without the tests its change needs, so every event and
every path rule is checked here, including the fall-backs that run everything."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "ci" / "select-jobs.sh"
ALL = {"backend": "true", "frontend": "true", "smoke": "true"}
NONE = {"backend": "false", "frontend": "false", "smoke": "false"}


def select(tmp_path, **inputs):
    """Runs the script like the workflow does and returns its outputs and run summary."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    for name in ("EVENT", "ACTION", "DRAFT", "CHANGED_FILES", "DIFF_BASE"):
        env.pop(name, None)
    env["GITHUB_STEP_SUMMARY"] = str(tmp_path / "summary.md")
    env.update(inputs)
    result = subprocess.run(
        ["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    outputs = dict(line.split("=", 1) for line in result.stdout.splitlines())
    return outputs, (tmp_path / "summary.md").read_text()


def pr_push(tmp_path, *files):
    return select(
        tmp_path,
        EVENT="pull_request",
        ACTION="synchronize",
        DRAFT="false",
        CHANGED_FILES="\n".join(files),
    )[0]


@pytest.mark.parametrize(
    "inputs",
    [
        {"EVENT": "push"},
        {"EVENT": "workflow_dispatch"},
        {"EVENT": "pull_request", "ACTION": "ready_for_review", "DRAFT": "false"},
        {"EVENT": "pull_request", "ACTION": "opened", "DRAFT": "false"},
        {"EVENT": "pull_request", "ACTION": "reopened", "DRAFT": "false"},
        {"EVENT": "merge_group"},
    ],
    ids=["push", "manual", "ready-for-review", "opened", "reopened", "unexpected-event"],
)
def test_these_events_run_every_job_whatever_changed(tmp_path, inputs):
    outputs, summary = select(tmp_path, CHANGED_FILES="docs/README.md", **inputs)
    assert outputs == ALL
    assert "Mode: **full**" in summary


@pytest.mark.parametrize("action", ["opened", "synchronize", "reopened"])
def test_a_draft_runs_no_job(tmp_path, action):
    outputs, summary = select(
        tmp_path,
        EVENT="pull_request",
        ACTION=action,
        DRAFT="true",
        CHANGED_FILES="apps/api/src/civiscope_api/main.py",
    )
    assert outputs == NONE
    assert "Mode: **draft**" in summary


@pytest.mark.parametrize(
    ("path", "backend", "frontend", "smoke"),
    [
        ("apps/api/src/civiscope_api/main.py", "true", "false", "true"),
        ("apps/api/uv.lock", "true", "false", "true"),
        ("apps/web/lib/catalog.ts", "false", "true", "true"),
        ("apps/web/hosted/lib/analysis-transparency.ts", "true", "true", "true"),
        ("apps/web/hosted/tests/live-integration/run_api.py", "true", "true", "true"),
        ("deploy/hosted-api/hosted-runtime-grants.sql", "true", "false", "false"),
        ("data/synthetic/ville_a/original.html", "true", "false", "true"),
        ("docs/architecture/evidence-request-examples/a.json", "true", "false", "false"),
        ("scripts/check-test-shards.py", "true", "false", "true"),
        ("scripts/configure-local.py", "true", "false", "true"),
        ("scripts/smoke.sh", "false", "false", "true"),
        ("scripts/unified-frontend/run.sh", "false", "false", "true"),
        (".github/workflows/ci.yml", "true", "true", "true"),
        ("scripts/ci/select-jobs.sh", "true", "true", "true"),
        ("compose.yaml", "true", "true", "true"),
        ("Makefile", "true", "true", "true"),
        (".nvmrc", "true", "true", "true"),
        (".env.example", "true", "true", "true"),
        ("docs/architecture/citizen-platform.md", "false", "false", "false"),
        ("README.md", "false", "false", "false"),
        ("deploy/google-cloud/citizen/prepare-build.sh", "false", "false", "false"),
        (".github/dependabot.yml", "false", "false", "false"),
    ],
)
def test_a_pull_request_push_runs_the_jobs_its_files_affect(
    tmp_path, path, backend, frontend, smoke
):
    assert pr_push(tmp_path, path) == {"backend": backend, "frontend": frontend, "smoke": smoke}


def test_the_jobs_of_several_files_add_up(tmp_path):
    outputs = pr_push(tmp_path, "docs/a.md", "apps/web/lib/a.ts", "deploy/hosted-api/x.sql")
    assert outputs == ALL


def test_a_file_no_rule_knows_runs_every_job(tmp_path):
    outputs, summary = select(
        tmp_path,
        EVENT="pull_request",
        ACTION="synchronize",
        DRAFT="false",
        CHANGED_FILES="docs/a.md\nnew-folder/tool.py",
    )
    assert outputs == ALL
    assert "new-folder/tool.py" in summary


def test_every_job_runs_when_the_changed_files_are_unknown(tmp_path):
    # Not a commit, so git diff fails.
    outputs = select(
        tmp_path, EVENT="pull_request", ACTION="synchronize", DRAFT="false", DIFF_BASE="0" * 40
    )[0]
    assert outputs == ALL


def test_an_empty_change_runs_every_job(tmp_path):
    assert pr_push(tmp_path) == ALL


def test_a_missing_event_fails_instead_of_skipping_jobs(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in {"EVENT", "GITHUB_STEP_SUMMARY"}}
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, timeout=30)
    assert result.returncode != 0
