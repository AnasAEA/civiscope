"""Tests for #7 end-to-end system evaluation runner."""

import importlib.util
from pathlib import Path

import pytest

_EVAL_PATH = Path(__file__).resolve().parents[2] / "evaluation" / "system_eval.py"
_SPEC = importlib.util.spec_from_file_location("system_eval", _EVAL_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_EVAL = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_EVAL)

percentile = _EVAL.percentile
run_evidence_quality_and_correction_probe = _EVAL.run_evidence_quality_and_correction_probe
run_flood_and_quiet_case = _EVAL.run_flood_and_quiet_case


def test_percentile_computes_nearest_rank() -> None:
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 50) == 30.0
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 95) == 50.0
    with pytest.raises(ValueError):
        percentile([], 50)


@pytest.mark.integration
def test_system_eval_flood_and_evidence_quality(database) -> None:
    # Run bootstrap-based quality probe first while the fixture schema is empty, then flood.
    quality = run_evidence_quality_and_correction_probe(database)
    assert quality["v1_artifacts"] == 6
    assert quality["v1_spans_verified"] > 0
    assert quality["v1_declared_years"] == ["2024", "2026"]
    assert quality["v2_artifacts"] == 7
    assert quality["v2_corroboration_candidate_state"] == "received"
    assert quality["v2_corroboration_gap_state"] == "open"
    assert quality["v3_rejected_relationship_persisted"] is True
    assert quality["rerun_preserved_machine_version_id"] is True
    assert quality["access_checks"] == {
        "unauthenticated_investigation_status": 401,
        "receipt_token_on_investigation_status": 403,
        "unknown_receipt_status": 404,
    }

    flood = run_flood_and_quiet_case(database, replays=3, distinct_flood=3)
    assert flood["distinct_replay_receipts"] == 1
    assert flood["idempotent_replays_measured"] == 2
    assert flood["initial_submission_latency_ms"]["count"] == 5
    assert flood["idempotent_replay_latency_ms"]["count"] == 2
    assert flood["quiet_case_status"] == "succeeded"
    assert flood["quiet_case_artifacts"] == 4
    assert flood["flood_artifact_counts_seen"] == [6]
