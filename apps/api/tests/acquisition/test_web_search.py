import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from acq_support import page, request
from pydantic import SecretStr

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.question_focus import QueryFocus
from civiscope_api.acquisition.web_search import (
    BraveSearchProvider,
    OpenAlexSearchProvider,
    ProviderQuota,
    PublicSearchSource,
    TavilySearchProvider,
    WikipediaSearchProvider,
    build_search_providers,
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
        SEED, (BraveSearchProvider(api_key=SecretStr(secret_key)),), max_queries=1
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
            TavilySearchProvider(api_key=SecretStr("tvly-test-key")),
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


@pytest.mark.parametrize("focused", (False, True))
def test_reserved_search_capacity_prevents_hyperlinks_from_starving_search(monkeypatch, focused):
    link1 = "https://bulletin.civiscope-demo.org/articles/related-1"
    link2 = "https://bulletin.civiscope-demo.org/articles/related-2"
    link3 = "https://bulletin.civiscope-demo.org/articles/related-3"
    link4 = "https://editorial.civiscope-demo.org/articles/related-4"
    if focused:
        link1 = "https://updates.civiscope-demo.org/articles/related-1"
        link2 = "https://analysis.civiscope-demo.org/articles/related-2"
        link3 = "https://archive.civiscope-demo.org/articles/related-3"
    fourth_link = f'<a href="{link4}">2024 global temperature update four</a>' if focused else ""
    tavily_resp = json.dumps(
        {
            "results": [
                {
                    "url": OFFICIAL,
                    "title": "NOAA 2024 global temperature anomaly 1.55 C",
                    "content": "Official NOAA 2024 dataset. Ranking-only marker.",
                }
            ]
        }
    ).encode()
    routes = {
        SEED: page(
            "Global temperature 2024",
            f"<p>Global temperature in 2024 reached 1.55 °C above pre-industrial levels. "
            f'<a href="{link1}">2024 global temperature update one</a> '
            f'<a href="{link2}">2024 global temperature update two</a> '
            f'<a href="{link3}">2024 global temperature update three</a>. {fourth_link}</p>',
        ),
        link1: page("Update 1", "<p>Global temperature 2024 follow-up one.</p>"),
        link2: page("Update 2", "<p>Global temperature 2024 follow-up two.</p>"),
        link3: page("Update 3", "<p>Global temperature 2024 follow-up three.</p>"),
        link4: page("Update 4", "<p>Global temperature 2024 follow-up four.</p>"),
        OFFICIAL: page("NOAA 2024", "<p>NOAA measured 2024 global temperature anomaly.</p>"),
    }

    async def get(fetcher, url, *, internal_path=None, **_):
        if url == "https://api.tavily.com/search":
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
        (TavilySearchProvider(api_key=SecretStr("tvly-reserved-test")),),
        max_queries=1,
        reserved_search_pages=1,
        question_focus=QueryFocus.from_question("How much did global temperature rise in 2024?")
        if focused
        else None,
    )
    run = asyncio.run(
        collect(
            request(
                SEED,
                adapter.policy,
                max_page_fetches=3,
                max_depth=1,
                max_discovery_requests=1,
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    acquired = {a.source_url for a in run.artifacts}
    assert all(not e.hint for e in run.discovery_trace if e.method is DiscoveryMethod.SEARCH_INDEX)
    assert "Ranking-only marker" not in run.model_dump_json()
    # Even with 3 seed hyperlinks and max_page_fetches=3, reserved search slot acquires NOAA.
    assert OFFICIAL in acquired
    assert len(acquired) == 3


def test_quota_exhaustion_and_search_errors_fall_back_to_hyperlinks(monkeypatch, tmp_path):
    linked = "https://independent.civiscope-demo.org/reports/climate-2024"
    routes = {
        SEED: page(
            "Global temperature 2024",
            f"<p>Global temperature in 2024 reached 1.55 °C. "
            f'<a href="{linked}">Independent 2024 climate report</a>.</p>',
        ),
        linked: page("Independent report", "<p>Independent 2024 climate dataset confirmation.</p>"),
    }

    async def get_429(fetcher, url, *, internal_path=None, **_):
        if url == "https://api.tavily.com/search":
            return FetchOutcome(
                FetchStatus.HTTP_ERROR,
                url,
                http_status=429,
                message="HTTP 429 rate limited",
                requests_made=1,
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

    monkeypatch.setattr(Fetcher, "get", get_429)
    ledger = tmp_path / "quota.json"
    quota = ProviderQuota(
        max_per_investigation=1, max_global_daily=1, max_global_total=1, ledger_path=ledger
    )
    adapter1 = PublicSearchSource.for_seed_with_search(
        SEED,
        (TavilySearchProvider(api_key=SecretStr("tvly-secret-1")),),
        max_queries=2,
        quota=quota,
    )
    run1 = asyncio.run(
        collect(
            request(
                SEED, adapter1.policy, max_page_fetches=3, max_depth=1, max_discovery_requests=2
            ),
            sources={adapter1.policy.policy_id: adapter1},
            boundary=public_boundary(),
        )
    )
    # Tavily 429 still fell back cleanly to fetching the linked independent report.
    assert {a.source_url for a in run1.artifacts} == {SEED, linked}
    assert run1.budget.discovery_requests == 1

    # Second investigation hits the global lifetime quota=1 and skips Tavily completely.
    adapter2 = PublicSearchSource.for_seed_with_search(
        SEED,
        (TavilySearchProvider(api_key=SecretStr("tvly-secret-1")),),
        max_queries=2,
        quota=quota,
    )
    run2 = asyncio.run(
        collect(
            request(
                SEED, adapter2.policy, max_page_fetches=3, max_depth=1, max_discovery_requests=2
            ),
            sources={adapter2.policy.policy_id: adapter2},
            boundary=public_boundary(),
        )
    )
    assert {a.source_url for a in run2.artifacts} == {SEED, linked}
    assert run2.budget.discovery_requests == 0
    assert any("degraded gracefully" in lim.detail for lim in run2.coverage_limitations)


def test_secret_file_loading_masking_and_query_pii_scrubbing(monkeypatch, tmp_path):
    secret = "tvly-super-secret-value-99999"
    key_file = tmp_path / "tavily.key"
    key_file.write_text(secret + "\n", encoding="utf-8")
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY_FILE", str(key_file))
    (provider,) = build_search_providers("tavily")
    assert isinstance(provider, TavilySearchProvider)
    assert secret not in repr(provider)
    assert secret not in str(provider)
    assert provider.api_key.get_secret_value() == secret

    email = "alice" + "@" + "example.test"
    noisy = _artifact(
        "Climate report 2024",
        f"Contact {email} or bearer tvly-leak1234567890 with id "
        "123e4567-e89b-12d3-a456-426614174000 about 1.55 °C global anomaly in 2024.",
    )
    queries = generate_claim_queries(noisy, max_queries=2)
    joined = " ".join(queries)
    assert email not in joined
    assert "tvly-leak1234567890" not in joined
    assert "123e4567-e89b-12d3-a456-426614174000" not in joined
    assert "2024" in joined


def test_bilingual_legal_regulatory_queries_keep_issuers_provisions_and_accents():
    french_legal = _artifact(
        "FOOTBALL – COUPE D’AFRIQUE DES NATIONS (CAN) 2025 LE TRIBUNAL ARBITRAL DU SPORT (TAS) "
        "ADMET L’APPEL DE LA FÉDÉRATION SÉNÉGALAISE DE FOOTBALL (FSF)",
        "Rédaction 24 novembre 2026 - 16:15 0\n\n"
        "Par conséquent, le résultat acquis à l’issue de la finale de la CAN 2025 est confirmé "
        "(1-0 pour le Sénégal).\n\n"
        "La FRMF a estimé qu’en quittant le terrain momentanément, l’équipe du Sénégal avait "
        "violé les articles 82 et 84 des Règlements de la CAN, ce qui aurait dû conduire "
        "l’arbitre à arrêter le match de manière anticipée.",
    )
    queries = generate_claim_queries(french_legal, max_queries=2)
    assert len(queries) == 2
    assert "cons" not in queries[0].split() and "cons" not in queries[1].split()
    assert "estim" not in queries[0].split() and "estim" not in queries[1].split()
    assert "16:15" not in " ".join(queries)
    assert {"FRMF", "articles", "Règlements", "82", "84"} <= set(queries[0].split())
    assert {"TAS", "TRIBUNAL", "ARBITRAL", "APPEL"} <= set(queries[1].split())
