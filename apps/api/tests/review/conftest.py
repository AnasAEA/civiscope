"""Contract fixtures for unpublished #38 dependencies, not its migration or worker."""

import asyncio
import os
import secrets
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.types.json import Jsonb
from test_checkpoint import settings, submission

from civiscope_api import checkpoint_store
from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus
from civiscope_api.contracts import ReportSubmission
from civiscope_api.investigation import analyze_evidence, assemble_investigation
from civiscope_api.investigation.retrieval import SeedAnchoredBM25
from civiscope_api.main import create_app
from civiscope_api.receipts import ReportAccepted, receipt_token, token_digest
from civiscope_api.review.schema import create_correction_tables, create_principals
from civiscope_api.review.store import AppliedAttributions


class FixtureIntegration:
    """A transaction spy and manifest reader; does not implement #38 queue/publication."""

    def load_attributions(self, conn, investigation_id, applied_job_id):
        row = conn.execute(
            """SELECT manifest FROM fixture_applied_inputs
               WHERE investigation_id = %s AND job_id = %s""",
            (investigation_id, applied_job_id),
        ).fetchone()
        manifest = row["manifest"]
        return AppliedAttributions(
            investigation_id,
            applied_job_id,
            frozenset(UUID(c) for c in manifest["contribution_ids"]),
            {
                v: frozenset(UUID(p) if p else None for p in authors)
                for v, authors in manifest["artifact_contributors"].items()
            },
        )

    def request_reassembly(self, conn, investigation_id, expected_revision):
        row = conn.execute(
            """UPDATE investigations SET revision = revision + 1
               WHERE id = %s AND revision = %s RETURNING revision""",
            (investigation_id, expected_revision),
        ).fetchone()
        assert row is not None
        conn.execute(
            "INSERT INTO fixture_update_requests VALUES (%s, %s)",
            (investigation_id, row["revision"]),
        )
        return row["revision"]


