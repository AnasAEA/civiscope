"""Produce the public-safe fictional training export on a disposable database."""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from civiscope_api import worker
from civiscope_api.checkpoint_store import connection
from civiscope_api.main import create_app
from civiscope_api.publication_export import (
    CatalogApproval,
    PublicationRefusal,
    export_catalog,
    write_catalog,
)
from civiscope_api.review.bootstrap import provision
from civiscope_api.settings import Settings

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT / "tests"))
from test_citizen_update_loop_integration import (  # noqa: E402
    ENGLISH,
    as_actor,
    contribution,
    correction_for,
    get,
    path_of,
    verify_citations,
    work,
)
from test_evidence_requests_integration import invite_for  # noqa: E402


def snapshot(client, path, reviewer, state):
    record = state["current_version"]
    history_url = f"{path}/versions/{record['version_record_id']}"
    verify_citations(client, history_url, record["version"], reviewer)
    return get(client, history_url, reviewer), get(
        client, f"{history_url}/evidence-requests", reviewer
    )


def record_story(settings, client, bundle):
    path, reviewer = path_of(bundle), as_actor(bundle, "reviewer")
    work(settings)
    first, requests1 = snapshot(client, path, reviewer, get(client, path, reviewer))
    request = next(
        item
        for item in requests1["requests"]
        if item["kind"] == "insufficient_independent_corroboration"
    )
    invited = invite_for(client, bundle, request_id=request["request_id"])
    assert invited.status_code == 201
    accepted = contribution(
        client,
        bundle,
        invited.json(),
        ENGLISH,
        evidence_request_id=request["request_id"],
    )
    assert accepted.status_code == 202
    work(settings)
    state = get(client, path, reviewer)
    second, requests2 = snapshot(client, path, reviewer, state)
    added = set(second["version"]["changes"]["added_artifact_versions"])
    assert len(added) == 1
    addressed = next(
        item for item in requests2["requests"] if item["request_id"] == request["request_id"]
    )
    assert addressed["gap"]["state"] == "open"
    assert any(
        item["artifact_version_id"] in added and item["collection"] == "stored"
        for item in addressed["candidate"]["items"]
    )
    index = next(
        index
        for index, item in enumerate(second["version"]["relationships"])
        if item["basis"] == "machine_inferred"
        and added.intersection((item["source_version_id"], item["target_version_id"]))
    )
    correction = correction_for(state, index)
    response = client.post(path + "/corrections", json=correction, headers=reviewer)
    assert response.status_code == 202
    event = response.json()["correction"]
    work(settings, count=1)
    third, requests3 = snapshot(client, path, reviewer, get(client, path, reviewer))
    assert third["version"]["changes"]["removed_relationships"] == [correction["relationship_id"]]
    assert [first["sequence"], second["sequence"], third["sequence"]] == [1, 2, 3]
    for saved, requests in ((first, requests1), (second, requests2)):
        url = f"{path}/versions/{saved['version_record_id']}"
        assert get(client, url, reviewer) == saved
        assert get(client, url + "/evidence-requests", reviewer) == requests
    return [(first, requests1), (second, requests2), (third, requests3)], event


def approved_version(record, requests, event):
    version = record["version"]
    return {
        "record_id": record["version_record_id"],
        "source_urls": [item["source_url"] for item in version["artifacts"]],
        "relationship_ids": [item["relationship_id"] for item in record["relationship_refs"]],
        "request_ids": [
            item["request_id"]
            for item in requests["requests"]
            if item["target"] is None or item["target"]["url"]
        ],
        "corrections": (
            [{"event_id": event["correction_id"], "note": event["reason"]}] if event else []
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    dsn = os.environ["CIVISCOPE_SHOWCASE_DATABASE_URL"]
    settings = Settings(
        _env_file=None,
        database_url=dsn,
        checkpoint_enabled=True,
        checkpoint_environment="test",
        development_identity_enabled=True,
        receipt_signing_key="fictional-showcase-local-receipts-only",
        retrieval_mode="bm25",
    )
    if (
        len(settings.database_url.hosts()) != 1
        or settings.database_url.hosts()[0]["host"] != "127.0.0.1"
    ):
        parser.error("the showcase requires a dedicated loopback database")
    with connection(settings) as conn:
        if conn.execute(
            "SELECT count(*) AS n FROM pg_tables WHERE schemaname = 'public'"
        ).fetchone()["n"]:
            parser.error("the showcase requires an empty disposable database")
    os.environ["DATABASE_URL"] = dsn
    command.upgrade(Config(str(API_ROOT / "alembic.ini")), "head")
    with TemporaryDirectory() as private:
        bundle_path = Path(private) / "local-bundle.json"
        provision(settings, bundle_path)
        bundle = json.loads(bundle_path.read_text())
        bundle_path.unlink()
    try:
        with TestClient(create_app(settings), client=("127.0.0.1", 50123)) as client:
            history, event = record_story(settings, client, bundle)
    finally:
        worker._ANALYSIS.stop()

    approval = CatalogApproval.model_validate(
        {
            "investigations": [
                {
                    "slug": "fictional-blue-sludge",
                    "title": "The blue sludge story (fictional)",
                    "question": (
                        "How did a fictional story about blue sludge spread across publications?"
                    ),
                    "summary": (
                        "A training scenario showing a report, a citizen contribution "
                        "and a reviewer correction."
                    ),
                    "versions": [
                        approved_version(
                            record, requests, event if record["sequence"] == 3 else None
                        )
                        for record, requests in history
                    ],
                }
            ]
        }
    )
    request_sets = {record["version_record_id"]: requests for record, requests in history}
    with connection(settings) as conn:
        # Start the export snapshot after the connection's environment check.
        conn.rollback()
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            export_catalog(conn, approval, request_sets)
        except PublicationRefusal:
            pass
        else:
            raise AssertionError("The live exporter accepted fictional material")
        catalog = export_catalog(conn, approval, request_sets, fictional=True)
    versions = catalog["investigations"][0]["versions"]
    assert [len(item["sources"]) for item in versions] == [6, 7, 7]
    assert versions[2]["corrections"][0]["state"] == "included"
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "fictional-showcase.json"
    write_catalog(path, catalog)
    artifact = path.read_bytes()
    for private_marker in (
        b"private_token",
        b"credential_digest",
        b"author_id",
        b"receipt_id",
        b"inv_",
    ):
        assert private_marker not in artifact
    assert not any(
        actor["credential"].encode() in artifact for actor in bundle["principals"].values()
    )
    manifest = {
        "contract": catalog["contract"],
        "sha256": hashlib.sha256(artifact).hexdigest(),
        "bytes": len(artifact),
        "history_verified": True,
        "live_export_refused": True,
        "versions": [
            {
                "number": item["number"],
                "machine_id": item["machine_id"],
                "sources": len(item["sources"]),
                "relationships": len(item["relationships"]),
                "quotes": sum(len(rel["citations"]) for rel in item["relationships"]),
                "requests": item["requests"],
                "corrections": item["corrections"],
            }
            for item in versions
        ],
    }
    write_catalog(args.output / "fictional-showcase-manifest.json", manifest)
    print("Exported the fictional training scenario with three immutable versions.")


if __name__ == "__main__":
    main()
