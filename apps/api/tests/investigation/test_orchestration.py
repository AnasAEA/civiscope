"""Seed URL to machine investigation version, with a test double standing in for retrieval."""

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from acq_support import SEED, SHARED, A, B, Site, default_routes, page, policy
from acq_support import request as build_request
from pydantic import ValidationError

from civiscope_api.acquisition import FeedSource
from civiscope_api.acquisition.rank import terms
from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MachineInvestigationVersion,
    MethodRef,
    RelationshipType,
    RunStatus,
    ScoreSemantics,
)
from civiscope_api.investigation import acquire_evidence, analyze_evidence, assemble_investigation

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


class TokenOverlapRetrieval:
    """Test double for the retrieval component. Not a production retriever.

    Pairs the first passages of two documents when they share enough vocabulary.
    """

    method = MethodRef(name="test-double-token-overlap", version="0")

    def related(self, artifacts: Sequence[ArtifactVersion]) -> list[InferredRelationship]:
        found = []
        for index, first in enumerate(artifacts):
            for second in artifacts[index + 1 :]:
                a, b = set(terms(first.text)), set(terms(second.text))
                score = len(a & b) / len(a | b)
                if score < 0.2:
                    continue
                pa, pb = first.passages[0], second.passages[0]
                found.append(
                    InferredRelationship(
                        source_version_id=first.version_id,
                        target_version_id=second.version_id,
                        relationship_type=RelationshipType.TOPICAL_SIMILARITY,
                        supporting_spans=(
                            first.span(pa.start, pa.end),
                            second.span(pb.start, pb.end),
                        ),
                        method=self.method,
                        score=round(score, 3),
                        score_semantics=ScoreSemantics.TOKEN_OVERLAP,
                        limitations=("Vocabulary overlap only.",),
                    )
                )
        return found


def acquire(routes=None, **budget):
    async def scenario():
        site = Site(routes)
        async with site.serve():
            source = policy()
            return await acquire_evidence(
                build_request(SEED, source, **budget),
                sources={source.policy_id: FeedSource(source)},
                boundary=site.boundary(),
            )

    return asyncio.run(scenario())


def investigate(routes=None, **options) -> MachineInvestigationVersion:
    acquisition = acquire(routes)
    analysis = analyze_evidence(acquisition.artifacts, TokenOverlapRetrieval())
    return assemble_investigation(acquisition, analysis, now=lambda: NOW, **options)


def test_seed_to_machine_version_keeps_observed_and_inferred_findings_apart() -> None:
    acquisition = acquire()
    analysis = analyze_evidence(acquisition.artifacts, TokenOverlapRetrieval())
    version = assemble_investigation(acquisition, analysis, now=lambda: NOW)

    assert version.generated_by == "machine"
    assert version.investigation_id == "case-test" and version.run_id == "run-test"
    assert version.run_status is RunStatus.PARTIAL  # the 404 is carried through, not hidden
    assert len(version.artifacts) == 5
    by_basis = {basis: [r for r in version.relationships if r.basis == basis]
                for basis in ("observed", "machine_inferred")}  # fmt: skip
    assert {r.relationship_type for r in by_basis["observed"]} == {
        RelationshipType.EXPLICIT_HYPERLINK, RelationshipType.SHARED_TEXT,
    }  # fmt: skip
    assert by_basis["machine_inferred"]
    assert all(r.limitations and r.score is not None for r in by_basis["machine_inferred"])
    # Every finding quotes text that is really in a collected artifact.
    texts = {artifact.version_id: artifact for artifact in acquisition.artifacts}
    for relationship in version.relationships:
        assert all(texts[s.artifact_version_id].supports(s) for s in relationship.supporting_spans)
    assert version.coverage_limitations == acquisition.coverage_limitations
    assert any("not agreement" in limitation for limitation in version.analysis_limitations)
    assert MachineInvestigationVersion.model_validate_json(version.model_dump_json()) == version


def test_machine_version_has_no_endorsement_or_verdict_field() -> None:
    fields = set(MachineInvestigationVersion.model_fields)
    assert not fields & {"endorsed", "endorsement", "verdict", "assessment", "status", "confidence"}
    payload = investigate().model_dump()
    for forbidden in (
        {"endorsed_by": "reviewer-1"},
        {"generated_by": "human"},
        {"verdict": "true"},
    ):
        with pytest.raises(ValidationError):
            MachineInvestigationVersion.model_validate({**payload, **forbidden})


def test_chronology_keeps_declared_and_collected_times_separate() -> None:
    version = investigate()
    dated = [
        e for e in version.chronology if e.declared_published_at and e.declared_published_at.parsed
    ]
    undated = [e for e in version.chronology if e not in dated]
    assert [e.source_url for e in dated] == [SEED, f"{A}/news/water-test-results"]
    assert dated[0].declared_published_at.parsed < dated[1].declared_published_at.parsed
    assert version.chronology[: len(dated)] == tuple(dated)  # undated entries come last
    assert {e.source_url for e in undated} == {
        f"{A}/news/council-statement", f"{A}/news/test-method", f"{B}/wire/water-notice-copy",
    }  # fmt: skip
    assert all(e.collected_at is not None for e in version.chronology)
    # The copy has no declared date, so nothing here says which of the two came first.
    names = set(MachineInvestigationVersion.model_fields) | set(type(dated[0]).model_fields)
    assert not names & {"origin", "first_published_by", "source_of", "earliest", "propagation"}


