"""evidence-request-1: what one publication still needs, and how that changed since the last one.

Requests are machine output, computed on read from a stored publication. They are not part of
``machine_version_id`` and never say that a report is true or false. Each request says what is
missing and points at the stored evidence that shows it. See
docs/architecture/evidence-request-contract.md.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.acquisition import TextSpan
from civiscope_api.contracts.common import (
    ContractModel,
    DeclaredDate,
    HttpUrlStr,
    Identifier,
    MethodRef,
    ShortText,
    derive_id,
)
from civiscope_api.contracts.runs import CoverageLimitationCode

CONTRACT = "evidence-request-1"
RULES = MethodRef(name="civiscope-evidence-rules", version="2")
"""Version 2 tells shared wording from indirect connectivity and drops the copy wording of date
requests. ``CONTRACT`` and every request key stay the same, so request IDs do not change."""
CLAIM_RULES = MethodRef(name=RULES.name, version="4")

Wording = Annotated[str, StringConstraints(min_length=1, max_length=600)]
RequestId = Annotated[str, StringConstraints(pattern=r"^erq_[0-9a-f]{32}$")]


class RequestKind(StrEnum):
    MISSING_PRIMARY_SOURCE = "missing_primary_source"
    """A stored page links to a page the collection did not try: outside the policy or too deep."""
    INACCESSIBLE_DOCUMENT = "inaccessible_document"
    """The collector tried the page and got nothing usable, or the budget ran out before it."""
    CONFLICTING_PUBLICATION_DATE = "conflicting_publication_date"
    """One identical passage is stored in pages whose declared dates are far apart. It does not
    say which page came first or that one copied another."""
    INSUFFICIENT_INDEPENDENT_CORROBORATION = "insufficient_independent_corroboration"
    """No stored page is established as independent of the reported page. Always true in v1."""
    CLAIM_PRIMARY_EVIDENCE = "claim_primary_evidence"
    """Ask for a primary record that can be used to check a quoted claim."""


KIND_ORDER = {kind: index for index, kind in enumerate(RequestKind)}
KIND_LABELS = {
    RequestKind.MISSING_PRIMARY_SOURCE: "Missing primary source",
    RequestKind.INACCESSIBLE_DOCUMENT: "Inaccessible document",
    RequestKind.CONFLICTING_PUBLICATION_DATE: "Conflicting publication date",
    RequestKind.INSUFFICIENT_INDEPENDENT_CORROBORATION: "Independent corroboration",
    RequestKind.CLAIM_PRIMARY_EVIDENCE: "Primary evidence for a claim",
}


def request_id_for(investigation_id: str, *key: str) -> str:
    """Stable identity of one gap. The key is semantic (a URL, a passage digest, the reported
    page), never a publication UUID, a machine version ID or a list position."""
    return derive_id("erq", CONTRACT, investigation_id, *key)


class GapState(StrEnum):
    OPEN = "open"
    """The rule that found the gap still holds in this publication."""
    RESOLVED = "resolved"
    """A deterministic closure rule holds. In v1 only: the requested document is now stored."""
    UNKNOWN = "unknown"
    """The publication does not hold what the rule needs to decide."""


class GapRule(StrEnum):
    DOCUMENT_NOT_STORED = "document_not_stored"
    DOCUMENT_STORED = "document_stored"
    NEEDS_REVIEW = "needs_review"
    """No automatic rule can close this kind (which date is right, which source is independent)."""
    REPORTED_PAGE_MISSING = "reported_page_missing"
    EVIDENCE_WITHDRAWN = "evidence_withdrawn"
    """Only in a comparison: the evidence behind an earlier request is no longer published."""


class Gap(ContractModel):
    state: GapState
    rule: GapRule
    detail: Wording

    @model_validator(mode="after")
    def _rule_fits_state(self) -> Self:
        allowed = {
            GapState.OPEN: {GapRule.DOCUMENT_NOT_STORED, GapRule.NEEDS_REVIEW},
            GapState.RESOLVED: {GapRule.DOCUMENT_STORED},
            GapState.UNKNOWN: {GapRule.REPORTED_PAGE_MISSING, GapRule.EVIDENCE_WITHDRAWN},
        }
        if self.rule not in allowed[self.state]:
            raise ValueError(f"gap rule {self.rule} cannot give state {self.state}")
        return self


class ReferenceRole(StrEnum):
    REPORTED_PAGE = "reported_page"
    CITING_PAGE = "citing_page"
    """Its span is the anchor text of the link to the requested document."""
    RESOLVING_PAGE = "resolving_page"
    """The stored copy of the requested document."""
    DATED_PAGE = "dated_page"
    """Holds the passage at its span. ``declared_published_at`` is that page's own claim."""
    UNDATED_PAGE = "undated_page"
    """Holds the passage at its span and declares no exact date."""
    CONNECTED_PAGE = "connected_page"
    """At least one direct connection to the reported page."""
    INDIRECTLY_CONNECTED_PAGE = "indirectly_connected_page"
    """Reached through recorded shared-text relationships, with no observed direct connection."""
    UNCONNECTED_PAGE = "unconnected_page"
    """No observed connection to the reported page. That does NOT make it independent."""
    CLAIM_PASSAGE = "claim_passage"
    RELATED_PASSAGE = "related_passage"
    REPEATED_CLAIM = "repeated_claim"


