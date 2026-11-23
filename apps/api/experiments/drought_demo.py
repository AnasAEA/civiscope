"""Run the GOV.UK pilot with a narrower source policy in a disposable local stack."""

import argparse
import asyncio
import json
import logging
import os
import secrets
import socket
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx2
import psycopg
import uvicorn
from live_govuk import summarize_collection
from psycopg import sql

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import FeedSource, govuk, public_boundary
from civiscope_api.contracts import (
    InvestigationRunResult,
    MachineInvestigationVersion,
    OriginRule,
    SourcePolicy,
)
from civiscope_api.main import create_app
from civiscope_api.settings import REPO_ROOT, Settings

REPORTS_PATH = "/government/publications/dry-weather-and-drought-in-england-2026-summary-reports"
SEED = f"https://www.gov.uk{REPORTS_PATH}"
WEEKLY_REPORTS = (
    "dry-weather-and-drought-in-england-13-to-19-november-2026",
    "dry-weather-and-drought-in-england-6-to-13-november-2026",
    "dry-weather-and-drought-in-england-30-october-to-5-november-2026",
)
REVIEWED_PATHS = frozenset((REPORTS_PATH, *(f"{REPORTS_PATH}/{week}" for week in WEEKLY_REPORTS)))


class DroughtOrigin(OriginRule):
    def permits(self, url: str) -> bool:
        parts = urlsplit(url)
        return super().permits(url) and parts.path in REVIEWED_PATHS and not parts.query


POLICY = SourcePolicy(
    policy_id="govuk-drought-demo",
    version="2026-11-23-r2",
    description="Three reviewed Environment Agency drought reports linked from the GOV.UK index.",
    reuse_purpose="Open Government Licence v3.0 with attribution for eligible text.",
    allowed_origins=(
        DroughtOrigin(scheme="https", host="www.gov.uk", path_prefixes=(REPORTS_PATH,)),
    ),
    max_requests_per_host=10,
)
BUDGET = govuk.GOVUK_PILOT_BUDGET.model_copy(
    update={"max_page_fetches": 4, "max_discovery_requests": 0}
)
WEB = REPO_ROOT / "apps" / "web"


def docker(*args: str, env=None) -> str:
    return subprocess.run(
        ["docker", *args], env=env, check=True, capture_output=True, text=True, timeout=120
    ).stdout.strip()


@contextmanager
def database() -> Iterator[Settings]:
    """Use a new container and let the schema owner provision and remove the pilot schema."""
    owner_password = secrets.token_hex(24)
    runtime_password = secrets.token_hex(24)
    container = docker(
        "run",
        "--rm",
        "-d",
        "--publish",
        "127.0.0.1::5432",
        "--env",
        "POSTGRES_PASSWORD",
        "postgres:17.11-alpine",
        env={**os.environ, "POSTGRES_PASSWORD": owner_password},
    )
    try:
        port = int(docker("port", container, "5432/tcp").removeprefix("127.0.0.1:"))
        owner_url = f"postgresql://postgres:{owner_password}@127.0.0.1:{port}/postgres"
        for _ in range(50):
            try:
                with psycopg.connect(owner_url, connect_timeout=1) as conn:
                    conn.execute(
                        sql.SQL("CREATE ROLE drought_runtime LOGIN PASSWORD {}").format(
                            sql.Literal(runtime_password)
                        )
                    )
                break
            except psycopg.OperationalError:
                time.sleep(0.2)
        else:
            raise RuntimeError("The disposable PostgreSQL instance did not start")

        schema, _ = govuk.provision_pilot_schema(owner_url, runtime_role="drought_runtime")
        try:
            runtime_url = (
                f"postgresql://drought_runtime:{runtime_password}@127.0.0.1:{port}/postgres"
            )
            yield Settings(
                _env_file=None,
                database_url=govuk.isolated_schema_url(runtime_url, schema),
                checkpoint_enabled=True,
                checkpoint_environment="development",
                development_identity_enabled=False,
                live_pilot_enabled=True,
                live_pilot_schema=schema,
                receipt_signing_key=secrets.token_hex(32),
                retrieval_mode="bm25",
            )
        finally:
            worker._ANALYSIS.stop()
            govuk.drop_pilot_schema(owner_url, schema)
            with psycopg.connect(owner_url) as conn:
                assert conn.execute("SELECT to_regnamespace(%s)", (schema,)).fetchone() == (None,)
    finally:
        docker("stop", container)


