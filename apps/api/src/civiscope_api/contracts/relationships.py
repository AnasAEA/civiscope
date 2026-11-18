"""Candidate relationships between artifact versions.

Two categories that must never be confused:

* observed: something that is literally there (a hyperlink, identical text);
* machine_inferred: something a method suggests (similarity, same assertion, opposing stance).

No relationship type expresses agreement, coordination, origin or transmission. Chronology is
reported separately and proves none of them.
"""

import math
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.artifacts import EvidenceSpan
from civiscope_api.contracts.common import (
    ContractModel,
    Identifier,
    MethodRef,
    content_fingerprint,
    derive_id,
)

Limitation = Annotated[str, StringConstraints(min_length=1, max_length=500)]


class RelationshipType(StrEnum):
    EXPLICIT_HYPERLINK = "explicit_hyperlink"
    """Source contains a link whose target is the other artifact. Directed: source -> target."""
    SHARED_TEXT = "shared_text"
    """The quoted spans are character-for-character identical. Says nothing about who copied."""
    TOPICAL_SIMILARITY = "topical_similarity"
    """A method rates the passages as related in topic. Related is not agreement."""
    SAME_ASSERTION = "same_assertion"
    """A method suggests both passages make the same assertion."""
    OPPOSING_STANCE = "opposing_stance"
    """A method suggests the passages take opposing positions on the same assertion."""


OBSERVED_TYPES = frozenset({RelationshipType.EXPLICIT_HYPERLINK, RelationshipType.SHARED_TEXT})
INFERRED_TYPES = frozenset(RelationshipType) - OBSERVED_TYPES


class ScoreSemantics(StrEnum):
    """What a score measures. Scores with different semantics are not comparable."""

    COSINE_SIMILARITY = "cosine_similarity"
    LEXICAL_BM25 = "lexical_bm25"
    TOKEN_OVERLAP = "token_overlap"
    CALIBRATED_PROBABILITY = "calibrated_probability"
    UNCALIBRATED_MODEL_SCORE = "uncalibrated_model_score"


class _RelationshipBase(ContractModel):
    source_version_id: Identifier
    target_version_id: Identifier = Field(
        description="For symmetric types the order carries no meaning."
    )
    relationship_type: RelationshipType
    supporting_spans: tuple[EvidenceSpan, ...] = Field(min_length=1)
    method: MethodRef
    limitations: tuple[Limitation, ...] = ()

    @model_validator(mode="after")
    def _endpoints_and_spans(self) -> Self:
        if self.source_version_id == self.target_version_id:
            raise ValueError("a relationship needs two different artifact versions")
        endpoints = {self.source_version_id, self.target_version_id}
        if any(span.artifact_version_id not in endpoints for span in self.supporting_spans):
            raise ValueError("supporting spans must quote the source or target version")
        return self

    @property
    def relationship_id(self) -> str:
        """Logical identity: stable across reruns for the same versions, type and method.

        This is the scope a reviewer's correction attaches to. It deliberately leaves out spans,
        score and limitations, so it does NOT tell two findings apart; use content_fingerprint.
        """
        return derive_id(
            "rel",
            self.source_version_id,
            self.target_version_id,
            self.relationship_type,
            self.method.name,
            self.method.version,
        )

    @property
    def content_fingerprint(self) -> str:
        """Identity of everything the relationship claims, spans, score and limitations included.

        Two relationships with the same relationship_id but different supporting evidence or score
        have different fingerprints. The machine version ID is built from these.
        """
        payload = self.model_dump(mode="json")
        if "score" in payload:
            # One spelling per number: Postgres JSONB turns -0.0 into 0 and stores very large
            # floats as integers, so the raw value would hash differently after a round trip.
            payload["score"] = repr(float(payload["score"]) + 0.0)
        return content_fingerprint("relc", payload)


class ObservedRelationship(_RelationshipBase):
    basis: Literal["observed"] = "observed"

    @model_validator(mode="after")
    def _observable_type(self) -> Self:
        if self.relationship_type not in OBSERVED_TYPES:
            raise ValueError(f"{self.relationship_type} cannot be observed; it is an inference")
        if self.relationship_type is RelationshipType.SHARED_TEXT:
            quoted = {span.artifact_version_id for span in self.supporting_spans}
            if quoted != {self.source_version_id, self.target_version_id}:
                raise ValueError("shared_text must quote both versions")
            if len({span.quote for span in self.supporting_spans}) != 1:
                raise ValueError("shared_text spans must contain identical text")
        elif any(
            span.artifact_version_id != self.source_version_id for span in self.supporting_spans
        ):
            raise ValueError("an explicit_hyperlink is supported by the linking (source) version")
        return self


class InferredRelationship(_RelationshipBase):
    basis: Literal["machine_inferred"] = "machine_inferred"
    score: float
    score_semantics: ScoreSemantics
    limitations: tuple[Limitation, ...] = Field(
        min_length=1, description="An inference always states at least one known limit."
    )

    @model_validator(mode="after")
    def _inferable_type(self) -> Self:
        if self.relationship_type not in INFERRED_TYPES:
            raise ValueError(f"{self.relationship_type} must be recorded as observed")
        if not math.isfinite(self.score):
            raise ValueError("score must be a finite number")
        bounded = (ScoreSemantics.CALIBRATED_PROBABILITY, ScoreSemantics.TOKEN_OVERLAP)
        if self.score_semantics in bounded and not 0.0 <= self.score <= 1.0:
            raise ValueError(f"{self.score_semantics} scores lie in [0, 1]")
        if self.score_semantics is ScoreSemantics.COSINE_SIMILARITY and not -1 <= self.score <= 1:
            raise ValueError("cosine_similarity scores lie in [-1, 1]")
        return self


RelationshipCandidate = Annotated[
    ObservedRelationship | InferredRelationship, Field(discriminator="basis")
]
"""A candidate only. Neither kind is a human assessment, and no endpoint may promote one to it."""
