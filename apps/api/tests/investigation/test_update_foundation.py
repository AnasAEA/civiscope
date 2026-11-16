"""Identity rules the citizen update loop will rely on. The loop itself is not built.

A second version is assembled against the first; its diff must name every part of the version ID
that changed, so "store a new version" can be decided on the ID alone and shown from the diff.
Corrections attach to relationship_id and survive a rescored rerun. An endorsement will point at
a machine_version_id, so a stored version must keep that ID through a JSON round trip.
"""

import pytest
from pydantic import ValidationError
from test_orchestration import TokenOverlapRetrieval, acquire
from test_version_identity import baseline, moved_target_span, version, with_relationships

from civiscope_api.contracts import CoverageLimitation, MachineInvestigationVersion
from civiscope_api.contracts.runs import CoverageLimitationCode
from civiscope_api.investigation import analyze_evidence


def test_an_unchanged_rerun_has_the_same_id_and_an_empty_diff():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    again = version(acquisition, analysis, previous=first)
    assert again.machine_version_id == first.machine_version_id
    assert again.changes.is_empty


def test_new_evidence_gives_a_second_version_that_lists_it():
    full = acquire()
    smaller = full.model_copy(
        update={
            "artifacts": full.artifacts[:-1],
            "relationships": tuple(
                r
                for r in full.relationships
                if full.artifacts[-1].version_id not in (r.source_version_id, r.target_version_id)
            ),
        }
    )
    first = version(smaller, analyze_evidence(smaller.artifacts, TokenOverlapRetrieval()))
    second = version(
        full, analyze_evidence(full.artifacts, TokenOverlapRetrieval()), previous=first
    )
    assert second.machine_version_id != first.machine_version_id
    assert second.changes.previous_version_id == first.machine_version_id
    assert second.changes.added_artifact_versions == (full.artifacts[-1].version_id,)
    assert "chronology" in second.changes.other_changes


def test_a_limitation_only_change_is_not_an_empty_diff():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    extra = CoverageLimitation(
        code=CoverageLimitationCode.FETCH_FAILURES, detail="One fetch failed."
    )
    changed = acquisition.model_copy(
        update={"coverage_limitations": (*acquisition.coverage_limitations, extra)}
    )
    second = version(changed, analysis, previous=first)
    assert second.machine_version_id != first.machine_version_id
    assert not second.changes.is_empty
    assert second.changes.other_changes == ("coverage_limitations",)


def test_a_correction_keeps_applying_when_the_rejected_finding_is_rescored():
    acquisition, analysis = baseline()
    rejected = analysis.relationships[0]
    first = version(acquisition, analysis, rejected_relationship_ids={rejected.relationship_id})
    moved = moved_target_span(rejected, acquisition.artifacts)
    rerun = with_relationships(analysis, (moved, *analysis.relationships[1:]))
    second = version(
        acquisition, rerun, previous=first, rejected_relationship_ids={rejected.relationship_id}
    )
    assert rejected.relationship_id in second.suppressed_by_correction
    assert rejected.relationship_id not in {r.relationship_id for r in second.relationships}


def test_a_stored_version_keeps_its_id_and_cannot_claim_a_false_diff():
    acquisition, analysis = baseline()
    first = version(acquisition, analysis)
    second = version(acquisition, analysis, previous=first)
    # What an endorsement would freeze: the stored JSON gives back the same ID.
    stored = MachineInvestigationVersion.model_validate_json(second.model_dump_json())
    assert stored.machine_version_id == first.machine_version_id

    lying = second.model_dump(mode="json")
    lying["changes"]["added_relationships"] = [analysis.relationships[0].relationship_id]
    with pytest.raises(ValidationError, match="changes must be empty exactly when"):
        MachineInvestigationVersion.model_validate(lying)
