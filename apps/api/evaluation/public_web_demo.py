"""Collect public links in an isolated process and analyze the format-1 result offline."""

import argparse
import asyncio
import json
import socket
import sys
from contextlib import suppress
from dataclasses import replace
from time import monotonic, perf_counter
from uuid import uuid4

from pilot_dns import PublicDnsLookup

from civiscope_api.acquisition.collector import AcquisitionOptions, collect
from civiscope_api.acquisition.cross_domain import (
    CrossDomainSource,
    PublisherOrigin,
    source_overlap,
)
from civiscope_api.acquisition.fetch import FetchLimits
from civiscope_api.acquisition.govuk import GOVUK_INDEX
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.question_focus import QueryFocus
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.acquisition.web_search import (
    MAX_CLAIM_QUERIES,
    SEARCH_POLICY_VERSION,
    LocalProviderQuota,
    PublicSearchSource,
    SearchCredentialsUnavailable,
    build_search_providers,
)
from civiscope_api.claim_comparison.projection import compare_requests
from civiscope_api.claim_comparison.semantic import comparator_from_env, semantic_profile
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    InvestigationRunResult,
    MachineInvestigationVersion,
    OriginRule,
)
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)
from civiscope_api.gaps.demo_reassembly import (
    AssembledPublication,
    DemoContribution,
    publish_initial_version,
    reassemble_version,
)
from civiscope_api.gaps.question_requests import project_question_requests
from civiscope_api.gaps.rules import AddressedContribution
from civiscope_api.investigation.question_findings import (
    QuestionContext,
    QuestionFindings,
    QuestionPassage,
)
from civiscope_api.investigation.question_retrieval import (
    STAGES,
    implementation,
    retrieve_question_evidence,
)
from civiscope_api.review.requests import EvidenceRequestsResponse

MAX_BUNDLE_BYTES = 8_000_000
# When the command started, so the semantic deadline covers reading the input and publishing too.
_COMMAND_STARTED: float | None = None


def govuk_index_source(link_source: PublicLinkSource) -> CrossDomainSource:
    (operator,) = link_source.policy.allowed_origins
    if operator.host == "www.gov.uk":
        raise ValueError("use a non-GOV.UK public article for this comparison")
    government = OriginRule(scheme="https", host="www.gov.uk", path_prefixes=("/government/news",))
    index_origin = OriginRule(
        scheme="https", host="www.gov.uk", path_prefixes=("/api/search.json",)
    )
    policy = link_source.policy.model_copy(
        update={
            "version": f"{link_source.policy.version}-govuk-index",
            "allowed_origins": (operator, government, index_origin),
        }
    )
    return CrossDomainSource(
        policy,
        (PublisherOrigin(operator.host, operator), PublisherOrigin("GOV.UK", government)),
        (replace(GOVUK_INDEX, max_results=10),),
        max_rounds=1,
        max_document_redirects=2,
    )


