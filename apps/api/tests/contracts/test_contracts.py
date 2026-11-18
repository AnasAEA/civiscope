"""Contract tests: the invariants every component may rely on."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import TypeAdapter, ValidationError

from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    AcquisitionResult,
    ArtifactVersion,
    ConnectorKind,
    ContributorContext,
    DeclaredDate,
    DiscoveryMethod,
    EvidenceSpan,
    ExtractionStatus,
    FailureDetail,
    FailureStage,
    FetchStatus,
    InferredRelationship,
    InvestigationRunResult,
    MethodRef,
    ObservedRelationship,
    OriginRule,
    RelationshipCandidate,
    RelationshipType,
    ReportSubmission,
    RunStatus,
    ScoreSemantics,
    SourcePolicy,
    StopReason,
)
from civiscope_api.contracts.examples import (
    COLLECTED_AT,
    SEED_URL,
    example_artifact,
    example_policy,
    example_report,
    example_request,
    example_run_result,
)

RELATIONSHIP = TypeAdapter(RelationshipCandidate)
METHOD = MethodRef(name="test-method", version="1")
AT = "@"  # built at runtime so URL userinfo cases do not look like e-mail addresses


def changed(model, **updates):
    """Re-validate a model with some fields replaced (model_copy would skip validation)."""
    return type(model).model_validate({**model.model_dump(), **updates})


# --- reports ------------------------------------------------------------


def test_report_requires_a_url_or_an_excerpt() -> None:
    with pytest.raises(ValidationError, match="submitted_url, an excerpt"):
        changed(example_report(), submitted_url=None)
    assert changed(example_report(), submitted_url=None, excerpt="A permitted quotation.")


@pytest.mark.parametrize("missing", ["collection_id", "contributor", "idempotency_key"])
def test_report_required_fields(missing: str) -> None:
    payload = example_report().model_dump()
    del payload[missing]
    with pytest.raises(ValidationError, match=missing):
        ReportSubmission.model_validate(payload)


@pytest.mark.parametrize(
    "url",
    [
        "ftp://town-a.example/file",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "//town-a.example/x",
        f"https://user:secret{AT}town-a.example/",
        "https://town-a.example/a b",
        "https://town-a.example:99999/",
        "https:///nohost",
    ],
)
def test_urls_must_be_absolute_http_without_credentials(url: str) -> None:
    with pytest.raises(ValidationError):
        changed(example_report(), submitted_url=url)


def test_submitted_url_is_kept_exactly_as_received() -> None:
    url = "HTTPS://Town-A.example/News/../x?utm_source=share#frag"
    assert changed(example_report(), submitted_url=url).submitted_url == url


def test_unknown_fields_are_rejected_and_models_are_immutable() -> None:
    with pytest.raises(ValidationError, match="allow_private"):
        AcquisitionRequest.model_validate({**example_request().model_dump(), "allow_private": True})
    with pytest.raises(ValidationError, match="connector"):
        AcquisitionRequest.model_validate(
            {**example_request().model_dump(), "connector": "fixture"}
        )
    with pytest.raises(ValidationError, match="frozen"):
        example_report().collection_id = "other"


def test_idempotency_fingerprint_ignores_the_key_but_not_the_payload() -> None:
    report = example_report()
    retry = changed(report, idempotency_key="another-key-0002")
    different = changed(report, contributor=ContributorContext(session_ref="sess-other"))
    assert report.payload_fingerprint() == retry.payload_fingerprint()
    assert report.payload_fingerprint() != different.payload_fingerprint()


# --- time ------------------------------------------------------------


def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        changed(example_report(), claimed_observed_at=datetime(2026, 11, 13, 8, 0))


def test_timestamps_are_normalised_to_utc_and_survive_json() -> None:
    paris = timezone(timedelta(hours=1))
    report = changed(
        example_report(), claimed_observed_at=datetime(2026, 11, 13, 9, 5, tzinfo=paris)
    )
    assert report.claimed_observed_at == datetime(2026, 11, 13, 8, 5, tzinfo=UTC)
    assert report.claimed_observed_at.utcoffset() == timedelta(0)
    assert '"claimed_observed_at":"2026-11-13T08:05:00Z"' in report.model_dump_json()


def test_declared_date_keeps_the_raw_claim_when_it_cannot_be_parsed() -> None:
    declared = DeclaredDate(raw="last Tuesday", source_field="meta:date")
    assert declared.parsed is None
    artifact = example_artifact(SEED_URL, "Synthetic text.", title="t", declared=declared)
    assert artifact.declared_published_at.raw == "last Tuesday"
    # Collection time is ours; the declared date is the source's. They are separate fields.
    assert artifact.provenance.collected_at == COLLECTED_AT


def test_missing_declared_date_is_valid_and_distinct_from_collection_time() -> None:
    artifact = example_artifact(SEED_URL, "Synthetic text.", title="t")
    assert artifact.declared_published_at is None
    assert artifact.provenance.collected_at is not None


# --- source policy and requests ------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://town-a.example/news/water-notice", True),
        ("https://town-a.example/news", True),
        ("https://TOWN-A.example/news/x", True),
        ("https://town-a.example:443/news/x", True),
        ("https://town-a.example/newsroom", False),
        ("https://town-a.example/admin", False),
        ("https://town-a.example/news/../admin", False),
        ("https://town-a.example/news/%2e%2e/admin", False),
        ("https://town-a.example/news/..%2Fadmin", False),
        ("http://town-a.example/news/x", False),
        ("https://town-a.example:8443/news/x", False),
        ("https://town-a.example.evil.example/news/x", False),
        ("https://evil.example/news/?u=https://town-a.example/news/", False),
        (f"https://town-a.example{AT}evil.example/news/x", False),
    ],
)
def test_policy_scope_is_exact_about_origin_and_path(url: str, allowed: bool) -> None:
    assert example_policy().permits(url) is allowed


def test_origin_rules_reject_wildcards_and_uppercase_hosts() -> None:
    for host in ("*.example", "Town-A.example", "town-a.example/", "", "127.0.0.1", "10.1"):
        with pytest.raises(ValidationError):
            OriginRule(scheme="https", host=host)


def test_discovery_endpoints_must_be_inside_the_policy() -> None:
    payload = example_policy().model_dump()
    payload["discovery_endpoints"] = [{"url": "https://elsewhere.example/feed.xml", "kind": "feed"}]
    with pytest.raises(ValidationError, match="outside allowed_origins"):
        SourcePolicy.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_page_fetches", 0),
        ("max_page_fetches", 51),
        ("max_elapsed_seconds", 0),
        ("max_elapsed_seconds", 601),
        ("max_response_bytes", 10_000_001),
        ("max_concurrency", 9),
        ("max_retries_per_url", 3),
    ],
)
def test_budgets_are_finite_and_bounded(field: str, value: float) -> None:
    with pytest.raises(ValidationError, match=field):
        AcquisitionBudget(**{field: value})


def test_request_depth_is_bounded() -> None:
    with pytest.raises(ValidationError, match="max_depth"):
        changed(example_request(), max_depth=4)


# --- acquisition results ------------------------------------------------------------


def failed_result(**overrides) -> AcquisitionResult:
    base = {
        "requested_url": SEED_URL,
        "fetch_status": FetchStatus.TIMEOUT,
        "discovery_method": DiscoveryMethod.SEED,
        "depth": 0,
        "connector": ConnectorKind.PUBLIC,
        "source_policy": example_policy().ref,
        "collected_at": COLLECTED_AT,
        "failure": FailureDetail(stage=FailureStage.FETCH, message="timed out after 10s"),
    }
    return AcquisitionResult.model_validate({**base, **overrides})


def test_failed_acquisition_states_a_reason_and_carries_no_content() -> None:
    result = failed_result()
    assert result.artifact_version_id is None and result.final_url is None
    with pytest.raises(ValidationError, match="must state its failure"):
        failed_result(failure=None)
    with pytest.raises(ValidationError, match="without fetched content"):
        failed_result(extraction_status=ExtractionStatus.EXTRACTED, artifact_version_id="av_x")
    with pytest.raises(ValidationError, match="only come from extracted content"):
        failed_result(excerpt="invented text")


def test_fetched_but_unextractable_result_is_a_valid_partial_outcome() -> None:
    fetched = example_run_result().acquisitions[0]
    empty = changed(
        fetched,
        extraction_status=ExtractionStatus.EMPTY,
        artifact_version_id=None,
        excerpt=None,
        outgoing_links=(),
        failure=FailureDetail(stage=FailureStage.EXTRACTION, message="no text content found"),
    )
    assert empty.fetch_status is FetchStatus.FETCHED and empty.content_digest
    with pytest.raises(ValidationError, match="must state its failure"):
        changed(empty, failure=None)


def test_fetched_result_needs_response_metadata_and_digest() -> None:
    fetched = example_run_result().acquisitions[0]
    for field in ("final_url", "response", "content_digest"):
        with pytest.raises(ValidationError, match="needs final_url, response and content_digest"):
            changed(fetched, **{field: None})


def test_only_the_seed_lacks_a_discovery_parent() -> None:
    with pytest.raises(ValidationError, match="discovery parent"):
        failed_result(discovery_method=DiscoveryMethod.HYPERLINK)
    with pytest.raises(ValidationError, match="discovery parent"):
        failed_result(discovery_parent_url="https://town-a.example/news/feed.xml")


@pytest.mark.parametrize("status", ["ok", "verified", "authentic", ""])
def test_unknown_fetch_states_are_rejected(status: str) -> None:
    with pytest.raises(ValidationError, match="fetch_status"):
        failed_result(fetch_status=status)


# --- artifacts and spans ------------------------------------------------------------


def test_artifact_identity_is_stable_and_version_identity_follows_content() -> None:
    first = example_artifact(SEED_URL, "Synthetic text, first version.", title="t")
    again = example_artifact(SEED_URL, "Synthetic text, first version.", title="t")
    edited = example_artifact(SEED_URL, "Synthetic text, edited later.", title="t")
    elsewhere = example_artifact(
        "https://town-b.example/copy", "Synthetic text, first version.", title="t"
    )
    assert first.version_id == again.version_id
    assert edited.artifact_id == first.artifact_id and edited.version_id != first.version_id
    # Identical text at another URL is a separate observation, never merged into one artifact.
    assert elsewhere.artifact_id != first.artifact_id
    assert elsewhere.text_digest == first.text_digest


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("text", "Tampered text.", "text_digest does not match"),
        ("version_id", "av_0000", "version_id does not match"),
        ("artifact_id", "art_0000", "artifact_id does not match"),
        ("source_url", "https://town-a.example/news/other", "artifact_id does not match"),
        ("extraction", {"name": "other-extractor", "version": "9"}, "version_id does not match"),
    ],
)
def test_artifact_version_cannot_be_altered_without_changing_identity(
    field, value, message
) -> None:
    artifact = example_artifact(SEED_URL, "Synthetic text.", title="t")
    with pytest.raises(ValidationError, match=message):
        changed(artifact, **{field: value})
    with pytest.raises(ValidationError, match="frozen"):
        artifact.text = "rewritten"


def test_passages_must_lie_inside_the_text_in_order() -> None:
    artifact = example_artifact(SEED_URL, "First line.\nSecond line.", title="t")
    assert [artifact.passage_text(p) for p in artifact.passages] == ["First line.", "Second line."]
    out_of_bounds = [{"passage_id": "p0", "start": 0, "end": 999}]
    overlapping = [
        {"passage_id": "p0", "start": 0, "end": 11},
        {"passage_id": "p1", "start": 5, "end": 20},
    ]
    duplicate_ids = [
        {"passage_id": "p0", "start": 0, "end": 5},
        {"passage_id": "p0", "start": 6, "end": 9},
    ]
    for passages in (out_of_bounds, overlapping):
        with pytest.raises(ValidationError, match="ordered, non-overlapping"):
            changed(artifact, passages=passages)
    with pytest.raises(ValidationError, match="unique"):
        changed(artifact, passages=duplicate_ids)


def test_spans_quote_the_text_and_count_code_points() -> None:
    artifact = example_artifact(SEED_URL, "Café 🚰 fermé à Ville-A.", title="t")
    span = artifact.span(5, 6)
    assert span.quote == "🚰" and artifact.supports(span)
    with pytest.raises(ValueError, match="outside the artifact text"):
        artifact.span(0, 999)
    with pytest.raises(ValidationError, match="quote length"):
        EvidenceSpan(artifact_version_id=artifact.version_id, start=0, end=4, quote="Café!")
    forged = EvidenceSpan(artifact_version_id=artifact.version_id, start=0, end=4, quote="Cafe")
    assert not artifact.supports(forged)


# --- relationships ------------------------------------------------------------


@pytest.fixture
def pair() -> tuple[ArtifactVersion, ArtifactVersion]:
    run = example_run_result()
    return run.artifacts[0], run.artifacts[1]


def test_observed_and_inferred_relationships_are_distinct_types(pair) -> None:
    observed, inferred = example_run_result().relationships
    assert isinstance(observed, ObservedRelationship) and observed.basis == "observed"
    assert isinstance(inferred, InferredRelationship) and inferred.basis == "machine_inferred"
    assert "score" not in observed.model_dump()
    # The discriminator decides the type when parsing JSON.
    assert isinstance(RELATIONSHIP.validate_json(inferred.model_dump_json()), InferredRelationship)
    assert isinstance(RELATIONSHIP.validate_json(observed.model_dump_json()), ObservedRelationship)


def test_an_inference_cannot_be_recorded_as_an_observation(pair) -> None:
    seed, linked = pair
    payload = {
        "basis": "observed",
        "source_version_id": seed.version_id,
        "target_version_id": linked.version_id,
        "relationship_type": "topical_similarity",
        "supporting_spans": [seed.span(0, 10).model_dump()],
        "method": METHOD.model_dump(),
    }
    with pytest.raises(ValidationError, match="cannot be observed"):
        RELATIONSHIP.validate_python(payload)
    with pytest.raises(ValidationError):  # an observation has no score to carry
        RELATIONSHIP.validate_python(
            {**payload, "relationship_type": "explicit_hyperlink", "score": 1}
        )


def test_an_observation_cannot_be_recorded_as_an_inference(pair) -> None:
    seed, linked = pair
    with pytest.raises(ValidationError, match="must be recorded as observed"):
        InferredRelationship(
            source_version_id=seed.version_id,
            target_version_id=linked.version_id,
            relationship_type=RelationshipType.EXPLICIT_HYPERLINK,
            supporting_spans=(seed.span(0, 10),),
            method=METHOD,
            score=1.0,
            score_semantics=ScoreSemantics.UNCALIBRATED_MODEL_SCORE,
            limitations=("n/a",),
        )


def test_inferred_relationships_need_score_semantics_and_limitations(pair) -> None:
    inferred = example_run_result().relationships[1]
    for field in ("score", "score_semantics", "limitations"):
        payload = inferred.model_dump()
        del payload[field]
        with pytest.raises(ValidationError, match=field):
            RELATIONSHIP.validate_python(payload)
    with pytest.raises(ValidationError, match="limitations"):
        changed(inferred, limitations=())
    with pytest.raises(ValidationError, match=r"lie in \[0, 1\]"):
        changed(inferred, score=1.5)
    with pytest.raises(ValidationError, match=r"lie in \[-1, 1\]"):
        changed(inferred, score=1.5, score_semantics="cosine_similarity")
    with pytest.raises(ValidationError):
        changed(inferred, score=float("nan"))


@pytest.mark.parametrize(
    "invented",
    ["agrees_with", "copied_from", "coordinated_with", "originated_from", "caused", "verified"],
)
def test_no_relationship_type_expresses_agreement_coordination_or_origin(invented: str) -> None:
    assert invented not in set(RelationshipType)
    with pytest.raises(ValidationError):
        changed(example_run_result().relationships[1], relationship_type=invented)


def test_relationship_basis_must_be_known() -> None:
    payload = {**example_run_result().relationships[0].model_dump(), "basis": "human_endorsed"}
    with pytest.raises(ValidationError, match="basis"):
        RELATIONSHIP.validate_python(payload)


def test_relationship_needs_evidence_from_its_own_endpoints(pair) -> None:
    seed, linked = pair
    observed = example_run_result().relationships[0]
    with pytest.raises(ValidationError, match="supporting_spans"):
        changed(observed, supporting_spans=())
    stranger = example_artifact("https://town-c.example/x", "Unrelated synthetic text.", title="t")
    with pytest.raises(ValidationError, match="must quote the source or target"):
        changed(observed, supporting_spans=[stranger.span(0, 9).model_dump()])
    with pytest.raises(ValidationError, match="two different artifact versions"):
        changed(observed, target_version_id=seed.version_id)
    with pytest.raises(ValidationError, match="supported by the linking"):
        changed(observed, supporting_spans=[linked.span(0, 9).model_dump()])


def test_shared_text_must_quote_identical_text_in_both_versions(pair) -> None:
    seed, linked = pair
    phrase = "ap water in Town A is safe to drink."
    a, b = seed.text.index(phrase), linked.text.index(phrase)
    shared = ObservedRelationship(
        source_version_id=seed.version_id,
        target_version_id=linked.version_id,
        relationship_type=RelationshipType.SHARED_TEXT,
        supporting_spans=(seed.span(a, a + len(phrase)), linked.span(b, b + len(phrase))),
        method=METHOD,
    )
    assert shared.supporting_spans[0].quote == shared.supporting_spans[1].quote
    with pytest.raises(ValidationError, match="identical text"):
        changed(
            shared,
            supporting_spans=[seed.span(0, 9).model_dump(), linked.span(1, 10).model_dump()],
        )
    with pytest.raises(ValidationError, match="quote both versions"):
        changed(shared, supporting_spans=[seed.span(a, a + len(phrase)).model_dump()])


def test_relationship_id_is_scoped_to_versions_type_and_method() -> None:
    observed, inferred = example_run_result().relationships
    assert observed.relationship_id == example_run_result().relationships[0].relationship_id
    assert observed.relationship_id != inferred.relationship_id
    newer = changed(inferred, method={"name": "example-lexical-baseline", "version": "1"})
    assert newer.relationship_id != inferred.relationship_id


# --- run results ------------------------------------------------------------


def test_run_result_round_trips_through_json() -> None:
    run = example_run_result()
    restored = InvestigationRunResult.model_validate_json(run.model_dump_json())
    assert restored == run
    assert restored.model_dump(mode="json") == run.model_dump(mode="json")
    assert InvestigationRunResult.model_json_schema()["title"] == "InvestigationRunResult"


def test_every_contract_example_round_trips() -> None:
    for model in (example_report(), example_request(), example_policy()):
        assert type(model).model_validate_json(model.model_dump_json()) == model


def test_partial_run_keeps_failures_beside_collected_evidence() -> None:
    run = example_run_result()
    statuses = [acquisition.fetch_status for acquisition in run.acquisitions]
    assert run.status is RunStatus.PARTIAL
    assert statuses.count(FetchStatus.FETCHED) == 2 and FetchStatus.HTTP_ERROR in statuses
    assert len(run.artifacts) == 2


def test_run_relationships_must_cite_text_that_is_really_in_the_run() -> None:
    run = example_run_result()
    observed = run.relationships[0].model_dump()
    span = observed["supporting_spans"][0]
    forged = {**observed, "supporting_spans": [{**span, "quote": "x" * len(span["quote"])}]}
    with pytest.raises(ValidationError, match="does not match the cited artifact text"):
        changed(run, relationships=[forged])
    with pytest.raises(ValidationError, match="missing from this run"):
        changed(run, artifacts=[run.artifacts[0].model_dump()], acquisitions=[])


def test_run_acquisitions_must_reference_artifacts_in_the_run() -> None:
    run = example_run_result()
    with pytest.raises(ValidationError, match="unknown artifact version"):
        changed(run, artifacts=[run.artifacts[0].model_dump()], relationships=[])


def test_run_always_states_a_coverage_limitation() -> None:
    with pytest.raises(ValidationError, match="coverage_limitations"):
        changed(example_run_result(), coverage_limitations=())


@pytest.mark.parametrize(
    ("status", "stop_reason"),
    [
        ("complete", "page_budget_exhausted"),
        ("blocked", "frontier_exhausted"),
        ("partial", "seed_not_permitted"),
        ("failed", "unknown_source_policy"),
        ("succeeded", "frontier_exhausted"),
        ("verified", "frontier_exhausted"),
    ],
)
def test_inconsistent_or_unknown_run_states_are_rejected(status: str, stop_reason: str) -> None:
    with pytest.raises(ValidationError):
        changed(example_run_result(), status=status, stop_reason=stop_reason)


def test_blocked_and_failed_runs_carry_no_artifacts() -> None:
    run = example_run_result()
    blocked = changed(
        run,
        status="blocked",
        stop_reason="seed_not_permitted",
        artifacts=[],
        relationships=[],
        acquisitions=[failed_result(fetch_status="blocked_by_policy").model_dump()],
    )
    assert blocked.status is RunStatus.BLOCKED and not blocked.artifacts
    with pytest.raises(ValidationError, match="has no artifacts"):
        changed(run, status="failed", stop_reason="seed_unavailable")
    with pytest.raises(ValidationError, match="at least one artifact"):
        changed(blocked, status="partial", stop_reason=StopReason.TIME_BUDGET_EXHAUSTED)


def test_run_cannot_finish_before_it_starts() -> None:
    with pytest.raises(ValidationError, match="precedes"):
        changed(example_run_result(), finished_at=COLLECTED_AT - timedelta(seconds=1))
