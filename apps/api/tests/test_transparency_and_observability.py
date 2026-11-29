"""Regression tests for analysis transparency, export filtering, and worker observability."""

import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from civiscope_api import worker
from civiscope_api.acquisition.extract import EXTRACTION_METHOD
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    AcquisitionResult,
    AnalysisResult,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    InvestigationRunResult,
    OriginRule,
    Passage,
    ProvenanceRef,
    ResponseMetadata,
    RunStatus,
    SourcePolicy,
    StopReason,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.investigation.isolation import AnalysisFailed, AnalysisProcess, AnalysisTimeout
from civiscope_api.investigation.orchestration import (
    BASE_ANALYSIS_LIMITATION,
    assemble_investigation,
)
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION
from civiscope_api.investigation.retrieval import (
    BM25_SCORE_LIMITATION,
    NO_RETRIEVAL_LIMITATION,
    NoRetrieval,
)
from civiscope_api.publication_export import (
    SourceApproval,
    VersionApproval,
    project_version,
    public_analysis_limitations,
)
from civiscope_api.reassembly import ANCHOR_MISSING_LIMITATION
from civiscope_api.retrieval.bm25 import BM25_LIMITATION

NOW = datetime(2026, 11, 29, 18, 0, tzinfo=UTC)


def _sample_row_and_approval(analysis_limitations: tuple[str, ...]):
    url = "https://digital-strategy.ec.europa.eu/en/news/sample-dsa-notice"
    policy = SourcePolicy(
        policy_id="external-public-web",
        version="2026-11-29",
        description="Test policy",
        reuse_purpose="Test",
        allowed_origins=(
            OriginRule(
                scheme="https", host="digital-strategy.ec.europa.eu", path_prefixes=("/en/",)
            ),
        ),
    )
    run_id = f"run_{uuid4().hex[:16]}"
    inv_id = uuid4()
    text = "The European Commission opened formal Digital Services Act proceedings."
    raw = f"<html><body><p>{text}</p></body></html>".encode()
    art_id = artifact_id_for(url)
    cdigest = sha256_digest(raw)
    tdigest = text_digest(text)
    ver_id = artifact_version_id_for(art_id, tdigest, EXTRACTION_METHOD)
    artifact = ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=url,
        title="Sample DSA notice",
        text=text,
        passages=(Passage(passage_id="p0", start=0, end=len(text)),),
        extraction=EXTRACTION_METHOD,
        content_digest=cdigest,
        text_digest=tdigest,
        provenance=ProvenanceRef(
            run_id=run_id,
            requested_url=url,
            connector=ConnectorKind.PUBLIC,
            source_policy=policy.ref,
            discovery_method=DiscoveryMethod.SEED,
            collected_at=NOW,
        ),
    )
    req = AcquisitionRequest(
        run_id=run_id,
        investigation_id=str(inv_id),
        seed_url=url,
        source_policy=policy.ref,
        budget=AcquisitionBudget(
            max_page_fetches=1, max_discovery_requests=0, max_elapsed_seconds=10
        ),
        max_depth=0,
    )
    run = InvestigationRunResult(
        request=req,
        connector=ConnectorKind.PUBLIC,
        status=RunStatus.COMPLETE,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=NOW,
        finished_at=NOW,
        acquisitions=(
            AcquisitionResult(
                requested_url=url,
                final_url=url,
                fetch_status=FetchStatus.FETCHED,
                discovery_method=DiscoveryMethod.SEED,
                depth=0,
                connector=ConnectorKind.PUBLIC,
                source_policy=policy.ref,
                response=ResponseMetadata(
                    http_status=200,
                    content_type="text/html; charset=utf-8",
                    body_bytes=len(raw),
                ),
                extraction_status=ExtractionStatus.EXTRACTED,
                artifact_version_id=ver_id,
                title=artifact.title,
                content_digest=cdigest,
                collected_at=NOW,
            ),
        ),
        artifacts=(artifact,),
        budget=BudgetConsumption(
            page_fetch_attempts=1,
            discovery_requests=0,
            retries=0,
            bytes_received=len(raw),
            elapsed_seconds=0.1,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Bounded by source policy.",
            ),
        ),
    )
    analysis = AnalysisResult(
        method=NoRetrieval().method,
        analysed_version_ids=(ver_id,),
        limitations=(BASE_ANALYSIS_LIMITATION, *analysis_limitations),
    )
    version = assemble_investigation(run, analysis)
    rec_id = uuid4()
    row = {
        "id": rec_id,
        "investigation_id": inv_id,
        "sequence": 1,
        "created_at": NOW,
        "machine_version_id": version.machine_version_id,
        "version": version.model_dump(mode="json"),
        "result": run.model_dump(mode="json"),
        "active_corrections": [],
        "previous_corrections": [],
    }
    approval = VersionApproval(
        record_id=rec_id,
        sources=[
            SourceApproval(
                url=url,
                publisher="European Commission",
                source_type="institutional",
                jurisdiction="EU",
                license_name="CC BY 4.0",
                license_url="https://creativecommons.org/licenses/by/4.0/",
                redistribution="excerpts_allowed",
            )
        ],
        relationship_ids=[],
    )
    return row, approval