async def acquire(
    raw_url: str,
    index_profile: str | None = None,
    *,
    investigation_id: str | None = None,
    single_page: bool = False,
    search_provider: str | None = None,
    search_allowance: int | None = None,
    optimized: bool = False,
    question_focus: QueryFocus | None = None,
) -> dict:
    seed_url = normalize_url(raw_url)
    if seed_url is None or seed_url != raw_url:
        raise ValueError("enter a canonical HTTPS URL without a query string or fragment")
    if index_profile and search_provider:
        raise ValueError("choose either --index-profile or --search-provider, not both")
    if search_allowance is not None and search_allowance < 0:
        raise ValueError("search_allowance must be non-negative")
    if investigation_id is not None and (
        not investigation_id
        or len(investigation_id) > 64
        or not all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in investigation_id)
    ):
        raise ValueError("investigation_id must be 1 to 64 ASCII letters, digits, '-' or '_'")
    link_source = PublicLinkSource.for_seed(seed_url, question_focus=question_focus)
    providers = ()
    if search_provider and not single_page and (search_allowance is None or search_allowance > 0):
        try:
            providers = build_search_providers(search_provider)
        except SearchCredentialsUnavailable:
            if search_allowance is None:
                raise
            # The gateway reservation stays debited. Collect through the ordinary link policy.
    if providers:
        allowance = (
            min(MAX_CLAIM_QUERIES, search_allowance)
            if search_allowance is not None
            else MAX_CLAIM_QUERIES
        )
        # Hard-cap the collector process to the exact allowance granted by the gateway.
        job_quota = (
            LocalProviderQuota(
                max_per_investigation=allowance,
                max_global_daily=allowance,
                max_global_total=allowance,
            )
            if search_allowance is not None
            else None
        )
        adapter = PublicSearchSource.for_seed_with_search(
            seed_url,
            providers,
            max_queries=allowance,
            quota=job_quota,
            question_focus=question_focus,
        )
        discovery_budget = (
            min(allowance, len(providers) * allowance)
            if search_allowance is not None
            else min(4, len(providers) * 2)
        )
    elif index_profile:
        adapter = govuk_index_source(link_source)
        discovery_budget = 0 if single_page else 1
    else:
        adapter = link_source
        discovery_budget = 0
    request = AcquisitionRequest(
        run_id=f"run-{uuid4().hex}",
        investigation_id=investigation_id or f"demo-{uuid4().hex}",
        seed_url=seed_url,
        source_policy=adapter.policy.ref,
        max_depth=0 if single_page else 2,
        budget=AcquisitionBudget(
            max_page_fetches=1 if single_page else 5,
            max_discovery_requests=discovery_budget,
            max_elapsed_seconds=22,
            max_concurrency=3,
            max_retries_per_url=0,
            max_response_bytes=1_000_000,
        ),
    )
    dns = PublicDnsLookup(
        monotonic() + request.budget.max_elapsed_seconds,
        reuse_session=optimized,
        cache_hosts=optimized,
    )
    options = AcquisitionOptions(robots_pacing_seconds=0.25) if optimized else None
    async with dns:
        run = await collect(
            request,
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(lookup=dns),
            fetch_limits=(
                None
                if index_profile
                else FetchLimits(max_redirects=2, request_timeout=8, read_timeout=4)
            ),
            options=options,
        )
    run = run.model_copy(
        update={
            "budget": run.budget.model_copy(
                update={"http_requests": run.budget.http_requests + dns.requests_made}
            ),
            "coverage_limitations": (
                *run.coverage_limitations,
                CoverageLimitation(
                    code=CoverageLimitationCode.BOUNDED_SCOPE,
                    detail=f"HTTP total includes {dns.requests_made} DNS-over-HTTPS request(s).",
                ),
            ),
        }
    )
    return stored_payload(in_format(run, RunResultFormat.COMPATIBLE))