ROLE_ORDER = {role: index for index, role in enumerate(ReferenceRole)}


class Connection(StrEnum):
    """What was observed between a page and the reported page. None of these makes a page
    dependent or independent; a person decides."""

    SHARED_TEXT = "shared_text"
    """An observed identical passage with the reported page itself. Identical wording only: a
    quotation of the same source gives it as well as a copy."""
    INDIRECT_SHARED_TEXT = "indirect_shared_text"
    """A path of recorded shared-text relationships to the reported page, with no direct
    shared-text relationship recorded between the two pages."""
    LINKS_TO_REPORT = "links_to_report"
    LINKED_FROM_REPORT = "linked_from_report"
    SAME_SITE = "same_site"


DIRECT_CONNECTIONS = frozenset(Connection) - {Connection.INDIRECT_SHARED_TEXT}


class EvidenceRef(ContractModel):
    """A stored artifact version of this publication, optionally a span of it."""

    role: ReferenceRole
    artifact_version_id: Identifier
    label: ShortText = Field(description="Host name, or 'Reported page'. Never page content.")
    span: TextSpan | None = None
    declared_published_at: DeclaredDate | None = None
    connections: tuple[Connection, ...] = ()
    quote: Wording | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _claim_quote(self) -> Self:
        if (self.quote is not None) != (self.role is ReferenceRole.CLAIM_PASSAGE):
            raise ValueError("only a claim passage carries an inline quote")
        if self.quote is not None and (
            self.span is None or len(self.quote) != self.span.end - self.span.start
        ):
            raise ValueError("claim quote length must match its span")
        return self


class AttemptOutcome(StrEnum):
    """Why a document is not stored. Failure values mirror FetchStatus and ExtractionStatus."""

    LOGIN_REQUIRED = "login_required"
    HTTP_ERROR = "http_error"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    RESPONSE_TOO_LARGE = "response_too_large"
    UNSUPPORTED_CONTENT = "unsupported_content"
    ACCESS_CHECK = "access_check"
    BLOCKED_BY_ROBOTS = "blocked_by_robots"
    BLOCKED_BY_POLICY = "blocked_by_policy"
    BLOCKED_DESTINATION = "blocked_destination"
    EXTRACTION_EMPTY = "extraction_empty"
    EXTRACTION_FAILED = "extraction_failed"
    NOT_REACHED_BUDGET = "not_reached_budget"
    """Discovery trace: skipped_budget. The run stopped before it."""
    BEYOND_DEPTH = "beyond_depth"
    """Discovery trace: skipped_depth on a hyperlink."""
    OUTSIDE_POLICY = "outside_policy"
    """The link is outside the source policy, from the stored link or the trace."""
    NOT_ATTEMPTED = "not_attempted"
    """An in-policy link with no attempt, and no discovery trace to say why."""


