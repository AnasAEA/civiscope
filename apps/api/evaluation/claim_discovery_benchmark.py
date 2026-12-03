"""Three-arm comparison: baseline links, optimized links (#172), and optimized search (#170).

Runs identical public seed articles under matched acquisition budgets and explicitly separates
search hits, acquired documents, relevant evidence passages, claim comparisons, and independent
corroboration sites.
"""

import argparse
import asyncio
import json
from time import perf_counter

from public_web_demo import acquire, analyze

from civiscope_api.acquisition.urls import origin_of, site_key_of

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

PROVIDER_COST_PER_REQUEST_USD = {
    "tavily": 0.008,  # $0.008/credit PAYG after 1,000 free monthly credits
    "brave": 0.005,  # ~$5/1,000 requests after $5/mo recurring credit
    "keyless-open": 0.0,
    "openalex": 0.0,
    "wikipedia": 0.0,
}


def summarize(capture: dict, bundle: dict, collect_seconds: float, provider: str | None) -> dict:
    run = capture
    bundle_json = json.loads(json.dumps(bundle, default=lambda item: item.model_dump(mode="json")))
    seed_url = run["request"]["seed_url"]
    seed_site = site_key_of(seed_url)
    artifacts = run["artifacts"]
    artifact_by_id = {a["version_id"]: a for a in artifacts}
    sites = sorted({site_key_of(a["source_url"]) for a in artifacts})
    search_acquired = [
        a["source_url"] for a in artifacts if a["provenance"]["discovery_method"] == "search_index"
    ]
    new_independent_search = [u for u in search_acquired if site_key_of(u) != seed_site]
    search_events = [
        ev for ev in run.get("discovery_trace", []) if ev.get("method") == "search_index"
    ]
    reqs = (bundle_json.get("evidence_requests") or {}).get("requests") or []
    claim_reqs = [r for r in reqs if r["kind"] == "claim_primary_evidence"]
    related_refs = [
        ref
        for r in claim_reqs
        for ref in r.get("references", [])
        if ref.get("role") == "related_passage"
    ]
    corroborating_sites = sorted(
        {
            site_key_of(artifact_by_id[ref["artifact_version_id"]]["source_url"])
            for ref in related_refs
            if ref.get("artifact_version_id") in artifact_by_id
            and site_key_of(artifact_by_id[ref["artifact_version_id"]]["source_url"]) != seed_site
        }
    )
    comparisons = (bundle_json.get("claim_comparisons") or {}).get("comparisons") or []
    verdict_counts = {
        "supports": sum(1 for c in comparisons if c.get("status") == "supports"),
        "contradicts": sum(1 for c in comparisons if c.get("status") == "contradicts"),
        "abstains": sum(1 for c in comparisons if c.get("status") == "abstains"),
    }
    search_reqs = run["budget"]["discovery_requests"]
    unit_cost = PROVIDER_COST_PER_REQUEST_USD.get(provider or "", 0.0)
    notes = [
        lim["detail"]
        for lim in run.get("coverage_limitations", [])
        if any(
            marker in lim["detail"]
            for marker in ("Claim-driven search", "degraded gracefully", "DNS-over-HTTPS")
        )
    ]
    return {
        "status": run["status"],
        "stop_reason": run["stop_reason"],
        "collect_seconds": round(collect_seconds, 3),
        "analysis_seconds": bundle_json.get("analysis_seconds"),
        "http_requests": run["budget"]["http_requests"],
        "search_requests": search_reqs,
        "estimated_paygo_usd": round(search_reqs * unit_cost, 4),
        "search_hits_traced": len(search_events),
        "acquired_documents": len(artifacts),
        "distinct_sites": len(sites),
        "external_origins": sorted(
            {
                origin_of(a["source_url"])
                for a in artifacts
                if site_key_of(a["source_url"]) != seed_site
            }
        ),
        "newly_acquired_independent_search_urls": new_independent_search,
        "claim_requests": len(claim_reqs),
        "relevant_evidence_passages": len(related_refs),
        "independent_corroboration_sites": corroborating_sites,
        "claim_comparisons": verdict_counts,
        "notes": notes,
    }


async def run_case(name: str, url: str, provider: str) -> dict:
    t0 = perf_counter()
    base_capture = await acquire(url, optimized=False)
    base_s = perf_counter() - t0
    base_bundle = analyze(base_capture, [])

    t1 = perf_counter()
    opt_capture = await acquire(url, optimized=True)
    opt_s = perf_counter() - t1
    opt_bundle = analyze(opt_capture, [])

    t2 = perf_counter()
    search_capture = await acquire(url, search_provider=provider, optimized=True)
    search_s = perf_counter() - t2
    search_bundle = analyze(search_capture, [])

    return {
        "case": name,
        "seed_url": url,
        "provider": provider,
        "baseline_hyperlink": summarize(base_capture, base_bundle, base_s, None),
        "optimized_hyperlink": summarize(opt_capture, opt_bundle, opt_s, None),
        "optimized_search": summarize(search_capture, search_bundle, search_s, provider),
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider",
        default="keyless-open",
        choices=("tavily", "brave", "keyless-open", "openalex", "wikipedia"),
    )
    args = parser.parse_args()
    results = []
    for name, url in DEFAULT_SEEDS:
        results.append(await run_case(name, url, args.provider))
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
