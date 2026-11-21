"""Unit and Postgres integration tests for the controlled GOV.UK live-pilot profile."""

import asyncio
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import ValidationError
from test_checkpoint import settings, submission

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import fixture_boundary, public_boundary
from civiscope_api.acquisition.extract import EXTRACTION_METHOD
from civiscope_api.acquisition.govuk import (
    GOVUK_INDEX,
    GOVUK_PILOT_BUDGET,
    GOVUK_PILOT_COLLECTION_ID,
    GOVUK_PILOT_MAX_DEPTH,
    GOVUK_PILOT_SEED,
    GOVUK_POLICY,
    collect_govuk_pilot,
    drop_pilot_schema,
    govuk_pilot_request,
    is_govuk_pilot_seed,
    is_isolated_live_pilot_schema,
    is_trusted_govuk_pilot_request,
    isolated_schema_url,
    provision_pilot_schema,
)
from civiscope_api.checkpoint_corpus import COLLECTION_ID
from civiscope_api.contracts import (
    AcquisitionResult,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DeclaredDate,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    InvestigationRunResult,
    MachineInvestigationVersion,
    Passage,
    ProvenanceRef,
    ReportSubmission,
    ResponseMetadata,
    RunStatus,
    SourcePolicyRef,
    StopReason,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.main import create_app

PILOT_SCHEMA_SAMPLE = "govuk_live_pilot_unit01"


def pilot_submission(**overrides) -> dict:
    base = {
        "collection_id": GOVUK_PILOT_COLLECTION_ID,
        "submitted_url": GOVUK_PILOT_SEED,
        "contributor": {
            "session_ref": "pilot-test-session",
            "note": "Controlled live-pilot test submission.",
        },
        "idempotency_key": f"pilot-key-{uuid4().hex}",
    }
    return {**base, **overrides}


def _sample_govuk_run(run_id: str, investigation_id: str) -> InvestigationRunResult:
    """Offline run result shaped like a completed GOV.UK pilot collection for pipeline tests."""
    request = govuk_pilot_request(run_id, investigation_id, GOVUK_PILOT_SEED)
    collected_at = datetime(2026, 11, 21, 8, 30, tzinfo=UTC)
    pages = [
        (
            GOVUK_PILOT_SEED,
            DiscoveryMethod.SEED,
            None,
            0,
            "Synthetic unit-test title for the approved pilot seed",
            (
                "Synthetic unit-test title for the approved pilot seed\n"
                "Synthetic shared passage used only in offline pipeline unit tests to verify "
                "exact span offsets and BM25 retrieval.\n"
                "Synthetic seed paragraph discussing energy infrastructure and disinformation."
            ),
            "2026-02-04T11:36:00+00:00",
        ),
        (
            "https://www.gov.uk/government/speeches/synthetic-second-page-for-unit-test",
            DiscoveryMethod.SEARCH_INDEX,
            GOVUK_INDEX.url("synthetic query terms"),
            1,
            "Synthetic unit-test title for the discovered speech",
            (
                "Synthetic unit-test title for the discovered speech\n"
                "Synthetic shared passage used only in offline pipeline unit tests to verify "
                "exact span offsets and BM25 retrieval.\n"
                "Synthetic discovered paragraph discussing energy infrastructure and ceasefire."
            ),
            "2026-01-21T16:10:00+00:00",
        ),
    ]
    artifacts: list[ArtifactVersion] = []
    acquisitions: list[AcquisitionResult] = []
    for url, method, parent_url, depth, title, text, raw_date in pages:
        lines = text.split("\n")
        passages = []
        cursor = 0
        for idx, line in enumerate(lines):
            end = cursor + len(line)
            passages.append(Passage(passage_id=f"p{idx:04d}", start=cursor, end=end))
            cursor = end + 1
        art_id = artifact_id_for(url)
        t_digest = text_digest(text)
        c_digest = sha256_digest(text.encode())
        v_id = artifact_version_id_for(art_id, t_digest, EXTRACTION_METHOD)
        declared = DeclaredDate(
            raw=raw_date,
            parsed=datetime.fromisoformat(raw_date),
            source_field="json-ld:datePublished",
        )
        artifacts.append(
            ArtifactVersion(
                artifact_id=art_id,
                version_id=v_id,
                source_url=url,
                provenance=ProvenanceRef(
                    run_id=run_id,
                    requested_url=url,
                    collected_at=collected_at,
                    connector=ConnectorKind.PUBLIC,
                    source_policy=GOVUK_POLICY.ref,
                    discovery_method=method,
                ),
                title=title,
                language="en",
                text=text,
                passages=tuple(passages),
                extraction=EXTRACTION_METHOD,
                content_digest=c_digest,
                text_digest=t_digest,
                declared_published_at=declared,
            )
        )
        acquisitions.append(
            AcquisitionResult(
                requested_url=url,
                final_url=url,
                discovery_method=method,
                discovery_parent_url=parent_url,
                depth=depth,
                connector=ConnectorKind.PUBLIC,
                source_policy=GOVUK_POLICY.ref,
                collected_at=collected_at,
                fetch_status=FetchStatus.FETCHED,
                extraction_status=ExtractionStatus.EXTRACTED,
                response=ResponseMetadata(
                    http_status=200,
                    content_type="text/html; charset=utf-8",
                    body_bytes=len(text.encode()),
                    attempts=1,
                ),
                artifact_version_id=v_id,
                content_digest=c_digest,
                title=title,
                excerpt=text[:280],
                declared_published_at=declared,
            )
        )
    return InvestigationRunResult(
        request=request,
        connector=ConnectorKind.PUBLIC,
        status=RunStatus.COMPLETE,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=collected_at,
        finished_at=collected_at,
        budget=BudgetConsumption(
            page_fetch_attempts=2,
            discovery_requests=3,
            retries=0,
            robots_requests=1,
            http_requests=6,
            bytes_received=2048,
            elapsed_seconds=2.5,
        ),
        acquisitions=tuple(acquisitions),
        artifacts=tuple(artifacts),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Collection was limited to policy govuk-news (2026-11-13).",
            ),
        ),
    )


