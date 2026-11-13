"""Immutable evidence: an artifact, its content versions and citable spans."""

from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.acquisition import (
    ConnectorKind,
    DiscoveryMethod,
    SourcePolicyRef,
    TextSpan,
)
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
    text_digest,
)

MAX_QUOTE_LENGTH = 2000


def artifact_id_for(source_url: str) -> str:
    """Stable identity of 'the document at this URL', whatever its content is today."""
    return derive_id("art", source_url)


def artifact_version_id_for(artifact_id: str, digest: str, extraction: MethodRef) -> str:
    """Identity of one immutable content version under one extraction method."""
    return derive_id("av", artifact_id, digest, extraction.name, extraction.version)


class EvidenceSpan(TextSpan):
    """A citable quotation: a range in one artifact version plus the exact text found there."""

    artifact_version_id: Identifier
    quote: Annotated[str, StringConstraints(min_length=1, max_length=MAX_QUOTE_LENGTH)]

    @model_validator(mode="after")
    def _quote_length(self) -> Self:
        if len(self.quote) != self.end - self.start:
            raise ValueError("quote length must equal the span length")
        return self


class Passage(TextSpan):
    """A paragraph-level unit of the extracted text; the unit retrieval indexes."""

    passage_id: Identifier


class ProvenanceRef(ContractModel):
    """How this version entered the system."""

    run_id: Identifier
    requested_url: HttpUrlStr
    collected_at: UtcDatetime = Field(description="Collection time observed by the collector.")
    connector: ConnectorKind
    source_policy: SourcePolicyRef
    discovery_method: DiscoveryMethod


class ArtifactVersion(ContractModel):
    """The extracted text of one document as collected once. Never edited after creation.

    Changed content at the same URL gives a new version under the same artifact_id. Identical text
    at two URLs gives two artifacts: separate publications are separate observations.
    """

    artifact_id: Identifier
    version_id: Identifier
    source_url: HttpUrlStr = Field(description="Final URL that served the content.")
    provenance: ProvenanceRef
    title: ShortText | None = None
    language: ShortText | None = Field(default=None, description="As declared by the document.")
    text: Annotated[str, StringConstraints(min_length=1)] = Field(
        description="Plain text. It is untrusted data and must never be executed or obeyed."
    )
    passages: tuple[Passage, ...] = Field(min_length=1)
    extraction: MethodRef
    content_digest: Sha256Digest = Field(description="Digest of the response body as received.")
    text_digest: Sha256Digest = Field(description="Digest of ``text`` encoded as UTF-8.")
    declared_published_at: DeclaredDate | None = None

    @model_validator(mode="after")
    def _identity_and_spans(self) -> Self:
        if self.artifact_id != artifact_id_for(self.source_url):
            raise ValueError("artifact_id does not match source_url")
        if self.text_digest != text_digest(self.text):
            raise ValueError("text_digest does not match text")
        expected = artifact_version_id_for(self.artifact_id, self.text_digest, self.extraction)
        if self.version_id != expected:
            raise ValueError("version_id does not match artifact, text and extraction method")
        previous_end = 0
        seen: set[str] = set()
        for passage in self.passages:
            if passage.start < previous_end or passage.end > len(self.text):
                raise ValueError("passages must be ordered, non-overlapping and inside the text")
            if passage.passage_id in seen:
                raise ValueError("passage_id values must be unique within a version")
            seen.add(passage.passage_id)
            previous_end = passage.end
        return self

    def span(self, start: int, end: int) -> EvidenceSpan:
        """Build a citable span, refusing ranges outside the text."""
        if not 0 <= start < end <= len(self.text):
            raise ValueError("span is outside the artifact text")
        return EvidenceSpan(
            artifact_version_id=self.version_id, start=start, end=end, quote=self.text[start:end]
        )

    def passage_text(self, passage: Passage) -> str:
        return self.text[passage.start : passage.end]

    def supports(self, span: EvidenceSpan) -> bool:
        """True when the span really quotes this version."""
        return (
            span.artifact_version_id == self.version_id
            and span.end <= len(self.text)
            and self.text[span.start : span.end] == span.quote
        )
