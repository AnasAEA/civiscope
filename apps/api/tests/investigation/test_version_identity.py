"""Machine version identity: logical relationship IDs, content fingerprints and version IDs."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from test_orchestration import NOW, TokenOverlapRetrieval, acquire

from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus, load_corpus
from civiscope_api.contracts import (
    AnalysisResult,
    InferredRelationship,
    MachineInvestigationVersion,
)
from civiscope_api.investigation import NoRetrieval, analyze_evidence, assemble_investigation


def baseline():
    acquisition = acquire()
    analysis = analyze_evidence(acquisition.artifacts, TokenOverlapRetrieval())
    assert analysis.relationships, "the test double should suggest at least one relationship"
    return acquisition, analysis


def with_relationships(analysis: AnalysisResult, relationships) -> AnalysisResult:
    return analysis.model_copy(update={"relationships": tuple(relationships)})


def moved_target_span(relationship: InferredRelationship, artifacts) -> InferredRelationship:
    """Same endpoints, type and method, but quoting a shorter part of the target passage."""
    target = next(a for a in artifacts if a.version_id == relationship.target_version_id)
    old = relationship.supporting_spans[1]
    new = target.span(old.start, old.end - 5)
    return relationship.model_copy(
        update={"supporting_spans": (relationship.supporting_spans[0], new)}
    )


def version(acquisition, analysis, **options) -> MachineInvestigationVersion:
    return assemble_investigation(acquisition, analysis, now=lambda: NOW, **options)


def test_same_findings_in_a_different_order_give_the_same_version_id():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    shuffled_run = acquisition.model_copy(
        update={"relationships": tuple(reversed(acquisition.relationships))}
    )
    shuffled = with_relationships(analysis, reversed(analysis.relationships))
    assert len(acquisition.relationships) + len(analysis.relationships) > 1
    again = version(shuffled_run, shuffled)
    assert again.machine_version_id == first.machine_version_id
    # The order really changed, so the equal ID is not trivial.
    assert [r.relationship_id for r in again.relationships] != [
        r.relationship_id for r in first.relationships
    ]


def test_different_supporting_spans_give_a_different_version_id():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    original = analysis.relationships[0]
    moved = moved_target_span(original, acquisition.artifacts)
    assert moved.relationship_id == original.relationship_id
    assert moved.content_fingerprint != original.content_fingerprint
    second = version(
        acquisition, with_relationships(analysis, (moved, *analysis.relationships[1:]))
    )
    assert second.machine_version_id != first.machine_version_id


def test_a_different_score_gives_a_different_version_id():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    original = analysis.relationships[0]
    rescored = original.model_copy(update={"score": round(original.score / 2, 3)})
    assert rescored.relationship_id == original.relationship_id
    second = version(
        acquisition, with_relationships(analysis, (rescored, *analysis.relationships[1:]))
    )
    assert second.machine_version_id != first.machine_version_id


def test_different_limitations_give_a_different_version_id():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    failed = analysis.model_copy(
        update={"limitations": (*analysis.limitations, "Retrieval failed.")}
    )
    assert version(acquisition, failed).machine_version_id != first.machine_version_id


def test_corrections_keep_using_the_stable_relationship_id():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    original = analysis.relationships[0]
    moved = moved_target_span(original, acquisition.artifacts)
    changed = with_relationships(analysis, (moved, *analysis.relationships[1:]))

    second = version(acquisition, changed, previous=first)
    assert second.changes.changed_relationships == (original.relationship_id,)
    assert original.relationship_id not in second.changes.added_relationships
    assert not second.changes.is_empty

    # A reviewer rejected the relationship on the first version. New spans do not bring it back.
    corrected = version(
        acquisition, changed, previous=first, rejected_relationship_ids={original.relationship_id}
    )
    assert original.relationship_id not in {r.relationship_id for r in corrected.relationships}
    assert corrected.suppressed_by_correction == (original.relationship_id,)
    assert corrected.changes.removed_relationships == (original.relationship_id,)


def test_duplicate_candidates_keep_the_same_one_whatever_their_order():
    acquisition, analysis = baseline()
    original = analysis.relationships[0]
    moved = moved_target_span(original, acquisition.artifacts)

    class Fixed:
        method = TokenOverlapRetrieval.method

        def __init__(self, relationships):
            self.relationships = relationships

        def related(self, artifacts):
            return self.relationships

    forward = analyze_evidence(acquisition.artifacts, Fixed([original, moved]))
    backward = analyze_evidence(acquisition.artifacts, Fixed([moved, original]))
    assert forward.relationships == backward.relationships
    assert len(forward.relationships) == 1


def test_an_unchanged_rerun_keeps_the_version_id():
    corpus = load_corpus()
    investigation_id = "rerun-case"
    versions = []
    for run_id in ("run-first", "run-second"):
        request = acquisition_request(run_id, investigation_id, corpus.seed_urls[0])
        result = asyncio.run(collect_corpus(request, "test"))
        created = datetime(2026, 11, 16, tzinfo=UTC) + timedelta(hours=len(versions))
        versions.append(
            assemble_investigation(
                result, analyze_evidence(result.artifacts, NoRetrieval()), now=lambda c=created: c
            )
        )
    first, second = versions
    assert first.run_id != second.run_id and first.created_at != second.created_at
    assert first.chronology[0].collected_at != second.chronology[0].collected_at
    assert first.machine_version_id == second.machine_version_id


def test_a_tampered_finding_fails_the_version_id_check():
    acquisition, analysis = baseline()
    stored = version(acquisition, analysis).model_dump(mode="json")
    inferred = next(r for r in stored["relationships"] if r["basis"] == "machine_inferred")
    inferred["score"] = 0.01
    with pytest.raises(ValidationError, match="machine_version_id does not match"):
        MachineInvestigationVersion.model_validate(stored)


def test_duplicate_chronology_entry_is_rejected_even_when_every_artifact_appears():
    acquisition, analysis = baseline()
    stored = version(acquisition, analysis).model_dump(mode="json")
    assert {e["version_id"] for e in stored["chronology"]} == {
        a["version_id"] for a in stored["artifacts"]
    }
    stored["chronology"].append(stored["chronology"][0])
    with pytest.raises(ValidationError, match="more than once"):
        MachineInvestigationVersion.model_validate(stored)


def test_the_same_relationship_id_twice_in_one_version_is_rejected():
    acquisition, analysis = baseline()
    stored = version(acquisition, analysis).model_dump(mode="json")
    stored["relationships"].append(stored["relationships"][0])
    with pytest.raises(ValidationError, match="only once"):
        MachineInvestigationVersion.model_validate(stored)


def load_migration():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "migrations/versions/0004_content_version_ids.py"
    spec = importlib.util.spec_from_file_location("migration_0004", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_derives_the_same_ids_as_the_contract():
    from civiscope_api.contracts.common import derive_id

    migration = load_migration()
    acquisition, analysis = baseline()
    current = version(acquisition, analysis)
    stored = current.model_dump(mode="json")
    assert migration.content_version_id(stored) == current.machine_version_id
    legacy = derive_id(
        "mv",
        current.investigation_id,
        *sorted(a.version_id for a in current.artifacts),
        "|",
        *sorted(r.relationship_id for r in current.relationships),
    )
    assert migration.legacy_version_id(stored) == legacy


def replace_artifact(acquisition, index, **changes):
    artifacts = list(acquisition.artifacts)
    artifacts[index] = artifacts[index].model_copy(update=changes)
    return acquisition.model_copy(update={"artifacts": tuple(artifacts)})


def test_a_changed_title_or_declared_date_gives_a_different_version_id():
    from civiscope_api.contracts import DeclaredDate

    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    # Same extracted text, so the artifact version ID does not change. The chronology does.
    retitled = replace_artifact(acquisition, 1, title="Another title")
    assert retitled.artifacts[1].version_id == acquisition.artifacts[1].version_id
    assert version(retitled, analysis).machine_version_id != first.machine_version_id
    redated = replace_artifact(
        acquisition,
        1,
        declared_published_at=DeclaredDate(
            raw="2020-01-01T00:00:00Z",
            parsed=datetime(2020, 1, 1, tzinfo=UTC),
            source_field="meta:article:published_time",
        ),
    )
    assert version(redated, analysis).machine_version_id != first.machine_version_id


@pytest.mark.parametrize(("score", "as_stored"), [(-0.0, 0), (1e16, 10_000_000_000_000_000)])
def test_scores_hash_the_same_after_postgres_normalises_them(score, as_stored):
    acquisition, analysis = baseline()
    relationship = InferredRelationship.model_validate(
        {
            **analysis.relationships[0].model_dump(),
            "score": score,
            "score_semantics": "lexical_bm25",
        }
    )
    stored = relationship.model_dump(mode="json")
    stored["score"] = as_stored  # what JSONB gives back
    reread = InferredRelationship.model_validate(stored)
    assert reread.content_fingerprint == relationship.content_fingerprint


def test_an_infinite_score_is_rejected():
    acquisition, analysis = baseline()
    dumped = analysis.relationships[0].model_dump()
    dumped["score_semantics"] = "lexical_bm25"
    dumped["score"] = float("inf")
    with pytest.raises(ValidationError, match="finite"):
        InferredRelationship.model_validate(dumped)
