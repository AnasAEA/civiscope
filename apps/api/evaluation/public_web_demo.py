"""Collect public links in an isolated process and analyze the format-1 result offline."""

import argparse
import asyncio
import json
import sys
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
)
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)
from civiscope_api.gaps import contracts as gap_contracts
from civiscope_api.gaps.rules import Publication, derive_requests
from civiscope_api.investigation.pipeline import investigate
from civiscope_api.investigation.retrieval import SeedAnchoredBM25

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
        update={"version": "1-govuk-index", "allowed_origins": (operator, government, index_origin)}
    )
    return CrossDomainSource(
        policy,
        (PublisherOrigin(operator.host, operator), PublisherOrigin("GOV.UK", government)),
        (replace(GOVUK_INDEX, max_results=10),),
        max_rounds=1,
        max_document_redirects=2,
    )


async def acquire(raw_url: str, index_profile: str | None = None) -> dict:
    seed_url = normalize_url(raw_url)
    if seed_url is None or seed_url != raw_url:
        raise ValueError("enter a canonical HTTPS URL without a query string or fragment")
    link_source = PublicLinkSource.for_seed(seed_url)
    adapter = govuk_index_source(link_source) if index_profile else link_source
    request = AcquisitionRequest(
        run_id=f"run-{uuid4().hex}",
        investigation_id=f"demo-{uuid4().hex}",
        seed_url=seed_url,
        source_policy=adapter.policy.ref,
        max_depth=2,
        budget=AcquisitionBudget(
            max_page_fetches=5,
            max_discovery_requests=1 if index_profile else 0,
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
    if (
        run.request.source_policy.policy_id != "public-link-demo"
        or run.connector is not ConnectorKind.PUBLIC
    ):
        raise ValueError("the demo accepts only public-link-demo acquisitions")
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


def analyze(payload: dict, quotes: list[tuple[str, str]]) -> dict:
    run = validate_capture(payload)
    started = perf_counter()
    version = investigate(run, SeedAnchoredBM25())
    record_id = (
        str(uuid5(NAMESPACE_URL, f"civiscope-public-link-demo:{version.machine_version_id}"))
        if version
        else None
    )
    requests = None
    if version:
        if getattr(getattr(gap_contracts, "CLAIM_RULES", None), "version", None) != "4":
            raise ValueError("the demo analysis needs claim rules v4 from #135 in the source tree")
        requests = derive_requests(
            Publication(version, run, (), version_record_id=record_id), include_claims=True
        )
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    for relationship in version.relationships if version else ():
        if not all(
            artifacts[span.artifact_version_id].supports(span)
            for span in relationship.supporting_spans
        ):
            raise ValueError("analysis produced an invalid evidence span")
    comparisons = None
    if version and requests is not None:
        # A's bounded comparison (#140) over the claim requests above, read against the
        # published artifacts only. The reader shows it as the claim-comparison-1 sidecar.
        comparisons = compare_requests(
            requests.model_dump(mode="json"),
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
        "run_result": payload,
        "machine_version": version,
        "version_record_id": record_id,
        "evidence_requests": requests,
        "claim_comparisons": comparisons,
        "review_spans": reviewed,
        "source_overlap": [
            {"kind": item.kind, "version_ids": item.version_ids, "url": item.url}
            for item in source_overlap(run)
        ],
        "analysis_seconds": round(perf_counter() - started, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("collect")
    live.add_argument("url")
    live.add_argument("--index-profile", choices=("govuk",))
    offline = commands.add_parser("analyze", help="read a public format-1 result from stdin")
    offline.add_argument(
        "--quote",
        action="append",
        nargs=2,
        metavar=("URL", "EXACT_TEXT"),
        help="anchor a reviewer-selected quote in an acquired original",
    )
    args = parser.parse_args()
    try:
        if args.command == "collect":
            result = asyncio.run(acquire(args.url, args.index_profile))
        else:
            data = sys.stdin.buffer.read(MAX_BUNDLE_BYTES + 1)
            if len(data) > MAX_BUNDLE_BYTES:
                raise ValueError("acquisition bundle exceeds the demo input limit")
            result = analyze(json.loads(data), args.quote or [])
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, default=lambda item: item.model_dump(mode="json")))


if __name__ == "__main__":
    main()