TRIED = frozenset(
    {
        AttemptOutcome.LOGIN_REQUIRED,
        AttemptOutcome.HTTP_ERROR,
        AttemptOutcome.TIMEOUT,
        AttemptOutcome.NETWORK_ERROR,
        AttemptOutcome.RESPONSE_TOO_LARGE,
        AttemptOutcome.UNSUPPORTED_CONTENT,
        AttemptOutcome.ACCESS_CHECK,
        AttemptOutcome.BLOCKED_BY_ROBOTS,
        AttemptOutcome.BLOCKED_BY_POLICY,
        AttemptOutcome.BLOCKED_DESTINATION,
        AttemptOutcome.EXTRACTION_EMPTY,
        AttemptOutcome.EXTRACTION_FAILED,
    }
)
"""Outcomes of a real collection attempt. These and NOT_REACHED_BUDGET make a document
inaccessible; the others make it a missing primary source."""


class AttemptRef(ContractModel):
    """Identical attempts are merged: same outcome, HTTP status and origin give one entry."""

    outcome: AttemptOutcome
    http_status: int | None = Field(default=None, ge=100, le=599)
    by_contribution: bool = Field(description="True when a citizen contribution submitted the URL.")
    count: int = Field(ge=1)


class DocumentTarget(ContractModel):
    """The document a document request asks for.

    ``url`` is withheld (None) when the URL was only ever submitted by a contribution and no
    stored page, discovery trace or report names it: submitted URLs stay private.
    """

    url: HttpUrlStr | None
    host: ShortText | None

    @model_validator(mode="after")
    def _withheld_together(self) -> Self:
        if (self.url is None) != (self.host is None):
            raise ValueError("url and host are shown or withheld together")
        return self


class CandidateBasis(StrEnum):
    ADDRESSED = "addressed"
    """The contribution named this request. Needs the contribution field described in the doc."""
    SAME_DOCUMENT = "same_document"
    """A contribution submitted the requested document's own URL."""
    SAME_ASSERTION = "same_assertion"
    """The investigation's method suggested the page makes the reported page's assertion, and no
    connection to the reported page was observed. Only the opt-in verified mode produces it."""


class Candidate(ContractModel):
    basis: CandidateBasis
    collection: Literal["stored", "not_collected"]
    artifact_version_id: Identifier | None = None
    label: ShortText | None = None

    @model_validator(mode="after")
    def _stored_has_artifact(self) -> Self:
        if (self.collection == "stored") != (self.artifact_version_id is not None):
            raise ValueError("a stored candidate names its artifact version, and only it does")
        return self


class CandidateState(ContractModel):
    """Whether candidate evidence was received. Receiving a source never resolves a gap."""

    state: Literal["none", "received"]
    items: tuple[Candidate, ...] = ()

    @model_validator(mode="after")
    def _state_matches_items(self) -> Self:
        if (self.state == "received") != bool(self.items):
            raise ValueError("candidate state is 'received' exactly when items are listed")
        return self


NO_CANDIDATE = CandidateState(state="none")


class EvidenceRequest(ContractModel):
    request_id: RequestId
    kind: RequestKind
    type_label: ShortText
    title: Wording
    reason: Wording = Field(description="Why the gap was identified, from stored evidence only.")
    action: Wording = Field(description="What a contributor can submit.")
    target: DocumentTarget | None = None
    references: tuple[EvidenceRef, ...] = ()
    attempts: tuple[AttemptRef, ...] = ()
    limitation_codes: tuple[CoverageLimitationCode, ...] = Field(
        default=(), description="Coverage limitations of this publication that bear on the gap."
    )
    gap: Gap
    candidate: CandidateState = NO_CANDIDATE

    @model_validator(mode="after")
    def _shape(self) -> Self:
        document = self.kind in (
            RequestKind.MISSING_PRIMARY_SOURCE,
            RequestKind.INACCESSIBLE_DOCUMENT,
        )
        if document != (self.target is not None):
            raise ValueError("document requests, and only they, name a target")
        if self.type_label != KIND_LABELS[self.kind]:
            raise ValueError("type_label must be the kind's label")
        claims = sum(r.role is ReferenceRole.CLAIM_PASSAGE for r in self.references)
        if claims != (1 if self.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE else 0):
            raise ValueError("a claim request must cite exactly one claim passage")
        if self.gap.state is GapState.RESOLVED and not any(
            r.role is ReferenceRole.RESOLVING_PAGE for r in self.references
        ):
            raise ValueError("a resolved request cites the stored page that resolved it")
        return self


