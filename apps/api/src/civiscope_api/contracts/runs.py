"""The result of one bounded acquisition run."""

from collections.abc import Sequence
from datetime import date
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.acquisition import (
    AcquisitionRequest,
    AcquisitionResult,
    ConnectorKind,
    DiscoveryMethod,
)
from civiscope_api.contracts.artifacts import ArtifactVersion
from civiscope_api.contracts.common import (
    CONTRACT_VERSION,
    ContractModel,
    HttpUrlStr,
    Identifier,
    Sha256Digest,
    ShortText,
    UtcDatetime,
)
from civiscope_api.contracts.relationships import RelationshipCandidate

PASSAGE_STRUCTURE_META_VERSION = "1"
DOCUMENT_METADATA_VERSION = "1"
LanguageTag = Annotated[
    str, StringConstraints(pattern=r"^(?:[a-z]{2,3}(?:-[a-z0-9]{1,8})*|x-default)$")
]
"""A BCP 47 tag in lower case, as the source declared it after normalisation (``fr``, ``en-gb``)."""


class RunStatus(StrEnum):
    """How the scheduled work ended. None of these is a statement about truth or sufficiency."""

    COMPLETE = "complete"
    """The frontier was exhausted inside the declared scope with no failed attempt."""
    PARTIAL = "partial"
    """Useful material was collected, but a budget ran out or some attempts failed."""
    BLOCKED = "blocked"
    """Policy forbade the work before any content was collected."""
    FAILED = "failed"
    """Nothing could be collected."""


class StopReason(StrEnum):
    FRONTIER_EXHAUSTED = "frontier_exhausted"
    PAGE_BUDGET_EXHAUSTED = "page_budget_exhausted"
    TIME_BUDGET_EXHAUSTED = "time_budget_exhausted"
    SEED_NOT_PERMITTED = "seed_not_permitted"
    UNKNOWN_SOURCE_POLICY = "unknown_source_policy"
    SEED_UNAVAILABLE = "seed_unavailable"
    CANCELLED = "cancelled"


class FrontierDecision(StrEnum):
    """What the run decided about a URL it came across."""

    ENQUEUED = "enqueued"
    SKIPPED_OUT_OF_POLICY = "skipped_out_of_policy"
    SKIPPED_DEPTH = "skipped_depth"
    SKIPPED_ALREADY_SEEN = "skipped_already_seen"
    SKIPPED_LOW_RELEVANCE = "skipped_low_relevance"
    SKIPPED_BUDGET = "skipped_budget"
    SKIPPED_HOST_QUOTA = "skipped_host_quota"


class DiscoveryEvent(ContractModel):
    """One entry of the discovery trace: a URL the run learned about and what it did with it."""

    sequence: int = Field(ge=0)
    url: HttpUrlStr
    method: DiscoveryMethod
    parent_url: HttpUrlStr | None = None
    depth: int = Field(ge=0)
    decision: FrontierDecision
    relevance_score: float | None = Field(
        default=None, description="Deterministic ranking score. A ranking aid, not a finding."
    )
    hint: Annotated[str, StringConstraints(max_length=300)] = Field(
        default="", description="Anchor text or feed title that came with the URL."
    )


class BudgetConsumption(ContractModel):
    page_fetch_attempts: int = Field(ge=0)
    discovery_requests: int = Field(ge=0)
    retries: int = Field(ge=0)
    robots_requests: int = Field(default=0, ge=0, description="At most one per policy origin.")
    http_requests: int = Field(
        default=0, ge=0, description="Every request sent, redirect hops included."
    )
    bytes_received: int = Field(ge=0)
    elapsed_seconds: float = Field(ge=0)


class CoverageLimitationCode(StrEnum):
    BOUNDED_SCOPE = "bounded_scope"
    BUDGET_EXHAUSTED = "budget_exhausted"
    OUT_OF_POLICY_LINKS = "out_of_policy_links"
    FETCH_FAILURES = "fetch_failures"
    EXTRACTION_FAILURES = "extraction_failures"
    DISCOVERY_UNAVAILABLE = "discovery_unavailable"
    MISSING_DATES = "missing_dates"
    RELEVANCE_FILTER = "relevance_filter"
    TRACE_TRUNCATED = "trace_truncated"


class CoverageLimitation(ContractModel):
    code: CoverageLimitationCode
    detail: ShortText


class ExtractedPassageMeta(ContractModel):
    """Compact DOM structural signals for one extracted passage."""

    block_tag: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    in_header: bool = False
    in_chrome_container: bool = False
    css_chrome_match: bool = False
    link_density: float = Field(default=0.0, ge=0.0, le=1.0)


