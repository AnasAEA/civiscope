"""Acquisition request, source policy and per-URL result contracts.

A request can only *reference* a source policy. Policies and the connector that enforces the
network boundary come from trusted application configuration, never from a client payload.
"""

from enum import StrEnum
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.common import (
    ContractModel,
    DeclaredDate,
    HttpUrlStr,
    Identifier,
    Sha256Digest,
    ShortText,
    UtcDatetime,
)

Hostname = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$")]
PathPrefix = Annotated[str, StringConstraints(pattern=r"^/[^\s?#]*$")]


class ConnectorKind(StrEnum):
    """Which network boundary produced a result. Recorded on results; never accepted in requests."""

    PUBLIC = "public"
    FIXTURE = "fixture"


class OriginRule(ContractModel):
    """One reviewed origin and the path prefixes under it that may be fetched."""

    scheme: Literal["http", "https"]
    host: Hostname = Field(description="Exact lower-case host name. No wildcards, no IP literals.")
    port: int | None = Field(
        default=None, ge=1, le=65535, description="None means the default port of the scheme."
    )
    path_prefixes: tuple[PathPrefix, ...] = Field(default=("/",), min_length=1)

    @model_validator(mode="after")
    def _named_host(self) -> Self:
        if not any(character.isalpha() for character in self.host.rsplit(".", 1)[-1]):
            raise ValueError("host must be a name, not an IP address")
        return self

    def permits(self, url: str) -> bool:
        parts = urlsplit(url)
        try:
            port = parts.port
        except ValueError:
            return False
        if parts.scheme != self.scheme or (parts.hostname or "").lower() != self.host:
            return False
        default_port = 443 if self.scheme == "https" else 80
        if port == 0 or (default_port if port is None else port) != (self.port or default_port):
            return False
        path = parts.path or "/"
        return any(_path_within(path, prefix) for prefix in self.path_prefixes)


def _path_within(path: str, prefix: str) -> bool:
    # Dot segments and encoded separators could make a server read a different path than we matched.
    lowered = path.lower()
    if (
        any(segment.startswith("..") for segment in path.split("/"))
        or "\\" in path
        or any(e in lowered for e in ("%2e", "%2f", "%5c"))
    ):
        return False
    if prefix.endswith("/"):
        return path.startswith(prefix)
    return path == prefix or path.startswith(prefix + "/")


class DiscoveryEndpointKind(StrEnum):
    FEED = "feed"
    """An RSS 2.0 or Atom document listing recent items."""


class DiscoveryEndpoint(ContractModel):
    url: HttpUrlStr
    kind: DiscoveryEndpointKind = DiscoveryEndpointKind.FEED


class SourcePolicyRef(ContractModel):
    policy_id: Identifier
    version: Identifier


class SourcePolicy(ContractModel):
    """A reviewed statement of what may be collected from where, and for which purpose.

    Nothing in a fetched page, a submitted URL or a model proposal can widen it.
    """

    policy_id: Identifier
    version: Identifier
    description: ShortText
    reuse_purpose: ShortText = Field(
        description="The reviewed purpose and reuse condition, e.g. the licence relied on."
    )
    allowed_origins: tuple[OriginRule, ...] = Field(min_length=1)
    discovery_endpoints: tuple[DiscoveryEndpoint, ...] = ()
    max_requests_per_host: int = Field(default=30, ge=1, le=200)
    min_request_interval_seconds: float = Field(default=1.0, ge=0.0, le=60.0)
    respect_robots_txt: bool = True

    @property
    def ref(self) -> SourcePolicyRef:
        return SourcePolicyRef(policy_id=self.policy_id, version=self.version)

    def permits(self, url: str) -> bool:
        return any(rule.permits(url) for rule in self.allowed_origins)

    @model_validator(mode="after")
    def _discovery_within_scope(self) -> Self:
        for endpoint in self.discovery_endpoints:
            if not self.permits(endpoint.url):
                raise ValueError(f"discovery endpoint is outside allowed_origins: {endpoint.url}")
        return self


class AcquisitionBudget(ContractModel):
    """Finite limits for one run. Every network request counts against exactly one counter."""

    max_page_fetches: int = Field(
        default=20,
        ge=1,
        le=50,
        description="Document fetch attempts that reach the network, seed and retries included.",
    )
    max_discovery_requests: int = Field(
        default=5, ge=0, le=20, description="Feed and index requests."
    )
    max_elapsed_seconds: float = Field(default=120.0, gt=0, le=600)
    max_response_bytes: int = Field(
        default=2_000_000, ge=1_024, le=10_000_000, description="Per response, after decompression."
    )
    max_concurrency: int = Field(default=3, ge=1, le=8)
    max_retries_per_url: int = Field(default=1, ge=0, le=2)


class AcquisitionRequest(ContractModel):
    """Everything the collector needs to run one bounded acquisition."""

    run_id: Identifier
    investigation_id: Identifier | None = None
    seed_url: HttpUrlStr
    source_policy: SourcePolicyRef = Field(
        description="Resolved against the trusted policy registry; unknown references are refused."
    )
    max_depth: int = Field(
        default=2, ge=0, le=3, description="Link hops from the seed. Feed items are at depth 1."
    )
    budget: AcquisitionBudget = AcquisitionBudget()


