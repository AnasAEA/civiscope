"""Valid example payloads built from fictional sources.

Teammates can import these in tests instead of hand-writing dictionaries. Everything here is
synthetic: reserved ``.example`` hosts and invented content.
"""

from datetime import UTC, datetime

from civiscope_api.contracts import (
    AcquisitionRequest,
    AcquisitionResult,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    ContributorContext,
    CoverageLimitation,
    CoverageLimitationCode,
    DeclaredDate,
    DiscoveryEndpoint,
    DiscoveryEvent,
    DiscoveryMethod,
    ExtractionStatus,
    FailureDetail,
    FailureStage,
    FetchStatus,
    FrontierDecision,
    InferredRelationship,
    InvestigationRunResult,
    MethodRef,
    ObservedRelationship,
    OriginRule,
    OutgoingLink,
    Passage,
    ProvenanceRef,
    RelationshipType,
    ReportSubmission,
    ResponseMetadata,
    RunStatus,
    ScoreSemantics,
    SourcePolicy,
    StopReason,
    TextSpan,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)

COLLECTED_AT = datetime(2026, 11, 13, 9, 30, tzinfo=UTC)
EXTRACTION = MethodRef(name="civiscope-html-text", version="1")
SEED_URL = "https://town-a.example/news/water-notice"
LINKED_URL = "https://town-a.example/news/council-statement"
MISSING_URL = "https://town-a.example/news/removed-page"


def example_policy() -> SourcePolicy:
    return SourcePolicy(
        policy_id="synthetic-town-a",
        version="2026-11-13",
        description="Synthetic fixture: fictional local news site (not a real source).",
        reuse_purpose="Authored test material; unrestricted reuse inside the project.",
        allowed_origins=(
            OriginRule(scheme="https", host="town-a.example", path_prefixes=("/news",)),
        ),
        discovery_endpoints=(DiscoveryEndpoint(url="https://town-a.example/news/feed.xml"),),
        min_request_interval_seconds=0.0,
    )


def example_report() -> ReportSubmission:
    return ReportSubmission(
        collection_id="col-demo",
        submitted_url=SEED_URL,
        contributor=ContributorContext(
            session_ref="sess-7f3a",
            note="Shared in a neighbourhood group this morning.",
            language="en",
        ),
        claimed_observed_at=datetime(2026, 11, 13, 8, 5, tzinfo=UTC),
        idempotency_key="b7d1c9e2-report-0001",
    )


def example_request() -> AcquisitionRequest:
    return AcquisitionRequest(
        run_id="run-0001",
        investigation_id="case-0001",
        seed_url=SEED_URL,
        source_policy=example_policy().ref,
    )


def example_artifact(
    url: str,
    text: str,
    *,
    title: str,
    method: DiscoveryMethod = DiscoveryMethod.SEED,
    declared: DeclaredDate | None = None,
) -> ArtifactVersion:
    """Build a valid version with one passage per non-empty line."""
    passages: list[Passage] = []
    offset = 0
    for index, line in enumerate(text.split("\n")):
        if line:
            passages.append(Passage(passage_id=f"p{index}", start=offset, end=offset + len(line)))
        offset += len(line) + 1
    artifact_id = artifact_id_for(url)
    digest = text_digest(text)
    return ArtifactVersion(
        artifact_id=artifact_id,
        version_id=artifact_version_id_for(artifact_id, digest, EXTRACTION),
        source_url=url,
        provenance=ProvenanceRef(
            run_id="run-0001",
            requested_url=url,
            collected_at=COLLECTED_AT,
            connector=ConnectorKind.FIXTURE,
            source_policy=example_policy().ref,
            discovery_method=method,
        ),
        title=title,
        language="en",
        text=text,
        passages=tuple(passages),
        extraction=EXTRACTION,
        content_digest=sha256_digest(text.encode()),
        text_digest=digest,
        declared_published_at=declared,
    )


def _fetched(
    artifact: ArtifactVersion, *, parent: str | None, links: tuple[OutgoingLink, ...] = ()
):
    return AcquisitionResult(
        requested_url=artifact.source_url,
        final_url=artifact.source_url,
        fetch_status=FetchStatus.FETCHED,
        discovery_method=artifact.provenance.discovery_method,
        discovery_parent_url=parent,
        depth=0 if parent is None else 1,
        connector=ConnectorKind.FIXTURE,
        source_policy=artifact.provenance.source_policy,
        response=ResponseMetadata(
            http_status=200, content_type="text/html; charset=utf-8", body_bytes=len(artifact.text)
        ),
        extraction_status=ExtractionStatus.EXTRACTED,
        artifact_version_id=artifact.version_id,
        title=artifact.title,
        excerpt=artifact.text[:200],
        content_digest=artifact.content_digest,
        collected_at=COLLECTED_AT,
        declared_published_at=artifact.declared_published_at,
        outgoing_links=links,
    )