class Incomplete(StrEnum):
    DISCOVERY_TRACE_UNAVAILABLE = "discovery_trace_unavailable"
    """Skipped links could not be told apart (budget, depth): they show as not_attempted."""
    DISCOVERY_TRACE_TRUNCATED = "discovery_trace_truncated"
    REQUESTS_TRUNCATED = "requests_truncated"


class Unavailable(StrEnum):
    LEGACY_PUBLICATION = "legacy_publication"
    """Stored before its run was kept, or under another version ID scheme."""
    PROVENANCE_MISSING = "provenance_missing"
    PROVENANCE_MISMATCH = "provenance_mismatch"
    """The stored run does not match the publication it should have built."""


class EvidenceRequestSet(ContractModel):
    """All requests of one publication, in a fixed order."""

    contract: Literal["evidence-request-1"] = CONTRACT
    generated_by: Literal["machine"] = "machine"
    rules: MethodRef = RULES
    investigation_id: Identifier
    machine_version_id: Identifier | None = Field(
        default=None, description="The publication's version hash, for checking only."
    )
    version_record_id: Identifier | None = Field(
        default=None, description="The publication the references point into, set by the reader."
    )
    state: Literal["available", "unavailable"]
    unavailable_reason: Unavailable | None = None
    incomplete: tuple[Incomplete, ...] = ()
    requests: tuple[EvidenceRequest, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.state == "unavailable") != (self.unavailable_reason is not None):
            raise ValueError("an unavailable set states why, and only it does")
        if self.state == "unavailable" and self.requests:
            raise ValueError("an unavailable set lists no requests")
        ids = [request.request_id for request in self.requests]
        if len(ids) != len(set(ids)):
            raise ValueError("a request_id appears once per publication")
        order = [(KIND_ORDER[r.kind], r.request_id) for r in self.requests]
        if order != sorted(order):
            raise ValueError("requests are ordered by kind, then request_id")
        return self

    def get(self, request_id: str) -> EvidenceRequest | None:
        return next((r for r in self.requests if r.request_id == request_id), None)


class RequestChange(StrEnum):
    OPENED = "opened"
    UNCHANGED = "unchanged"
    EVIDENCE_CHANGED = "evidence_changed"
    """Same gap state and candidates; the references, attempts or wording changed."""
    CANDIDATE_RECEIVED = "candidate_received"
    """New candidate evidence; the gap state did not change."""
    RESOLVED = "resolved"
    REOPENED = "reopened"
    STATE_CHANGED = "state_changed"
    """Any other gap state change, e.g. open to unknown."""
    WITHDRAWN = "withdrawn"
    """In the previous publication only. Not a resolution: the current gap is unknown."""
    NOT_COMPARABLE = "not_comparable"


class RequestTransition(ContractModel):
    request_id: RequestId
    kind: RequestKind
    change: RequestChange
    previous_gap: GapState | None
    current_gap: GapState | None
    new_candidates: tuple[Candidate, ...] = ()
    detail: Wording


class RequestComparison(ContractModel):
    contract: Literal["evidence-request-1"] = CONTRACT
    investigation_id: Identifier
    previous_machine_version_id: Identifier | None
    current_machine_version_id: Identifier | None
    comparable: bool
    """False when either set is unavailable (every transition is ``not_comparable``) or when
    ``requests_truncated`` omits a document request on one side only (other transitions stay valid).
    """
    transitions: tuple[RequestTransition, ...] = ()
