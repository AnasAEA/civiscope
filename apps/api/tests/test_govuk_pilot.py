"""Unit and Postgres integration tests for the controlled GOV.UK live-pilot profile."""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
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
    govuk_pilot_request,
    is_govuk_pilot_seed,
    is_trusted_govuk_pilot_request,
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


def test_live_pilot_is_disabled_by_default_and_separated_from_synthetic_profile():
    default_cfg = settings()
    assert default_cfg.live_pilot_enabled is False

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

    # When enabled, only (GOVUK_PILOT_COLLECTION_ID, GOVUK_PILOT_SEED) is accepted for live runs.
    enabled_cfg = settings(live_pilot_enabled=True)
    client_enabled = TestClient(create_app(enabled_cfg))
    # Synthetic seed under live collection is rejected.
    assert (
        client_enabled.post(
            "/reports",
            json=pilot_submission(submitted_url="http://checkpoint.example/news/water-notice"),
        ).status_code
        == 422
    )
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
    # Hosted environment still refuses intake even if live_pilot_enabled is set.
    hosted_client = TestClient(
        create_app(settings(checkpoint_environment="hosted", live_pilot_enabled=True))
    )
    assert hosted_client.post("/reports", json=pilot_submission()).status_code == 503


def test_govuk_pilot_request_and_trust_guards():
    job_id, report_id = str(uuid4()), str(uuid4())
    assert is_govuk_pilot_seed(GOVUK_PILOT_SEED) is True
    assert is_govuk_pilot_seed("https://www.gov.uk/government/news/example") is False
    assert is_govuk_pilot_seed(None) is False

    req = govuk_pilot_request(job_id, report_id, GOVUK_PILOT_SEED)
    assert req.source_policy == GOVUK_POLICY.ref
    assert req.max_depth == GOVUK_PILOT_MAX_DEPTH
    assert req.budget == GOVUK_PILOT_BUDGET
    assert is_trusted_govuk_pilot_request(req) is True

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
def test_govuk_pilot_end_to_end_pipeline_and_finite_retention(database, monkeypatch):
    pilot_db = database.model_copy(
        update={"live_pilot_enabled": True, "live_pilot_retention_seconds": 3600}
    )
    client = TestClient(create_app(pilot_db))

    # Keep a synthetic report in the same schema to verify retention purge never touches it.
    syn_resp = client.post("/reports", json=submission())
    assert syn_resp.status_code == 202
    syn_accepted = syn_resp.json()
    assert asyncio.run(worker.run_once(pilot_db)) is True

    # Submit the approved GOV.UK pilot seed.
    payload = pilot_submission()
    resp = client.post("/reports", json=payload)
    assert resp.status_code == 202
    accepted = resp.json()
    receipt_url = f"/receipts/{accepted['receipt_id']}"
    auth = {"Authorization": f"Bearer {accepted['private_token']}"}

    async def fake_collect_govuk_pilot(request, environment, *, live_pilot_enabled=False, **_):
        assert live_pilot_enabled is True
        assert environment == "test"
        return _sample_govuk_run(request.run_id, request.investigation_id)

    monkeypatch.setattr(worker, "collect_govuk_pilot", fake_collect_govuk_pilot)
    assert asyncio.run(worker.run_once(pilot_db)) is True

    got = client.get(receipt_url, headers=auth)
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

    # Every supporting span quotes the exact character offsets of the stored artifact text.
    texts = {}
    for ref in inv.artifacts:
        art_resp = client.get(f"{receipt_url}/artifacts/{ref.version_id}", headers=auth)
        assert art_resp.status_code == 200
        art = ArtifactVersion.model_validate(art_resp.json())
        assert art.provenance.connector is ConnectorKind.PUBLIC
        assert art.provenance.source_policy == GOVUK_POLICY.ref
        texts[ref.version_id] = art.text
    for rel in inv.relationships:
        for span in rel.supporting_spans:
            assert texts[span.artifact_version_id][span.start : span.end] == span.quote

    # Finite retention: purge live-pilot records and verify synthetic records remain untouched.
    purged = checkpoint_store.purge_live_pilot(pilot_db, max_age_seconds=0)
    assert purged == 1
    assert client.get(receipt_url, headers=auth).status_code == 404
    for ref in inv.artifacts:
        art_url = f"{receipt_url}/artifacts/{ref.version_id}"
        assert client.get(art_url, headers=auth).status_code == 404

    with checkpoint_store.connection(pilot_db) as conn:
        live_reports = conn.execute(
            "SELECT count(*) AS n FROM reports WHERE collection_id = %s",
            (GOVUK_PILOT_COLLECTION_ID,),
        ).fetchone()["n"]
        live_artifacts = conn.execute(
            """SELECT count(*) AS n FROM artifact_versions
               WHERE artifact->'provenance'->'source_policy'->>'policy_id' = %s""",
            (GOVUK_POLICY.policy_id,),
        ).fetchone()["n"]
        assert live_reports == 0
        assert live_artifacts == 0

    # The synthetic receipt in the same database is still readable.
    syn_got = client.get(
        f"/receipts/{syn_accepted['receipt_id']}",
        headers={"Authorization": f"Bearer {syn_accepted['private_token']}"},
    )
    assert syn_got.status_code == 200
    assert syn_got.json()["machine_version"]["fixture"] is True
