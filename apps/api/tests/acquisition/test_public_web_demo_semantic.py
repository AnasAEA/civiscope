import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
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


@pytest.mark.parametrize(
    ("capture_name", "claim_start"),
    [
        ("two_letter_bp", "Third-quarter profits fell 30%"),
        ("two_letter_ec", "Eurozone growth will slow to 0.8%"),
        ("two_letter_gm", "The carmaker will cut 2,000 jobs"),
    ],
)
def test_two_letter_speaker_captures_cannot_verify_their_own_claim(
    monkeypatch, capture_name, claim_start
):
    api_dir = Path(__file__).resolve().parents[2]
    fixture = api_dir / "tests" / "fixtures" / "semantic" / f"{capture_name}.json"
    monkeypatch.syspath_prepend(str(api_dir / "evaluation"))
    import public_web_demo

    comparator = fake_comparator()

    def support(premises, hypotheses):
        return np.tile([0.99, 0.005, 0.005], (len(premises), 1))

    monkeypatch.setattr(comparator.models.verifier, "nli", support)
    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", lambda: comparator)
    bundle = public_web_demo.analyze(json.loads(fixture.read_bytes()), [])
    assert bundle["comparison_profile"]["used"] == "semantic"
    (finding,) = [
        item
        for item in bundle["claim_comparisons"].comparisons
        if item.claim.text.startswith(claim_start)
    ]
    assert (finding.status, finding.reason) == ("abstains", "no_independent_source")
    assert any(item.reason == "reported_speaker" for item in finding.evidence)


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


def _library_finding(monkeypatch, speaker: str, evidence: str):
    seed = f"{speaker} said funding had improved. The county opened 12 public libraries in 2024."
    payload = _capture_pages(monkeypatch, seed, evidence)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    import public_web_demo

    monkeypatch.setenv(semantic.PROFILE_ENV, "semantic")
    monkeypatch.setattr(semantic, "comparator_from_env", fake_comparator)
    bundle = public_web_demo.analyze(payload, [])
    assert bundle["comparison_profile"]["used"] == "semantic"
    (finding,) = [
        comparison
        for comparison in bundle["claim_comparisons"].comparisons
        if comparison.claim.text == "The county opened 12 public libraries in 2024."
    ]
    return finding


_FULL_NAME = ("Dana Whitfield", "DANA WHITFIELD", "Dana WhitField")
_SURNAME = ("Whitfield", "WHITFIELD", "WhitField")
_FULL_WITH_PARTICLE = ("Ana de Vries", "ANA DE VRIES", "Ana De VrIes")
_SURNAME_WITHOUT_PARTICLE = ("Vries", "VRIES", "VrIes")
_OFFICE = ("Central Statistics Office", "CENTRAL STATISTICS OFFICE", "Central STATISTICS Office")
_COUNCIL = (
    "Council on Criminal Justice",
    "COUNCIL ON CRIMINAL JUSTICE",
    "Council On CrimInal Justice",
)


@pytest.mark.parametrize(
    ("speakers", "reports"),
    [
        (_FULL_NAME, _SURNAME),
        (_SURNAME, _FULL_NAME),
        (_FULL_WITH_PARTICLE, _SURNAME_WITHOUT_PARTICLE),
        (_SURNAME_WITHOUT_PARTICLE, _FULL_WITH_PARTICLE),
        (_OFFICE, _OFFICE),
        (_COUNCIL, _COUNCIL),
    ],
    ids=[
        "full-to-surname",
        "surname-to-full",
        "name-particle-to-surname",
        "surname-to-name-particle",
        "institution",
        "institution-with-connector",
    ],
)
@pytest.mark.parametrize("speaker_case", range(3), ids=["seed-title", "seed-upper", "seed-mixed"])
@pytest.mark.parametrize(
    "report_case", range(3), ids=["report-title", "report-upper", "report-mixed"]
)
def test_speaker_case_is_symmetric_through_verification(
    monkeypatch, speakers, reports, speaker_case, report_case
):
    report = f"The number of new public libraries in 2024 was 12, {reports[report_case]} said."
    finding = _library_finding(monkeypatch, speakers[speaker_case], report)
    assert (finding.status, finding.reason) == ("abstains", "no_independent_source")
    assert any(item.reason == "reported_speaker" for item in finding.evidence)


@pytest.mark.parametrize(
    ("speaker", "evidence_prefix", "gated"),
    [
        ("WHO", "WHO figures show", True),
        ("WHO", "Who was affected? Records show", False),
        ("WHO", "The WHOLE survey shows", False),
        ("Who", "WHO figures show", False),
        ("ONS", "ONS figures show", True),
        ("ONS", "Records from Ons show", False),
        ("Ons", "ONS figures show", False),
        ("OnS", "ONS figures show", False),
        ("FBI", "FBI figures show", True),
        ("FBI", "Records from Fbi show", False),
        ("BP", "BP figures show", True),
        ("BP", "Records from Bp show", False),
        ("EC", "EC figures show", True),
        ("EC", "Records from ECOM show", False),
        ("IS", "IS figures show", True),
        ("IS", "Is that right? Records show", False),
        ("ED YOUNG", "Records on young families show", False),
        ("Ed Young", "YOUNG FAMILIES gained access. Records show", True),
        ("Dana Whitfield", "The WHITFIELDS estate records show", False),
        ("DANA WHITFIELD", "Taylor Whitfield's records show", True),
        ("CENTRAL STATISTICS OFFICE", "The central statistics office records show", False),
        ("DANA WHITFIELD", "The council's published register shows", False),
        ("CENTRAL STATISTICS OFFICE", "The independently audited register shows", False),
    ],
)
def test_acronyms_word_boundaries_and_independent_controls(
    monkeypatch, speaker, evidence_prefix, gated
):
    finding = _library_finding(
        monkeypatch, speaker, f"{evidence_prefix} 12 public libraries opened in the county in 2024."
    )
    if gated:
        assert (finding.status, finding.reason) == ("abstains", "no_independent_source")
        assert any(item.reason == "reported_speaker" for item in finding.evidence)
    else:
        assert finding.status == "supports"
        assert any(item.reason == "semantic_entailment" for item in finding.evidence)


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
