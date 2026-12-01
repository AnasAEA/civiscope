import pytest
from pydantic import ValidationError

from civiscope_api.claim_comparison import (
    ClaimComparisons,
    ComparisonClaim,
    EvidenceCandidate,
    compare_claim,
)
from civiscope_api.claim_comparison.projection import compare_requests
from civiscope_api.contracts.examples import example_artifact


def _artifact(text, name="record"):
    return example_artifact(f"https://records.example/{name}", text, title=name)


def _candidate(artifact, index=0, **kwargs):
    passage = artifact.passages[index]
    return EvidenceCandidate(span=artifact.span(passage.start, passage.end), **kwargs)


@pytest.mark.parametrize(
    ("claim", "source", "status", "reason"),
    [
        (
            "Every WMO dataset exceeded 1.5°C in 2024.",
            "Some WMO temperature datasets did not exceed 1.5°C in 2024.",
            "contradicts",
            "quantifier_conflict",
        ),
        (
            "Some WMO dataset exceeded 1.5°C in 2024.",
            "All 6 WMO datasets exceeded 1.5°C in 2024.",
            "supports",
            "quantifier_agrees",
        ),
        (
            "All WMO datasets exceeded 1.5°C in 2024.",
            "Some WMO datasets exceeded 1.5°C in 2024.",
            "abstains",
            "quantifier_unresolved",
        ),
        (
            "None of the WMO datasets exceeded 1.5°C in 2024.",
            "Not every WMO dataset exceeded 1.5°C in 2024.",
            "abstains",
            "quantifier_unresolved",
        ),
        (
            "Every WMO dataset exceeded 1.5°C in 2024.",
            "No WMO dataset exceeded 1.5°C in 2024.",
            "contradicts",
            "quantifier_conflict",
        ),
        (
            "Every WMO dataset exceeded 1.5°C in 2024.",
            "All 6 WMO datasets exceeded 1.5°C in 2023.",
            "abstains",
            "period_mismatch",
        ),
        (
            "All 5 WMO datasets exceeded 1.5°C in 2024.",
            "All 6 WMO datasets exceeded 1.5°C in 2024.",
            "abstains",
            "scope_mismatch",
        ),
        (
            "DART changed Dimorphos’s orbital period by 32 seconds.",
            "DART shortened the orbital period of Dimorphos by 32 minutes.",
            "contradicts",
            "value_or_unit_mismatch",
        ),
        (
            "DART changed Dimorphos’s orbital period by 0.5 hours.",
            "DART changed the orbital period of Dimorphos by 30 minutes.",
            "supports",
            "reported_value_matches",
        ),
        (
            "NASA DART changed Dimorphos’ orbital period by 1,920 seconds.",
            "DART changed the orbital period of Dimorphos by 32 minutes.",
            "supports",
            "reported_value_matches",
        ),
        (
            "DART changed Didymos’s orbital period by 32 seconds.",
            "DART shortened the orbital period of Dimorphos by 32 seconds.",
            "abstains",
            "entity_mismatch",
        ),
        (
            "DART changed Dimorphos’s orbital period by 32 seconds.",
            "DART did not change Dimorphos’s orbital period.",
            "contradicts",
            "negation",
        ),
        (
            "DART did not change Dimorphos’s orbital period by 0 seconds.",
            "DART changed Dimorphos’s orbital period by 30 minutes.",
            "supports",
            "value_or_unit_mismatch",
        ),
        (
            "DART changed Dimorphos’s orbital period by 32 seconds.",
            "DART shortened Dimorphos’s orbital period by 32 seconds and boosted its speed.",
            "abstains",
            "claim_not_addressed",
        ),
        (
            "DART hit Dimorphos on 2022-09-26.",
            "DART hit Dimorphos on September 26, 2022.",
            "supports",
            "date_matches",
        ),
        (
            "DART hit Dimorphos on 2022-09-26.",
            "DART hit Dimorphos on September 26.",
            "abstains",
            "date_incomplete",
        ),
        (
            "DART hit Dimorphos on 2022-09-26.",
            "DART hit Dimorphos on September 26, 2023.",
            "contradicts",
            "date_mismatch",
        ),
    ],
)
def test_material_differences(claim, source, status, reason):
    artifact = _artifact(source)
    observed = compare_claim(
        ComparisonClaim(claim_id="control", text=claim),
        [_candidate(artifact)],
        {artifact.version_id: artifact},
    )
    assert observed.status == status
    assert observed.evidence[0].reason == reason
    assert artifact.supports(observed.evidence[0].span)