def _with_role_credentials(url: str, role: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    port = f":{parts.port}" if parts.port else ""
    return urlunsplit(parts._replace(netloc=f"{role}:{password}@{host}{port}"))


def test_live_pilot_is_disabled_by_default_and_separated_from_synthetic_profile():
    default_cfg = settings()
    assert default_cfg.live_pilot_enabled is False
    assert default_cfg.live_pilot_schema is None

    # Default config rejects the GOV.UK pilot collection and seed.
    client_default = TestClient(create_app(default_cfg))
    assert client_default.post("/reports", json=pilot_submission()).status_code == 422
    assert (
        client_default.post(
            "/reports",
            json=pilot_submission(collection_id=COLLECTION_ID),
        ).status_code
        == 422
    )

    # Enabling live pilot without an isolated schema, in hosted mode, or with development identity
    # is rejected at startup.
    with pytest.raises(ValueError, match="isolated live_pilot_schema"):
        create_app(settings(live_pilot_enabled=True))
    with pytest.raises(ValueError, match="isolated live_pilot_schema"):
        create_app(
            settings(
                checkpoint_environment="hosted",
                live_pilot_enabled=True,
                live_pilot_schema=PILOT_SCHEMA_SAMPLE,
            )
        )
    with pytest.raises(ValueError, match="cannot share a process with development identity"):
        create_app(
            settings(
                live_pilot_enabled=True,
                live_pilot_schema=PILOT_SCHEMA_SAMPLE,
                development_identity_enabled=True,
            )
        )
    with pytest.raises(ValueError, match="cannot share a process with development identity"):
        worker.require_checkpoint(
            settings(
                live_pilot_enabled=True,
                live_pilot_schema=PILOT_SCHEMA_SAMPLE,
                development_identity_enabled=True,
            )
        )
    # 63-byte schema name is valid; 64/65-byte names are rejected to prevent PG identifier
    # truncation collisions.
    schema_63 = "govuk_live_pilot_" + "a" * 46
    assert len(schema_63) == 63
    assert is_isolated_live_pilot_schema(schema_63) is True
    assert settings(live_pilot_enabled=True, live_pilot_schema=schema_63).live_pilot_schema == (
        schema_63
    )
    for bad_schema in (
        "public",
        "checkpoint_test_abc123",
        "govuk_live_pilot_BAD",
        "govuk",
        "govuk_live_pilot_" + "a" * 47,
        "govuk_live_pilot_" + "a" * 48,
    ):
        assert is_isolated_live_pilot_schema(bad_schema) is False
        with pytest.raises(ValidationError):
            settings(live_pilot_enabled=True, live_pilot_schema=bad_schema)
        with pytest.raises(ValueError, match="refusing to drop non-pilot schema"):
            drop_pilot_schema("postgresql://local:placeholder@127.0.0.1:1/local", bad_schema)

    # When enabled with an isolated schema, only (GOVUK_PILOT_COLLECTION_ID, GOVUK_PILOT_SEED) is
    # accepted; synthetic submissions and unapproved URLs are rejected.
    enabled_cfg = settings(live_pilot_enabled=True, live_pilot_schema=PILOT_SCHEMA_SAMPLE)
    client_enabled = TestClient(create_app(enabled_cfg))
    # Synthetic seed under live collection is rejected.
    assert (
        client_enabled.post(
            "/reports",
            json=pilot_submission(submitted_url="http://checkpoint.example/news/water-notice"),
        ).status_code
        == 422
    )
    # Synthetic submission on a live-pilot instance is rejected (strict profile isolation).
    assert client_enabled.post("/reports", json=submission()).status_code == 422
    # Live seed under synthetic collection is rejected.
    assert (
        client_enabled.post(
            "/reports",
            json=submission(submitted_url=GOVUK_PILOT_SEED),
        ).status_code
        == 422
    )
    # Another in-policy GOV.UK URL that is not the single approved pilot seed is rejected.
    assert (
        client_enabled.post(
            "/reports",
            json=pilot_submission(
                submitted_url="https://www.gov.uk/government/news/other-unapproved-seed"
            ),
        ).status_code
        == 422
    )
    # Reviewer routes are disabled on live-pilot instances.
    assert client_enabled.get(f"/investigations/{uuid4()}").status_code == 503


def test_govuk_pilot_request_lease_and_trust_guards():
    job_id, report_id = str(uuid4()), str(uuid4())
    assert is_govuk_pilot_seed(GOVUK_PILOT_SEED) is True
    assert is_govuk_pilot_seed("https://www.gov.uk/government/news/example") is False
    assert is_govuk_pilot_seed(None) is False
    assert is_isolated_live_pilot_schema(PILOT_SCHEMA_SAMPLE) is True

    req = govuk_pilot_request(job_id, report_id, GOVUK_PILOT_SEED)
    assert req.source_policy == GOVUK_POLICY.ref
    assert req.max_depth == GOVUK_PILOT_MAX_DEPTH
    assert req.budget == GOVUK_PILOT_BUDGET
    assert is_trusted_govuk_pilot_request(req) is True

    # Live contribution jobs get LIVE_LEASE_SECONDS; reassembly and synthetic jobs keep 30s.
    assert (
        checkpoint_store.lease_seconds_for(
            {"kind": "contribution", "request": req.model_dump(mode="json")}
        )
        == checkpoint_store.LIVE_LEASE_SECONDS
    )
    assert (
        checkpoint_store.lease_seconds_for(
            {"kind": "reassemble", "request": req.model_dump(mode="json")}
        )
        == checkpoint_store.LEASE_SECONDS
    )

    with pytest.raises(ValueError, match="not the approved GOV.UK pilot seed"):
        govuk_pilot_request(job_id, report_id, "https://www.gov.uk/government/news/other")

    for mutation in (
        {"seed_url": "https://www.gov.uk/government/news/other"},
        {"source_policy": SourcePolicyRef(policy_id="govuk-news", version="2099-01-01")},
        {"max_depth": 3},
        {"budget": GOVUK_PILOT_BUDGET.model_copy(update={"max_page_fetches": 20})},
    ):
        tampered = req.model_copy(update=mutation)
        assert is_trusted_govuk_pilot_request(tampered) is False
        with pytest.raises(ValueError, match="differs from trusted GOV.UK pilot configuration"):
            asyncio.run(collect_govuk_pilot(tampered, "test", live_pilot_enabled=True))

    with pytest.raises(ValueError, match="explicit development/test opt-in"):
        asyncio.run(collect_govuk_pilot(req, "test", live_pilot_enabled=False))
    with pytest.raises(ValueError, match="explicit development/test opt-in"):
        asyncio.run(collect_govuk_pilot(req, "hosted", live_pilot_enabled=True))

    fb = fixture_boundary({"town-a.example": "127.0.0.1:8901"}, environment="test")
    with pytest.raises(ValueError, match="public network boundary"):
        asyncio.run(collect_govuk_pilot(req, "test", live_pilot_enabled=True, boundary=fb))


@pytest.mark.parametrize(
    "bad_ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.1",
        "64:ff9b::127.0.0.1",
    ],
)
def test_govuk_pilot_public_boundary_refuses_non_public_dns_resolution(bad_ip: str):
    req = govuk_pilot_request(str(uuid4()), str(uuid4()), GOVUK_PILOT_SEED)
    calls: list[tuple[str, int]] = []

    async def poisoned_lookup(host: str, port: int) -> list[str]:
        calls.append((host, port))
        return [bad_ip]

    result = asyncio.run(
        collect_govuk_pilot(
            req,
            "test",
            live_pilot_enabled=True,
            boundary=public_boundary(lookup=poisoned_lookup),
        )
    )
    assert calls
    assert result.status is RunStatus.BLOCKED
    assert result.stop_reason is StopReason.SEED_NOT_PERMITTED
    assert result.budget.page_fetch_attempts == 0
    assert result.budget.bytes_received == 0
    assert len(result.artifacts) == 0
    assert any(
        "outside the network boundary; nothing was sent" in lim.detail
        for lim in result.coverage_limitations
    )


