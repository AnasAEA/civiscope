"""Collector behaviour against a synthetic site served over real local sockets."""

import asyncio

import pytest
from acq_support import (
    SEED,
    SHARED,
    A,
    B,
    Site,
    collect_once,
    default_routes,
    page,
    policy,
    run_collector,
)
from acq_support import request as build_request
from aiohttp import web

from civiscope_api.acquisition import FeedSource, FetchLimits, collect
from civiscope_api.acquisition.extract import extract_html
from civiscope_api.acquisition.feeds import parse_feed
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.contracts import (
    ConnectorKind,
    CoverageLimitationCode,
    DiscoveryMethod,
    ExtractionStatus,
    FetchStatus,
    FrontierDecision,
    InvestigationRunResult,
    RelationshipType,
    RunStatus,
    StopReason,
)


def by_url(result: InvestigationRunResult) -> dict[str, object]:
    return {acquisition.requested_url: acquisition for acquisition in result.acquisitions}


def decisions(result: InvestigationRunResult) -> dict[str, FrontierDecision]:
    return {event.url: event.decision for event in result.discovery_trace}


def codes(result: InvestigationRunResult) -> set[CoverageLimitationCode]:
    return {limitation.code for limitation in result.coverage_limitations}


# --- the core journey -----------------------------------------------------------------------


def test_one_seed_leads_to_unseen_pages_with_content_and_provenance() -> None:
    result, site = collect_once()

    collected = {artifact.source_url: artifact for artifact in result.artifacts}
    assert set(collected) == {
        SEED,
        f"{A}/news/council-statement",  # explicit link in the seed
        f"{A}/news/water-test-results",  # feed item
        f"{B}/wire/water-notice-copy",  # feed item on a second permitted origin
        f"{A}/news/test-method",  # link found in a discovered page (depth 2)
    }
    results = collected[f"{A}/news/water-test-results"]
    assert "All tap water samples met the standard." in results.text
    assert results.title == "Water test results published for Town A"
    assert results.provenance.discovery_method is DiscoveryMethod.FEED
    assert results.provenance.connector is ConnectorKind.FIXTURE
    assert results.provenance.source_policy == policy().ref
    assert results.provenance.run_id == "run-test"
    assert results.declared_published_at.source_field == "json-ld:datePublished"
    acquisition = by_url(result)[f"{A}/news/water-test-results"]
    assert acquisition.discovery_parent_url == f"{A}/news/feed.xml"
    assert acquisition.artifact_version_id == results.version_id
    # The result is a valid contract payload and survives serialisation.
    assert InvestigationRunResult.model_validate_json(result.model_dump_json()) == result
    # Only pages the collector decided to fetch were requested.
    assert f"{A}/news/sports-day" not in site.hits
    assert result.budget.http_requests == len(site.hits)


def test_a_failure_is_reported_beside_the_evidence_and_nothing_is_fabricated() -> None:
    result, _ = collect_once()

    missing = by_url(result)[f"{A}/news/lab-results-archive"]
    assert result.status is RunStatus.PARTIAL
    assert result.stop_reason is StopReason.FRONTIER_EXHAUSTED
    assert missing.fetch_status is FetchStatus.HTTP_ERROR
    assert missing.failure.message == "HTTP 404"
    assert missing.artifact_version_id is None and missing.excerpt is None
    assert all("lab-results-archive" not in artifact.source_url for artifact in result.artifacts)
    assert CoverageLimitationCode.FETCH_FAILURES in codes(result)
    assert CoverageLimitationCode.BOUNDED_SCOPE in codes(result)


def test_boilerplate_and_scripts_are_not_part_of_the_extracted_text() -> None:
    result, _ = collect_once()
    seed = result.artifacts[0]
    assert seed.text.startswith("Water notice\nSynthetic test page.\n")
    assert "Sports" not in seed.text and "footer" not in seed.text.lower()
    assert [seed.passage_text(p) for p in seed.passages][2] == SHARED
    assert seed.language == "en"


# --- discovery --------------------------------------------------------------------------------