def test_public_analysis_limitations_allowlist_and_secret_stripping():
    # Normal BM25 completion adds no extra degradation limitation.
    assert (
        public_analysis_limitations(
            (BASE_ANALYSIS_LIMITATION, BM25_LIMITATION, BM25_SCORE_LIMITATION)
        )
        == []
    )

    # Specific degradation notices map cleanly without duplicating the generic failure note.
    timeout_notes = public_analysis_limitations(
        (BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION, worker.RETRIEVAL_TIMEOUT_LIMITATION)
    )
    assert len(timeout_notes) == 1
    assert "timed out" in timeout_notes[0].lower()
    assert len(timeout_notes[0]) <= 380

    skipped_notes = public_analysis_limitations(
        (BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION, worker.RETRIEVAL_SKIPPED_LIMITATION)
    )
    assert len(skipped_notes) == 1
    assert "skipped" in skipped_notes[0].lower()

    process_notes = public_analysis_limitations(
        (BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION, worker.RETRIEVAL_PROCESS_LIMITATION)
    )
    assert len(process_notes) == 1
    assert "stopped unexpectedly" in process_notes[0].lower()

    generic_notes = public_analysis_limitations(
        (BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION)
    )
    assert len(generic_notes) == 1
    assert "could not complete" in generic_notes[0].lower()

    anchor_notes = public_analysis_limitations(
        (BASE_ANALYSIS_LIMITATION, ANCHOR_MISSING_LIMITATION)
    )
    assert len(anchor_notes) == 1
    assert "seed page" in anchor_notes[0].lower()

    disabled_notes = public_analysis_limitations(
        (BASE_ANALYSIS_LIMITATION, NO_RETRIEVAL_LIMITATION)
    )
    assert len(disabled_notes) == 1
    assert "disabled" in disabled_notes[0].lower()

    # Arbitrary internal errors, secrets, or paths are never exported.
    leaked = public_analysis_limitations(
        (
            BASE_ANALYSIS_LIMITATION,
            "psycopg.OperationalError: password=topsecret host=10.0.0.5",
            "Traceback (most recent call last): /var/lib/civiscope/key.pem",
            worker.RETRIEVAL_TIMEOUT_LIMITATION,
        )
    )
    assert len(leaked) == 1
    assert "topsecret" not in leaked[0]
    assert "10.0.0.5" not in leaked[0]
    assert "key.pem" not in leaked[0]


def test_project_version_preserves_allowlisted_timeout_limitation_and_distinguishes_empty_ok():
    timeout_row, timeout_approval = _sample_row_and_approval(
        (
            RETRIEVAL_FAILED_LIMITATION,
            worker.RETRIEVAL_TIMEOUT_LIMITATION,
            "InternalError: secret_token=abc123",
        )
    )
    exported_timeout = project_version(None, timeout_row, timeout_approval, None)
    assert any("timed out" in item.lower() for item in exported_timeout["limitations"])
    assert all("abc123" not in item for item in exported_timeout["limitations"])

    ok_row, ok_approval = _sample_row_and_approval((BM25_LIMITATION, BM25_SCORE_LIMITATION))
    exported_ok = project_version(None, ok_row, ok_approval, None)
    assert not any(
        word in item.lower()
        for item in exported_ok["limitations"]
        for word in ("timed out", "skipped", "stopped unexpectedly", "could not complete")
    )


