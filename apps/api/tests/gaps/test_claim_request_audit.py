from pathlib import Path

import pytest

from civiscope_api.contracts import EvidenceSpan
from civiscope_api.gaps.contracts import RequestKind
from civiscope_api.gaps.demo_reassembly import (
    DemoContribution,
    publish_initial_version,
    reassemble_version,
)


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from evaluation.claim_request_audit import __main__, experiment

    return __main__, experiment


def preview_publication(experiment, publication, focus=""):
    return experiment.preview(
        publication.run,
        publication.machine_version,
        publication.evidence_requests,
        version_record_id=publication.version_record_id,
        focus=focus,
    )


def test_development_examples_report_detection_and_record_types(audit):
    benchmark, _ = audit
    reports = benchmark.development()
    ranking = benchmark.ranking_check()
    for language in ("en", "fr"):
        baseline, candidate = (reports[language][method] for method in ("baseline", "candidate"))
        assert baseline["counts"]["gold_claims"] == 19
        assert (
            candidate["counts"]["false_positive_examples"]
            < baseline["counts"]["false_positive_examples"]
        )
        assert candidate["by_kind"]["legal"]["correct_record_types"] == 4
        assert candidate["by_kind"]["decision"]["correct_record_types"] == 3
        assert candidate["by_kind"]["qualitative"]["exact_claims"] == 0
        assert ranking[language]["with_focus"]["relevant_at_3"] == 2


def test_focus_reorders_without_dropping_different_outcomes_or_repeating_quotes(audit):
    benchmark, experiment = audit
    early = "Le laboratoire a mesuré 12 degrés en soirée."
    denied = "Le jury d’appel a rejeté le recours portuaire."
    allowed = "Le jury d’appel a confirmé le recours portuaire."
    quote = f"{early}\n👀 {denied}\n👀 {denied}\n{allowed}"
    (seed,) = benchmark.development_run(quote, "fr").artifacts
    pool = experiment.candidates(seed)
    assert len(pool) == 3
    neutral = experiment.rank(pool, "Quel résultat pour l’appel portuaire ?")
    leading = experiment.rank(pool, "Le jury d’appel a-t-il rejeté le recours portuaire ?")
    assert set(neutral) == set(leading) == set(pool)
    for ranked in (neutral, leading):
        assert [item.kind for item in ranked] == ["decision", "decision", "quantity"]
        assert all(seed.supports(item.span) for item in ranked)


def test_preview_keeps_exact_published_citation_and_reassembly_ancestry(audit):
    benchmark, experiment = audit
    legal = "L’article 82 du règlement du port impose un permis de nuit."
    decision = "Le tribunal a annulé le refus en appel."
    run = benchmark.development_run(f"{legal}\n{decision}", "fr-FR")
    v1 = publish_initial_version(run)
    requests = v1.evidence_requests
    request_before = requests.model_dump_json()
    (request,) = [r for r in requests.requests if r.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE]
    v2 = reassemble_version(
        run,
        [DemoContribution(run=None)],
        previous_version=v1.machine_version,
        previous_requests=requests,
        previous_version_record_id=v1.version_record_id,
    )
    for version in (v1, v2):
        result = preview_publication(experiment, version, focus="Appel devant le tribunal")
        assert result["version_record_id"] == version.version_record_id
        assert result["machine_version_id"] == version.machine_version.machine_version_id
        assert result["previous_machine_version_id"] == (
            None if version is v1 else v1.machine_version.machine_version_id
        )
        new, existing = result["candidates"]
        assert new["published_request_id"] is None and new["record_type"] == "decision"
        assert existing["published_request_id"] == request.request_id
        assert existing["record_type"] == "regulation"
        assert existing["action"].startswith("Cherchez le texte officiel")
        ref = request.references[0]
        (seed,) = run.artifacts
        span = EvidenceSpan.model_validate(existing["span"])
        assert seed.supports(span) and span.quote == ref.quote == legal
        assert (span.start, span.end) == (ref.span.start, ref.span.end)
    assert requests.model_dump_json() == request_before
    assert v1.version_record_id != v2.version_record_id
    assert {
        row["preview_claim_id"] for row in preview_publication(experiment, v1)["candidates"]
    } == {row["preview_claim_id"] for row in preview_publication(experiment, v2)["candidates"]}
    with pytest.raises(ValueError, match="one publication"):
        experiment.preview(
            v2.run, v2.machine_version, requests, version_record_id=v2.version_record_id
        )
