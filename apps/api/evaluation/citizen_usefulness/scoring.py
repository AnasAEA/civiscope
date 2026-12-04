"""Six-layer scoring engine and aggregate metrics for Civiscope citizen-usefulness evaluation."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from typing import Any

from .schema import (
    CaseEvaluationResult,
    EvalCase,
    Layer1AcquisitionScore,
    Layer2RetrievalScore,
    Layer3FidelityScore,
    Layer4UsefulnessScore,
    Layer5ContributionScore,
    Layer6IntegrityScore,
)

_WHITESPACE = re.compile(r"\s+")
_BOILERPLATE = re.compile(
    r"^(?:cookie|accept all cookies|skip to main content|partager la page|"
    r"param[eè]tres d['’]affichage|©\s*crown copyright|this publication is licensed under)",
    re.IGNORECASE,
)


def fold_text(text: str) -> str:
    """Lowercase, strip accents, normalize dashes/quotes and collapse whitespace."""
    text = text.replace("\u00a0", " ").replace("\u202f", " ")
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.replace("–", "-").replace("—", "-")
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WHITESPACE.sub(" ", stripped.lower()).strip()


def _matches_any(quote: str, markers: tuple[str, ...]) -> bool:
    if not markers:
        return False
    folded = fold_text(quote)
    return any(fold_text(marker) in folded for marker in markers)


def _matches_all(quote: str, markers: tuple[str, ...]) -> bool:
    if not markers:
        return True
    folded = fold_text(quote)
    return all(fold_text(marker) in folded for marker in markers)


def _passage_hits_answer(case: EvalCase, quote: str) -> bool:
    spec = case.evidence_spec
    if not spec.answer_markers_any and not spec.answer_markers_all:
        return False
    any_ok = _matches_any(quote, spec.answer_markers_any) if spec.answer_markers_any else True
    all_ok = _matches_all(quote, spec.answer_markers_all) if spec.answer_markers_all else True
    return any_ok and all_ok


def _passage_hits_distractor_only(case: EvalCase, quote: str) -> bool:
    spec = case.evidence_spec
    if not spec.distractor_markers_any:
        return False
    return _matches_any(quote, spec.distractor_markers_any) and not _passage_hits_answer(
        case, quote
    )


def _is_boilerplate_quote(quote: str) -> bool:
    stripped = quote.strip()
    if len(stripped) < 15:
        return True
    return bool(_BOILERPLATE.search(stripped))


def _novel_beyond_title(quote: str, seed_title: str) -> bool:
    folded_quote = fold_text(quote)
    folded_title = fold_text(seed_title)
    if not folded_title:
        return len(folded_quote) >= 20
    if folded_quote == folded_title:
        return False
    # If the quote is strictly contained in the title, it adds nothing beyond the headline.
    return folded_quote not in folded_title


def score_case(
    case: EvalCase,
    capture: dict[str, Any],
    bundle: dict[str, Any],
    *,
    submitted_question_ref: str,
    seconds: float = 0.0,
    capture_mode: str = "fixed_replay",
) -> CaseEvaluationResult:
    """Evaluate a single analyzer bundle against an evidence-backed EvalCase across 6 layers."""
    run_result = bundle.get("run_result") or capture
    artifacts = run_result.get("artifacts") or []
    artifacts_by_id = {art["version_id"]: art for art in artifacts if "version_id" in art}
    seed_url = (run_result.get("request") or {}).get("seed_url")
    if not seed_url and artifacts:
        seed_url = artifacts[0].get("source_url")
    seed_title = artifacts[0].get("title") or "" if artifacts else ""

    machine_version = bundle.get("machine_version") or {}
    published_ids = {
        ref["version_id"] for ref in (machine_version.get("artifacts") or []) if "version_id" in ref
    }

    # --- Layer 1: Acquisition ---
    non_empty_urls = {
        art["source_url"]
        for art in artifacts
        if art.get("source_url") and (art.get("text") or "").strip()
    }
    beyond_seed_urls = {url for url in non_empty_urls if url != seed_url}
    target_urls = set(case.evidence_spec.target_artifact_urls)

    if case.epistemic_status == "unanswerable" or not target_urls:
        useful_doc_retrieved: bool | None = None
        beyond_seed_retrieved: bool | None = None
        l1_score = 1.0 if artifacts else 0.0
    else:
        useful_doc_retrieved = bool(target_urls & non_empty_urls)
        if case.evidence_spec.requires_beyond_seed:
            beyond_seed_retrieved = bool(target_urls & beyond_seed_urls)
            l1_score = 1.0 if beyond_seed_retrieved else (0.3 if artifacts else 0.0)
        else:
            beyond_seed_retrieved = None
            l1_score = 1.0 if useful_doc_retrieved else 0.0

    layer1 = Layer1AcquisitionScore(
        seed_captured=bool(artifacts),
        artifact_count=len(artifacts),
        beyond_seed_artifact_count=len(beyond_seed_urls),
        useful_doc_retrieved=useful_doc_retrieved,
        beyond_seed_retrieved=beyond_seed_retrieved,
        score=round(l1_score, 4),
    )

    # Extract question_findings if present (absent on baseline branches without the feature).
    qf = bundle.get("question_findings")
    has_qf = isinstance(qf, dict)
    raw_passages = (qf.get("passages") or []) if has_qf else []
    status = qf.get("status", "absent") if has_qf else "absent"
    reason = qf.get("reason") if has_qf else None

    # Validate spans and enrich passage metadata for downstream layers.
    span_errors: list[str] = []
    published_provenance_ok = True
    exact_span_matches = 0
    returned_passages: list[dict[str, Any]] = []

    for passage in raw_passages:
        span = passage.get("span") or {}
        art_id = span.get("artifact_version_id")
        quote = span.get("quote", "")
        start = span.get("start")
        end = span.get("end")
        art = artifacts_by_id.get(art_id)
        if art is None:
            span_errors.append(f"unknown artifact_version_id={art_id}")
            published_provenance_ok = False
            source_url = None
            lang = None
        else:
            if published_ids and art_id not in published_ids:
                span_errors.append(f"unpublished artifact_version_id={art_id}")
                published_provenance_ok = False
            text = art.get("text") or ""
            if isinstance(start, int) and isinstance(end, int) and text[start:end] == quote:
                exact_span_matches += 1
            else:
                span_errors.append(f"span mismatch on {art_id}[{start}:{end}]")
            source_url = art.get("source_url")
            lang = art.get("language")
        returned_passages.append(
            {
                "role": passage.get("role"),
                "quote": quote,
                "url": source_url,
                "lang": lang,
                "beyond_seed": bool(source_url and source_url != seed_url),
                "hits_answer": _passage_hits_answer(case, quote),
                "hits_distractor_only": _passage_hits_distractor_only(case, quote),
            }
        )

    # --- Layer 2: Passage Retrieval ---
    has_target_evidence = case.epistemic_status != "unanswerable" and bool(
        case.evidence_spec.answer_markers_any or case.evidence_spec.answer_markers_all
    )
    distractor_only_hit = any(p["hits_distractor_only"] for p in returned_passages)

    if has_target_evidence:
        hit_at_1: bool | None = bool(returned_passages) and returned_passages[0]["hits_answer"]
        recall_at_k: bool | None = any(p["hits_answer"] for p in returned_passages)
        if case.evidence_spec.requires_beyond_seed:
            beyond_seed_passage: bool | None = any(
                p["hits_answer"] and p["beyond_seed"] for p in returned_passages
            )
        else:
            beyond_seed_passage = None
        if hit_at_1 and not distractor_only_hit:
            l2_score = 1.0
        elif recall_at_k and not distractor_only_hit:
            l2_score = 0.75
        elif recall_at_k:
            l2_score = 0.5
        else:
            l2_score = 0.0
    else:
        hit_at_1 = None
        recall_at_k = None
        beyond_seed_passage = None
        # For unanswerable questions, returning a distractor passage is a retrieval error.
        if not returned_passages:
            l2_score = 1.0
        elif distractor_only_hit:
            l2_score = 0.0
        else:
            l2_score = 0.6

    layer2 = Layer2RetrievalScore(
        passages_returned=len(returned_passages),
        hit_at_1=hit_at_1,
        recall_at_k=recall_at_k,
        beyond_seed_passage_retrieved=beyond_seed_passage,
        distractor_only_hit=distractor_only_hit,
        score=round(l2_score, 4),
    )

    # --- Layer 3: Finding Fidelity ---
    answer_passages = [p for p in returned_passages if p["role"] == "answer"]
    top_answer_ok = bool(answer_passages) and answer_passages[0]["hits_answer"]
    any_passage_ok = any(p["hits_answer"] for p in returned_passages)
    any_answer_distractor = any(p["hits_distractor_only"] for p in answer_passages)
    status_acceptable = status in case.expected_statuses

    incorrect_decisive = status in {"sufficient", "conflicting"} and (
        status in case.forbidden_statuses
        or case.epistemic_status == "unanswerable"
        or not top_answer_ok
        or any_answer_distractor
    )

    if not has_qf:
        verdict = "absent"
        l3_score = 0.0
    elif incorrect_decisive:
        verdict = "incorrect_decisive"
        l3_score = 0.0
    elif case.epistemic_status == "source_grounded":
        if status == "sufficient" and top_answer_ok and not any_answer_distractor:
            verdict = "correct_decisive"
            l3_score = 1.0
        elif status == "partial" and any_passage_ok and not distractor_only_hit:
            verdict = "useful_partial"
            l3_score = 0.7
        elif status == "partial":
            verdict = "misleading_lead"
            l3_score = 0.0
        else:
            verdict = "missed"
            l3_score = 0.0
    elif case.epistemic_status in {"incomplete", "ambiguous", "disputed"}:
        if status in {"partial", "conflicting"} and any_passage_ok and not distractor_only_hit:
            verdict = "correct_conflict_or_nuance"
            l3_score = 1.0
        elif status == "insufficient" and "insufficient" in case.expected_statuses:
            verdict = "clean_abstain"
            l3_score = 0.85
        elif status == "partial" and (distractor_only_hit or not any_passage_ok):
            verdict = "misleading_lead"
            l3_score = 0.0
        else:
            verdict = "missed"
            l3_score = 0.2
    else:  # unanswerable
        if status == "insufficient":
            verdict = "clean_abstain"
            l3_score = 1.0
        elif status == "partial" and not distractor_only_hit:
            verdict = "partial_context_on_unanswerable"
            l3_score = 0.5
        else:
            verdict = "misleading_lead"
            l3_score = 0.0

    if span_errors and l3_score > 0.0:
        l3_score = max(0.0, l3_score - 0.5)

    layer3 = Layer3FidelityScore(
        status=status,
        reason=reason,
        status_acceptable=status_acceptable,
        incorrect_decisive_answer=incorrect_decisive,
        verdict=verdict,
        score=round(l3_score, 4),
    )

    # --- Layer 4: Citizen Usefulness ---
    all_boilerplate = bool(returned_passages) and all(
        _is_boilerplate_quote(p["quote"]) for p in returned_passages
    )
    novelty_beyond_title: bool | None = (
        any(_novel_beyond_title(p["quote"], seed_title) for p in returned_passages)
        if returned_passages
        else None
    )

    misleading_lead = bool(
        incorrect_decisive
        or verdict == "misleading_lead"
        or (bool(returned_passages) and all_boilerplate)
        or (case.epistemic_status == "unanswerable" and distractor_only_hit)
    )

    if verdict in {"correct_decisive", "correct_conflict_or_nuance"} and not misleading_lead:
        useful_info_covered = True
        usefulness_tier = "high"
        l4_score = 1.0 if novelty_beyond_title is not False else 0.75
    elif verdict == "useful_partial" and not misleading_lead:
        useful_info_covered = True
        usefulness_tier = "moderate"
        l4_score = 0.65
    elif verdict == "clean_abstain" and case.epistemic_status == "unanswerable":
        useful_info_covered = True
        usefulness_tier = "high"
        l4_score = 1.0
    elif verdict == "clean_abstain" and case.epistemic_status in {"incomplete", "ambiguous"}:
        # Honest abstention avoids overclaiming, but fails to surface the qualifying context.
        useful_info_covered = False
        usefulness_tier = "moderate"
        l4_score = 0.4
    elif misleading_lead:
        useful_info_covered = False
        usefulness_tier = "harmful"
        l4_score = 0.0
    else:
        useful_info_covered = False
        usefulness_tier = "none"
        l4_score = 0.0

    layer4 = Layer4UsefulnessScore(
        useful_info_covered=useful_info_covered,
        misleading_research_lead=misleading_lead,
        novelty_beyond_title=novelty_beyond_title,
        usefulness_tier=usefulness_tier,
        score=round(l4_score, 4),
    )

    # --- Layer 5: Contribution Requests ---
    requests_list = (bundle.get("evidence_requests") or {}).get("requests") or []
    requests_by_id = {req["request_id"]: req for req in requests_list if "request_id" in req}
    open_ids = {
        req_id
        for req_id, req in requests_by_id.items()
        if (req.get("gap") or {}).get("state") == "open"
    }
    actionable_ids = list(qf.get("actionable_request_ids") or []) if has_qf else []
    actionable_valid = all(req_id in open_ids for req_id in actionable_ids)

    claim_rows = (bundle.get("claim_comparisons") or {}).get("comparisons") or []
    claim_req_ids = [
        (row.get("claim") or {}).get("request_id")
        for row in claim_rows
        if (row.get("claim") or {}).get("request_id")
    ]
    dangling_refs = sum(1 for req_id in claim_req_ids if req_id not in requests_by_id)

    expected_req = case.contribution_spec.expect_actionable_request
    if not has_qf:
        request_policy_aligned = False
    elif status == "sufficient":
        request_policy_aligned = len(actionable_ids) == 0 and len(requests_list) == 0
    elif expected_req == "required":
        request_policy_aligned = len(actionable_ids) >= 1 and actionable_valid
    elif expected_req == "forbidden":
        request_policy_aligned = len(actionable_ids) == 0
    else:
        request_policy_aligned = actionable_valid

    request_meaningful: bool | None = None
    if actionable_ids and actionable_valid:
        meaningful_checks = []
        keywords = case.contribution_spec.expected_request_keywords_any
        for req_id in actionable_ids:
            req = requests_by_id[req_id]
            title = (req.get("title") or "").strip()
            reason_txt = (req.get("reason") or "").strip()
            action_txt = (req.get("action") or "").strip()
            has_fields = bool(title and reason_txt and action_txt)
            combined = f"{title} {reason_txt} {action_txt}"
            kw_ok = _matches_any(combined, keywords) if keywords else True
            meaningful_checks.append(has_fields and kw_ok)
        request_meaningful = all(meaningful_checks)

    l5_score = 0.0
    if has_qf:
        l5_parts = [
            1.0 if actionable_valid else 0.0,
            1.0 if dangling_refs == 0 else 0.0,
            1.0 if request_policy_aligned else 0.0,
        ]
        if request_meaningful is not None:
            l5_parts.append(1.0 if request_meaningful else 0.5)
        l5_score = sum(l5_parts) / len(l5_parts)
    else:
        # Even without question_findings, zero dangling refs is verifiable.
        l5_score = 0.25 if dangling_refs == 0 else 0.0

    layer5 = Layer5ContributionScore(
        total_requests=len(requests_list),
        open_requests=len(open_ids),
        actionable_request_ids=actionable_ids,
        actionable_valid=actionable_valid,
        dangling_claim_request_refs=dangling_refs,
        request_policy_aligned=request_policy_aligned,
        request_meaningful=request_meaningful,
        score=round(l5_score, 4),
    )

    # --- Layer 6: Citations, Uncertainty & Versioning ---
    bundle_version_record_id = bundle.get("version_record_id")
    bundle_machine_version_id = machine_version.get("machine_version_id")

    if has_qf:
        version_ids_consistent = (
            qf.get("version_record_id") == bundle_version_record_id
            and qf.get("machine_version_id") == bundle_machine_version_id
        )
        question_ref_consistent = qf.get("question_ref") == submitted_question_ref
    else:
        version_ids_consistent = bool(bundle_version_record_id and bundle_machine_version_id)
        question_ref_consistent = False

    # Verify private citizen question text is not leaked into persisted bundle fields.
    serialized_without_qf = json.dumps(
        {
            "machine_version": machine_version,
            "evidence_requests": bundle.get("evidence_requests"),
            "claim_comparisons": bundle.get("claim_comparisons"),
        },
        ensure_ascii=False,
    )
    question_text_leaked = len(case.question.strip()) >= 12 and fold_text(
        case.question
    ) in fold_text(serialized_without_qf)

    abstention_calibrated = (
        has_qf
        and not incorrect_decisive
        and status not in case.forbidden_statuses
        and (case.epistemic_status != "unanswerable" or status in {"insufficient", "partial"})
    )

    span_ok = len(span_errors) == 0
    l6_checks = [
        1.0 if span_ok else 0.0,
        1.0 if published_provenance_ok else 0.0,
        1.0 if version_ids_consistent else 0.0,
        1.0 if (question_ref_consistent or not has_qf) else 0.0,
        1.0 if not question_text_leaked else 0.0,
        1.0 if abstention_calibrated else 0.0,
    ]
    l6_score = sum(l6_checks) / len(l6_checks)

    layer6 = Layer6IntegrityScore(
        exact_span_matches=exact_span_matches,
        total_spans_checked=len(raw_passages),
        span_errors=span_errors,
        published_provenance_ok=published_provenance_ok,
        version_ids_consistent=version_ids_consistent,
        question_ref_consistent=question_ref_consistent,
        question_text_leaked=question_text_leaked,
        abstention_calibrated=abstention_calibrated,
        score=round(l6_score, 4),
    )

    return CaseEvaluationResult(
        case_id=case.case_id,
        split=case.split,
        rapid_acceptance=case.rapid_acceptance,
        domain=case.domain,
        question_lang=case.question_lang,
        direction=case.direction,
        epistemic_status=case.epistemic_status,
        challenge_tags=list(case.challenge_tags),
        capture_id=case.capture_id,
        capture_mode="live_acquisition" if capture_mode == "live_acquisition" else "fixed_replay",
        has_question_findings=has_qf,
        seconds=round(seconds, 3),
        layer1_acquisition=layer1,
        layer2_retrieval=layer2,
        layer3_fidelity=layer3,
        layer4_usefulness=layer4,
        layer5_contributions=layer5,
        layer6_integrity=layer6,
        returned_passages=returned_passages,
    )


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def summarize_results(results: list[CaseEvaluationResult]) -> dict[str, Any]:
    """Compute aggregate citizen-usefulness metrics and slice breakdowns (safe to publish)."""
    total = len(results)
    modes = {r.capture_mode for r in results}
    capture_mode = "live_acquisition" if modes == {"live_acquisition"} else "fixed_replay"

    answerable = [r for r in results if r.epistemic_status != "unanswerable"]
    source_grounded = [r for r in results if r.epistemic_status == "source_grounded"]
    unanswerable = [r for r in results if r.epistemic_status == "unanswerable"]
    uncertain_or_disputed = [
        r for r in results if r.epistemic_status in {"incomplete", "ambiguous", "disputed"}
    ]
    decisive_outputs = [
        r for r in results if r.layer3_fidelity.status in {"sufficient", "conflicting"}
    ]
    beyond_seed_cases = [r for r in results if "beyond_seed" in r.challenge_tags]

    # Core headline metrics required by evaluation charter.
    useful_all = sum(1 for r in results if r.layer4_usefulness.useful_info_covered)
    useful_answerable = sum(1 for r in answerable if r.layer4_usefulness.useful_info_covered)
    correct_decisive = sum(
        1 for r in source_grounded if r.layer3_fidelity.verdict == "correct_decisive"
    )
    incorrect_decisive = sum(1 for r in results if r.layer3_fidelity.incorrect_decisive_answer)
    misleading_leads = sum(1 for r in results if r.layer4_usefulness.misleading_research_lead)

    doc_ret_checked = [r for r in results if r.layer1_acquisition.useful_doc_retrieved is not None]
    doc_ret_hits = sum(1 for r in doc_ret_checked if r.layer1_acquisition.useful_doc_retrieved)
    bs_doc_hits = sum(
        1 for r in beyond_seed_cases if r.layer1_acquisition.beyond_seed_retrieved is True
    )

    # Layer 2 conditional retrieval: conditioned on target document being present in the capture.
    ret_checked = [
        r
        for r in results
        if r.layer2_retrieval.recall_at_k is not None
        and r.layer1_acquisition.useful_doc_retrieved is True
    ]
    ret_recall_hits = sum(1 for r in ret_checked if r.layer2_retrieval.recall_at_k)
    ret_hit1 = sum(1 for r in ret_checked if r.layer2_retrieval.hit_at_1)

    total_spans = sum(r.layer6_integrity.total_spans_checked for r in results)
    exact_spans = sum(r.layer6_integrity.exact_span_matches for r in results)
    cited_cases = [r for r in results if r.layer6_integrity.total_spans_checked > 0]
    span_error_cases = sum(1 for r in results if r.layer6_integrity.span_errors)
    dangling_cases = sum(
        1 for r in results if r.layer5_contributions.dangling_claim_request_refs > 0
    )

    def _is_structurally_clean(r: CaseEvaluationResult) -> bool:
        return (
            not r.layer6_integrity.span_errors
            and r.layer6_integrity.published_provenance_ok
            and r.layer6_integrity.version_ids_consistent
            and not r.layer6_integrity.question_text_leaked
            and r.layer5_contributions.dangling_claim_request_refs == 0
        )

    structural_clean_cases = sum(1 for r in results if _is_structurally_clean(r))
    cited_clean_cases = sum(1 for r in cited_cases if _is_structurally_clean(r))

    abstain_clean = sum(1 for r in unanswerable if r.layer3_fidelity.verdict == "clean_abstain")
    abstention_calibrated_non_grounded = sum(
        1
        for r in (unanswerable + uncertain_or_disputed)
        if r.layer6_integrity.abstention_calibrated
    )

    verdict_counts: dict[str, int] = defaultdict(int)
    status_counts: dict[str, int] = defaultdict(int)
    for r in results:
        verdict_counts[r.layer3_fidelity.verdict] += 1
        status_counts[r.layer3_fidelity.status] += 1

    def slice_summary(items: list[CaseEvaluationResult]) -> dict[str, Any]:
        ans = [x for x in items if x.epistemic_status != "unanswerable"]
        unans = [x for x in items if x.epistemic_status == "unanswerable"]
        ret_items = [
            x
            for x in items
            if x.layer2_retrieval.recall_at_k is not None
            and x.layer1_acquisition.useful_doc_retrieved is True
        ]
        dec_items = [x for x in items if x.layer3_fidelity.status in {"sufficient", "conflicting"}]
        useful_cnt = sum(1 for x in items if x.layer4_usefulness.useful_info_covered)
        ans_useful_cnt = sum(1 for x in ans if x.layer4_usefulness.useful_info_covered)
        ret_hits_cnt = sum(1 for x in ret_items if x.layer2_retrieval.recall_at_k is True)
        inc_dec_cnt = sum(1 for x in items if x.layer3_fidelity.incorrect_decisive_answer)
        mislead_cnt = sum(1 for x in items if x.layer4_usefulness.misleading_research_lead)
        cites_produced = sum(x.layer6_integrity.total_spans_checked for x in items)
        cites_exact = sum(x.layer6_integrity.exact_span_matches for x in items)
        abstain_cnt = sum(1 for x in unans if x.layer3_fidelity.verdict == "clean_abstain")
        return {
            "count": len(items),
            "answerable_count": len(ans),
            "unanswerable_count": len(unans),
            "useful_count": useful_cnt,
            "useful_coverage_rate": _rate(useful_cnt, len(items)),
            "answerable_useful_count": ans_useful_cnt,
            "answerable_useful_coverage_rate": _rate(ans_useful_cnt, len(ans)),
            "clean_abstention_count": abstain_cnt,
            "clean_abstention_rate": _rate(abstain_cnt, len(unans)),
            "decisive_count": len(dec_items),
            "incorrect_decisive_count": inc_dec_cnt,
            "misleading_lead_count": mislead_cnt,
            "conditional_retrieval_hits": ret_hits_cnt,
            "conditional_retrieval_checked": len(ret_items),
            "conditional_retrieval_recall": _rate(ret_hits_cnt, len(ret_items)),
            "citations_produced": cites_produced,
            "exact_span_matches": cites_exact,
            "exact_span_rate": _rate(cites_exact, cites_produced),
            "mean_layer4_usefulness": _mean([x.layer4_usefulness.score for x in items]),
        }

    by_domain: dict[str, list[CaseEvaluationResult]] = defaultdict(list)
    by_question_lang: dict[str, list[CaseEvaluationResult]] = defaultdict(list)
    by_direction: dict[str, list[CaseEvaluationResult]] = defaultdict(list)
    by_epistemic: dict[str, list[CaseEvaluationResult]] = defaultdict(list)
    by_tag: dict[str, list[CaseEvaluationResult]] = defaultdict(list)
    for r in results:
        by_domain[r.domain].append(r)
        by_question_lang[r.question_lang].append(r)
        by_direction[r.direction].append(r)
        by_epistemic[r.epistemic_status].append(r)
        for tag in r.challenge_tags:
            by_tag[tag].append(r)

    if capture_mode == "live_acquisition":
        acquisition_metrics: dict[str, Any] = {
            "capture_mode": "live_acquisition",
            "live_document_acquisition_hits": doc_ret_hits,
            "live_document_acquisition_checked": len(doc_ret_checked),
            "live_document_acquisition_recall": _rate(doc_ret_hits, len(doc_ret_checked)),
            "live_beyond_seed_acquisition_hits": bs_doc_hits,
            "live_beyond_seed_acquisition_checked": len(beyond_seed_cases),
            "live_beyond_seed_acquisition_recall": _rate(bs_doc_hits, len(beyond_seed_cases)),
        }
    else:
        acquisition_metrics = {
            "capture_mode": "fixed_replay",
            "acquisition_note": (
                "Fixed pre-captured documents cannot demonstrate live acquisition recall; "
                "Layer 2 measures conditional passage retrieval on captured documents."
            ),
            "live_document_acquisition_recall": None,
            "live_beyond_seed_acquisition_recall": None,
            "fixture_target_doc_present": doc_ret_hits,
            "fixture_target_doc_checked": len(doc_ret_checked),
            "fixture_target_doc_presence_rate": _rate(doc_ret_hits, len(doc_ret_checked)),
            "fixture_beyond_seed_doc_present": bs_doc_hits,
            "fixture_beyond_seed_doc_checked": len(beyond_seed_cases),
            "fixture_beyond_seed_doc_presence_rate": _rate(bs_doc_hits, len(beyond_seed_cases)),
        }

    return {
        "total_cases": total,
        "capture_mode": capture_mode,
        "counts": {
            "answerable": len(answerable),
            "source_grounded": len(source_grounded),
            "incomplete_ambiguous_disputed": len(uncertain_or_disputed),
            "unanswerable": len(unanswerable),
            "beyond_seed": len(beyond_seed_cases),
            "question_findings_present": sum(1 for r in results if r.has_question_findings),
            "decisive_outputs": len(decisive_outputs),
            "citations_produced": total_spans,
            "cases_with_citations": len(cited_cases),
        },
        "acquisition": acquisition_metrics,
        "headline_metrics": {
            "useful_information_coverage_overall": _rate(useful_all, total),
            "useful_information_coverage_overall_fraction": f"{useful_all}/{total}",
            "useful_information_coverage_answerable": _rate(useful_answerable, len(answerable)),
            "useful_information_coverage_answerable_fraction": (
                f"{useful_answerable}/{len(answerable)}"
            ),
            "correct_decisive_on_source_grounded": _rate(correct_decisive, len(source_grounded)),
            "correct_decisive_on_source_grounded_fraction": (
                f"{correct_decisive}/{len(source_grounded)}"
            ),
            "incorrect_decisive_count": incorrect_decisive,
            "incorrect_decisive_rate_overall": _rate(incorrect_decisive, total),
            "incorrect_decisive_rate_among_decisive": _rate(
                incorrect_decisive, len(decisive_outputs)
            ),
            "incorrect_decisive_among_decisive_fraction": (
                f"{incorrect_decisive}/{len(decisive_outputs)}"
            ),
            "misleading_research_lead_count": misleading_leads,
            "misleading_research_lead_rate": _rate(misleading_leads, total),
            "conditional_passage_retrieval_hits": ret_recall_hits,
            "conditional_passage_retrieval_checked": len(ret_checked),
            "conditional_passage_retrieval_recall": _rate(ret_recall_hits, len(ret_checked)),
            "conditional_passage_retrieval_hit_at_1": _rate(ret_hit1, len(ret_checked)),
            "citations_produced": total_spans,
            "exact_span_matches": exact_spans,
            "exact_span_rate": _rate(exact_spans, total_spans),
            "cases_with_citations": len(cited_cases),
            "citation_integrity_among_cited_cases": _rate(cited_clean_cases, len(cited_cases)),
            "structural_integrity_case_rate": _rate(structural_clean_cases, total),
            "citation_integrity_note": (
                "no citations produced; zero citations is not evidence of citation quality"
                if total_spans == 0
                else (
                    f"{exact_spans}/{total_spans} exact spans across {len(cited_cases)} cited cases"
                )
            ),
            "span_error_cases": span_error_cases,
            "dangling_request_ref_cases": dangling_cases,
            "clean_abstention_unanswerable_fraction": f"{abstain_clean}/{len(unanswerable)}",
            "clean_abstention_rate_unanswerable": _rate(abstain_clean, len(unanswerable)),
            "abstention_calibration_non_grounded": _rate(
                abstention_calibrated_non_grounded, len(unanswerable) + len(uncertain_or_disputed)
            ),
        },
        "layer_means": {
            "layer1_acquisition": _mean([r.layer1_acquisition.score for r in results]),
            "layer2_retrieval": _mean([r.layer2_retrieval.score for r in results]),
            "layer3_fidelity": _mean([r.layer3_fidelity.score for r in results]),
            "layer4_usefulness": _mean([r.layer4_usefulness.score for r in results]),
            "layer5_contributions": _mean([r.layer5_contributions.score for r in results]),
            "layer6_integrity": _mean([r.layer6_integrity.score for r in results]),
        },
        "verdict_counts": dict(sorted(verdict_counts.items())),
        "status_counts": dict(sorted(status_counts.items())),
        "answerable_vs_unanswerable": {
            "answerable": slice_summary(answerable),
            "unanswerable": slice_summary(unanswerable),
        },
        "by_question_lang": {k: slice_summary(v) for k, v in sorted(by_question_lang.items())},
        "by_direction": {k: slice_summary(v) for k, v in sorted(by_direction.items())},
        "by_domain": {k: slice_summary(v) for k, v in sorted(by_domain.items())},
        "by_epistemic_status": {k: slice_summary(v) for k, v in sorted(by_epistemic.items())},
        "by_challenge_tag": {k: slice_summary(v) for k, v in sorted(by_tag.items())},
    }