def validate_capture(payload: dict) -> InvestigationRunResult:
    if stored_format(payload) is not RunResultFormat.COMPATIBLE:
        raise ValueError("the demo expects a format-1 acquisition")
    run = InvestigationRunResult.model_validate(payload)
    if run.request.source_policy.policy_id != "public-link-demo":
        raise ValueError("the demo accepts only public-link-demo acquisitions")
    # Older versions record seed-only scope wording and leave resolver HTTP out of the total.
    link_source = PublicLinkSource.for_seed(run.request.seed_url)
    current = [
        link_source.policy.ref,
        link_source.policy.ref.model_copy(update={"version": SEARCH_POLICY_VERSION}),
    ]
    with suppress(ValueError):  # GOV.UK seeds have no index arm
        current.append(govuk_index_source(link_source).policy.ref)
    if run.request.source_policy not in current or run.connector is not ConnectorKind.PUBLIC:
        raise ValueError(
            "the capture predates the current scope and request accounting; collect it again"
        )
    acquisitions = {}
    links = set()
    for acquired in run.acquisitions:
        if (
            acquired.source_policy != run.request.source_policy
            or acquired.connector != run.connector
            or not run.started_at <= acquired.collected_at <= run.finished_at
        ):
            raise ValueError("acquisition does not belong to the capture")
        if (
            acquired.discovery_method is DiscoveryMethod.SEED
            and acquired.requested_url != run.request.seed_url
        ):
            raise ValueError("seed acquisition does not match the capture")
        if acquired.artifact_version_id is not None:
            acquisitions.setdefault(acquired.artifact_version_id, []).append(acquired)
        if acquired.final_url is not None:
            links.update((acquired.final_url, link.url) for link in acquired.outgoing_links)
    for acquired in run.acquisitions:
        if (
            acquired.discovery_method is DiscoveryMethod.HYPERLINK
            and (acquired.discovery_parent_url, acquired.requested_url) not in links
        ):
            raise ValueError("hyperlink acquisition has no matching link in its captured parent")
    for artifact in run.artifacts:
        provenance = artifact.provenance
        matching = acquisitions.get(artifact.version_id, [])
        if (
            provenance.run_id != run.run_id
            or provenance.source_policy != run.request.source_policy
            or provenance.connector != run.connector
            or not all(item.final_url == artifact.source_url for item in matching)
            or not any(
                item.requested_url == provenance.requested_url
                and item.collected_at == provenance.collected_at
                and item.discovery_method == provenance.discovery_method
                and item.content_digest == artifact.content_digest
                and item.declared_published_at == artifact.declared_published_at
                for item in matching
            )
        ):
            raise ValueError(
                "artifact provenance does not match its capture and acquisition record"
            )
    return run