def test_exact_copies_share_wording_and_do_not_add_support():
    text = "DART changed Dimorphos’s orbital period by 30 minutes."
    original = _artifact(f"🚀\n{text}", "original")
    copy = _artifact(text.upper(), "copy")
    claim = ComparisonClaim(claim_id="control", text=text)
    observed = compare_claim(
        claim,
        [_candidate(original, 1), _candidate(copy)],
        {original.version_id: original, copy.version_id: copy},
    )
    result = ClaimComparisons(version_record_id="record", comparisons=(observed,))
    assert ClaimComparisons.model_validate_json(result.model_dump_json()) == result
    first, second = observed.evidence
    assert (first.relationship, second.relationship) == ("supports", "repeated")
    assert first.span.start == 2
    assert first.source_independence == "unknown"
    assert second.source_independence == "shared_wording"


def test_request_cannot_use_its_own_claim_or_repeat_as_corroboration():
    text = "DART changed Dimorphos’s orbital period by 30 minutes."
    report = _artifact(text, "report")
    copy = _artifact(text, "copy")
    claim = ComparisonClaim(
        claim_id="erq_control", request_id="erq_control", text=text, span=_candidate(report).span
    )
    observed = compare_claim(
        claim,
        [_candidate(report), _candidate(copy)],
        {report.version_id: report, copy.version_id: copy},
    )
    assert (observed.status, observed.reason) == ("abstains", "repeated_wording_only")
    assert [item.relationship for item in observed.evidence] == ["repeated"]


def test_request_repeat_uses_word_boundaries():
    report = _artifact("DART hit Dimorphos on September 2.", "report")
    source = _artifact("DART hit Dimorphos on September 26.", "source")
    claim = ComparisonClaim(claim_id="control", text=report.text, span=_candidate(report).span)
    observed = compare_claim(
        claim, [_candidate(source)], {report.version_id: report, source.version_id: source}
    )
    assert observed.status == "contradicts"


def test_flagged_repeated_reference_wins_when_also_sent_as_related():
    artifact = _artifact("DART changed Dimorphos’s orbital period by 30 minutes.")
    claim = ComparisonClaim(claim_id="control", text=artifact.text)
    observed = compare_claim(
        claim,
        [_candidate(artifact), _candidate(artifact, repeated_claim=True)],
        {artifact.version_id: artifact},
    )
    assert [item.relationship for item in observed.evidence] == ["repeated"]


def test_conflicting_passages_abstain_without_resolving_by_vote():
    source = _artifact(
        "DART changed Dimorphos’s orbital period by 30 minutes.\n"
        "DART shortened Dimorphos’s orbital period by 40 minutes."
    )
    claim = ComparisonClaim(
        claim_id="control", text="DART changed Dimorphos’s orbital period by 30 minutes."
    )
    observed = compare_claim(
        claim, [_candidate(source), _candidate(source, 1)], {source.version_id: source}
    )
    assert (observed.status, observed.reason) == ("abstains", "conflicting_evidence")
    assert [item.relationship for item in observed.evidence] == ["supports", "contradicts"]


def test_rejects_spans_with_mismatched_stored_quote():
    artifact = _artifact("DART changed Dimorphos’s orbital period by 30 minutes.")
    span = _candidate(artifact).span
    wrong = span.model_copy(update={"quote": span.quote.replace("30", "32")})
    with pytest.raises(ValueError, match="span does not match stored artifact"):
        compare_claim(
            ComparisonClaim(claim_id="control", text=span.quote),
            [EvidenceCandidate(span=wrong)],
            {artifact.version_id: artifact},
        )
    with pytest.raises(ValidationError, match="claim text must equal"):
        ComparisonClaim(claim_id="control", text=wrong.quote, span=span)