@pytest.fixture
def review_database():
    url = os.environ.get("CIVISCOPE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CIVISCOPE_TEST_DATABASE_URL for reviewer PostgreSQL acceptance tests")
    schema = f"review_test_{uuid4().hex}"
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    query["options"] = f"-csearch_path={schema}"
    scoped = urlunsplit(parts._replace(query=urlencode(query)))
    config = settings(database_url=scoped, development_identity_enabled=True)
    migration = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = scoped
    from civiscope_api.settings import get_settings

    get_settings.cache_clear()
    try:
        command.upgrade(migration, "0004_content_version_ids")
        with checkpoint_store.connection(config) as conn:
            create_principals(conn)
            # Only the shared columns #18 reads. Replace with #38's migration when published.
            conn.execute("""
                CREATE TABLE investigations (
                    id uuid PRIMARY KEY, collection_id text NOT NULL,
                    current_version_record_id uuid, revision bigint NOT NULL DEFAULT 1,
                    applied_revision bigint NOT NULL DEFAULT 1,
                    applied_job_id uuid REFERENCES investigation_jobs(id)
                );
                CREATE TABLE machine_versions (
                    version_record_id uuid PRIMARY KEY,
                    investigation_id uuid NOT NULL REFERENCES investigations(id),
                    machine_version_id text NOT NULL, version jsonb NOT NULL,
                    UNIQUE(investigation_id, version_record_id)
                );
                CREATE TABLE contributions (
                    id uuid PRIMARY KEY,
                    investigation_id uuid NOT NULL REFERENCES investigations(id),
                    report_id uuid NOT NULL UNIQUE REFERENCES reports(id),
                    contributor_principal_id uuid REFERENCES principals(id)
                );
                CREATE TABLE invitation_capabilities (
                    id uuid PRIMARY KEY, investigation_id uuid REFERENCES investigations(id),
                    token_digest text NOT NULL UNIQUE, revoked_at timestamptz,
                    expires_at timestamptz NOT NULL
                );
                CREATE TABLE fixture_applied_inputs (
                    investigation_id uuid PRIMARY KEY, job_id uuid, manifest jsonb NOT NULL
                );
                CREATE TABLE fixture_update_requests (
                    investigation_id uuid, revision bigint, PRIMARY KEY(investigation_id, revision)
                );
            """)
            create_correction_tables(conn)
        yield config
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        get_settings.cache_clear()
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def case(review_database):
    config = review_database
    report = submission(submitted_url="http://eco-lanceur.example/scandale_boue_bleue.html")
    validated = ReportSubmission.model_validate(report)
    investigation_id, job_id, receipt_id = uuid4(), uuid4(), uuid4()
    accepted = ReportAccepted(
        receipt_id=receipt_id,
        private_token=receipt_token(receipt_id, config.receipt_signing_key.get_secret_value()),
    )
    actors = {
        name: uuid4()
        for name in ("reporter", "contributor", "manager", "reviewer", "reader", "service")
    }
    tokens = {name: "prn_" + secrets.token_urlsafe(32) for name in actors}
    with checkpoint_store.connection(config) as conn:
        conn.execute(
            """INSERT INTO reports
               (id, collection_id, idempotency_key, payload_fingerprint, submission)
               VALUES (%s, %s, %s, %s, %s)""",
            (
                investigation_id,
                validated.collection_id,
                validated.idempotency_key,
                validated.payload_fingerprint(),
                Jsonb(report),
            ),
        )
        conn.execute(
            "INSERT INTO investigation_jobs (id, report_id, request) VALUES (%s, %s, '{}')",
            (job_id, investigation_id),
        )
        conn.execute(
            "INSERT INTO receipts (id, report_id, job_id, token_digest) VALUES (%s, %s, %s, %s)",
            (receipt_id, investigation_id, job_id, token_digest(accepted.private_token)),
        )
        conn.execute(
            """INSERT INTO investigations(id, collection_id, applied_job_id)
               VALUES (%s, 'checkpoint-fixture', %s)""",
            (investigation_id, job_id),
        )
        for name, principal_id in actors.items():
            conn.execute(
                "INSERT INTO principals VALUES (%s, %s, %s, true, true)",
                (
                    principal_id,
                    "service" if name == "service" else "human",
                    token_digest(tokens[name]),
                ),
            )
        for name in actors:
            permissions = ["investigation:read"]
            if name in ("reviewer", "reporter", "contributor", "service"):
                permissions.append("correction:write")
            if name == "manager":
                permissions.append("invitation:manage")
            for permission in permissions:
                conn.execute(
                    "INSERT INTO principal_permissions VALUES (%s, %s, %s, %s, NULL)",
                    (uuid4(), actors[name], permission, investigation_id),
                )
    request = acquisition_request(str(job_id), str(investigation_id), report["submitted_url"])
    acquisition = asyncio.run(collect_corpus(request, "test"))
    analysis = analyze_evidence(acquisition.artifacts, SeedAnchoredBM25())
    version = assemble_investigation(acquisition, analysis)
    target = next(r for r in version.relationships if r.basis == "machine_inferred")
    version_record_id, contribution_id = uuid4(), uuid4()
    manifest = {
        "contribution_ids": [str(contribution_id)],
        "artifact_contributors": {
            a.version_id: [str(actors["reporter"])] for a in acquisition.artifacts
        },
    }
    with checkpoint_store.connection(config) as conn:
        conn.execute(
            "INSERT INTO machine_versions VALUES (%s, %s, %s, %s)",
            (
                version_record_id,
                investigation_id,
                version.machine_version_id,
                Jsonb(version.model_dump(mode="json")),
            ),
        )
        conn.execute(
            "UPDATE investigations SET current_version_record_id = %s WHERE id = %s",
            (version_record_id, investigation_id),
        )
        conn.execute(
            "INSERT INTO contributions VALUES (%s, %s, %s, %s)",
            (contribution_id, investigation_id, investigation_id, actors["reporter"]),
        )
        conn.execute(
            "INSERT INTO fixture_applied_inputs VALUES (%s, %s, %s)",
            (investigation_id, job_id, Jsonb(manifest)),
        )
    integration = FixtureIntegration()
    client = TestClient(
        create_app(config, correction_integration=integration), client=("127.0.0.1", 50000)
    )
    return SimpleNamespace(
        settings=config,
        accepted=accepted,
        actors=actors,
        tokens=tokens,
        id=investigation_id,
        job_id=job_id,
        record_id=version_record_id,
        acquisition=acquisition,
        analysis=analysis,
        version=version,
        target=target,
        manifest=manifest,
        integration=integration,
        client=client,
        path=f"/investigations/{investigation_id}/corrections",
    )
