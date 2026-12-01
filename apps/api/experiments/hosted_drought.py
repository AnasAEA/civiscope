"""Make a local-only publication catalog from the controlled drought pilot in PR #68."""

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from civiscope_api.acquisition.govuk import is_isolated_live_pilot_schema
from civiscope_api.contracts import InvestigationRunResult, MachineInvestigationVersion
from civiscope_api.main import create_app
from civiscope_api.publication_export import CatalogApproval, export_catalog, write_catalog

# The same pinned image as compose.yaml, so `docker ps --filter ancestor=` finds its container.
POSTGRES_IMAGE = (
    "postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b"
)


def verify_backup(settings, machine_id: str) -> None:
    """Restore an in-memory backup into a fresh database in the disposable container."""
    port = settings.database_url.hosts()[0]["port"]
    schema = settings.live_pilot_schema
    if not is_isolated_live_pilot_schema(schema):
        raise RuntimeError("Recovery rehearsal requires the disposable pilot schema")
    containers = subprocess.check_output(
        [
            "docker",
            "ps",
            "--filter",
            f"ancestor={POSTGRES_IMAGE}",
            "--format",
            "{{.ID}} {{.Ports}}",
        ],
        text=True,
    )
    matches = [
        line.split()[0] for line in containers.splitlines() if f"127.0.0.1:{port}->5432/tcp" in line
    ]
    if len(matches) != 1:
        raise RuntimeError("Couldn't identify the disposable database container")
    docker = ["docker", "exec", "-i", matches[0]]
    target = f"reader_restore_{uuid4().hex[:12]}"
    backup = subprocess.run(
        [
            *docker,
            "pg_dump",
            "-U",
            "postgres",
            "-Fc",
            "--no-owner",
            "--no-acl",
            "-n",
            schema,
            "postgres",
        ],
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    subprocess.run([*docker, "createdb", "-U", "postgres", target], check=True, timeout=30)
    try:
        subprocess.run(
            [*docker, "pg_restore", "-U", "postgres", "-d", target, "--exit-on-error"],
            input=backup,
            capture_output=True,
            check=True,
            timeout=30,
        )
        restored = subprocess.check_output(
            [
                *docker,
                "psql",
                "-U",
                "postgres",
                "-d",
                target,
                "-Atc",
                f"SELECT machine_version_id FROM {schema}.machine_versions WHERE sequence = 1",
            ],
            text=True,
            timeout=30,
        ).strip()
        if restored != machine_id:
            raise RuntimeError("Restored database does not contain the same V1")
    finally:
        subprocess.run([*docker, "dropdb", "-U", "postgres", target], check=True, timeout=30)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify-backup", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--offline", action="store_true")
    args = parser.parse_args()

    sys.path.insert(0, str(args.pilot_directory.resolve()))
    import drought_demo

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        parser.error("use a new output path outside the tracked repository")

    with drought_demo.database() as settings, drought_demo.demo_policy(args.offline):
        with TestClient(create_app(settings)) as client:
            accepted = client.post(
                "/reports",
                json={
                    "collection_id": "govuk-live-pilot",
                    "submitted_url": drought_demo.SEED,
                    "contributor": {
                        "session_ref": "hosted-reader-rehearsal",
                        "note": "Private rehearsal note",
                    },
                    "idempotency_key": uuid4().hex,
                },
            )
            if accepted.status_code != 202:
                raise RuntimeError(f"Pilot intake returned {accepted.status_code}")
            asyncio.run(drought_demo.drain_jobs(settings))
            receipt = accepted.json()
            status = (
                client.get(
                    f"/receipts/{receipt['receipt_id']}",
                    headers={"Authorization": f"Bearer {receipt['private_token']}"},
                )
                .raise_for_status()
                .json()["status"]
            )
        with psycopg.connect(str(settings.database_url), row_factory=dict_row) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = conn.execute(
                """SELECT v.version_record_id, v.version, j.result
                     FROM machine_versions v JOIN investigation_jobs j ON j.id = v.job_id"""
            ).fetchone()
            if row is None:
                if not args.offline or status not in ("blocked", "failed"):
                    raise RuntimeError(f"No publication. Receipt status was {status}")
                print(f"Offline receipt {status}. No publication exported.")
                return
            if args.offline:
                raise RuntimeError("An offline run unexpectedly reached publication")

            version = MachineInvestigationVersion.model_validate(row["version"])
            run = InvestigationRunResult.model_validate(row["result"])
            selection = {
                "investigations": [
                    {
                        "slug": "england-drought",
                        "title": "England’s November drought reports",
                        "question": (
                            "What did the Environment Agency report about drought in England "
                            "through 19 November 2026?"
                        ),
                        "summary": (
                            "Explore three weekly reports and the agency index that connects "
                            "them. The pages represent one publisher’s account of the period."
                        ),
                        "versions": [
                            {
                                "record_id": row["version_record_id"],
                                "source_urls": [artifact.source_url for artifact in run.artifacts],
                                "relationship_ids": [
                                    item.relationship_id for item in version.relationships
                                ],
                            }
                        ],
                    }
                ],
            }
            catalog = export_catalog(conn, CatalogApproval.model_validate(selection), {})
        public_text = str(catalog)
        for private in (
            receipt["receipt_id"],
            receipt["private_token"],
            "Private rehearsal note",
            run.run_id,
        ):
            if private in public_text:
                raise RuntimeError("A private field reached the projection")
        write_catalog(args.output, catalog)
        if args.verify_backup:
            verify_backup(settings, version.machine_version_id)
            print("PostgreSQL logical backup restored the same immutable V1.")
        print(
            f"Local rehearsal only. {len(run.artifacts)} pages, "
            f"{len(version.relationships)} relationships, {run.budget.http_requests} HTTP attempts."
        )
    print("The pilot verified schema removal and stopped its dedicated database.")


if __name__ == "__main__":
    main()