def test_feed_items_are_ranked_and_unrelated_ones_are_skipped_with_a_reason() -> None:
    result, site = collect_once()
    trace = {event.url: event for event in result.discovery_trace}
    assert trace[f"{A}/news/water-test-results"].method is DiscoveryMethod.FEED
    assert trace[f"{A}/news/water-test-results"].decision is FrontierDecision.ENQUEUED
    assert trace[f"{A}/news/sports-day"].decision is FrontierDecision.SKIPPED_LOW_RELEVANCE
    assert trace[f"{A}/news/sports-day"].relevance_score == 0.0
    assert CoverageLimitationCode.RELEVANCE_FILTER in codes(result)
    assert site.hits.count(f"{A}/news/feed.xml") == 1
    assert result.budget.discovery_requests == 1


def test_feed_advertised_by_the_seed_page_is_used_when_the_policy_lists_none() -> None:
    result, site = collect_once(source=policy(discovery_endpoints=()))
    assert f"{A}/news/feed.xml" in site.hits
    assert f"{A}/news/water-test-results" in {a.source_url for a in result.artifacts}


def test_an_advertised_feed_outside_the_policy_is_not_requested() -> None:
    routes = default_routes()
    routes[SEED] = page(
        "Water notice",
        "<p>Tap water notice.</p>",
        head='<link rel="alternate" type="application/atom+xml" href="http://town-b.example/feed">',
    )
    result, site = collect_once(routes, source=policy(discovery_endpoints=()))
    assert all("town-b.example" not in hit for hit in site.hits)
    assert result.budget.discovery_requests == 0


def test_unusable_feed_is_a_coverage_limitation_not_a_crash() -> None:
    routes = default_routes()
    routes[f"{A}/news/feed.xml"] = (200, {"Content-Type": "application/rss+xml"}, "<html>no</html>")
    result, _ = collect_once(routes)
    assert CoverageLimitationCode.DISCOVERY_UNAVAILABLE in codes(result)
    assert result.status is RunStatus.PARTIAL
    assert f"{A}/news/council-statement" in {a.source_url for a in result.artifacts}


def test_hyperlinks_become_observed_relationships_citing_the_anchor() -> None:
    result, _ = collect_once()
    versions = {artifact.version_id: artifact for artifact in result.artifacts}
    links = [
        r
        for r in result.relationships
        if r.relationship_type is RelationshipType.EXPLICIT_HYPERLINK
    ]
    described = {
        (
            versions[r.source_version_id].source_url,
            versions[r.target_version_id].source_url,
        ): r.supporting_spans[0].quote
        for r in links
    }
    assert described == {
        (SEED, f"{A}/news/council-statement"): "council statement",
        (f"{A}/news/council-statement", f"{A}/news/test-method"): "water test method",
    }
    assert all(r.basis == "observed" for r in links)


def test_out_of_policy_and_too_deep_links_are_recorded_but_never_requested() -> None:
    result, site = collect_once()
    outcome = decisions(result)
    assert outcome["https://outside.example/blog"] is FrontierDecision.SKIPPED_OUT_OF_POLICY
    assert outcome[f"{A}/admin/login"] is FrontierDecision.SKIPPED_OUT_OF_POLICY
    assert outcome[f"{A}/news/deep-page"] is FrontierDecision.SKIPPED_DEPTH
    assert not any(
        "outside.example" in hit or "/admin" in hit or "deep-page" in hit for hit in site.hits
    )
    seed_links = {link.url: link.in_policy for link in result.acquisitions[0].outgoing_links}
    assert seed_links["https://outside.example/blog"] is False
    assert CoverageLimitationCode.OUT_OF_POLICY_LINKS in codes(result)


def test_depth_zero_collects_only_the_seed() -> None:
    result, site = collect_once(max_depth=0)
    assert [a.source_url for a in result.artifacts] == [SEED]
    assert site.paths() == ["/robots.txt", "/news/water-notice"]
    assert result.status is RunStatus.COMPLETE