async def no_dns(_host: str, _port: int) -> list[str]:
    return []


@contextmanager
def demo_policy(offline: bool):
    # The normal entry points still enforce an exact server-selected seed, policy and budget.
    collect = govuk.collect_govuk_pilot

    async def collect_demo(request, environment, *, live_pilot_enabled=False):
        return await collect(
            request,
            environment,
            live_pilot_enabled=live_pilot_enabled,
            boundary=public_boundary(lookup=no_dns) if offline else None,
        )

    with (
        patch.multiple(
            govuk,
            GOVUK_POLICY=POLICY,
            GOVUK_PILOT_SEED=SEED,
            GOVUK_PILOT_BUDGET=BUDGET,
            GOVUK_PILOT_MAX_DEPTH=1,
            govuk_pilot_source=lambda _planner=None: FeedSource(POLICY),
        ),
        patch.object(checkpoint_store, "GOVUK_POLICY", POLICY),
        patch.multiple(worker, GOVUK_POLICY=POLICY, collect_govuk_pilot=collect_demo),
    ):
        yield


def wait_for(client: httpx2.Client, url: str) -> None:
    for _ in range(100):
        try:
            if client.get(url, timeout=0.5).is_success:
                return
        except httpx2.TransportError:
            pass
        time.sleep(0.15)
    raise RuntimeError("A local demo service did not start")


@contextmanager
def local_servers(settings: Settings, output: Path):
    with socket.socket() as api_socket, socket.socket() as web_socket:
        api_socket.bind(("127.0.0.1", 0))
        web_socket.bind(("127.0.0.1", 0))
        api = f"http://127.0.0.1:{api_socket.getsockname()[1]}"
        web_port = web_socket.getsockname()[1]
        web_socket.close()

        server = uvicorn.Server(
            uvicorn.Config(
                create_app(settings), proxy_headers=False, access_log=False, log_level="warning"
            )
        )
        api_thread = threading.Thread(target=server.run, kwargs={"sockets": [api_socket]})
        api_thread.start()
        try:
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("CIVISCOPE_DEMO_")
            }
            next_command = WEB / "node_modules" / "next" / "dist" / "bin" / "next"
            with (output / "next.log").open("w") as log:
                frontend = subprocess.Popen(
                    [
                        "node",
                        str(next_command),
                        "start",
                        "--hostname",
                        "127.0.0.1",
                        "--port",
                        str(web_port),
                    ],
                    cwd=WEB,
                    env={**env, "API_BASE_URL": api},
                    stdout=log,
                    stderr=log,
                )
                try:
                    with httpx2.Client(base_url=api, trust_env=False) as client:
                        web = f"http://127.0.0.1:{web_port}"
                        wait_for(client, "/ready")
                        wait_for(client, web)
                        yield client, web
                finally:
                    if frontend.poll() is None:
                        frontend.terminate()
                        try:
                            frontend.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            frontend.kill()
                            frontend.wait()
        finally:
            server.should_exit = True
            api_thread.join()


async def drain_jobs(settings: Settings) -> None:
    deadline = time.monotonic() + 135
    while time.monotonic() < deadline:
        worked = await worker.run_once(settings)
        with checkpoint_store.connection(settings) as conn:
            pending = conn.execute(
                "SELECT count(*) AS count FROM investigation_jobs "
                "WHERE status IN ('queued', 'running')"
            ).fetchone()["count"]
        if pending == 0:
            return
        if not worked:
            await asyncio.sleep(0.25)
    raise RuntimeError("The local worker did not finish before the rehearsal deadline")