class FetchStatus(StrEnum):
    """Outcome of one fetch attempt. FETCHED says bytes arrived, not that the source is genuine."""

    FETCHED = "fetched"
    BLOCKED_BY_POLICY = "blocked_by_policy"
    BLOCKED_BY_ROBOTS = "blocked_by_robots"
    BLOCKED_DESTINATION = "blocked_destination"
    LOGIN_REQUIRED = "login_required"
    HTTP_ERROR = "http_error"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    RESPONSE_TOO_LARGE = "response_too_large"
    UNSUPPORTED_CONTENT = "unsupported_content"
    ACCESS_CHECK = "access_check"
    """The server answered with an interstitial that asks the client to run a script, solve a
    check or wait and reload, instead of the document. It is reported, never passed or retried."""


class ExtractionStatus(StrEnum):
    EXTRACTED = "extracted"
    PARTIAL = "partial"
    """Text was stored, but only part of the document: ``failure`` says what is missing."""
    EMPTY = "empty"
    FAILED = "failed"
    NOT_ATTEMPTED = "not_attempted"


STORED_EXTRACTIONS = frozenset({ExtractionStatus.EXTRACTED, ExtractionStatus.PARTIAL})


class DiscoveryMethod(StrEnum):
    """How a URL became known to the run."""

    SEED = "seed"
    FEED = "feed"
    HYPERLINK = "hyperlink"
    SEARCH_INDEX = "search_index"


class ResponseMetadata(ContractModel):
    """What the server said. Headers are assertions by the source."""

    http_status: int = Field(ge=100, le=599)
    content_type: ShortText | None = None
    content_encoding: ShortText | None = None
    body_bytes: int = Field(ge=0, description="Length after decompression.")
    redirect_chain: tuple[HttpUrlStr, ...] = Field(
        default=(), description="Every URL requested before the final one, in order."
    )
    etag: ShortText | None = None
    last_modified: ShortText | None = None
    attempts: int = Field(default=1, ge=1)


class TextSpan(ContractModel):
    """Half-open character range [start, end) in an artifact version's text.

    Offsets count Unicode code points (Python ``str`` indices), not bytes or UTF-16 units.
    """

    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("span end must be greater than start")
        return self


class OutgoingLink(ContractModel):
    """A hyperlink that is really present in the fetched document: an observation."""

    url: HttpUrlStr = Field(description="Absolute, normalised target.")
    anchor_text: Annotated[str, StringConstraints(max_length=300)] = ""
    span: TextSpan | None = Field(
        default=None, description="Where the anchor sits in the extracted text, when it does."
    )
    in_policy: bool = Field(description="Whether the source policy would permit fetching it.")


class FailureStage(StrEnum):
    POLICY = "policy"
    FETCH = "fetch"
    EXTRACTION = "extraction"


class FailureDetail(ContractModel):
    stage: FailureStage
    message: ShortText = Field(description="Operator-readable reason. Never page content.")


class AcquisitionResult(ContractModel):
    """The record of one URL the run tried to collect, successful or not.

    A failure is evidence about the collection, not about the world: an unreachable source does not
    show that the source does not exist.
    """

    requested_url: HttpUrlStr
    final_url: HttpUrlStr | None = Field(
        default=None, description="URL that served the content, after validated redirects."
    )
    fetch_status: FetchStatus
    discovery_method: DiscoveryMethod
    discovery_parent_url: HttpUrlStr | None = Field(
        default=None, description="Document or feed in which this URL was found. None for the seed."
    )
    depth: int = Field(ge=0)
    connector: ConnectorKind
    source_policy: SourcePolicyRef
    response: ResponseMetadata | None = None
    extraction_status: ExtractionStatus = ExtractionStatus.NOT_ATTEMPTED
    artifact_version_id: Identifier | None = Field(
        default=None, description="The ArtifactVersion holding the full extracted text."
    )
    title: ShortText | None = None
    excerpt: ShortText | None = Field(
        default=None, description="Opening of the extracted text, for trace display only."
    )
    content_digest: Sha256Digest | None = Field(
        default=None, description="SHA-256 of the response body as received, after decompression."
    )
    collected_at: UtcDatetime = Field(description="When this run made the attempt. Observed by us.")
    declared_published_at: DeclaredDate | None = None
    outgoing_links: tuple[OutgoingLink, ...] = ()
    failure: FailureDetail | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        fetched = self.fetch_status is FetchStatus.FETCHED
        if fetched:
            if self.final_url is None or self.response is None or self.content_digest is None:
                raise ValueError("a fetched result needs final_url, response and content_digest")
        else:
            if self.failure is None:
                raise ValueError("a result that was not fetched must state its failure")
            if self.extraction_status is not ExtractionStatus.NOT_ATTEMPTED:
                raise ValueError("extraction cannot be attempted without fetched content")
        extracted = self.extraction_status in STORED_EXTRACTIONS
        if extracted != (self.artifact_version_id is not None):
            raise ValueError("artifact_version_id is set exactly when extraction succeeded")
        if not extracted and (self.outgoing_links or self.excerpt):
            raise ValueError("links and excerpts can only come from extracted content")
        unfinished = (ExtractionStatus.EMPTY, ExtractionStatus.FAILED, ExtractionStatus.PARTIAL)
        if self.extraction_status in unfinished and self.failure is None:
            raise ValueError("an empty, failed or partial extraction must state its failure")
        if (self.discovery_method is DiscoveryMethod.SEED) != (self.discovery_parent_url is None):
            raise ValueError("only the seed has no discovery parent")
        return self