class ArtifactPassageStructure(ContractModel):
    """Run-scoped structural sidecar keyed by (version_id, content_digest, meta_version)."""

    version_id: Identifier
    content_digest: Sha256Digest
    meta_version: Identifier = PASSAGE_STRUCTURE_META_VERSION
    passages: tuple[ExtractedPassageMeta, ...] = Field(min_length=1)


def resolve_passage_structure(
    artifact: ArtifactVersion,
    passage_structure: Sequence[ArtifactPassageStructure] | None,
    *,
    meta_version: str = PASSAGE_STRUCTURE_META_VERSION,
) -> tuple[ExtractedPassageMeta, ...] | None:
    """Return matching passage metadata for ``artifact``, or None when missing or inconsistent."""
    if not passage_structure:
        return None
    for entry in passage_structure:
        if (
            entry.version_id == artifact.version_id
            and entry.content_digest == artifact.content_digest
            and entry.meta_version == meta_version
            and len(entry.passages) == len(artifact.passages)
        ):
            return entry.passages
    return None


class DateKind(StrEnum):
    PUBLISHED = "published"
    MODIFIED = "modified"


class DateConfidence(StrEnum):
    """How far the declared publication date can be relied on. About the declaration only."""

    HIGH = "high"
    """Two independent fields of the page give the same day."""
    MEDIUM = "medium"
    """One structured field gives it and nothing in the page disagrees."""
    LOW = "low"
    """Only visible text or the feed gives it, it is not an exact instant, or fields disagree."""


class DateCandidate(ContractModel):
    """One date the source declares about itself, kept with where it was found."""

    raw: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    kind: DateKind
    source_field: Annotated[str, StringConstraints(min_length=1, max_length=80)] = Field(
        description="meta:<name>, json-ld:<key>, html:time[datetime], text:<label>, feed, pdf:<key>"
    )
    calendar_date: date | None = Field(
        default=None, description="The day as written, in the source's own time zone."
    )
    parsed: UtcDatetime | None = Field(
        default=None, description="Set only when the source names an exact instant."
    )


class LanguageEvidence(ContractModel):
    value: LanguageTag
    source: Annotated[str, StringConstraints(min_length=1, max_length=80)] = Field(
        description="html:lang, html:xml:lang, http:content-language, meta:content-language, "
        "meta:og:locale or pdf:lang"
    )


class AlternateVersion(ContractModel):
    """A translation the page links to with hreflang. Not fetched because of this."""

    language: LanguageTag
    url: HttpUrlStr
    in_policy: bool


class PageSpan(ContractModel):
    """Where one PDF page sits in the extracted text: [start, end) in code points."""

    page_number: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            raise ValueError("page span end precedes its start")
        return self


class DocumentMetadata(ContractModel):
    """Run-scoped side-car of what a stored document declares about itself.

    Keyed like the passage structure, so it never changes an artifact version or its identity.
    Every value is a declaration by the source, with its provenance, not a finding.
    """

    version_id: Identifier
    content_digest: Sha256Digest
    meta_version: Identifier = DOCUMENT_METADATA_VERSION
    canonical_url: HttpUrlStr | None = Field(
        default=None, description="The page's rel=canonical, resolved. Not followed."
    )
    duplicate_of: Identifier | None = Field(
        default=None,
        description="An earlier version in this run with the same text on the same host.",
    )
    language: LanguageTag | None = Field(
        default=None, description="The first valid declaration, in the order of the evidence."
    )
    language_evidence: tuple[LanguageEvidence, ...] = Field(default=(), max_length=10)
    alternates: tuple[AlternateVersion, ...] = Field(default=(), max_length=50)
    date_candidates: tuple[DateCandidate, ...] = Field(default=(), max_length=20)
    published_confidence: DateConfidence | None = Field(
        default=None,
        description="Confidence in the artifact's declared_published_at; None when it has none.",
    )
    notes: tuple[Annotated[str, StringConstraints(min_length=1, max_length=300)], ...] = Field(
        default=(), max_length=10, description="Disagreements and caveats, operator-readable."
    )
    pages: tuple[PageSpan, ...] = Field(
        default=(), description="PDF only: one span per extracted page, in order."
    )

    @model_validator(mode="after")
    def _pages_in_order(self) -> Self:
        numbers = [page.page_number for page in self.pages]
        if numbers != sorted(set(numbers)):
            raise ValueError("pages must be unique and in order")
        for previous, page in zip(self.pages, self.pages[1:], strict=False):
            if page.start < previous.end:
                raise ValueError("page spans must not overlap")
        return self

    def page_for(self, offset: int) -> int | None:
        """The PDF page holding text offset ``offset``, for citing a span by page."""
        for page in self.pages:
            if page.start <= offset < page.end:
                return page.page_number
        return None


