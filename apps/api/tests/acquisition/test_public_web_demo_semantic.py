from pathlib import Path

from semantic_doubles import fake_comparator
from test_public_web_demo_comparison import capture

from civiscope_api.claim_comparison import semantic


def test_semantic_profile_keeps_request_ids_and_exact_spans(monkeypatch):
    payload = capture(monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setattr(public_web_demo, "comparator_from_env", fake_comparator)
    bundle = public_web_demo.analyze(payload, [])
    comparisons = bundle["claim_comparisons"]
    assert bundle["comparison_profile"]["used"] == "semantic"
    assert comparisons.method.name == "civiscope-semantic-claim-comparison"
    assert comparisons.version_record_id == bundle["version_record_id"]
    claim_requests = [
        r.request_id
        for r in bundle["evidence_requests"].requests
        if r.kind.value == "claim_primary_evidence"
    ]
    linked = [c.claim.request_id for c in comparisons.comparisons if c.claim.request_id]
    assert linked == claim_requests
    artifacts = {a["version_id"]: a["text"] for a in bundle["run_result"]["artifacts"]}
    for comparison in comparisons.comparisons:
        span = comparison.claim.span
        assert artifacts[span.artifact_version_id][span.start : span.end] == comparison.claim.text
        for item in comparison.evidence:
            quote = artifacts[item.span.artifact_version_id][item.span.start : item.span.end]
            assert quote == item.span.quote
    extracted = [c for c in comparisons.comparisons if c.claim.request_id is None]
    assert all(c.claim.claim_id.startswith("clm_") for c in extracted)


def test_missing_models_fall_back_to_the_deterministic_comparison(monkeypatch, tmp_path):
    payload = capture(monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setenv(semantic.MODEL_DIR_ENV, str(tmp_path))
    semantic.comparator_from_env.cache_clear()
    try:
        bundle = public_web_demo.analyze(payload, [])
    finally:
        semantic.comparator_from_env.cache_clear()
    assert bundle["comparison_profile"]["used"] == "deterministic"
    assert "provenance.json is missing" in bundle["comparison_profile"]["fallback"]
    assert bundle["claim_comparisons"].method.name == "civiscope-bounded-claim-comparison"


def test_default_profile_leaves_the_bundle_unchanged(monkeypatch):
    payload = capture(monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.delenv(semantic.PROFILE_ENV, raising=False)
    semantic.comparator_from_env.cache_clear()
    bundle = public_web_demo.analyze(payload, [])
    assert "comparison_profile" not in bundle
    assert bundle["claim_comparisons"].method.name == "civiscope-bounded-claim-comparison"
