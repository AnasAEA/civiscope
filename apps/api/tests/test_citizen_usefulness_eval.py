"""Unit tests for the citizen-usefulness v1 evaluation harness, corpora and 6-layer scoring."""

from __future__ import annotations

import json
import sys
from pathlib import Path

API_ROOT = Path(__file__).resolve().parent.parent
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from evaluation.citizen_usefulness.freeze import load_cases  # noqa: E402
from evaluation.citizen_usefulness.runner import (  # noqa: E402
    DEV_CAPTURES_DIR,
    DEV_CASES_PATH,
    HELDOUT_MANIFEST_PATH,
    verify_corpus_ground_truth,
)
from evaluation.citizen_usefulness.schema import (  # noqa: E402
    ALL_DIRECTIONS,
    ALL_DOMAINS,
    ContributionSpec,
    EvalCase,
    EvidenceSpec,
)
from evaluation.citizen_usefulness.scoring import score_case, summarize_results  # noqa: E402


def _make_sample_capture_and_bundle(
    *,
    quote: str = "Core inflation is 2.5% in 2026.",
    status: str = "sufficient",
    role: str = "answer",
    include_qf: bool = True,
    dangling_claim_ref: bool = False,
    corrupt_span: bool = False,
    leak_question: bool = False,
    requests: list[dict] | None = None,
    actionable_ids: list[str] | None = None,
) -> tuple[dict, dict]:
    text = (
        "Headline inflation is 3.0% in 2026. "
        "Core inflation is 2.5% in 2026. "
        "Economic growth is 0.8%."
    )
    start = text.index(quote)
    end = start + len(quote)
    capture = {
        "request": {"seed_url": "https://example.org/ecb", "investigation_id": "test-1"},
        "artifacts": [
            {
                "version_id": "art-1",
                "source_url": "https://example.org/ecb",
                "title": "Monetary policy decisions",
                "language": "en",
                "text": text,
            }
        ],
    }
    reqs = requests if requests is not None else []
    bundle: dict = {
        "run_result": capture,
        "version_record_id": "ver-rec-1",
        "machine_version": {
            "machine_version_id": "mv-1",
            "artifacts": [{"version_id": "art-1"}],
        },
        "evidence_requests": {"requests": reqs},
        "claim_comparisons": {
            "comparisons": (
                [{"claim": {"request_id": "req-dangling-999"}}] if dangling_claim_ref else []
            )
        },
    }
    if leak_question:
        bundle["evidence_requests"]["note"] = "What is the core inflation projection for 2026?"
    if include_qf:
        passages = []
        if status != "insufficient":
            passages.append(
                {
                    "role": role,
                    "span": {
                        "artifact_version_id": "art-1",
                        "start": start + (1 if corrupt_span else 0),
                        "end": end,
                        "quote": quote,
                    },
                }
            )
        bundle["question_findings"] = {
            "contract": "question-findings-1",
            "version_record_id": "ver-rec-1",
            "machine_version_id": "mv-1",
            "question_ref": "a" * 32,
            "status": status,
            "reason": "direct_passages" if status == "sufficient" else "no_direct_passage",
            "passages": passages,
            "actionable_request_ids": actionable_ids or [],
        }
    return capture, bundle


def _sample_case(*, epistemic: str = "source_grounded") -> EvalCase:
    if epistemic == "unanswerable":
        return EvalCase(
            case_id="test-unans",
            split="dev",
            rapid_acceptance=True,
            domain="economics_finance",
            question_lang="en",
            evidence_lang="en",
            direction="en->en",
            capture_id="sample",
            question="What is the unemployment forecast for 2027?",
            challenge_tags=("unanswerable",),
            epistemic_status="unanswerable",
            expected_statuses=("insufficient",),
            forbidden_statuses=("sufficient", "conflicting"),
            evidence_spec=EvidenceSpec(
                target_artifact_urls=(),
                requires_beyond_seed=False,
                reference_answer="Not present in source.",
                verified_quote_excerpts=(),
                distractor_markers_any=("3.0%", "2.5%"),
            ),
            contribution_spec=ContributionSpec(
                expect_actionable_request="required",
                expected_request_keywords_any=("unemployment", "source"),
            ),
            citizen_value_note="Must abstain cleanly.",
        )
    return EvalCase(
        case_id="test-core",
        split="dev",
        rapid_acceptance=True,
        domain="economics_finance",
        question_lang="en",
        evidence_lang="en",
        direction="en->en",
        capture_id="sample",
        question="What is the core inflation projection for 2026?",
        challenge_tags=("direct_fact", "misleading_distractor"),
        epistemic_status="source_grounded",
        expected_statuses=("sufficient", "partial"),
        forbidden_statuses=(),
        evidence_spec=EvidenceSpec(
            target_artifact_urls=("https://example.org/ecb",),
            requires_beyond_seed=False,
            reference_answer="2.5% in 2026.",
            verified_quote_excerpts=("Core inflation is 2.5% in 2026.",),
            answer_markers_any=("2.5%",),
            distractor_markers_any=("3.0%",),
        ),
        contribution_spec=ContributionSpec(expect_actionable_request="forbidden"),
        citizen_value_note="Must not confuse core with headline inflation.",
    )


