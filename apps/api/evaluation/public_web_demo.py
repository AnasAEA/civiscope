"""Collect public links in an isolated process and analyze the format-1 result offline."""

import argparse
import asyncio
import json
import sys
from time import perf_counter
from uuid import NAMESPACE_URL, uuid4, uuid5

from pilot_dns import public_dns_lookup

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.cross_domain import source_overlap
from civiscope_api.acquisition.fetch import FetchLimits
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import AcquisitionBudget, AcquisitionRequest, InvestigationRunResult
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)
from civiscope_api.gaps.rules import Publication, derive_requests
from civiscope_api.investigation.pipeline import investigate
from civiscope_api.investigation.retrieval import SeedAnchoredBM25

MAX_BUNDLE_BYTES = 8_000_000


async def acquire(raw_url: str) -> dict:
    seed_url = normalize_url(raw_url)
    if seed_url is None or seed_url != raw_url:
        raise ValueError("enter a canonical HTTPS URL without a query string or fragment")
    adapter = PublicLinkSource.for_seed(seed_url)
    request = AcquisitionRequest(
        run_id=f"run-{uuid4().hex}",
        investigation_id=f"demo-{uuid4().hex}",
        seed_url=seed_url,
        source_policy=adapter.policy.ref,
        max_depth=2,
        budget=AcquisitionBudget(
            max_page_fetches=5,
            max_discovery_requests=0,
            max_elapsed_seconds=22,
            max_concurrency=3,
            max_retries_per_url=0,
            max_response_bytes=1_000_000,
        ),
    )
    run = await collect(
        request,
        sources={adapter.policy.policy_id: adapter},
        boundary=public_boundary(lookup=public_dns_lookup),
        fetch_limits=FetchLimits(max_redirects=2, request_timeout=8, read_timeout=4),
    )
    return stored_payload(in_format(run, RunResultFormat.COMPATIBLE))


def analyze(payload: dict, quotes: list[tuple[str, str]]) -> dict:
    if stored_format(payload) is not RunResultFormat.COMPATIBLE:
        raise ValueError("the demo expects a format-1 acquisition")
    run = InvestigationRunResult.model_validate(payload)
    if run.request.source_policy.policy_id != "public-link-demo":
        raise ValueError("the demo accepts only public-link-demo acquisitions")
    started = perf_counter()
    version = investigate(run, SeedAnchoredBM25())
    record_id = (
        str(uuid5(NAMESPACE_URL, f"civiscope-public-link-demo:{version.machine_version_id}"))
        if version
        else None
    )
    requests = (
        derive_requests(Publication(version, run, (), version_record_id=record_id))
        if version
        else None
    )
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    for relationship in version.relationships if version else ():
        if not all(
            artifacts[span.artifact_version_id].supports(span)
            for span in relationship.supporting_spans
        ):
            raise ValueError("analysis produced an invalid evidence span")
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
    commands.add_parser("collect").add_argument("url")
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
            result = asyncio.run(acquire(args.url))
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
