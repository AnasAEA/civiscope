import asyncio
from pathlib import Path

from acq_support import page, request
from semantic_doubles import fake_comparator
from test_public_web_demo_comparison import capture

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.claim_comparison import semantic
from civiscope_api.claim_comparison.semantic import Policy
from civiscope_api.contracts import FetchStatus
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload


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


def _capture_pages(monkeypatch, seed_text: str, evidence_text: str) -> dict:
    seed = "https://bulletin.civiscope-demo.org/articles/libraries"
    evidence = "https://council.civiscope-demo.org/articles/libraries"
    routes = {
        seed: page(
            "Libraries",
            f'<p>{seed_text}</p><p>The <a href="{evidence}">council library report</a> is out.</p>',
        ),
        evidence: page("Council library report", f"<p>{evidence_text}</p>"),
    }

    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = routes[url].encode()
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    adapter = PublicLinkSource.for_seed(seed)
    run = asyncio.run(
        collect(
            request(
                seed, adapter.policy, max_page_fetches=2, max_depth=1, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    return stored_payload(in_format(run, RunResultFormat.COMPATIBLE))


def test_exhausted_budget_leaves_unread_passages_open(monkeypatch):
    payload = _capture_pages(
        monkeypatch,
        "The county council opened twelve new public libraries across the region last spring.",
        "Visitors praised the reading rooms and the longer opening hours at the county libraries.",
    )
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    def no_time():
        comparator = fake_comparator()
        return type(comparator)(comparator.models, Policy(time_budget_seconds=0))

    monkeypatch.setattr(public_web_demo, "comparator_from_env", no_time)
    bundle = public_web_demo.analyze(payload, [])
    evidence = [
        item
        for comparison in bundle["claim_comparisons"].comparisons
        for item in comparison.evidence
    ]
    unread = [item for item in evidence if item.reason == "time_budget_exhausted"]
    assert unread
    assert all(item.relationship == "insufficient" for item in unread)


def test_verifier_failure_falls_back_to_the_rules(monkeypatch):
    payload = _capture_pages(
        monkeypatch,
        "The county council opened twelve new public libraries across the region last spring.",
        "Visitors praised the reading rooms and the longer opening hours at the county libraries.",
    )
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    comparator = fake_comparator()

    def broken(premises, hypotheses):
        raise RuntimeError("onnxruntime session failed")

    monkeypatch.setattr(comparator.models.verifier, "nli", broken)
    monkeypatch.setattr(public_web_demo, "comparator_from_env", lambda: comparator)
    bundle = public_web_demo.analyze(payload, [])
    assert bundle["comparison_profile"]["used"] == "deterministic"
    assert bundle["comparison_profile"]["fallback"].startswith("RuntimeError")
    assert bundle["claim_comparisons"].method.name == "civiscope-bounded-claim-comparison"