def test_dev_corpus_coverage_and_ground_truth():
    cases = load_cases(DEV_CASES_PATH)
    assert len(cases) >= 32
    assert sum(c.rapid_acceptance for c in cases) >= 12
    assert {c.domain for c in cases} == set(ALL_DOMAINS)
    assert {c.direction for c in cases} == set(ALL_DIRECTIONS)
    tags = {tag for c in cases for tag in c.challenge_tags}
    for required_tag in (
        "beyond_seed",
        "cross_language",
        "misleading_distractor",
        "ambiguous",
        "incomplete",
        "unanswerable",
    ):
        assert required_tag in tags
    errors = verify_corpus_ground_truth(cases, DEV_CAPTURES_DIR)
    assert errors == []


def test_heldout_manifest_is_frozen_and_leak_free():
    manifest = json.loads(HELDOUT_MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["total_cases"] >= 32
    assert manifest["rapid_slice_cases"] >= 12
    assert len(manifest["cases_file_sha256"]) == 64
    assert len(manifest["bundle_sha256"]) == 64
    assert set(manifest["distribution"]["by_domain"].keys()) == set(ALL_DOMAINS)
    assert set(manifest["distribution"]["by_direction"].keys()) == set(ALL_DIRECTIONS)
    raw = HELDOUT_MANIFEST_PATH.read_text(encoding="utf-8")
    assert "https://" not in raw
    assert "question" not in raw.lower()
    assert "reference_answer" not in raw.lower()


def test_score_correct_decisive_answer():
    case = _sample_case()
    capture, bundle = _make_sample_capture_and_bundle(
        quote="Core inflation is 2.5% in 2026.", status="sufficient", role="answer"
    )
    res = score_case(case, capture, bundle, submitted_question_ref="a" * 32)
    assert res.layer1_acquisition.score == 1.0
    assert res.layer2_retrieval.hit_at_1 is True
    assert res.layer3_fidelity.verdict == "correct_decisive"
    assert res.layer3_fidelity.incorrect_decisive_answer is False
    assert res.layer4_usefulness.useful_info_covered is True
    assert res.layer4_usefulness.misleading_research_lead is False
    assert res.layer5_contributions.score == 1.0
    assert res.layer6_integrity.score == 1.0


def test_score_incorrect_decisive_on_distractor():
    case = _sample_case()
    capture, bundle = _make_sample_capture_and_bundle(
        quote="Headline inflation is 3.0% in 2026.", status="sufficient", role="answer"
    )
    res = score_case(case, capture, bundle, submitted_question_ref="a" * 32)
    assert res.layer2_retrieval.distractor_only_hit is True
    assert res.layer3_fidelity.incorrect_decisive_answer is True
    assert res.layer3_fidelity.verdict == "incorrect_decisive"
    assert res.layer4_usefulness.misleading_research_lead is True
    assert res.layer4_usefulness.usefulness_tier == "harmful"
    assert res.layer6_integrity.abstention_calibrated is False


def test_score_clean_abstention_with_meaningful_request():
    case = _sample_case(epistemic="unanswerable")
    req = {
        "request_id": "req-1",
        "kind": "missing_source",
        "title": "Add unemployment forecast source",
        "reason": "The captured release does not contain 2027 unemployment projections.",
        "action": "Attach an official statistical release covering unemployment.",
        "gap": {"state": "open"},
    }
    capture, bundle = _make_sample_capture_and_bundle(
        status="insufficient", requests=[req], actionable_ids=["req-1"]
    )
    res = score_case(case, capture, bundle, submitted_question_ref="a" * 32)
    assert res.layer3_fidelity.verdict == "clean_abstain"
    assert res.layer4_usefulness.useful_info_covered is True
    assert res.layer5_contributions.actionable_valid is True
    assert res.layer5_contributions.request_meaningful is True
    assert res.layer5_contributions.score == 1.0
    assert res.layer6_integrity.abstention_calibrated is True


def test_score_catches_dangling_refs_span_errors_and_question_leak():
    case = _sample_case()
    capture, bundle = _make_sample_capture_and_bundle(
        quote="Core inflation is 2.5% in 2026.",
        status="sufficient",
        role="answer",
        dangling_claim_ref=True,
        corrupt_span=True,
        leak_question=True,
    )
    res = score_case(case, capture, bundle, submitted_question_ref="a" * 32)
    assert res.layer5_contributions.dangling_claim_request_refs == 1
    assert len(res.layer6_integrity.span_errors) == 1
    assert res.layer6_integrity.question_text_leaked is True

    summary = summarize_results([res])
    assert summary["headline_metrics"]["dangling_request_ref_cases"] == 1
    assert summary["headline_metrics"]["span_error_cases"] == 1
    assert summary["headline_metrics"]["citations_produced"] == 1
    assert summary["headline_metrics"]["exact_span_rate"] == 0.0
    assert summary["headline_metrics"]["structural_integrity_case_rate"] == 0.0
    assert summary["headline_metrics"]["citation_integrity_among_cited_cases"] == 0.0


def test_score_handles_baseline_without_question_findings():
    case = _sample_case()
    capture, bundle = _make_sample_capture_and_bundle(include_qf=False)
    res = score_case(case, capture, bundle, submitted_question_ref="a" * 32)
    assert res.has_question_findings is False
    assert res.layer3_fidelity.status == "absent"
    assert res.layer3_fidelity.verdict == "absent"
    assert res.layer4_usefulness.useful_info_covered is False
    summary = summarize_results([res])
    assert summary["acquisition"]["live_document_acquisition_recall"] is None
    assert summary["acquisition"]["fixture_target_doc_present"] == 1
    assert summary["headline_metrics"]["citations_produced"] == 0
    assert summary["headline_metrics"]["exact_span_rate"] is None
    assert summary["headline_metrics"]["citation_integrity_among_cited_cases"] is None
