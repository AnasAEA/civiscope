import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from acq_support import page, request

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.web_search import (
    BraveSearchProvider,
    OpenAlexSearchProvider,
    PublicSearchSource,
    TavilySearchProvider,
    WikipediaSearchProvider,
    generate_claim_queries,
    source_priority_tier,
)
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    FetchStatus,
    FrontierDecision,
    MethodRef,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
)
from civiscope_api.contracts.common import sha256_digest, text_digest
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload

SEED = "https://bulletin.civiscope-demo.org/articles/climate-2024"
OFFICIAL = "https://www.noaa.gov/news-release/global-climate-2024-temperature"
SCHOLAR = "https://arxiv.org/abs/2501.01234"
SOCIAL = "https://x.com/user/status/123456"
PRIVATE = "https://192.168.1.50/internal/report"
TOKEN_URL = "https://www.noaa.gov/news-release/global-climate-2024?token=secret"


def _artifact(title: str, text: str) -> ArtifactVersion:
    method = MethodRef(name="html-test", version="1")
    aid = artifact_id_for(SEED)
    digest = text_digest(text)
    return ArtifactVersion(
        artifact_id=aid,
        version_id=artifact_version_id_for(aid, digest, method),
        source_url=SEED,
        provenance=ProvenanceRef(
            run_id="run-1",
            requested_url=SEED,
            collected_at=datetime(2026, 12, 1, tzinfo=UTC),
            connector=ConnectorKind.PUBLIC,
            source_policy=SourcePolicyRef(policy_id="public-link-demo", version="2-search"),
            discovery_method=DiscoveryMethod.SEED,
        ),
        title=title,
        text=text,
        passages=(Passage(passage_id="p0000", start=0, end=len(text)),),
        extraction=method,
        content_digest=sha256_digest(text.encode()),
        text_digest=digest,
    )


def test_claim_queries_preserve_quantities_units_and_years():
    seed = _artifact(
        "NASA confirms DART impact changed asteroid motion",
        "NASA confirmed the DART spacecraft altered Dimorphos orbital period by 32 minutes "
        "around Didymos in October 2022, exceeding the 73 seconds benchmark.",
    )
    queries = generate_claim_queries(seed, max_queries=2)
    assert queries
    joined = " ".join(queries).lower()
    assert "dart" in joined
    assert "32" in joined or "minutes" in joined
    assert all(len(q) <= 100 for q in queries)


def test_source_priority_ranks_primary_and_independent_ahead_of_same_origin_and_social():
    seed_origin = "https://bulletin.civiscope-demo.org"
    assert source_priority_tier(OFFICIAL, seed_origin=seed_origin) == 0
    assert source_priority_tier(SCHOLAR, seed_origin=seed_origin) == 0
    assert (
        source_priority_tier(
            "https://independent.example.org/reports/climate-2024", seed_origin=seed_origin
        )
        == 1
    )
    assert (
        source_priority_tier(
            "https://independent.example.org/story/climate-2024", seed_origin=seed_origin
        )
        == 2
    )
    assert (
        source_priority_tier(
            "https://bulletin.civiscope-demo.org/articles/other", seed_origin=seed_origin
        )
        == 3
    )
    assert source_priority_tier(SOCIAL, seed_origin=seed_origin) == 4


