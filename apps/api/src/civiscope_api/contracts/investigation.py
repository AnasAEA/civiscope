"""Analysis output and the immutable machine investigation version.

Provisional groundwork for issue #17. These are machine outputs. There is deliberately no field for
endorsement, verdict or confidence in a conclusion: a human assessment is a separate resource that
refers to one frozen machine version.
"""

from collections.abc import Iterable
from typing import Literal, Self

from pydantic import Field, model_validator

from civiscope_api.contracts.common import (
    ContractModel,
    DeclaredDate,
    HttpUrlStr,
    Identifier,
    MethodRef,
    Sha256Digest,
    ShortText,
    UtcDatetime,
    canonical_json,
    content_fingerprint,
)
from civiscope_api.contracts.relationships import (
    InferredRelationship,
    Limitation,
    ObservedRelationship,
    RelationshipCandidate,
)
from civiscope_api.contracts.runs import CoverageLimitation, RunStatus, StopReason

_AnyRelationship = ObservedRelationship | InferredRelationship


class AnalysisResult(ContractModel):
    """What retrieval and analysis suggest about a set of artifact versions."""

    method: MethodRef
    analysed_version_ids: tuple[Identifier, ...]
    relationships: tuple[InferredRelationship, ...] = ()
    rejected_candidates: int = Field(
        default=0, ge=0, description="Provider outputs dropped because they failed validation."
    )
    limitations: tuple[Limitation, ...] = Field(min_length=1)


class ArtifactRef(ContractModel):
    """Manifest entry: enough to find and verify the evidence a version was built from."""

    artifact_id: Identifier
    version_id: Identifier
    source_url: HttpUrlStr
    text_digest: Sha256Digest


class ChronologyEntry(ContractModel):
    """Two different times for one document, never merged.

    ``declared_published_at`` is the source's claim and may be absent or wrong. ``collected_at`` is
    when we fetched it. Neither says where a statement originated or how it travelled.
    """

    version_id: Identifier
    source_url: HttpUrlStr
    title: ShortText | None = None
    declared_published_at: DeclaredDate | None = None
    collected_at: UtcDatetime


class ChangeSummary(ContractModel):
    """Difference from the previous machine version of the same investigation."""

    previous_version_id: Identifier
    added_artifact_versions: tuple[Identifier, ...] = ()
    removed_artifact_versions: tuple[Identifier, ...] = ()
    added_relationships: tuple[Identifier, ...] = ()
    removed_relationships: tuple[Identifier, ...] = ()
    changed_relationships: tuple[Identifier, ...] = Field(
        default=(),
        description="Relationship IDs present in both versions whose spans, score or limitations "
        "changed. The relationship_id stays the same so corrections still apply.",
    )
    other_changes: tuple[str, ...] = Field(
        default=(),
        description="Other parts of the version ID that changed: chronology, methods, run_status, "
        "stop_reason, coverage_limitations, analysis_limitations or suppressed_by_correction.",
    )

    @property
    def is_empty(self) -> bool:
        """True exactly when the new version has the same machine_version_id as the previous."""
        return not (
            self.added_artifact_versions
            or self.removed_artifact_versions
            or self.added_relationships
            or self.removed_relationships
            or self.changed_relationships
            or self.other_changes
        )