def test_robots_txt_is_honoured() -> None:
    result, site = collect_once()
    memo = by_url(result)[f"{A}/news/private/memo"]
    assert memo.fetch_status is FetchStatus.BLOCKED_BY_ROBOTS
    assert f"{A}/news/private/memo" not in site.hits
    assert result.budget.robots_requests == 2


def test_unreadable_robots_txt_keeps_the_collector_out() -> None:
    routes = default_routes()
    routes[f"{A}/robots.txt"] = (503, {}, "down")
    result, site = collect_once(routes)
    assert result.status is RunStatus.BLOCKED
    assert result.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_ROBOTS
    assert site.paths() == ["/robots.txt"]


# --- source allowlist -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "seed",
    [
        f"{A}/admin/login",
        "http://town-c.example/news/x",
        "https://town-a.example/news/water-notice",
        f"{A}:8080/news/water-notice",
        f"{A}/news/../admin/login",
        "http://127.0.0.1/news/water-notice",
    ],
)
def test_seed_outside_the_policy_is_refused_without_any_request(seed: str) -> None:
    result, site = collect_once(seed=seed)
    assert result.status is RunStatus.BLOCKED
    assert result.stop_reason is StopReason.SEED_NOT_PERMITTED
    assert result.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_POLICY
    assert not result.artifacts and site.hits == []


def test_unknown_policy_or_version_is_refused_without_any_request() -> None:
    async def scenario(source):
        site = Site()
        async with site.serve():
            result = await collect(
                build_request(SEED, source),
                sources={"synthetic-towns": FeedSource(policy())},
                boundary=site.boundary(),
            )
            return result, site

    for source in (policy(policy_id="other"), policy(version="test-2")):
        result, site = asyncio.run(scenario(source))
        assert result.status is RunStatus.BLOCKED
        assert result.stop_reason is StopReason.UNKNOWN_SOURCE_POLICY
        assert site.hits == [] and not result.acquisitions


# --- redirects --------------------------------------------------------------------------------


def redirect(location: str, status: int = 302):
    return (status, {"Location": location}, b"")


def test_permitted_redirect_is_followed_and_recorded() -> None:
    routes = default_routes()
    routes[f"{A}/news/moved"] = redirect("/news/council-statement", 301)
    result, _ = collect_once(routes, seed=f"{A}/news/moved", max_depth=0)
    acquisition = result.acquisitions[0]
    assert acquisition.requested_url == f"{A}/news/moved"
    assert acquisition.final_url == f"{A}/news/council-statement"
    assert acquisition.response.redirect_chain == (f"{A}/news/moved",)
    assert result.artifacts[0].source_url == f"{A}/news/council-statement"
    assert result.artifacts[0].provenance.requested_url == f"{A}/news/moved"


@pytest.mark.parametrize(
    "location",
    [
        "http://town-c.example/news/x",
        "/admin/login",
        "https://outside.example/",
        "ftp://x.example/",
    ],
)
def test_redirect_leaving_the_policy_is_not_followed(location: str) -> None:
    routes = default_routes()
    routes[f"{A}/news/moved"] = redirect(location)
    result, site = collect_once(routes, seed=f"{A}/news/moved")
    assert result.status is RunStatus.FAILED
    assert result.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_POLICY
    assert "redirect target" in result.acquisitions[0].failure.message
    assert site.paths() == ["/robots.txt", "/news/moved"]


def test_redirect_loops_end() -> None:
    routes = default_routes()
    routes[f"{A}/news/loop"] = redirect("/news/loop")
    result, site = collect_once(routes, seed=f"{A}/news/loop")
    assert result.acquisitions[0].fetch_status is FetchStatus.HTTP_ERROR
    assert result.acquisitions[0].failure.message == "too many redirects"
    assert site.paths().count("/news/loop") == 6


# --- duplicates and changes -----------------------------------------------------------------