def test_brave_claim_search_discovers_unlinked_primary_source_without_leaking_key(monkeypatch):
    seen_calls: list[tuple[str, str, dict | None]] = []
    secret_key = "test-brave-secret-token"
    brave_payload = json.dumps(
        {
            "web": {
                "results": [
                    {
                        "url": PRIVATE,
                        "title": "Internal 2024 global temperature climate report",
                        "description": "Private host must never be admitted or fetched.",
                    },
                    {
                        "url": TOKEN_URL,
                        "title": "Tokenized 2024 global temperature report",
                        "description": "Query string URL must be skipped.",
                    },
                    {
                        "url": SOCIAL,
                        "title": "Social post on 2024 global temperature 1.55 C",
                        "description": "Deprioritized social discussion.",
                    },
                    {
                        "url": OFFICIAL,
                        "title": "NOAA 2024 global temperature anomaly 1.55 C report",
                        "description": "Official NOAA 2024 global temperature dataset report.",
                    },
                ]
            }
        }
    ).encode()
    routes = {
        SEED: page(
            "Global temperature record 2024",
            "<p>Global average temperature in 2024 reached 1.55 °C above pre-industrial levels, "
            "though not all climate datasets exceeded 1.5 °C.</p>",
        ),
        OFFICIAL: page(
            "NOAA 2024 global temperature report",
            "<p>NOAA confirmed 2024 was the warmest year in its 175-year global record.</p>",
        ),
    }

    async def get(
        fetcher,
        url,
        *,
        internal_path=None,
        method="GET",
        extra_headers=None,
        json_body=None,
        **_,
    ):
        assert fetcher._permitted(url, internal_path)
        seen_calls.append((method, url, extra_headers))
        if url.startswith("https://api.search.brave.com/"):
            assert extra_headers == {"X-Subscription-Token": secret_key}
            return FetchOutcome(
                FetchStatus.FETCHED,
                url,
                final_url=url,
                http_status=200,
                content_type="application/json",
                body=brave_payload,
                requests_made=1,
                bytes_received=len(brave_payload),
            )
        # Provider credentials must NEVER be sent to publisher or robots requests.
        assert extra_headers is None
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = routes[url].encode()
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    adapter = PublicSearchSource.for_seed_with_search(
        SEED, (BraveSearchProvider(api_key=secret_key),), max_queries=1
    )
    run = asyncio.run(
        collect(
            request(
                SEED,
                adapter.policy,
                max_page_fetches=2,
                max_depth=1,
                max_discovery_requests=1,
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    # Seed has ZERO outgoing links, yet NOAA was discovered and acquired via claim search.
    assert [a.source_url for a in run.artifacts] == [SEED, OFFICIAL]
    assert run.acquisitions[1].discovery_method is DiscoveryMethod.SEARCH_INDEX
    assert (
        run.acquisitions[1].discovery_parent_url == "https://api.search.brave.com/res/v1/web/search"
    )
    assert run.budget.discovery_requests == 1
    assert secret_key not in json.dumps(stored_payload(in_format(run, RunResultFormat.COMPATIBLE)))

    # Search trace distinguishes hits from acquired evidence and records skipped unsafe URLs.
    decisions = {ev.url: ev.decision for ev in run.discovery_trace}
    assert decisions[OFFICIAL] is FrontierDecision.ENQUEUED
    assert decisions[PRIVATE] is FrontierDecision.SKIPPED_OUT_OF_POLICY
    assert all(url != PRIVATE for _, url, _ in seen_calls)

    # validate_capture accepts policy version 2-search.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    from public_web_demo import validate_capture

    capture = stored_payload(in_format(run, RunResultFormat.COMPATIBLE))
    assert validate_capture(capture).run_id == run.run_id


def test_tavily_and_keyless_providers_enforce_post_flags_and_bounds(monkeypatch):
    seen_bodies: list[dict] = []
    tavily_resp = json.dumps(
        {
            "results": [
                {
                    "url": OFFICIAL,
                    "title": "NOAA 2024 global temperature report",
                    "content": "Global temperature 2024 record 1.55 C.",
                }
            ]
        }
    ).encode()
    openalex_resp = json.dumps(
        {
            "results": [
                {
                    "title": "Global temperature 2024 analysis",
                    "open_access": {"oa_url": SCHOLAR},
                    "primary_location": {"landing_page_url": SCHOLAR},
                }
            ]
        }
    ).encode()
    wiki_resp = json.dumps(
        {
            "query": {
                "search": [
                    {
                        "title": "Global surface temperature",
                        "snippet": "2024 global temperature record 1.55 C",
                    }
                ]
            }
        }
    ).encode()
    routes = {
        SEED: page(
            "Global temperature 2024",
            "<p>Global average temperature in 2024 reached 1.55 °C above baseline.</p>",
        ),
        OFFICIAL: page("NOAA 2024", "<p>NOAA 2024 global temperature dataset.</p>"),
        SCHOLAR: page("ArXiv 2024", "<p>Peer-reviewed 2024 temperature dataset.</p>"),
        "https://en.wikipedia.org/wiki/Global_surface_temperature": page(
            "Global surface temperature", "<p>Global surface temperature record 2024.</p>"
        ),
    }

    async def get(
        fetcher,
        url,
        *,
        internal_path=None,
        method="GET",
        extra_headers=None,
        json_body=None,
        **_,
    ):
        assert fetcher._permitted(url, internal_path)
        if url == "https://api.tavily.com/search":
            assert method == "POST"
            assert extra_headers == {"Authorization": "Bearer tvly-test-key"}
            assert json_body["include_raw_content"] is False
            assert json_body["include_answer"] is False
            seen_bodies.append(json_body)
            return FetchOutcome(
                FetchStatus.FETCHED,
                url,
                final_url=url,
                http_status=200,
                content_type="application/json",
                body=tavily_resp,
                requests_made=1,
                bytes_received=len(tavily_resp),
            )
        if url.startswith("https://api.openalex.org/works"):
            return FetchOutcome(
                FetchStatus.FETCHED,
                url,
                final_url=url,
                http_status=200,
                content_type="application/json",
                body=openalex_resp,
                requests_made=1,
                bytes_received=len(openalex_resp),
            )
        if url.startswith("https://en.wikipedia.org/w/api.php"):
            return FetchOutcome(
                FetchStatus.FETCHED,
                url,
                final_url=url,
                http_status=200,
                content_type="application/json",
                body=wiki_resp,
                requests_made=1,
                bytes_received=len(wiki_resp),
            )
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = routes[url].encode()
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    adapter = PublicSearchSource.for_seed_with_search(
        SEED,
        (
            TavilySearchProvider(api_key="tvly-test-key"),
            OpenAlexSearchProvider(),
            WikipediaSearchProvider(),
        ),
        max_queries=1,
    )
    run = asyncio.run(
        collect(
            request(
                SEED,
                adapter.policy,
                max_page_fetches=4,
                max_depth=1,
                max_discovery_requests=3,
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert len(seen_bodies) == 1
    assert run.budget.discovery_requests == 3
    acquired_urls = {a.source_url for a in run.artifacts}
    assert {SEED, OFFICIAL, SCHOLAR} <= acquired_urls