class InvestigationRunResult(ContractModel):
    """Everything one run collected, how it got there and what it could not cover.

    Machine output only. It may be shown to an investigator without endorsement and can never set
    or change a human assessment.
    """

    contract_version: str = CONTRACT_VERSION
    request: AcquisitionRequest
    connector: ConnectorKind
    status: RunStatus
    stop_reason: StopReason
    started_at: UtcDatetime
    finished_at: UtcDatetime
    acquisitions: tuple[AcquisitionResult, ...] = ()
    artifacts: tuple[ArtifactVersion, ...] = ()
    passage_structure: tuple[ArtifactPassageStructure, ...] = ()
    document_metadata: tuple[DocumentMetadata, ...] = ()
    discovery_trace: tuple[DiscoveryEvent, ...] = ()
    relationships: tuple[RelationshipCandidate, ...] = ()
    budget: BudgetConsumption
    coverage_limitations: tuple[CoverageLimitation, ...] = Field(
        min_length=1, description="Never empty: every run is bounded by at least its source policy."
    )

    @property
    def run_id(self) -> str:
        return self.request.run_id

    def passage_structure_for(
        self,
        artifact: ArtifactVersion,
        *,
        meta_version: str = PASSAGE_STRUCTURE_META_VERSION,
    ) -> tuple[ExtractedPassageMeta, ...] | None:
        """Return matching passage metadata for ``artifact``, or None to fall back explicitly."""
        return resolve_passage_structure(
            artifact, self.passage_structure, meta_version=meta_version
        )

    def document_metadata_for(self, artifact: ArtifactVersion) -> DocumentMetadata | None:
        """The side-car entry for ``artifact``, or None when there is none for this version."""
        for entry in self.document_metadata:
            if (
                entry.version_id == artifact.version_id
                and entry.content_digest == artifact.content_digest
                and entry.meta_version == DOCUMENT_METADATA_VERSION
            ):
                return entry
        return None

    @model_validator(mode="after")
    def _integrity(self) -> Self:
        if self.finished_at < self.started_at:
            raise ValueError("finished_at precedes started_at")
        versions = {artifact.version_id: artifact for artifact in self.artifacts}
        if len(versions) != len(self.artifacts):
            raise ValueError("artifact versions must be unique within a run")
        seen_metadata: set[tuple[str, str]] = set()
        for entry in self.document_metadata:
            artifact = versions.get(entry.version_id)
            if artifact is None:
                raise ValueError(
                    f"document_metadata references unknown artifact version {entry.version_id}"
                )
            if entry.duplicate_of is not None and entry.duplicate_of not in versions:
                raise ValueError("document_metadata duplicate_of is missing from this run")
            if entry.pages and entry.pages[-1].end > len(artifact.text):
                raise ValueError("a page span runs past the artifact text")
            key = (entry.version_id, entry.meta_version)
            if key in seen_metadata:
                raise ValueError("document_metadata entries must be unique per artifact")
            seen_metadata.add(key)
        seen_structure: set[tuple[str, str, str]] = set()
        for entry in self.passage_structure:
            if entry.version_id not in versions:
                raise ValueError(
                    f"passage_structure references unknown artifact version {entry.version_id}"
                )
            key = (entry.version_id, entry.content_digest, entry.meta_version)
            if key in seen_structure:
                raise ValueError("passage_structure entries must be unique per artifact key")
            seen_structure.add(key)
        for acquisition in self.acquisitions:
            reference = acquisition.artifact_version_id
            if reference is not None and reference not in versions:
                raise ValueError(f"acquisition references unknown artifact version {reference}")
        for relationship in self.relationships:
            for span in relationship.supporting_spans:
                version = versions.get(span.artifact_version_id)
                if version is None:
                    raise ValueError("relationship cites an artifact version missing from this run")
                if not version.supports(span):
                    raise ValueError("relationship span does not match the cited artifact text")
            for endpoint in (relationship.source_version_id, relationship.target_version_id):
                if endpoint not in versions:
                    raise ValueError("relationship endpoint is missing from this run")
        blocked_reasons = (StopReason.SEED_NOT_PERMITTED, StopReason.UNKNOWN_SOURCE_POLICY)
        if (self.status is RunStatus.BLOCKED) != (self.stop_reason in blocked_reasons):
            raise ValueError("blocked status and policy stop reasons go together")
        if self.status in (RunStatus.BLOCKED, RunStatus.FAILED) and self.artifacts:
            raise ValueError("a blocked or failed run has no artifacts")
        if self.status in (RunStatus.COMPLETE, RunStatus.PARTIAL) and not self.artifacts:
            raise ValueError("a complete or partial run has at least one artifact")
        if (
            self.status is RunStatus.COMPLETE
            and self.stop_reason is not StopReason.FRONTIER_EXHAUSTED
        ):
            raise ValueError("a complete run stops because its frontier is exhausted")
        return self