def example_run_result() -> InvestigationRunResult:
    """A partial run: two pages, one failure, one observed and one inferred relationship."""
    seed_text = (
        "Synthetic notice: tap water in Town A is safe to drink.\n"
        "The council statement gives the test results."
    )
    linked_text = (
        "Synthetic statement: the council published the water test results.\n"
        "Tap water in Town A is safe to drink."
    )
    seed = example_artifact(
        SEED_URL,
        seed_text,
        title="Water notice (synthetic)",
        declared=DeclaredDate(
            raw="2026-11-12T07:00:00+01:00",
            parsed=datetime(2026, 11, 12, 6, 0, tzinfo=UTC),
            source_field="meta:article:published_time",
        ),
    )
    linked = example_artifact(
        LINKED_URL,
        linked_text,
        title="Council statement (synthetic)",
        method=DiscoveryMethod.HYPERLINK,
    )
    anchor_start = seed_text.index("council statement")
    anchor = TextSpan(start=anchor_start, end=anchor_start + len("council statement"))
    link = OutgoingLink(
        url=LINKED_URL, anchor_text="council statement", span=anchor, in_policy=True
    )
    dead = OutgoingLink(url=MISSING_URL, anchor_text="", in_policy=True)

    hyperlink = ObservedRelationship(
        source_version_id=seed.version_id,
        target_version_id=linked.version_id,
        relationship_type=RelationshipType.EXPLICIT_HYPERLINK,
        supporting_spans=(seed.span(anchor.start, anchor.end),),
        method=MethodRef(name="civiscope-link-extractor", version="1"),
    )
    similar = InferredRelationship(
        source_version_id=seed.version_id,
        target_version_id=linked.version_id,
        relationship_type=RelationshipType.TOPICAL_SIMILARITY,
        supporting_spans=(seed.span(0, 55), linked.span(67, len(linked_text))),
        method=MethodRef(name="example-lexical-baseline", version="0"),
        score=0.71,
        score_semantics=ScoreSemantics.TOKEN_OVERLAP,
        limitations=("Shared vocabulary only; says nothing about agreement or origin.",),
    )
    failed = AcquisitionResult(
        requested_url=MISSING_URL,
        fetch_status=FetchStatus.HTTP_ERROR,
        discovery_method=DiscoveryMethod.HYPERLINK,
        discovery_parent_url=SEED_URL,
        depth=1,
        connector=ConnectorKind.FIXTURE,
        source_policy=example_policy().ref,
        collected_at=COLLECTED_AT,
        failure=FailureDetail(stage=FailureStage.FETCH, message="HTTP 404"),
    )
    return InvestigationRunResult(
        request=example_request(),
        connector=ConnectorKind.FIXTURE,
        status=RunStatus.PARTIAL,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=COLLECTED_AT,
        finished_at=COLLECTED_AT,
        acquisitions=(
            _fetched(seed, parent=None, links=(link, dead)),
            _fetched(linked, parent=SEED_URL),
            failed,
        ),
        artifacts=(seed, linked),
        discovery_trace=(
            DiscoveryEvent(
                sequence=0,
                url=SEED_URL,
                method=DiscoveryMethod.SEED,
                depth=0,
                decision=FrontierDecision.ENQUEUED,
            ),
            DiscoveryEvent(
                sequence=1,
                url=LINKED_URL,
                method=DiscoveryMethod.HYPERLINK,
                parent_url=SEED_URL,
                depth=1,
                decision=FrontierDecision.ENQUEUED,
                relevance_score=0.5,
                hint="council statement",
            ),
            DiscoveryEvent(
                sequence=2,
                url=MISSING_URL,
                method=DiscoveryMethod.HYPERLINK,
                parent_url=SEED_URL,
                depth=1,
                decision=FrontierDecision.ENQUEUED,
                relevance_score=0.0,
            ),
        ),
        relationships=(hyperlink, similar),
        budget=BudgetConsumption(
            page_fetch_attempts=3,
            discovery_requests=1,
            retries=0,
            bytes_received=2048,
            elapsed_seconds=0.4,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Only https://town-a.example/news was in scope; this is not exhaustive.",
            ),
            CoverageLimitation(
                code=CoverageLimitationCode.FETCH_FAILURES,
                detail="1 permitted URL could not be fetched; that does not show it never existed.",
            ),
        ),
    )
