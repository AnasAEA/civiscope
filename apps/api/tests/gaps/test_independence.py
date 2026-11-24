"""Independence is never inferred: not from another domain, a separate page or a lack of copying."""

from collections.abc import Sequence
from dataclasses import dataclass

from conftest import COPY, PARAPHRASE, SEED, publish

from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.gaps import GapState
from civiscope_api.gaps.contracts import Connection, ReferenceRole


def corroboration(published):
    return next(
        r
        for r in published.requests.requests
        if r.kind.value == "insufficient_independent_corroboration"
    )


def role_of(published, url: str):
    request = corroboration(published)
    version_ids = {a.version_id for a in published.version.artifacts if a.source_url == url}
    return next(r for r in request.references if r.artifact_version_id in version_ids)


def test_another_domain_without_copied_text_is_unconnected_not_independent(journey):
    reference = role_of(journey.v2, PARAPHRASE)
    assert reference.role is ReferenceRole.UNCONNECTED_PAGE
    assert reference.connections == ()
    request = corroboration(journey.v2)
    assert "does not establish independence" in request.reason
    assert request.gap.state is GapState.OPEN


def test_a_copy_on_another_domain_is_connected(journey):
    reference = role_of(journey.v1, COPY)
    assert reference.role is ReferenceRole.CONNECTED_PAGE
    assert Connection.SHARED_TEXT in reference.connections


@dataclass(frozen=True)
class SameAssertion:
    """Says every page in ``urls`` makes the reported page's assertion, as the verifier could."""

    urls: tuple[str, ...]
    method = MethodRef(name="test-double-same-assertion", version="0")

    def related(self, artifacts: Sequence[ArtifactVersion]) -> list[InferredRelationship]:
        seed = next(a for a in artifacts if a.source_url == SEED)
        return [
            InferredRelationship(
                source_version_id=seed.version_id,
                target_version_id=other.version_id,
                relationship_type=RelationshipType.SAME_ASSERTION,
                supporting_spans=(
                    seed.span(seed.passages[0].start, seed.passages[0].end),
                    other.span(other.passages[0].start, other.passages[0].end),
                ),
                method=self.method,
                score=0.9,
                score_semantics=ScoreSemantics.UNCALIBRATED_MODEL_SCORE,
                limitations=("Test double.",),
            )
            for other in artifacts
            if other.source_url in self.urls
        ]


def test_a_same_assertion_suggestion_is_a_candidate_and_never_a_resolution(journey):
    provider = SameAssertion((PARAPHRASE, COPY))
    published = publish(
        [journey.seed, journey.paraphrase], "job-v2-verified", journey.v1.version, provider=provider
    )
    request = corroboration(published)
    # The copy shares text with the report, so its agreement corroborates nothing.
    [candidate] = request.candidate.items
    stored = {a.version_id: a.source_url for a in published.version.artifacts}
    assert stored[candidate.artifact_version_id] == PARAPHRASE
    assert candidate.basis.value == "same_assertion"
    assert request.gap.state is GapState.OPEN
