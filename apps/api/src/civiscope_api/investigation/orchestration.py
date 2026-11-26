"""Glue between acquisition, retrieval and the versioned machine dossier."""

import inspect
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Protocol

from civiscope_api.acquisition import NetworkBoundary, SourceAdapter, collect
from civiscope_api.contracts import (
    AcquisitionRequest,
    ArtifactPassageStructure,
    ArtifactVersion,
    InferredRelationship,
    InvestigationRunResult,
    MethodRef,
    RelationshipCandidate,
)
from civiscope_api.contracts.common import content_fingerprint
from civiscope_api.contracts.investigation import (
    AnalysisResult,
    ArtifactRef,
    ChangeSummary,
    ChronologyEntry,
    MachineInvestigationVersion,
)

BASE_ANALYSIS_LIMITATION = (
    "Suggested relationships come from an automatic method. They indicate material worth reading "
    "together, not agreement, coordination, origin or truth."
)


class RetrievalProvider(Protocol):
    """What the orchestration needs from the retrieval and analysis component.

    The provider receives artifact versions and returns candidate relationships that quote them.
    It decides its own indexing, models and thresholds.
    """

    method: MethodRef

    def related(self, artifacts: Sequence[ArtifactVersion]) -> Sequence[InferredRelationship]: ...


async def acquire_evidence(
    request: AcquisitionRequest,
    *,
    sources: Mapping[str, SourceAdapter],
    boundary: NetworkBoundary,
) -> InvestigationRunResult:
    """Run one bounded acquisition. Sources and boundary come from trusted configuration."""
    return await collect(request, sources=sources, boundary=boundary)


def _keep_one(kept: dict[str, RelationshipCandidate], candidate: RelationshipCandidate) -> None:
    """Two candidates with the same relationship_id: keep the same one whatever their order."""
    current = kept.get(candidate.relationship_id)
    if current is None or candidate.content_fingerprint < current.content_fingerprint:
        kept[candidate.relationship_id] = candidate


def analyze_evidence(
    artifacts: Sequence[ArtifactVersion],
    retrieval: RetrievalProvider,
    *,
    passage_structure: Sequence[ArtifactPassageStructure] = (),
) -> AnalysisResult:
    """Ask the provider for candidates and keep only those that really quote the given artifacts."""
    versions = {artifact.version_id: artifact for artifact in artifacts}
    kept: dict[str, RelationshipCandidate] = {}
    rejected = 0
    if len(artifacts) > 1:
        if "passage_structure" in inspect.signature(retrieval.related).parameters:
            candidates = retrieval.related(artifacts, passage_structure=passage_structure)
        else:
            candidates = retrieval.related(artifacts)
    else:
        candidates = ()
    for candidate in candidates:
        valid = (
            isinstance(candidate, InferredRelationship)
            and candidate.source_version_id in versions
            and candidate.target_version_id in versions
            and all(
                span.artifact_version_id in versions
                and versions[span.artifact_version_id].supports(span)
                for span in candidate.supporting_spans
            )
        )
        if valid:
            _keep_one(kept, candidate)
        else:
            rejected += 1
    limitations = [BASE_ANALYSIS_LIMITATION]
    if rejected:
        limitations.append(
            f"{rejected} candidate(s) from the provider were dropped because they did not quote "
            "the collected text."
        )
    if len(artifacts) < 2:
        limitations.append("Fewer than two documents were collected, so nothing could be compared.")
    return AnalysisResult(
        method=retrieval.method,
        analysed_version_ids=tuple(versions),
        relationships=tuple(kept.values()),
        rejected_candidates=rejected,
        limitations=tuple(limitations),
    )


def _chronology(artifacts: Sequence[ArtifactVersion]) -> tuple[ChronologyEntry, ...]:
    def key(artifact: ArtifactVersion) -> tuple[int, datetime, str]:
        declared = artifact.declared_published_at
        if declared is not None and declared.parsed is not None:
            return (0, declared.parsed, artifact.source_url)
        return (1, artifact.provenance.collected_at, artifact.source_url)

    return tuple(
        ChronologyEntry(
            version_id=artifact.version_id,
            source_url=artifact.source_url,
            title=artifact.title,
            declared_published_at=artifact.declared_published_at,
            collected_at=artifact.provenance.collected_at,
        )
        for artifact in sorted(artifacts, key=key)
    )


