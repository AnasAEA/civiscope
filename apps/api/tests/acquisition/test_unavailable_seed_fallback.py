"""Tests for opt-in unavailable-seed fallback discovery and downstream comparison guards."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from acq_support import page, request

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.question_focus import QueryFocus
from civiscope_api.acquisition.sources import Candidate, DiscoveryContext
from civiscope_api.acquisition.unavailable_seed import (
    is_permitted_fallback_url,
    plan_unavailable_seed_fallback,
)
from civiscope_api.acquisition.web_search import LocalProviderQuota, PublicSearchSource
from civiscope_api.claim_comparison.projection import compare_requests
from civiscope_api.claim_comparison.semantic_article import seed_artifact
from civiscope_api.contracts import (
    DiscoveryMethod,
    FetchStatus,
    OriginRule,
    RunStatus,
    StopReason,
)
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload
from civiscope_api.gaps.demo_reassembly import publish_initial_version
from civiscope_api.reassembly import ANCHOR_MISSING_LIMITATION


class StaticFallbackProvider:
    name = "static-fallback"
    endpoint = "https://search.civiscope-fallback.test/v1"

    def __init__(self, candidates: list[Candidate]) -> None:
        self._candidates = candidates
        self.queries_seen: list[str] = []

    def origin_rule(self) -> OriginRule:
        return OriginRule(
            scheme="https",
            host="search.civiscope-fallback.test",
            path_prefixes=("/v1",),
        )

    async def search(self, context: DiscoveryContext, query: str) -> list[Candidate]:
        self.queries_seen.append(query)
        return list(self._candidates)


def _mock_fetcher(
    routes: dict[str, FetchOutcome],
    *,
    robots_blocked: set[str] = frozenset(),
):
    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path == "/robots.txt":
            if any(url.startswith(origin) for origin in robots_blocked):
                body = b"User-agent: *\nDisallow: /\n"
                return FetchOutcome(
                    FetchStatus.FETCHED,
                    url,
                    final_url=url,
                    http_status=200,
                    content_type="text/plain",
                    body=body,
                    requests_made=1,
                    bytes_received=len(body),
                )
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        return routes[url]

    return get


def _ok_html(url: str, title: str, body_html: str) -> FetchOutcome:
    raw = page(title, body_html).encode("utf-8")
    return FetchOutcome(
        FetchStatus.FETCHED,
        url,
        final_url=url,
        http_status=200,
        content_type="text/html; charset=utf-8",
        body=raw,
        requests_made=1,
        bytes_received=len(raw),
    )


def test_nyt_403_access_check_collects_alternative_reporting_without_fake_comparisons(
    monkeypatch,
):
    nyt_url = "https://www.nytimes.com/2025/11/14/world/europe/france-unemployment-rate-rises.html"
    insee_url = "https://www.insee.fr/en/statistiques/8670125"
    reuters_url = "https://www.reuters.com/world/europe/france-unemployment-rate-2025/"
    archive_url = "https://archive.is/nyt-france-unemployment-2025"
    nyt_mobile = "https://mobile.nytimes.com/2025/11/14/world/europe/france-unemployment.html"
    social_url = "https://x.com/econnews/status/12345"

    provider = StaticFallbackProvider(
        [
            Candidate(
                archive_url,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "Archive copy: France unemployment rate rises November 2025",
            ),
            Candidate(
                nyt_mobile,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "NYT Mobile: France unemployment rate rises November 2025",
            ),
            Candidate(
                social_url,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "France unemployment rate rises November 2025 thread",
            ),
            Candidate(
                insee_url,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "INSEE: France unemployment rate stood at 7.4% in November 2025 release",
            ),
            Candidate(
                reuters_url,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "France unemployment rate rises to 7.4% in Q3 2025, INSEE reports",
            ),
        ]
    )
    routes = {
        nyt_url: FetchOutcome(
            FetchStatus.ACCESS_CHECK,
            nyt_url,
            http_status=403,
            message="HTTP 403 access check instead of the document",
            requests_made=1,
        ),
        insee_url: _ok_html(
            insee_url,
            "France unemployment rate Q3 2025",
            "<p>In Q3 2025, the unemployment rate in France stood at 7.4% according to INSEE.</p>",
        ),
        reuters_url: _ok_html(
            reuters_url,
            "France unemployment rate rises to 7.4%",
            "<p>France's unemployment rate rose to 7.4% in the third quarter of 2025.</p>",
        ),
    }
    monkeypatch.setattr(Fetcher, "get", _mock_fetcher(routes))

    focus = QueryFocus.from_question(
        "What was France's unemployment rate in Q3 2025? Private: Alice Secret"
    )
    adapter = PublicSearchSource.for_seed_with_search(
        nyt_url,
        (provider,),
        max_queries=2,
        question_focus=focus,
        allow_unavailable_seed_fallback=True,
    )
    run = asyncio.run(
        collect(
            request(
                nyt_url,
                adapter.policy,
                max_page_fetches=5,
                max_depth=2,
                max_discovery_requests=2,
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
            now=lambda: datetime(2026, 12, 4, tzinfo=UTC),
        )
    )

    # 1. Original failure record is preserved and status is PARTIAL (never COMPLETE).
    assert run.status is RunStatus.PARTIAL
    assert run.acquisitions[0].discovery_method is DiscoveryMethod.SEED
    assert run.acquisitions[0].requested_url == nyt_url
    assert run.acquisitions[0].fetch_status is FetchStatus.ACCESS_CHECK
    assert run.acquisitions[0].artifact_version_id is None

    # 2. Alternative reporting collected; bypass/archive/sibling/social URLs rejected.
    fetched_urls = [a.source_url for a in run.artifacts]
    assert insee_url in fetched_urls
    assert reuters_url in fetched_urls
    assert all(u not in fetched_urls for u in (nyt_url, archive_url, nyt_mobile, social_url))
    assert all(a.provenance.discovery_method is DiscoveryMethod.SEARCH_INDEX for a in run.artifacts)
    assert seed_artifact(run) is None

    # 3. Privacy preserved and provenance limitation explicitly distinguishes alternative reporting.
    assert provider.queries_seen
    assert "Alice" not in " ".join(provider.queries_seen)
    assert "Secret" not in " ".join(provider.queries_seen)
    assert any(
        "independent alternative reporting" in lim.detail and "not bypassed" in lim.detail
        for lim in run.coverage_limitations
    )

    # 4. Downstream capture validation, unanchored publication, and ZERO comparisons against seed.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    from public_web_demo import validate_capture

    capture = stored_payload(in_format(run, RunResultFormat.COMPATIBLE))
    validated = validate_capture(capture)
    pub = publish_initial_version(validated)
    assert pub.machine_version is not None
    assert ANCHOR_MISSING_LIMITATION in pub.machine_version.analysis_limitations
    assert pub.evidence_requests is not None
    assert not any(
        req.kind.value == "claim_primary_evidence" for req in pub.evidence_requests.requests
    )
    comparisons = compare_requests(
        pub.evidence_requests.model_dump(mode="json"),
        version_record_id=pub.version_record_id or "",
        machine_version_id=pub.machine_version.machine_version_id,
        artifacts={a.version_id: a for a in validated.artifacts},
    )
    assert comparisons.comparisons == ()


def test_cnn_too_large_exceeding_1mb_recovers_via_alternative_reporting(monkeypatch):
    cnn_url = "https://www.cnn.com/2025/10/22/europe/louvre-museum-reopens-after-heist/index.html"
    alt_url = "https://www.france24.com/en/france/20251022-louvre-museum-reopens-after-heist"
    provider = StaticFallbackProvider(
        [
            Candidate(
                alt_url,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "Louvre museum reopens to visitors on October 22, 2025 after heist",
            )
        ]
    )
    routes = {
        cnn_url: FetchOutcome(
            FetchStatus.RESPONSE_TOO_LARGE,
            cnn_url,
            http_status=200,
            message="response exceeded 1000000 bytes",
            requests_made=1,
        ),
        alt_url: _ok_html(
            alt_url,
            "Louvre museum reopens",
            "<p>The Louvre museum reopened to visitors on October 22, 2025.</p>",
        ),
    }
    monkeypatch.setattr(Fetcher, "get", _mock_fetcher(routes))
    adapter = PublicSearchSource.for_seed_with_search(
        cnn_url,
        (provider,),
        max_queries=2,
        question_focus=QueryFocus.from_question("When did the Louvre museum reopen?"),
        allow_unavailable_seed_fallback=True,
    )
    run = asyncio.run(
        collect(
            request(
                cnn_url,
                adapter.policy,
                max_page_fetches=5,
                max_depth=2,
                max_discovery_requests=2,
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert run.status is RunStatus.PARTIAL
    assert run.acquisitions[0].fetch_status is FetchStatus.RESPONSE_TOO_LARGE
    assert [a.source_url for a in run.artifacts] == [alt_url]


def test_default_off_does_not_run_fallback_on_unavailable_seed(monkeypatch):
    nyt_url = "https://www.nytimes.com/2025/11/14/world/europe/france-unemployment-rate-rises.html"
    provider = StaticFallbackProvider([])
    routes = {
        nyt_url: FetchOutcome(FetchStatus.ACCESS_CHECK, nyt_url, http_status=403, requests_made=1)
    }
    monkeypatch.setattr(Fetcher, "get", _mock_fetcher(routes))
    adapter = PublicSearchSource.for_seed_with_search(nyt_url, (provider,), max_queries=2)
    run = asyncio.run(
        collect(
            request(
                nyt_url, adapter.policy, max_page_fetches=5, max_depth=2, max_discovery_requests=2
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert run.status is RunStatus.FAILED
    assert run.stop_reason is StopReason.SEED_UNAVAILABLE
    assert provider.queries_seen == []


@pytest.mark.parametrize(
    "url",
    [
        "https://www.nytimes.com/2025/11/14/99887766.html",
        "https://www.thescore.com/news/3429151",
        "https://www.example-news.civiscope-demo.org/p/a8f92c1d9e04",
        "https://www.nytimes.com/private/alice-unemployment-report.html",
        "https://www.nytimes.com/invite/secret-code/france-unemployment.html",
        "https://www.nytimes.com/token/xyz987/france-unemployment.html",
        "https://www.nytimes.com/2025/11/14/alice@example.com-report.html",
        "https://www.nytimes.com/2025/11/14/550e8400-e29b-41d4-a716-446655440000.html",
        # Non-editorial paths without any denylisted keyword must still fail closed.
        "https://docs.civiscope-demo.org/files/jean-martin-medical-invoice",
        "https://portal.civiscope-demo.org/s/confidential-client-memo-draft",
        "https://www.nytimes.com/2025/11/14/world/jean-martin.html",
        "https://www.nytimes.com/2025/11/14/world/JeanMartin_Report.html",
    ],
)
def test_opaque_and_sensitive_url_paths_fail_closed_with_zero_queries(url: str):
    plan = plan_unavailable_seed_fallback(
        url,
        "HTTP 403 access check",
        QueryFocus.from_question("What was France's unemployment rate?"),
    )
    assert not plan.eligible
    assert plan.queries == ()


def test_blocked_publishers_irrelevant_results_and_exhausted_quota(monkeypatch):
    nyt_url = "https://www.nytimes.com/2025/11/14/world/europe/france-unemployment-rate-rises.html"
    blocked_alt = "https://www.ft.com/content/france-unemployment-rate-november-2025"
    open_alt = "https://www.insee.fr/en/statistiques/8670125"
    irrelevant_url = "https://www.sportsblog.civiscope-demo.org/tennis-results-2025"

    # 1. Blocked alternative falls through to accessible publisher; irrelevant dropped.
    provider = StaticFallbackProvider(
        [
            Candidate(
                irrelevant_url,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "Tennis championship scores and schedule in Paris",
            ),
            Candidate(
                blocked_alt,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "FT: France unemployment rate rises in November 2025",
            ),
            Candidate(
                open_alt,
                DiscoveryMethod.SEARCH_INDEX,
                StaticFallbackProvider.endpoint,
                "INSEE: France unemployment rate stood at 7.4% in November 2025",
            ),
        ]
    )
    routes = {
        nyt_url: FetchOutcome(FetchStatus.ACCESS_CHECK, nyt_url, http_status=403, requests_made=1),
        open_alt: _ok_html(open_alt, "INSEE", "<p>France unemployment rate 7.4%.</p>"),
    }
    monkeypatch.setattr(
        Fetcher, "get", _mock_fetcher(routes, robots_blocked={"https://www.ft.com"})
    )
    adapter = PublicSearchSource.for_seed_with_search(
        nyt_url,
        (provider,),
        max_queries=2,
        question_focus=QueryFocus.from_question("What was France's unemployment rate?"),
        allow_unavailable_seed_fallback=True,
    )
    run = asyncio.run(
        collect(
            request(
                nyt_url, adapter.policy, max_page_fetches=5, max_depth=2, max_discovery_requests=2
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert run.status is RunStatus.PARTIAL
    assert [a.source_url for a in run.artifacts] == [open_alt]
    assert irrelevant_url not in [a.requested_url for a in run.acquisitions]

    # 2. Exhausted search quota fails closed with 0 provider calls and SEED_UNAVAILABLE.
    quota_provider = StaticFallbackProvider([])
    zero_quota = LocalProviderQuota(max_per_investigation=0, max_global_daily=0, max_global_total=0)
    adapter_q = PublicSearchSource.for_seed_with_search(
        nyt_url,
        (quota_provider,),
        max_queries=2,
        quota=zero_quota,
        question_focus=QueryFocus.from_question("What was France's unemployment rate?"),
        allow_unavailable_seed_fallback=True,
    )
    run_q = asyncio.run(
        collect(
            request(
                nyt_url, adapter_q.policy, max_page_fetches=5, max_depth=2, max_discovery_requests=2
            ),
            sources={adapter_q.policy.policy_id: adapter_q},
            boundary=public_boundary(),
        )
    )
    assert run_q.status is RunStatus.FAILED
    assert run_q.stop_reason is StopReason.SEED_UNAVAILABLE
    assert quota_provider.queries_seen == []
    assert adapter_q.fallback_reasons


def test_bypass_and_sibling_domain_guard():
    seed = "https://www.nytimes.com/2025/11/14/world/europe/france-unemployment.html"
    assert not is_permitted_fallback_url("https://www.nytimes.com/other", seed_url=seed)
    assert not is_permitted_fallback_url("https://mobile.nytimes.com/other", seed_url=seed)
    assert not is_permitted_fallback_url("https://archive.is/abc", seed_url=seed)
    assert not is_permitted_fallback_url("https://web.archive.org/web/2025/nyt", seed_url=seed)
    assert not is_permitted_fallback_url("https://12ft.io/proxy", seed_url=seed)
    assert is_permitted_fallback_url("https://www.insee.fr/fr/statistiques/8670123", seed_url=seed)