def _bundle_from_publication(
    publication: AssembledPublication,
    run_payload: dict,
    quotes: list[tuple[str, str]],
    started: float,
    question: QuestionContext | None = None,
    previous_requests: EvidenceRequestsResponse | None = None,
) -> dict:
    run = publication.run
    version = publication.machine_version
    record_id = publication.version_record_id
    requests_output = publication.evidence_requests
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    comparisons = None
    profile: dict = {"requested": "deterministic", "used": None}
    findings = None
    retrieval = None
    if version is not None and requests_output is not None and record_id is not None:
        # A's bounded comparison (#140) over the claim requests above, read against the
        # published artifacts only. The reader shows it as the claim-comparison-1 sidecar.
        published = {ref.version_id: artifacts[ref.version_id] for ref in version.artifacts}
        response = requests_output.model_dump(mode="json")
        origin = _COMMAND_STARTED or monotonic() - (perf_counter() - started)
        if question is not None:
            evidence = None
            fingerprint = None
            deadline = min(origin + 19, monotonic() + 14)
            try:
                models = comparator_from_env().models
                fingerprint = getattr(models, "fingerprint", None)
                evidence = retrieve_question_evidence(
                    run,
                    tuple(published.values()),
                    question.question,
                    models.encoder,
                    deadline,
                )
            except Exception:
                # Preserve offline fallback without logging private question text or model inputs.
                pass
            passages = None if evidence is None else evidence.spans
            findings = QuestionFindings(
                question_ref=question.question_ref,
                version_record_id=record_id,
                machine_version_id=version.machine_version_id,
                status="partial" if passages else "insufficient",
                reason=(
                    "retrieval_unavailable"
                    if passages is None
                    else "scope_incomplete"
                    if passages
                    else "no_direct_passage"
                ),
                passages=tuple(
                    QuestionPassage(role="context", span=span) for span in (passages or ())
                ),
            )
            requests_output = project_question_requests(
                run,
                question,
                findings,
                requests_output,
                previous_requests,
                uncovered=frozenset() if evidence is None else evidence.uncovered,
            )
            # question_findings keeps method version "1" for the deployed reader, so the
            # code that produced it is recorded here, in the published bundle itself.
            retrieval = {
                "method": implementation(fingerprint),
                "stages": STAGES,
                "model_fingerprint": fingerprint,
                "request_rules": requests_output.rules,
            }
            findings = findings.model_copy(
                update={
                    "actionable_request_ids": tuple(
                        r.request_id for r in requests_output.requests if r.gap.state == "open"
                    ),
                }
            )
        # Never raises: any problem leaves comparisons None and says why in the profile.
        comparisons, profile = semantic_profile(
            run,
            response,
            version_record_id=record_id,
            machine_version_id=version.machine_version_id,
            artifacts=published,
            started=origin,
        )
        if comparisons is None:
            comparisons = compare_requests(
                response,
                version_record_id=record_id,
                machine_version_id=version.machine_version_id,
                artifacts=published,
            )
            profile["used"] = "deterministic"
        # A comparison keeps its evidence when the question hides the request it came from.
        published_request_ids = {request.request_id for request in requests_output.requests}
        published_comparisons = []
        for comparison in comparisons.comparisons:
            request_id = comparison.claim.request_id
            if request_id is not None and request_id not in published_request_ids:
                claim = comparison.claim.model_copy(update={"request_id": None})
                comparison = comparison.model_copy(update={"claim": claim})
            published_comparisons.append(comparison)
        comparisons = comparisons.model_copy(update={"comparisons": tuple(published_comparisons)})
    by_url = {artifact.source_url: artifact for artifact in run.artifacts}
    reviewed = []
    for url, quote in quotes:
        artifact = by_url.get(url)
        if artifact is None or not quote or artifact.text.count(quote) != 1:
            raise ValueError("review quote must match exactly once in the acquired original")
        start = artifact.text.index(quote)
        reviewed.append({"source_url": url, "span": artifact.span(start, start + len(quote))})
    bundle = {
        "format": 1,
        "run_result": run_payload,
        "machine_version": version,
        "version_record_id": record_id,
        "evidence_requests": requests_output,
        "claim_comparisons": comparisons,
        "review_spans": reviewed,
        "source_overlap": [
            {"kind": item.kind, "version_ids": item.version_ids, "url": item.url}
            for item in source_overlap(run)
        ],
        "analysis_seconds": round(perf_counter() - started, 4),
    }
    if profile["requested"] != "deterministic":
        # Only present when the semantic profile was asked for, so default bundles are unchanged.
        bundle["comparison_profile"] = profile
    if findings is not None:
        bundle["question_findings"] = findings
        bundle["question_retrieval"] = retrieval
    return bundle


def parse_question(payload: dict) -> QuestionContext | None:
    if "question_context" not in payload:
        return None
    try:
        return QuestionContext.model_validate(payload["question_context"])
    except ValueError:
        raise ValueError("invalid question context") from None


def analyze(payload: dict, quotes: list[tuple[str, str]]) -> dict:
    question = parse_question(payload)
    if question is not None:
        payload = payload["capture"]
    run = validate_capture(payload)
    started = perf_counter()
    publication = publish_initial_version(run)
    return _bundle_from_publication(publication, payload, quotes, started, question)


def _parse_addressed(items: object) -> tuple[AddressedContribution, ...]:
    if items is None:
        return ()
    if not isinstance(items, list):
        raise ValueError("addressed must be a list")
    return tuple(
        AddressedContribution(
            request_id=str(item["request_id"]),
            submitted_url=str(item["submitted_url"]),
        )
        for item in items
    )