def assemble_investigation(
    acquisition: InvestigationRunResult,
    analysis: AnalysisResult,
    *,
    previous: MachineInvestigationVersion | None = None,
    rejected_relationship_ids: Collection[str] = frozenset(),
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> MachineInvestigationVersion:
    """Build an immutable machine version from one run and its analysis.

    ``rejected_relationship_ids`` are interpretations a reviewer has rejected. A relationship ID
    covers the same artifact versions, type and method, so a rerun does not bring one back.
    ``previous`` is the investigation's last machine version, used only to describe what changed.
    """
    if not acquisition.artifacts:
        raise ValueError("a machine version needs at least one collected artifact")
    if acquisition.request.investigation_id is None:
        raise ValueError("the acquisition request must name the investigation")
    if previous is not None and previous.investigation_id != acquisition.request.investigation_id:
        raise ValueError("previous version belongs to another investigation")
    collected = {artifact.version_id for artifact in acquisition.artifacts}
    if not set(analysis.analysed_version_ids) <= collected:
        raise ValueError("analysis covers artifact versions that this run did not collect")

    candidates: dict[str, RelationshipCandidate] = {}
    for relationship in (*acquisition.relationships, *analysis.relationships):
        _keep_one(candidates, relationship)
    rejected = set(rejected_relationship_ids)
    relationships = tuple(r for key, r in candidates.items() if key not in rejected)
    suppressed = tuple(sorted(key for key in candidates if key in rejected))

    version_ids = tuple(artifact.version_id for artifact in acquisition.artifacts)
    methods = {(r.method.name, r.method.version): r.method for r in relationships}
    methods[(analysis.method.name, analysis.method.version)] = analysis.method
    for artifact in acquisition.artifacts:
        methods[(artifact.extraction.name, artifact.extraction.version)] = artifact.extraction
    method_refs = tuple(methods[key] for key in sorted(methods))
    chronology = _chronology(acquisition.artifacts)
    material = MachineInvestigationVersion.id_material(
        investigation_id=acquisition.request.investigation_id,
        artifact_version_ids=version_ids,
        relationships=relationships,
        methods=method_refs,
        run_status=acquisition.status,
        stop_reason=acquisition.stop_reason,
        coverage_limitations=acquisition.coverage_limitations,
        analysis_limitations=analysis.limitations,
        suppressed_by_correction=suppressed,
        chronology=chronology,
    )

    changes = version_changes(previous, version_ids, relationships, material)

    return MachineInvestigationVersion(
        machine_version_id=content_fingerprint("mv", material),
        investigation_id=acquisition.request.investigation_id,
        run_id=acquisition.run_id,
        created_at=now(),
        run_status=acquisition.status,
        stop_reason=acquisition.stop_reason,
        artifacts=tuple(
            ArtifactRef(
                artifact_id=artifact.artifact_id,
                version_id=artifact.version_id,
                source_url=artifact.source_url,
                text_digest=artifact.text_digest,
            )
            for artifact in acquisition.artifacts
        ),
        relationships=relationships,
        chronology=chronology,
        methods=method_refs,
        coverage_limitations=acquisition.coverage_limitations,
        analysis_limitations=analysis.limitations,
        suppressed_by_correction=suppressed,
        changes=changes,
    )


def version_changes(
    previous: MachineInvestigationVersion | None,
    version_ids: Sequence[str],
    relationships: Sequence[RelationshipCandidate],
    material: dict,
) -> ChangeSummary | None:
    if previous is None:
        return None
    before_versions = {artifact.version_id for artifact in previous.artifacts}
    before = {r.relationship_id: r.content_fingerprint for r in previous.relationships}
    current = {r.relationship_id: r.content_fingerprint for r in relationships}
    before_material = previous.own_id_material()
    detailed = {"investigation_id", "artifact_versions", "relationships"}
    return ChangeSummary(
        previous_version_id=previous.machine_version_id,
        added_artifact_versions=tuple(v for v in version_ids if v not in before_versions),
        removed_artifact_versions=tuple(sorted(before_versions - set(version_ids))),
        added_relationships=tuple(r for r in current if r not in before),
        removed_relationships=tuple(sorted(set(before) - set(current))),
        changed_relationships=tuple(
            sorted(r for r in current if r in before and before[r] != current[r])
        ),
        other_changes=tuple(
            sorted(
                part
                for part in material
                if part not in detailed and material[part] != before_material[part]
            )
        ),
    )