def test_identical_text_at_two_urls_stays_two_observations_linked_as_shared_text() -> None:
    result, _ = collect_once()
    versions = {artifact.version_id: artifact for artifact in result.artifacts}
    shared = [
        r for r in result.relationships if r.relationship_type is RelationshipType.SHARED_TEXT
    ]
    assert len(shared) == 1
    urls = {
        versions[shared[0].source_version_id].source_url,
        versions[shared[0].target_version_id].source_url,
    }
    assert urls == {SEED, f"{B}/wire/water-notice-copy"}
    assert {span.quote for span in shared[0].supporting_spans} == {SHARED}
    assert shared[0].basis == "observed" and shared[0].limitations
    assert len({artifact.artifact_id for artifact in result.artifacts}) == len(result.artifacts)


def test_byte_identical_pages_at_two_urls_are_not_merged() -> None:
    routes = default_routes()
    routes[f"{A}/news/mirror"] = routes[f"{A}/news/council-statement"]
    routes[SEED] = page(
        "Water notice",
        "<p><a href='/news/council-statement'>council statement</a> and its "
        "<a href='/news/mirror'>mirror of the council statement</a>.</p>",
    )
    result, _ = collect_once(routes, max_depth=1, source=policy(discovery_endpoints=()))
    first, second = result.artifacts[1], result.artifacts[2]
    assert first.text_digest == second.text_digest and first.content_digest == second.content_digest
    assert first.artifact_id != second.artifact_id and first.version_id != second.version_id


def test_two_urls_redirecting_to_one_page_yield_one_artifact() -> None:
    routes = default_routes()
    routes[f"{A}/news/short"] = redirect("/news/council-statement")
    routes[SEED] = page(
        "Water notice",
        "<p><a href='/news/council-statement'>council statement</a> "
        "<a href='/news/short'>short link to the council statement</a></p>",
    )
    result, _ = collect_once(routes, max_depth=1, source=policy(discovery_endpoints=()))
    assert len(result.artifacts) == 2
    assert len({a.artifact_version_id for a in result.acquisitions[1:]}) == 1


def test_same_url_is_never_fetched_twice_in_a_run() -> None:
    result, site = collect_once()
    pages = [hit for hit in site.hits if not hit.endswith("robots.txt")]
    assert len(pages) == len(set(pages))


def test_recollecting_unchanged_content_gives_identical_identifiers() -> None:
    first, _ = collect_once()
    second, _ = collect_once()
    assert [a.version_id for a in first.artifacts] == [a.version_id for a in second.artifacts]
    assert [r.relationship_id for r in first.relationships] == [
        r.relationship_id for r in second.relationships
    ]


def test_changed_content_gives_a_new_version_of_the_same_artifact() -> None:
    before, _ = collect_once(max_depth=0)
    routes = default_routes()
    routes[SEED] = page("Water notice", "<p>Updated: boil tap water until further notice.</p>")
    after, _ = collect_once(routes, max_depth=0)
    old, new = before.artifacts[0], after.artifacts[0]
    assert old.artifact_id == new.artifact_id
    assert old.version_id != new.version_id and old.text_digest != new.text_digest
    assert "boil tap water" in new.text and "boil tap water" not in old.text


# --- extraction and dates -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("route", "fetch", "extraction"),
    [
        (
            "<html><body><script>var x = 'only code';</script></body></html>",
            FetchStatus.FETCHED,
            ExtractionStatus.EMPTY,
        ),
        ((200, {"Content-Type": "text/html"}, b""), FetchStatus.FETCHED, ExtractionStatus.FAILED),
        (
            (200, {"Content-Type": "application/pdf"}, b"%PDF-1.7"),
            FetchStatus.UNSUPPORTED_CONTENT,
            ExtractionStatus.NOT_ATTEMPTED,
        ),
        (
            (200, {}, b"no content type"),
            FetchStatus.UNSUPPORTED_CONTENT,
            ExtractionStatus.NOT_ATTEMPTED,
        ),
    ],
)
def test_unextractable_pages_are_reported_and_yield_no_artifact(route, fetch, extraction) -> None:
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = route
    result, _ = collect_once(routes)
    acquisition = by_url(result)[f"{A}/news/council-statement"]
    assert (acquisition.fetch_status, acquisition.extraction_status) == (fetch, extraction)
    assert acquisition.artifact_version_id is None and acquisition.failure is not None
    assert result.status is RunStatus.PARTIAL and len(result.artifacts) >= 1