def test_same_evidence_gives_the_same_version_and_new_evidence_a_new_one() -> None:
    first = investigate()
    again = investigate()
    assert first.machine_version_id == again.machine_version_id and first.changes is None
    snapshot = first.model_dump_json()

    routes = default_routes()
    routes[f"{A}/news/citizen-photo"] = page(
        "Resident photo of the tap water notice",
        "<p>A resident shared the printed water notice.</p>",
    )
    routes[SEED] = page(
        "Water notice",
        f"<p>{SHARED}</p><p>The <a href='/news/council-statement'>council statement</a> and a "
        "<a href='/news/citizen-photo'>resident photo of the water notice</a>.</p>",
        head='<meta property="article:published_time" content="2026-11-12T07:00:00+01:00">',
    )
    updated = investigate(routes, previous=first)
    assert updated.machine_version_id != first.machine_version_id
    assert updated.changes.previous_version_id == first.machine_version_id
    added_urls = {a.source_url for a in updated.artifacts
                  if a.version_id in updated.changes.added_artifact_versions}  # fmt: skip
    assert f"{A}/news/citizen-photo" in added_urls
    assert updated.changes.added_relationships and not updated.changes.is_empty
    # The earlier version is untouched: immutable and still valid.
    with pytest.raises(ValidationError, match="frozen"):
        first.relationships = ()
    assert first.model_dump_json() == snapshot


def test_a_rejected_interpretation_does_not_return_on_rerun() -> None:
    first = investigate()
    wrong = next(r for r in first.relationships if r.basis == "machine_inferred")
    rerun = investigate(previous=first, rejected_relationship_ids={wrong.relationship_id})
    assert wrong.relationship_id not in {r.relationship_id for r in rerun.relationships}
    assert rerun.suppressed_by_correction == (wrong.relationship_id,)
    assert rerun.changes.removed_relationships == (wrong.relationship_id,)
    assert len(rerun.artifacts) == len(first.artifacts)  # the source observation is preserved
    # A new method version is a new scope: the correction does not silently extend to it.
    newer = InferredRelationship.model_validate(
        {**wrong.model_dump(), "method": {"name": wrong.method.name, "version": "1"}}
    )
    assert newer.relationship_id != wrong.relationship_id


class Fabricating:
    """A provider that returns candidates quoting text nobody collected."""

    method = MethodRef(name="test-double-fabricating", version="0")

    def related(self, artifacts: Sequence[ArtifactVersion]) -> list[InferredRelationship]:
        first, second = artifacts[0], artifacts[1]
        honest = first.span(0, 12)
        forged = honest.model_copy(update={"quote": "x" * 12})
        stranger = honest.model_copy(update={"artifact_version_id": "av_unknown"})

        def candidate(span, target=second.version_id):
            return InferredRelationship.model_construct(
                basis="machine_inferred",
                source_version_id=first.version_id,
                target_version_id=target,
                relationship_type=RelationshipType.SAME_ASSERTION,
                supporting_spans=(span,),
                method=self.method,
                score=0.99,
                score_semantics=ScoreSemantics.UNCALIBRATED_MODEL_SCORE,
                limitations=("none",),
            )

        return [
            candidate(honest),
            candidate(forged),
            candidate(stranger),
            candidate(honest, "av_x"),
        ]


def test_provider_output_that_does_not_quote_collected_text_is_dropped() -> None:
    acquisition = acquire()
    analysis = analyze_evidence(acquisition.artifacts, Fabricating())
    assert len(analysis.relationships) == 1 and analysis.rejected_candidates == 3
    assert any("dropped" in limitation for limitation in analysis.limitations)
    version = assemble_investigation(acquisition, analysis, now=lambda: NOW)
    assert sum(r.method.name == "test-double-fabricating" for r in version.relationships) == 1


def test_single_document_yields_a_version_with_no_suggestions() -> None:
    acquisition = acquire(max_depth=0)
    analysis = analyze_evidence(acquisition.artifacts, TokenOverlapRetrieval())
    version = assemble_investigation(acquisition, analysis, now=lambda: NOW)
    assert not version.relationships and len(version.artifacts) == 1
    assert any("Fewer than two" in limitation for limitation in version.analysis_limitations)


def test_nothing_is_assembled_from_a_run_that_collected_nothing() -> None:
    blocked = acquire(routes={})
    assert blocked.status is RunStatus.FAILED and not blocked.artifacts
    analysis = analyze_evidence(blocked.artifacts, TokenOverlapRetrieval())
    with pytest.raises(ValueError, match="at least one collected artifact"):
        assemble_investigation(blocked, analysis)


def test_analysis_of_other_artifacts_cannot_be_attached_to_a_run() -> None:
    acquisition = acquire(max_depth=0)
    other = analyze_evidence(acquire().artifacts, TokenOverlapRetrieval())
    with pytest.raises(ValueError, match="did not collect"):
        assemble_investigation(acquisition, other)