def capture_run(
    settings: Settings, client: httpx2.Client, web: str, output: Path, offline: bool, show: bool
):
    submission = {
        "collection_id": govuk.GOVUK_PILOT_COLLECTION_ID,
        "submitted_url": SEED,
        "contributor": {"session_ref": "drought-demo-operator"},
        "idempotency_key": secrets.token_hex(16),
    }
    rejected = client.post("/reports", json={**submission, "submitted_url": "https://www.gov.uk/"})
    assert rejected.status_code == 422
    accepted = client.post("/reports", json=submission)
    assert accepted.status_code == 202
    access = accepted.json()
    path = f"/receipts/{access['receipt_id']}"
    auth = {"Authorization": f"Bearer {access['private_token']}"}
    assert client.get(path).status_code == 401
    assert client.get(path, headers=auth).json()["status"] == "queued"
    asyncio.run(drain_jobs(settings))

    receipt = client.get(path, headers=auth).raise_for_status().json()
    with checkpoint_store.connection(settings) as conn:
        jobs = conn.execute(
            "SELECT kind, status, attempts, result FROM investigation_jobs ORDER BY kind"
        ).fetchall()
        publications = conn.execute(
            "SELECT sequence, created_at, version FROM machine_versions ORDER BY sequence"
        ).fetchall()
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM artifact_versions) AS artifacts, "
            "(SELECT count(*) FROM run_artifacts) AS run_artifacts"
        ).fetchone()
        can_update_version = conn.execute(
            "SELECT has_table_privilege('machine_versions', 'UPDATE') AS allowed"
        ).fetchone()["allowed"]
    assert [job["kind"] for job in jobs] == ["contribution", "reassemble"]
    assert not can_update_version
    run = InvestigationRunResult.model_validate(jobs[0]["result"])
    if offline:
        assert not run.artifacts and run.budget.bytes_received == 0
    assert counts == {"artifacts": len(run.artifacts), "run_artifacts": len(run.artifacts)}
    assert len(publications) == int(bool(run.artifacts))

    text_by_version = {}
    for artifact in run.artifacts:
        row = client.get(f"{path}/artifacts/{artifact.version_id}", headers=auth)
        text_by_version[artifact.version_id] = row.raise_for_status().json()["text"]

    def verify_version(raw):
        if raw is None:
            return None
        version = MachineInvestigationVersion.model_validate(raw)
        relationships = []
        for rel in version.relationships:
            for span in rel.supporting_spans:
                assert (
                    text_by_version[span.artifact_version_id][span.start : span.end] == span.quote
                )
            relationships.append(
                {
                    "id": rel.relationship_id,
                    "basis": rel.basis,
                    "kind": rel.relationship_type,
                    "spans_verified": len(rel.supporting_spans),
                }
            )
        return {
            "id": version.machine_version_id,
            "relationships": relationships,
            "counts": dict(Counter(item["basis"] for item in relationships)),
        }

    published = publications[0] if publications else None
    if run.artifacts:
        assert receipt["machine_version"]["fixture"] is False
    browser_command = ["node", "tests/live-dossier.mjs", str(output)]
    if show:
        browser_command.append("--show")
    browser = subprocess.run(
        browser_command,
        cwd=WEB,
        check=True,
        timeout=None if show else 60,
        capture_output=True,
        text=True,
        input=json.dumps(
            {
                "origin": web,
                "path": path,
                "token": access["private_token"],
                "artifactCount": len(run.artifacts),
                "status": receipt["status"],
            }
        ),
    )
    return {
        "seed_url": SEED,
        "mode": "offline_dns_refusal" if offline else "live",
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "receipt_status": receipt["status"],
        "receipt_failure_reason": receipt["failure_reason"],
        "jobs": [{key: job[key] for key in ("kind", "status", "attempts")} for job in jobs],
        "collection": summarize_collection(run),
        "stored_rows": counts,
        "runtime_can_update_publications": can_update_version,
        "receipt_version": verify_version(receipt["investigation"]),
        "publication": {
            "sequence": published["sequence"],
            "created_at": published["created_at"],
            **verify_version(published["version"]),
        }
        if published
        else None,
        "browser": json.loads(browser.stdout),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Opt in to the fixed GOV.UK source")
    mode.add_argument("--offline", action="store_true", help="Simulate a DNS failure locally")
    parser.add_argument("--output", type=Path, required=True, help="New local evidence directory")
    parser.add_argument(
        "--show", action="store_true", help="Leave the local browser open for review"
    )
    args = parser.parse_args()
    if not (WEB / ".next" / "BUILD_ID").is_file():
        parser.error("Build the web app first with corepack pnpm build")
    output = args.output.resolve()
    output.mkdir(mode=0o700)
    logging.getLogger(worker.__name__).setLevel(logging.INFO)
    worker_log = logging.FileHandler(output / "worker.log", encoding="utf-8")
    logging.getLogger(worker.__name__).addHandler(worker_log)
    with (
        database() as settings,
        demo_policy(args.offline),
        local_servers(settings, output) as (client, web),
    ):
        run = capture_run(settings, client, web, output, args.offline, args.show)
    run["schema_dropped_and_verified"] = True
    run["container_stopped"] = True
    (output / "run.json").write_text(json.dumps(run, indent=2, default=str) + "\n")
    print(f"{run['receipt_status']}: {output / 'run.json'}")


if __name__ == "__main__":
    main()