def test_unextractable_seed_fails_the_run_without_artifacts() -> None:
    routes = default_routes()
    routes[SEED] = "<html><body></body></html>"
    result, _ = collect_once(routes)
    assert result.status is RunStatus.FAILED
    assert result.stop_reason is StopReason.SEED_UNAVAILABLE
    assert not result.artifacts
    assert CoverageLimitationCode.EXTRACTION_FAILURES in codes(result)


def test_missing_and_inexact_dates_stay_unknown() -> None:
    result, _ = collect_once()
    dated = {artifact.source_url: artifact.declared_published_at for artifact in result.artifacts}
    assert dated[f"{A}/news/council-statement"] is None
    assert dated[f"{A}/news/test-method"].raw == "2026-11-10"
    assert dated[f"{A}/news/test-method"].parsed is None  # a day is not an instant
    assert dated[SEED].parsed.isoformat() == "2026-11-12T06:00:00+00:00"
    assert all(
        a.provenance.collected_at.isoformat() == "2026-11-13T10:00:00+00:00"
        for a in result.artifacts
    )
    assert CoverageLimitationCode.MISSING_DATES in codes(result)


def test_feed_date_is_kept_as_a_declared_claim_when_the_page_has_none() -> None:
    routes = default_routes()
    routes[f"{A}/news/water-test-results"] = page("Water test results", "<p>Tap water.</p>")
    result, _ = collect_once(routes)
    declared = by_url(result)[f"{A}/news/water-test-results"].declared_published_at
    assert declared.source_field == "feed:pubdate"
    assert declared.parsed.isoformat() == "2026-11-12T08:00:00+00:00"


def test_extraction_maps_anchor_spans_exactly() -> None:
    body = (
        "<html><body><main><h1>Title</h1><p>Before <a href='/x'>the <b>bold</b> link</a> after."
        "</p><p>Second&nbsp;paragraph <a href='/img'><img src='i.png'></a></p></main></body></html>"
    )
    document = extract_html(body.encode(), base_url="http://town-a.example/news/p")
    assert document.text == "Title\nBefore the bold link after.\nSecond paragraph"
    link, image = document.links
    assert document.text[link.start : link.end] == link.anchor_text == "the bold link"
    assert link.url == "http://town-a.example/x"
    assert (image.start, image.end, image.anchor_text) == (None, None, "")
    assert [document.text[s:e] for s, e in document.passages] == document.text.split("\n")


def test_feed_parser_reads_atom_and_resolves_no_entities() -> None:
    atom = b"""<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY a "AAAAAAAAAA">
      <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY x SYSTEM "file:///etc/passwd">]>
      <feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Water &b; &x;</title>
      <link rel="self" href="/self"/><link href="/news/a?utm_source=feed#top"/>
      <updated>2026-11-12T08:00:00Z</updated><summary type="html">&lt;b&gt;Tap&lt;/b&gt;</summary>
      </entry></feed>"""
    (entry,) = parse_feed(atom, base_url="http://town-a.example/feed")
    assert entry.url == "http://town-a.example/news/a"
    assert "AAAA" not in entry.title and "root:" not in entry.title
    assert entry.summary == "Tap"
    assert entry.declared_published_at.source_field == "feed:updated"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "HTTP://Town-A.example:80/news/./a/../b?utm_source=x&id=2#frag",
            "http://town-a.example/news/b?id=2",
        ),
        ("https://town-a.example:443", "https://town-a.example/"),
        ("http://town-a.example./news/", "http://town-a.example/news/"),
        ("javascript:alert(1)", None),
        ("mailto:someone", None),
        ("http://user:pw" + "@" + "town-a.example/", None),
        ("http://town-a.example:notaport/", None),
    ],
)
def test_url_normalisation(raw: str, expected: str | None) -> None:
    assert normalize_url(raw) == expected


# --- budgets and partial results ----------------------------------------------------------------


