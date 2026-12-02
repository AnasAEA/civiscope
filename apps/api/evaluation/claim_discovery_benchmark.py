"""Compare hyperlink-only vs claim-driven search acquisition on identical public seed URLs."""

import argparse
import asyncio
import json
from time import perf_counter

from public_web_demo import acquire, analyze

from civiscope_api.acquisition.urls import origin_of

DEFAULT_SEEDS = (
    (
        "met-office-2024",
        "https://www.metoffice.gov.uk/about-us/news-and-media/media-centre/"
        "weather-and-climate-news/2025/2024-record-breaking-watershed-year-for-global-climate",
    ),
    (
        "nasa-dart",
        "https://www.nasa.gov/news-release/"
        "nasa-confirms-dart-mission-impact-changed-asteroids-motion-in-space/",
    ),
    (
        "wmo-2024",
        "https://public.wmo.int/media/news/"
        "wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level",
    ),
)


def summarize(capture: dict, bundle: dict, collect_seconds: float) -> dict:
    run = capture
    bundle_json = json.loads(json.dumps(bundle, default=lambda item: item.model_dump(mode="json")))
    seed_url = run["request"]["seed_url"]
    seed_origin = origin_of(seed_url)
    artifacts = run["artifacts"]
    origins = sorted({origin_of(a["source_url"]) for a in artifacts})
    unlinked = [
        a["source_url"] for a in artifacts if a["provenance"]["discovery_method"] == "search_index"
    ]
    search_events = [
        ev for ev in run.get("discovery_trace", []) if ev.get("method") == "search_index"
    ]
    search_limitations = [
        lim["detail"]
        for lim in run.get("coverage_limitations", [])
        if "Claim-driven search" in lim["detail"] or "DNS-over-HTTPS" in lim["detail"]
    ]
    reqs = (bundle_json.get("evidence_requests") or {}).get("requests") or []
    claim_reqs = [r for r in reqs if r["kind"] == "claim_primary_evidence"]
    related_refs = sum(
        1
        for r in claim_reqs
        for ref in r.get("references", [])
        if ref.get("role") == "related_passage"
    )
    return {
        "status": run["status"],
        "stop_reason": run["stop_reason"],
        "policy": run["request"]["source_policy"],
        "collect_seconds": round(collect_seconds, 3),
        "analysis_seconds": bundle.get("analysis_seconds"),
        "http_requests": run["budget"]["http_requests"],
        "discovery_requests": run["budget"]["discovery_requests"],
        "artifacts": len(artifacts),
        "distinct_origins": len(origins),
        "external_origins": [o for o in origins if o != seed_origin],
        "search_hits_traced": len(search_events),
        "search_acquired_urls": unlinked,
        "claim_requests": len(claim_reqs),
        "claim_related_passages": related_refs,
        "notes": search_limitations,
    }


async def run_case(name: str, url: str, provider: str) -> dict:
    t0 = perf_counter()
    link_capture = await acquire(url)
    link_collect_s = perf_counter() - t0
    link_bundle = analyze(link_capture, [])

    t1 = perf_counter()
    search_capture = await acquire(url, search_provider=provider)
    search_collect_s = perf_counter() - t1
    search_bundle = analyze(search_capture, [])

    return {
        "case": name,
        "seed_url": url,
        "provider": provider,
        "hyperlink_only": summarize(link_capture, link_bundle, link_collect_s),
        "search_enhanced": summarize(search_capture, search_bundle, search_collect_s),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider",
        default="keyless-open",
        choices=("keyless-open", "openalex", "wikipedia", "brave", "tavily"),
    )
    args = parser.parse_args()
    results = []
    for name, url in DEFAULT_SEEDS:
        results.append(await run_case(name, url, args.provider))
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
