import asyncio
from pathlib import Path
from types import SimpleNamespace

from acq_support import page, request
from semantic_doubles import fake_comparator
from test_public_web_demo_comparison import capture

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.claim_comparison import semantic
from civiscope_api.claim_comparison.semantic import pipeline
from civiscope_api.contracts import FetchStatus
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload


def test_semantic_profile_keeps_request_ids_and_exact_spans(monkeypatch):
    payload = capture(monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", fake_comparator)
    bundle = public_web_demo.analyze(payload, [])
    comparisons = bundle["claim_comparisons"]
    profile = bundle["comparison_profile"]
    assert profile["used"] == "semantic"
    assert profile["bundle_fingerprint"] == fake_comparator().models.fingerprint
    assert profile["pool"]["windows_dropped"] == 0
    assert comparisons.method.version.startswith("4-")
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


def test_a_misspelled_profile_is_recorded_not_ignored(monkeypatch):
    payload = capture(monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantik")
    bundle = public_web_demo.analyze(payload, [])
    profile = bundle["comparison_profile"]
    assert profile["requested"] == "semantik"
    assert profile["used"] == "deterministic"
    assert "unknown" in profile["fallback"]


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


LIBRARIES = (
    "The county council opened twelve new public libraries across the region last spring.",
    "Visitors praised the reading rooms and the longer opening hours at the county libraries.",
)


def _late_comparator(monkeypatch, stage: str):
    """A comparator whose clock jumps past any deadline once ``stage`` has run."""
    clock = [0.0]
    monkeypatch.setattr(pipeline, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    comparator = fake_comparator()
    model = comparator.models.encoder if stage == "embed" else comparator.models.reranker
    original = getattr(model, stage)

    def late(*args):
        clock[0] = float("inf")
        return original(*args)

    monkeypatch.setattr(model, stage, late)
    return comparator


def test_the_deadline_during_verification_leaves_unread_passages_open(monkeypatch):
    payload = _capture_pages(monkeypatch, *LIBRARIES)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    comparator = _late_comparator(monkeypatch, "relevance")
    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", lambda: comparator)
    bundle = public_web_demo.analyze(payload, [])
    assert bundle["comparison_profile"]["used"] == "semantic"
    evidence = [
        item
        for comparison in bundle["claim_comparisons"].comparisons
        for item in comparison.evidence
    ]
    unread = [item for item in evidence if item.reason == "time_budget_exhausted"]
    assert unread
    assert bundle["comparison_profile"]["windows_unread"] == len(unread)
    assert all(item.relationship == "insufficient" for item in unread)


def test_the_deadline_during_retrieval_falls_back_to_the_rules(monkeypatch):
    payload = _capture_pages(monkeypatch, *LIBRARIES)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    comparator = _late_comparator(monkeypatch, "embed")
    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", lambda: comparator)
    bundle = public_web_demo.analyze(payload, [])
    assert bundle["comparison_profile"]["used"] == "deterministic"
    assert bundle["comparison_profile"]["fallback"].startswith("DeadlineExceeded")
    assert bundle["claim_comparisons"].method.name == "civiscope-bounded-claim-comparison"


def test_too_little_time_left_skips_the_models(monkeypatch):
    payload = _capture_pages(monkeypatch, *LIBRARIES)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    def never():
        raise AssertionError("the models must not be loaded")

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setenv(semantic.DEADLINE_ENV, "5")
    monkeypatch.setattr(semantic, "comparator_from_env", never)
    bundle = public_web_demo.analyze(payload, [])
    assert bundle["comparison_profile"]["used"] == "deterministic"
    assert "too little time" in bundle["comparison_profile"]["fallback"]


def test_a_copy_of_the_reported_story_is_not_support(monkeypatch):
    seed = (
        "The county council opened twelve new public libraries across the region last spring. "
        "Each library has a public reading room with forty seats for students. "
        "The libraries open at eight every weekday morning and close at nine. "
        "Visitors can borrow up to ten books at a time from any branch."
    )
    # The same article on another site, with the first sentence lightly edited.
    copy = seed.replace("opened twelve new public libraries", "opened 12 public libraries")
    payload = _capture_pages(monkeypatch, seed, copy)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", fake_comparator)
    bundle = public_web_demo.analyze(payload, [])
    comparisons = bundle["claim_comparisons"].comparisons
    assert comparisons
    assert all(c.status != "supports" for c in comparisons)
    evidence = [item for c in comparisons for item in c.evidence]
    assert evidence
    assert all(item.source_independence in ("same_story", "shared_wording") for item in evidence)
    assert any(c.reason == "no_independent_source" for c in comparisons)


def test_an_independent_page_on_the_same_site_still_supports(monkeypatch):
    payload = _capture_pages(
        monkeypatch,
        "The county council opened twelve new public libraries across the region last spring.",
        "The council's annual report lists the public libraries it opened in the region this "
        "year, twelve in all, each run by the county.",
    )
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", fake_comparator)
    bundle = public_web_demo.analyze(payload, [])
    assert any(c.status == "supports" for c in bundle["claim_comparisons"].comparisons)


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
    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", lambda: comparator)
    bundle = public_web_demo.analyze(payload, [])
    assert bundle["comparison_profile"]["used"] == "deterministic"
    assert bundle["comparison_profile"]["fallback"].startswith("RuntimeError")
    assert bundle["claim_comparisons"].method.name == "civiscope-bounded-claim-comparison"