@pytest.mark.integration
def test_govuk_pilot_isolated_schema_runtime_role_and_operator_cleanup(database, monkeypatch):
    """End-to-end live-pilot flow in an operator-owned disposable schema under a restricted
    non-owner runtime role, alongside an untouched synthetic schema with immutable history."""
    import os

    owner_base_url = os.environ["CIVISCOPE_TEST_DATABASE_URL"]
    # 1. Populate the synthetic schema with an investigation and immutable machine version record.
    syn_client = TestClient(create_app(database))
    syn_resp = syn_client.post("/reports", json=submission())
    assert syn_resp.status_code == 202
    syn_accepted = syn_resp.json()
    assert asyncio.run(worker.run_once(database)) is True  # contribution
    assert asyncio.run(worker.run_once(database)) is True  # reassemble -> machine_versions seq 1

    with checkpoint_store.connection(database) as conn:
        syn_schema = conn.execute("SELECT current_schema() AS s").fetchone()["s"]
        syn_mv_before = conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"]
        assert syn_mv_before == 1

    # 2. Attempting to submit or read across profiles against the synthetic schema fails closed.
    misconfigured = database.model_copy(
        update={"live_pilot_enabled": True, "live_pilot_schema": PILOT_SCHEMA_SAMPLE}
    )
    misconfigured_client = TestClient(create_app(misconfigured))
    assert misconfigured_client.post("/reports", json=pilot_submission()).status_code == 503
    assert (
        misconfigured_client.get(
            f"/receipts/{syn_accepted['receipt_id']}",
            headers={"Authorization": f"Bearer {syn_accepted['private_token']}"},
        ).status_code
        == 503
    )
    with pytest.raises(checkpoint_store.SchemaIsolationError):
        checkpoint_store.claim(misconfigured)
    with checkpoint_store.connection(database) as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM reports WHERE collection_id = %s",
                (GOVUK_PILOT_COLLECTION_ID,),
            ).fetchone()["n"]
            == 0
        )

    # 3. Operator creates a restricted runtime role and provisions an isolated pilot schema.
    runtime_role = f"pilot_rt_{uuid4().hex[:10]}"
    runtime_password = f"pw_{uuid4().hex}"
    pilot_schema = f"govuk_live_pilot_{uuid4().hex[:12]}"
    with psycopg.connect(owner_base_url, autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(runtime_role), sql.Literal(runtime_password)
            )
        )

    try:
        schema_name, owner_pilot_url = provision_pilot_schema(
            owner_base_url, pilot_schema, runtime_role=runtime_role
        )
        assert schema_name == pilot_schema
        runtime_pilot_url = isolated_schema_url(
            _with_role_credentials(owner_base_url, runtime_role, runtime_password),
            pilot_schema,
        )
        pilot_settings = database.model_copy(
            update={
                "database_url": runtime_pilot_url,
                "live_pilot_enabled": True,
                "live_pilot_schema": pilot_schema,
            }
        )
        pilot_client = TestClient(create_app(pilot_settings))

        # Synthetic writes into the disposable pilot schema are refused at both HTTP and store.
        assert pilot_client.post("/reports", json=submission()).status_code == 422
        with (
            checkpoint_store.connection(pilot_settings) as conn,
            pytest.raises(checkpoint_store.SchemaIsolationError),
        ):
            checkpoint_store.intake(
                conn,
                ReportSubmission.model_validate(submission()),
                pilot_settings.receipt_signing_key.get_secret_value(),
            )

        # Submit the approved GOV.UK pilot seed under the restricted runtime role.
        resp = pilot_client.post("/reports", json=pilot_submission())
        assert resp.status_code == 202
        accepted = resp.json()
        receipt_url = f"/receipts/{accepted['receipt_id']}"
        auth = {"Authorization": f"Bearer {accepted['private_token']}"}

        collect_calls = 0

        async def fake_collect_govuk_pilot(request, environment, *, live_pilot_enabled=False, **_):
            nonlocal collect_calls
            collect_calls += 1
            assert live_pilot_enabled is True
            assert environment == "test"
            return _sample_govuk_run(request.run_id, request.investigation_id)

        monkeypatch.setattr(worker, "collect_govuk_pilot", fake_collect_govuk_pilot)
        # First pass: contribution job collects via collect_govuk_pilot.
        assert asyncio.run(worker.run_once(pilot_settings)) is True
        assert collect_calls == 1
        # Second pass: reassemble job builds union from DB without re-fetching GOV.UK.
        assert asyncio.run(worker.run_once(pilot_settings)) is True
        assert collect_calls == 1
        assert asyncio.run(worker.run_once(pilot_settings)) is False

        # Verify receipt, provenance, exact evidence spans, and immutable machine_versions record 1.
        got = pilot_client.get(receipt_url, headers=auth)
        assert got.status_code == 200
        receipt = got.json()
        assert receipt["status"] == "succeeded"
        assert receipt["machine_version"]["fixture"] is False
        pages = receipt["machine_version"]["pages"]
        assert [p["discovery_method"] for p in pages] == ["seed", "search_index"]
        assert pages[1]["discovered_from_url"].startswith(f"{GOVUK_INDEX.endpoint}?q=")

        inv = MachineInvestigationVersion.model_validate(receipt["investigation"])
        assert inv.generated_by == "machine"
        assert len(inv.artifacts) == 2
        assert any(r.basis == "machine_inferred" for r in inv.relationships)

        texts = {}
        for ref in inv.artifacts:
            art_resp = pilot_client.get(f"{receipt_url}/artifacts/{ref.version_id}", headers=auth)
            assert art_resp.status_code == 200
            art = ArtifactVersion.model_validate(art_resp.json())
            assert art.provenance.connector is ConnectorKind.PUBLIC
            assert art.provenance.source_policy == GOVUK_POLICY.ref
            texts[ref.version_id] = art.text
        for rel in inv.relationships:
            for span in rel.supporting_spans:
                assert texts[span.artifact_version_id][span.start : span.end] == span.quote

        with checkpoint_store.connection(pilot_settings) as conn:
            inv_row = conn.execute(
                "SELECT id, revision, applied_revision, current_version_record_id "
                "FROM investigations"
            ).fetchone()
            assert inv_row["revision"] == 2
            assert inv_row["applied_revision"] == 2
            assert inv_row["current_version_record_id"] is not None
            mv_count = conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"]
            assert mv_count == 1

            # Citizen contribution into a live-pilot investigation is refused.
            with pytest.raises(checkpoint_store.SchemaIsolationError):
                checkpoint_store.contribute(
                    conn,
                    inv_row["id"],
                    ReportSubmission.model_validate(pilot_submission()),
                    pilot_settings.receipt_signing_key.get_secret_value(),
                )

        # Multi-schema search_path bypasses (pilot,syn or syn,pilot) are refused in both modes.
        from urllib.parse import parse_qsl, urlencode

        base_parts = urlsplit(owner_base_url)
        for multi_path, is_live, expected_schema in (
            (f"{pilot_schema},{syn_schema}", True, pilot_schema),
            (f"{syn_schema},{pilot_schema}", False, None),
        ):
            q = dict(parse_qsl(base_parts.query))
            q["options"] = f"-csearch_path={multi_path}"
            multi_url = urlunsplit(base_parts._replace(query=urlencode(q)))
            multi_cfg = database.model_copy(
                update={
                    "database_url": multi_url,
                    "live_pilot_enabled": is_live,
                    "live_pilot_schema": expected_schema,
                }
            )
            with pytest.raises(checkpoint_store.SchemaIsolationError):
                checkpoint_store.claim(multi_cfg)

        # Synthetic client pointed at the pilot schema cannot read live-pilot receipts (503).
        syn_on_pilot = database.model_copy(
            update={"database_url": runtime_pilot_url, "live_pilot_enabled": False}
        )
        syn_on_pilot_client = TestClient(create_app(syn_on_pilot))
        assert syn_on_pilot_client.get(receipt_url, headers=auth).status_code == 503
        with pytest.raises(checkpoint_store.SchemaIsolationError):
            checkpoint_store.claim(syn_on_pilot)

        # 4. Runtime role CANNOT delete immutable history or drop ANY schema.
        for forbidden_sql in (
            sql.SQL("DELETE FROM machine_versions"),
            sql.SQL("DELETE FROM contributions"),
            sql.SQL("DELETE FROM reports"),
            sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(pilot_schema)),
            sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(syn_schema)),
            sql.SQL("DROP SCHEMA public CASCADE"),
        ):
            with (
                psycopg.connect(runtime_pilot_url) as rt_conn,
                pytest.raises(psycopg.errors.InsufficientPrivilege),
            ):
                rt_conn.execute(forbidden_sql)

        # Even the schema owner cannot DELETE from immutable history (append-only triggers).
        with (
            psycopg.connect(owner_pilot_url) as owner_conn,
            pytest.raises(psycopg.errors.RaiseException, match="append-only"),
        ):
            owner_conn.execute("DELETE FROM machine_versions")

        # 5. Operator drops ONLY the isolated pilot schema; synthetic history stays untouched.
        drop_pilot_schema(owner_base_url, pilot_schema)
        with psycopg.connect(owner_base_url) as conn:
            still_there = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = %s)",
                (pilot_schema,),
            ).fetchone()[0]
            assert still_there is False

        syn_got = syn_client.get(
            f"/receipts/{syn_accepted['receipt_id']}",
            headers={"Authorization": f"Bearer {syn_accepted['private_token']}"},
        )
        assert syn_got.status_code == 200
        assert syn_got.json()["machine_version"]["fixture"] is True
        with checkpoint_store.connection(database) as conn:
            assert (
                conn.execute("SELECT count(*) AS n FROM machine_versions").fetchone()["n"]
                == syn_mv_before
            )
    finally:
        drop_pilot_schema(owner_base_url, pilot_schema)
        with psycopg.connect(owner_base_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(runtime_role)))