def test_page_budget_stops_the_run_and_keeps_what_was_collected() -> None:
    result, site = collect_once(max_page_fetches=2)
    assert result.status is RunStatus.PARTIAL
    assert result.stop_reason is StopReason.PAGE_BUDGET_EXHAUSTED
    assert result.budget.page_fetch_attempts == 2 and len(result.artifacts) == 2
    pages = [path for path in site.paths() if path not in ("/robots.txt", "/news/feed.xml")]
    assert len(pages) == 2
    skipped = [e for e in result.discovery_trace if e.decision is FrontierDecision.SKIPPED_BUDGET]
    assert len(skipped) >= 3
    assert CoverageLimitationCode.BUDGET_EXHAUSTED in codes(result)


def test_discovery_budget_of_zero_disables_feed_requests() -> None:
    result, site = collect_once(max_discovery_requests=0)
    assert f"{A}/news/feed.xml" not in site.hits
    assert CoverageLimitationCode.DISCOVERY_UNAVAILABLE in codes(result)
    assert f"{A}/news/council-statement" in {a.source_url for a in result.artifacts}


def test_time_budget_stops_slow_sources_and_reports_it() -> None:
    async def slow(_: web.Request) -> web.Response:
        await asyncio.sleep(5)
        return web.Response(text="late", content_type="text/html")

    routes = default_routes()
    routes[f"{A}/news/council-statement"] = slow
    routes[f"{B}/wire/water-notice-copy"] = slow
    result, _ = collect_once(
        routes, max_elapsed_seconds=1.0, max_concurrency=1, max_retries_per_url=0
    )
    assert result.budget.elapsed_seconds < 3
    assert result.status is RunStatus.PARTIAL
    assert result.stop_reason is StopReason.TIME_BUDGET_EXHAUSTED
    assert by_url(result)[f"{A}/news/council-statement"].fetch_status is FetchStatus.TIMEOUT
    assert result.artifacts[0].source_url == SEED
    assert any(e.decision is FrontierDecision.SKIPPED_BUDGET for e in result.discovery_trace)


def test_server_errors_are_retried_a_bounded_number_of_times() -> None:
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = (503, {}, "down")

    async def scenario():
        site = Site(routes)
        async with site.serve():
            source = policy()
            result = await collect(
                build_request(SEED, source, max_retries_per_url=2),
                sources={source.policy_id: FeedSource(source)},
                boundary=site.boundary(),
                sleep=lambda _seconds: asyncio.sleep(0),
            )
            return result, site

    result, site = asyncio.run(scenario())
    failed = by_url(result)[f"{A}/news/council-statement"]
    assert failed.fetch_status is FetchStatus.HTTP_ERROR and failed.response.attempts == 3
    assert site.paths().count("/news/council-statement") == 3
    assert result.budget.retries == 2
    assert result.budget.page_fetch_attempts == len(
        [p for p in site.paths() if p not in ("/robots.txt", "/news/feed.xml")]
    )


def test_login_walls_are_reported_and_not_worked_around() -> None:
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = (401, {"WWW-Authenticate": "Basic"}, "login")
    result, site = collect_once(routes)
    blocked = by_url(result)[f"{A}/news/council-statement"]
    assert blocked.fetch_status is FetchStatus.LOGIN_REQUIRED
    assert site.paths().count("/news/council-statement") == 1
    assert all("Authorization" not in request.headers for request in site.requests)


def test_per_host_quota_is_enforced() -> None:
    result, site = collect_once(source=policy(max_requests_per_host=3))
    town_a = [hit for hit in site.hits if hit.startswith(A)]
    assert len(town_a) == 3
    assert any(a.failure and "quota" in a.failure.message for a in result.acquisitions)


def test_requests_to_one_host_are_spaced_out() -> None:
    async def scenario():
        site = Site()
        async with site.serve():
            return await run_collector(
                site,
                source=policy(min_request_interval_seconds=0.15),
                max_page_fetches=3,
                limits=FetchLimits(),
            )

    result = asyncio.run(scenario())
    # robots.txt, seed, feed and two more pages on town-a: at least four gaps of 0.15 s.
    assert result.budget.elapsed_seconds >= 0.45