class MachineInvestigationVersion(ContractModel):
    """One immutable machine-generated state of an investigation.

    A later run produces a new version; it never edits this one and never changes a human
    assessment that refers to it.
    """

    generated_by: Literal["machine"] = "machine"
    machine_version_id: Identifier
    investigation_id: Identifier
    run_id: Identifier
    created_at: UtcDatetime
    run_status: RunStatus
    stop_reason: StopReason
    artifacts: tuple[ArtifactRef, ...] = Field(min_length=1)
    relationships: tuple[RelationshipCandidate, ...] = ()
    chronology: tuple[ChronologyEntry, ...] = Field(
        description="Ordered by declared date where one is known exactly; undated entries last."
    )
    methods: tuple[MethodRef, ...] = ()
    coverage_limitations: tuple[CoverageLimitation, ...] = Field(min_length=1)
    analysis_limitations: tuple[Limitation, ...] = ()
    suppressed_by_correction: tuple[Identifier, ...] = Field(
        default=(),
        description="Relationship IDs left out because a reviewer rejected them for this scope.",
    )
    changes: ChangeSummary | None = None

    @classmethod
    def derive_id(cls, **parts) -> str:
        """Same evidence and same findings give the same version ID, whichever run produced them.

        Takes the keyword arguments of ``id_material``.
        """
        return content_fingerprint("mv", cls.id_material(**parts))

    def own_id_material(self) -> dict:
        return self.id_material(
            investigation_id=self.investigation_id,
            artifact_version_ids=[artifact.version_id for artifact in self.artifacts],
            relationships=self.relationships,
            methods=self.methods,
            run_status=self.run_status,
            stop_reason=self.stop_reason,
            coverage_limitations=self.coverage_limitations,
            analysis_limitations=self.analysis_limitations,
            suppressed_by_correction=self.suppressed_by_correction,
            chronology=self.chronology,
        )

    @staticmethod
    def id_material(
        *,
        investigation_id: str,
        artifact_version_ids: Iterable[str],
        relationships: Iterable[_AnyRelationship],
        methods: Iterable[MethodRef],
        run_status: RunStatus,
        stop_reason: StopReason,
        coverage_limitations: Iterable[CoverageLimitation],
        analysis_limitations: Iterable[str],
        suppressed_by_correction: Iterable[str],
        chronology: Iterable[ChronologyEntry],
    ) -> dict:
        """Everything the version ID covers, one canonical entry per part.

        Each relationship counts through its content_fingerprint, so a changed span or score gives
        a new version even though its relationship_id (the correction scope) stays the same. Each
        chronology entry counts through its title and declared date, which the artifact version ID
        does not cover. Run ID, created_at and collection times are left out on purpose: an
        unchanged rerun must not look like a new finding. Every list is sorted, so input order
        does not matter.
        """
        return {
            "investigation_id": investigation_id,
            "artifact_versions": sorted(artifact_version_ids),
            "relationships": sorted(r.content_fingerprint for r in relationships),
            "methods": sorted([m.name, m.version] for m in methods),
            "run_status": str(run_status),
            "stop_reason": str(stop_reason),
            "coverage_limitations": sorted([str(c.code), c.detail] for c in coverage_limitations),
            "analysis_limitations": sorted(analysis_limitations),
            "suppressed_by_correction": sorted(suppressed_by_correction),
            "chronology": sorted(
                canonical_json(
                    [
                        entry.version_id,
                        entry.title,
                        entry.declared_published_at.model_dump(mode="json")
                        if entry.declared_published_at
                        else None,
                    ]
                )
                for entry in chronology
            ),
        }

    @model_validator(mode="after")
    def _integrity(self) -> Self:
        versions = {artifact.version_id for artifact in self.artifacts}
        if len(versions) != len(self.artifacts):
            raise ValueError("manifest entries must be unique")
        for relationship in self.relationships:
            cited = {span.artifact_version_id for span in relationship.supporting_spans}
            endpoints = {relationship.source_version_id, relationship.target_version_id}
            if not (cited | endpoints) <= versions:
                raise ValueError("relationship refers to an artifact version outside the manifest")
        relationship_ids = [r.relationship_id for r in self.relationships]
        if len(relationship_ids) != len(set(relationship_ids)):
            raise ValueError("a relationship_id may appear only once in a version")
        # Compare counts too: a set would accept (A, A, B) for a manifest of (A, B).
        listed = [entry.version_id for entry in self.chronology]
        if len(listed) != len(set(listed)):
            raise ValueError("chronology lists the same artifact version more than once")
        if set(listed) != versions:
            raise ValueError("chronology must list every manifest entry exactly once")
        if self.machine_version_id != content_fingerprint("mv", self.own_id_material()):
            raise ValueError("machine_version_id does not match its evidence and findings")
        if self.changes is not None and self.changes.is_empty != (
            self.changes.previous_version_id == self.machine_version_id
        ):
            raise ValueError("changes must be empty exactly when the version ID did not change")
        suppressed = set(self.suppressed_by_correction)
        if any(r.relationship_id in suppressed for r in self.relationships):
            raise ValueError("a relationship rejected by correction cannot also be listed")
        return self