def reassemble(manifest: dict) -> dict:
    """Reassemble V2+ using D's reusable demo_reassembly module."""
    if not isinstance(manifest, dict):
        raise ValueError("reassemble expects a JSON object manifest")
    started = perf_counter()
    question = parse_question(manifest)
    if "initial_run" in manifest:
        initial_run = validate_capture(manifest["initial_run"])
        raw_contributions = manifest.get("contributions")
        if not isinstance(raw_contributions, list):
            raise ValueError("contributions must be a list")
        contributions = tuple(
            DemoContribution(
                run=validate_capture(entry["run"]) if entry.get("run") is not None else None,
                addressed=_parse_addressed(entry.get("addressed")),
                outcome=entry.get("outcome"),
            )
            for entry in raw_contributions
        )
        extra_addressed = _parse_addressed(manifest.get("addressed"))
    else:
        raw_runs = manifest.get("runs")
        if not isinstance(raw_runs, list) or not raw_runs:
            raise ValueError("reassemble requires at least one captured run")
        runs = tuple(validate_capture(item) for item in raw_runs)
        if any(not run.artifacts for run in runs[1:]):
            raise ValueError("contribution yielded zero stored artifacts")
        initial_run = runs[0]
        contributions = tuple(DemoContribution(run=run) for run in runs[1:])
        extra_addressed = _parse_addressed(manifest.get("addressed"))

    previous_version_raw = manifest.get("previous_version")
    previous_version = (
        MachineInvestigationVersion.model_validate(previous_version_raw)
        if previous_version_raw is not None
        else None
    )
    previous_raw = manifest.get("previous_evidence_requests")
    previous_requests = (
        EvidenceRequestsResponse.model_validate(previous_raw) if previous_raw is not None else None
    )
    previous_record_id = manifest.get("previous_version_record_id")
    version_number = manifest.get("version_number")
    publication = reassemble_version(
        initial_run,
        contributions,
        addressed=extra_addressed,
        previous_version=previous_version,
        previous_requests=previous_requests,
        previous_version_record_id=str(previous_record_id) if previous_record_id else None,
        version_number=int(version_number) if version_number is not None else None,
    )
    union_payload = stored_payload(in_format(publication.run, RunResultFormat.COMPATIBLE))
    return _bundle_from_publication(
        publication, union_payload, [], started, question, previous_requests
    )


def _disable_network_sockets() -> None:
    """Defense-in-depth guard so offline analyze/reassemble cannot open sockets."""

    def blocked(*_args, **_kwargs):
        raise RuntimeError("network access is disabled during offline analysis")

    socket.socket = blocked  # type: ignore[assignment]
    socket.create_connection = blocked  # type: ignore[assignment]


def main() -> None:
    global _COMMAND_STARTED
    _COMMAND_STARTED = monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-input-bytes", type=int, default=MAX_BUNDLE_BYTES)
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("collect")
    live.add_argument("url")
    live.add_argument("--index-profile", choices=("govuk",))
    live.add_argument("--investigation-id")
    live.add_argument("--single-page", action="store_true")
    offline = commands.add_parser("analyze", help="read a public format-1 result from stdin")
    offline.add_argument(
        "--quote",
        action="append",
        nargs=2,
        metavar=("URL", "EXACT_TEXT"),
        help="anchor a reviewer-selected quote in an acquired original",
    )
    commands.add_parser("reassemble", help="read a V1-to-V2 reassembly manifest from stdin")
    args = parser.parse_args()
    try:
        if args.command == "collect":
            result = asyncio.run(
                acquire(
                    args.url,
                    args.index_profile,
                    investigation_id=args.investigation_id,
                    single_page=args.single_page,
                )
            )
        else:
            _disable_network_sockets()
            if not 1 <= args.max_input_bytes <= 24_000_000:
                raise ValueError("analysis input cap must be between 1 and 24,000,000 bytes")
            data = sys.stdin.buffer.read(args.max_input_bytes + 1)
            if len(data) > args.max_input_bytes:
                raise ValueError("acquisition bundle exceeds the demo input limit")
            parsed = json.loads(data)
            result = (
                analyze(parsed, args.quote or [])
                if args.command == "analyze"
                else reassemble(parsed)
            )
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, default=lambda item: item.model_dump(mode="json")))


if __name__ == "__main__":
    main()
