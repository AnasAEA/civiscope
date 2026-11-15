"""Analysis output and the immutable machine investigation version.

Provisional groundwork for issue #17. These are machine outputs. There is deliberately no field for
endorsement, verdict or confidence in a conclusion: a human assessment is a separate resource that
refers to one frozen machine version.
"""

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
    derive_id,
)
from civiscope_api.contracts.relationships import (
    InferredRelationship,
    Limitation,
    RelationshipCandidate,
)
from civiscope_api.contracts.runs import CoverageLimitation, RunStatus, StopReason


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

    @property
    def is_empty(self) -> bool:
        return not (
            self.added_artifact_versions
            or self.removed_artifact_versions
            or self.added_relationships
            or self.removed_relationships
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

    @staticmethod
    def derive_id(
        investigation_id: str, version_ids: tuple[str, ...], relationship_ids: tuple[str, ...]
    ) -> str:
        """Same evidence and same findings give the same version ID, whichever run produced them."""
        return derive_id(
            "mv", investigation_id, *sorted(version_ids), "|", *sorted(relationship_ids)
        )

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
        if {entry.version_id for entry in self.chronology} != versions:
            raise ValueError("chronology must list every manifest entry exactly once")
        expected = self.derive_id(
            self.investigation_id,
            tuple(versions),
            tuple(relationship.relationship_id for relationship in self.relationships),
        )
        if self.machine_version_id != expected:
            raise ValueError("machine_version_id does not match its evidence and findings")
        suppressed = set(self.suppressed_by_correction)
        if any(r.relationship_id in suppressed for r in self.relationships):
            raise ValueError("a relationship rejected by correction cannot also be listed")
        return self