def test_joins_v4_claim_span_and_id_to_exact_citations():
    report = _artifact("🌊\nDART changed Dimorphos’s orbital period by 32 seconds.", "report")
    record = _artifact("DART shortened the orbital period of Dimorphos by 32 minutes.", "source")
    copy = _artifact(report.passage_text(report.passages[1]), "copy")
    claim_span = _candidate(report, 1).span
    source_span = _candidate(record).span
    copy_span = _candidate(copy).span
    request_id = "erq_1d29747eb560320c1a85a9f0c6dd65cf"

    def reference(role, span):
        ref = {
            "role": role,
            "artifact_version_id": span.artifact_version_id,
            "span": {"start": span.start, "end": span.end},
        }
        if role == "claim_passage":
            ref["quote"] = span.quote
        return ref

    request = {
        "kind": "claim_primary_evidence",
        "request_id": request_id,
        "references": [
            reference("claim_passage", claim_span),
            reference("related_passage", source_span),
            reference("repeated_claim", copy_span),
        ],
        "gap": {"state": "open"},
    }
    response = {
        "contract": "evidence-request-1",
        "version_record_id": "record-1",
        "machine_version_id": "version-1",
        "rules": {"name": "civiscope-evidence-rules", "version": "4"},
        "requests": [request],
    }
    artifacts = {artifact.version_id: artifact for artifact in (report, record, copy)}
    out = compare_requests(
        response, version_record_id="record-1", machine_version_id="version-1", artifacts=artifacts
    )
    (result,) = out.comparisons
    assert result.claim.request_id == request_id
    assert result.claim.span == claim_span and claim_span.start == 2
    assert result.status == "contradicts"
    first, second = result.evidence
    assert first.span == source_span and first.reason == "value_or_unit_mismatch"
    assert second.span == copy_span and second.source_independence == "shared_wording"
    assert request["gap"] == {"state": "open"}
    with pytest.raises(ValueError, match="same publication"):
        compare_requests(
            response,
            version_record_id="record-2",
            machine_version_id="version-1",
            artifacts=artifacts,
        )


def test_general_comparison_joins_versioned_request_to_different_source_units():
    report = _artifact("🌉\nThe Riverton tunnel is 1.2 km long.", "bulletin")
    survey = _artifact("The length of the Riverton tunnel is 1,200 metres.", "survey")
    other = _artifact("The Riverdale tunnel is 1,200 metres long.", "other")
    claim_span = _candidate(report, 1).span
    source_span = _candidate(survey).span
    other_span = _candidate(other).span
    response = {
        "contract": "evidence-request-1",
        "version_record_id": "record",
        "machine_version_id": "machine",
        "rules": {"name": "civiscope-evidence-rules", "version": "4"},
        "requests": [
            {
                "kind": "claim_primary_evidence",
                "request_id": "erq_tunnel",
                "references": [
                    {
                        "role": role,
                        "artifact_version_id": span.artifact_version_id,
                        "span": {"start": span.start, "end": span.end},
                        "quote": span.quote,
                    }
                    for role, span in (
                        ("claim_passage", claim_span),
                        ("related_passage", source_span),
                        ("related_passage", other_span),
                    )
                ],
            }
        ],
    }
    out = compare_requests(
        response,
        version_record_id="record",
        machine_version_id="machine",
        artifacts={artifact.version_id: artifact for artifact in (report, survey, other)},
    )
    (result,) = out.comparisons
    matching, unrelated = result.evidence
    assert out.contract == "claim-comparison-1" and out.method.version == "2"
    assert result.claim.request_id == "erq_tunnel"
    assert result.claim.span == claim_span and claim_span.start == 2
    assert result.status == matching.relationship == "supports"
    assert matching.span == source_span and survey.supports(matching.span)
    assert unrelated.relationship == "insufficient" and unrelated.span == other_span


def test_conflicting_statements_in_one_passage_keep_claim_open():
    conflicting = _artifact(
        "Elm City requires a parking permit. Elm City does not require a parking permit.", "notice"
    )
    supporting = _artifact("Elm City requires a parking permit.", "summary")
    result = compare_claim(
        ComparisonClaim(claim_id="claim", text=supporting.text),
        [_candidate(conflicting), _candidate(supporting)],
        {artifact.version_id: artifact for artifact in (conflicting, supporting)},
    )
    assert result.status == "abstains" and result.reason == "conflicting_evidence"
    assert result.evidence[0].reason == "conflicting_evidence"
