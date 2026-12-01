"""Collect public links in an isolated process and analyze the format-1 result offline."""

import argparse
import asyncio
import json
import sys
from contextlib import suppress
from dataclasses import replace
from time import monotonic, perf_counter
from uuid import NAMESPACE_URL, uuid4, uuid5

from pilot_dns import PublicDnsLookup

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.cross_domain import (
    CrossDomainSource,
    PublisherOrigin,
    source_overlap,
)
from civiscope_api.acquisition.fetch import FetchLimits
from civiscope_api.acquisition.govuk import GOVUK_INDEX
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.claim_comparison.projection import compare_requests
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    InvestigationRunResult,
    OriginRule,
    RunStatus,
)
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)
from civiscope_api.gaps import contracts as gap_contracts
from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import EvidenceRequestSet
from civiscope_api.gaps.rules import AddressedContribution, Publication, derive_requests
from civiscope_api.investigation.pipeline import investigate
from civiscope_api.investigation.retrieval import SeedAnchoredBM25
from civiscope_api.reassembly import ContributionInput, union_run
from civiscope_api.review.requests import EvidenceRequestsResponse

MAX_BUNDLE_BYTES = 8_000_000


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
) -> dict:
    seed_url = normalize_url(raw_url)
    if seed_url is None or seed_url != raw_url:
        raise ValueError("enter a canonical HTTPS URL without a query string or fragment")
    if investigation_id is not None and (
        not investigation_id
        or len(investigation_id) > 64
        or not all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in investigation_id)
    ):
        raise ValueError("investigation_id must be 1 to 64 ASCII letters, digits, '-' or '_'")
    link_source = PublicLinkSource.for_seed(seed_url)
    adapter = govuk_index_source(link_source) if index_profile else link_source
    request = AcquisitionRequest(
        run_id=f"run-{uuid4().hex}",
        investigation_id=investigation_id or f"demo-{uuid4().hex}",
        seed_url=seed_url,
        source_policy=adapter.policy.ref,
        max_depth=0 if single_page else 2,
        budget=AcquisitionBudget(
            max_page_fetches=1 if single_page else 5,
            max_discovery_requests=1 if index_profile and not single_page else 0,
            max_elapsed_seconds=22,
            max_concurrency=3,
            max_retries_per_url=0,
            max_response_bytes=1_000_000,
        ),
    )
    dns = PublicDnsLookup(monotonic() + request.budget.max_elapsed_seconds)
    run = await collect(
        request,
        sources={adapter.policy.policy_id: adapter},
        boundary=public_boundary(lookup=dns),
        fetch_limits=(
            None
            if index_profile
            else FetchLimits(max_redirects=2, request_timeout=8, read_timeout=4)
        ),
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
    current = [link_source.policy.ref]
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


def _build_bundle(
    run: InvestigationRunResult,
    run_payload: dict,
    quotes: list[tuple[str, str]],
    *,
    included_runs: tuple[InvestigationRunResult, ...] = (),
    addressed: tuple[AddressedContribution, ...] = (),
    previous_requests: EvidenceRequestSet | None = None,
    version_number: int = 1,
) -> dict:
    started = perf_counter()
    version = investigate(run, SeedAnchoredBM25())
    if version is None:
        record_id = None
    elif version_number == 1 and not addressed:
        record_id = str(
            uuid5(NAMESPACE_URL, f"civiscope-public-link-demo:{version.machine_version_id}")
        )
    else:
        record_id = str(
            uuid5(
                NAMESPACE_URL,
                f"civiscope-public-link-demo:{version.machine_version_id}:v{version_number}:{len(addressed)}",
            )
        )
    requests_set = None
    requests_output: EvidenceRequestSet | EvidenceRequestsResponse | None = None
    if version:
        if getattr(getattr(gap_contracts, "CLAIM_RULES", None), "version", None) != "4":
            raise ValueError("the demo analysis needs claim rules v4 from #135 in the source tree")
        requests_set = derive_requests(
            Publication(
                version,
                run,
                included_runs,
                addressed=addressed,
                version_record_id=record_id,
            ),
            include_claims=True,
        )
        if previous_requests is not None:
            comparison = compare_request_status(previous_requests, requests_set)
            requests_output = EvidenceRequestsResponse(
                **requests_set.model_dump(),
                comparison=comparison,
            )
        else:
            requests_output = requests_set
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    for relationship in version.relationships if version else ():
        if not all(
            artifacts[span.artifact_version_id].supports(span)
            for span in relationship.supporting_spans
        ):
            raise ValueError("analysis produced an invalid evidence span")
    comparisons = None
    if version and requests_set is not None:
        # A's bounded comparison (#140) over the claim requests above, read against the
        # published artifacts only. The reader shows it as the claim-comparison-1 sidecar.
        comparisons = compare_requests(
            requests_set.model_dump(mode="json"),
            version_record_id=record_id,
            machine_version_id=version.machine_version_id,
            artifacts={ref.version_id: artifacts[ref.version_id] for ref in version.artifacts},
        )
    by_url = {artifact.source_url: artifact for artifact in run.artifacts}
    reviewed = []
    for url, quote in quotes:
        artifact = by_url.get(url)
        if artifact is None or not quote or artifact.text.count(quote) != 1:
            raise ValueError("review quote must match exactly once in the acquired original")
        start = artifact.text.index(quote)
        reviewed.append({"source_url": url, "span": artifact.span(start, start + len(quote))})
    return {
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


def analyze(payload: dict, quotes: list[tuple[str, str]]) -> dict:
    run = validate_capture(payload)
    return _build_bundle(run, payload, quotes)


def reassemble(manifest: dict) -> dict:
    """Reassemble V1 and contributed runs using D's union_run and recompute v4 requests."""
    if not isinstance(manifest, dict):
        raise ValueError("reassemble expects a JSON object manifest")
    raw_runs = manifest.get("runs")
    if not isinstance(raw_runs, list) or not raw_runs:
        raise ValueError("reassemble requires at least one captured run")
    runs = tuple(validate_capture(item) for item in raw_runs)
    base = runs[0].request
    for run in runs[1:]:
        if run.request.investigation_id != base.investigation_id:
            raise ValueError("all reassembled runs must belong to the same investigation")
    raw_addressed = manifest.get("addressed") or []
    if not isinstance(raw_addressed, list):
        raise ValueError("addressed must be a list")
    addressed = tuple(
        AddressedContribution(
            request_id=str(item["request_id"]),
            submitted_url=str(item["submitted_url"]),
        )
        for item in raw_addressed
    )
    previous_raw = manifest.get("previous_evidence_requests")
    previous_requests = (
        EvidenceRequestSet.model_validate(previous_raw) if previous_raw is not None else None
    )
    version_number = int(manifest.get("version_number", len(runs)))
    if version_number < 2:
        raise ValueError("reassembled version_number must be at least 2")
    inputs = tuple(
        ContributionInput(
            contribution_id=f"demo-contribution-{index}",
            job_id=run.run_id,
            outcome="succeeded" if run.status is RunStatus.COMPLETE else run.status.value,
            run=run,
        )
        for index, run in enumerate(runs, start=1)
    )
    reassemble_request = base.model_copy(update={"run_id": f"run-{uuid4().hex}"})
    union = union_run(reassemble_request, inputs)
    union_payload = stored_payload(in_format(union, RunResultFormat.COMPATIBLE))
    return _build_bundle(
        union,
        union_payload,
        [],
        included_runs=runs,
        addressed=addressed,
        previous_requests=previous_requests,
        version_number=version_number,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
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
            data = sys.stdin.buffer.read(MAX_BUNDLE_BYTES + 1)
            if len(data) > MAX_BUNDLE_BYTES:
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