def test_bounded_telemetry_labels_enforces_allowlisted_values():
    labels = worker.bounded_telemetry_labels(
        retrieval_mode="bm25",
        job_kind="reassemble",
        run_status="complete",
        fallback="timeout",
        prepare_status="ready",
    )
    assert labels == {
        "retrieval_mode": "bm25",
        "job_kind": "reassemble",
        "run_status": "complete",
        "fallback": "timeout",
        "prepare_status": "ready",
    }

    # Unexpected / high-cardinality inputs (UUIDs, URLs, method versions, raw errors) are bounded.
    unbounded = worker.bounded_telemetry_labels(
        retrieval_mode="0.2-e5614241f6-bge953dc6f6fp32-rankonly-n20-k10-c4",
        job_kind=str(uuid4()),
        run_status="https://example.invalid/secret",
        fallback="RuntimeError: /var/lib/civiscope/secret",
        prepare_status="custom-prepare-state",
    )
    assert unbounded == {
        "retrieval_mode": "other",
        "job_kind": "other",
        "run_status": "other",
        "fallback": "other",
        "prepare_status": "other",
    }


def test_frontend_analysis_transparency_matches_exact_backend_constants():
    from pathlib import Path

    ts_file = Path(__file__).resolve().parents[3] / "apps/web/hosted/lib/analysis-transparency.ts"
    source = ts_file.read_text(encoding="utf-8")
    for constant in (
        BASE_ANALYSIS_LIMITATION,
        BM25_LIMITATION,
        BM25_SCORE_LIMITATION,
        worker.RETRIEVAL_TIMEOUT_LIMITATION,
        worker.RETRIEVAL_SKIPPED_LIMITATION,
        worker.RETRIEVAL_PROCESS_LIMITATION,
        RETRIEVAL_FAILED_LIMITATION,
        ANCHOR_MISSING_LIMITATION,
        NO_RETRIEVAL_LIMITATION,
    ):
        assert constant in source, f"missing exact backend limitation in TS: {constant!r}"


@pytest.mark.anyio
async def test_prepare_analysis_logs_bounded_status_and_preserves_failure_handling(
    monkeypatch, caplog
):
    class _StubProcess:
        def __init__(
            self, *, ready: bool = False, error: Exception | None = None, restarts: int = 0
        ):
            self.ready = ready
            self._error = error
            self.restarts = restarts

        async def prepare(self, _provider, *, timeout: float):
            if self._error is not None:
                raise self._error
            self.ready = True

    caplog.set_level(logging.INFO, logger=worker.__name__)

    # 1. Cached child
    monkeypatch.setattr(worker, "_ANALYSIS", _StubProcess(ready=True, restarts=2))
    elapsed, status = await worker._prepare_analysis(NoRetrieval(), retrieval_mode="bm25")
    assert elapsed == 0.0 and status == "cached"

    # 2. Cold ready
    monkeypatch.setattr(worker, "_ANALYSIS", _StubProcess(ready=False, restarts=0))
    elapsed, status = await worker._prepare_analysis(NoRetrieval(), retrieval_mode="bm25")
    assert elapsed >= 0.0 and status == "ready"
    assert "mode=bm25" in caplog.text and "prepare_status=ready" in caplog.text

    # 3. Prepare timeout does not raise (worker semantics preserved)
    caplog.clear()
    monkeypatch.setattr(
        worker, "_ANALYSIS", _StubProcess(ready=False, error=AnalysisTimeout(), restarts=1)
    )
    elapsed, status = await worker._prepare_analysis(NoRetrieval(), retrieval_mode="bm25")
    assert elapsed >= 0.0 and status == "timeout"
    assert "prepare_status=timeout" in caplog.text and "child_restarts=1" in caplog.text

    # 4. Prepare failure does not raise
    caplog.clear()
    monkeypatch.setattr(
        worker, "_ANALYSIS", _StubProcess(ready=False, error=AnalysisFailed("boom"), restarts=3)
    )
    elapsed, status = await worker._prepare_analysis(NoRetrieval(), retrieval_mode="bm25")
    assert elapsed >= 0.0 and status == "failed"
    assert "prepare_status=failed" in caplog.text and "child_restarts=3" in caplog.text


def test_analysis_process_restarts_counter_tracks_respawns():
    proc = AnalysisProcess()
    assert proc.restarts == 0
    try:
        proc._ensure_started()
        assert proc.restarts == 0
        proc.stop()
        proc._ensure_started()
        assert proc.restarts == 1
        proc.stop()
        proc._ensure_started()
        assert proc.restarts == 2
    finally:
        proc.stop()
