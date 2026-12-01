"""Regression tests for findings of the independent review of the collector (2026-11-13)."""

import asyncio
import gzip
import time

import pytest
from acq_support import SEED, A, Site, collect_once, default_routes, page, policy

from civiscope_api.acquisition import FixtureUnavailableError, fixture_boundary
from civiscope_api.acquisition.extract import extract_html, parse_declared_date
from civiscope_api.acquisition.feeds import parse_feed
from civiscope_api.contracts import (
    ExtractionStatus,
    FetchStatus,
    RelationshipType,
    RunStatus,
)


def acquisition(result, name: str):
    return next(a for a in result.acquisitions if a.requested_url.endswith(name))


def test_nested_anchors_do_not_break_extraction() -> None:
    body = (
        b"<main><p><a href='/news/1'><b><a href='/news/2'>in</a></b> out</a> "
        b"<a href='/3'>in</a></p></main>"
    )
    document = extract_html(body, base_url=f"{A}/news/p")
    assert document.text == "in out in"
    assert all(
        document.text[link.start : link.end] == link.anchor_text
        for link in document.links
        if link.start is not None
    )
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = page("Council", body.decode())
    result, _ = collect_once(routes)
    assert acquisition(result, "council-statement").extraction_status is ExtractionStatus.EXTRACTED


@pytest.mark.parametrize(
    "raw",
    ["9999-12-31T23:59:59-00:01", "0001-01-01T00:00:00+00:01", "99999-01-01T00:00:00Z",
     "2026-13-45T99:00:00Z", "Fri, 31 Dec 9999 23:59:59 -0100"],
)  # fmt: skip
def test_extreme_declared_dates_are_kept_raw_and_never_raise(raw: str) -> None:
    declared = parse_declared_date(raw, "meta:date")
    assert declared.raw == raw and declared.parsed is None
    item = f"<item><link>{A}/news/x</link><pubDate>{raw}</pubDate></item>"
    feed = f"<rss><channel>{item}</channel></rss>"
    assert parse_feed(feed.encode(), base_url=f"{A}/feed")[0].declared_published_at.parsed is None
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = page(
        "Council", "<p>Tap water.</p>", head=f'<meta name="date" content="{raw}">'
    )
    result, _ = collect_once(routes)
    assert result.status is RunStatus.PARTIAL and len(result.artifacts) == 4


def test_malformed_meta_date_falls_back_to_later_valid_publication_date() -> None:
    body = page(
        "NIST Standard",
        '<p>Specification.</p><time datetime="2024-08-13T12:00:00Z">August 13, 2024</time>',
        head='<meta name="dcterms.created" content="[node:created]">',
    )
    document = extract_html(body.encode(), base_url=f"{A}/pub/nist")
    assert document.declared_published_at is not None
    assert document.declared_published_at.source_field == "html:time[datetime]"
    assert document.declared_published_at.raw == "2024-08-13T12:00:00Z"
    assert document.declared_published_at.parsed is not None


def test_a_page_of_links_is_extracted_in_linear_time_and_capped() -> None:
    body = b"<main>" + b"<a href=/news/x>w</a> " * 80_000 + b"</main>"
    assert len(body) > 1_500_000
    started = time.perf_counter()
    document = extract_html(body, base_url=f"{A}/news/p")
    assert time.perf_counter() - started < 5  # was about 30 s before the fix
    assert len(document.links) == 500 and len(document.text) == 159_999


def test_an_unexpected_extraction_error_fails_the_page_not_the_run(monkeypatch) -> None:
    from civiscope_api.acquisition import collector

    real = collector.extract_html

    def fragile(body, **options):
        if b"Council statement" in body:
            raise RuntimeError("unexpected")
        return real(body, **options)

    monkeypatch.setattr(collector, "extract_html", fragile)
    result, _ = collect_once()
    failed = acquisition(result, "council-statement")
    assert failed.extraction_status is ExtractionStatus.FAILED
    assert failed.failure.message == "extraction failed unexpectedly: RuntimeError"
    assert result.status is RunStatus.PARTIAL and result.artifacts


def test_highly_repetitive_pages_do_not_make_shared_text_pairing_explode() -> None:
    paragraph = (
        "<p>" + "Synthetic repeated paragraph about tap water tests in Town A. " * 2 + "</p>"
    )
    routes = default_routes()
    names = ["council-statement", "water-test-results", "test-method"]
    for name in names:
        routes[f"{A}/news/{name}"] = page(name, paragraph * 3000)
    routes[SEED] = page("Water notice", paragraph * 3000 + "".join(
        f"<p><a href='/news/{name}'>tap water {name}</a></p>" for name in names))  # fmt: skip
    started = time.perf_counter()
    result, _ = collect_once(routes, source=policy(discovery_endpoints=()), max_depth=1)
    assert time.perf_counter() - started < 10
    shared = [
        r for r in result.relationships if r.relationship_type is RelationshipType.SHARED_TEXT
    ]
    assert len(shared) == 6  # one per pair of the four documents


def test_redirect_into_a_path_robots_txt_disallows_is_not_followed() -> None:
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = (302, {"Location": "/news/private/memo"}, b"")
    result, site = collect_once(routes)
    blocked = acquisition(result, "council-statement")
    assert blocked.fetch_status is FetchStatus.BLOCKED_BY_ROBOTS
    assert "/news/private/memo" not in site.paths()
    assert all("private" not in artifact.source_url for artifact in result.artifacts)


def test_redirect_to_another_origin_checks_its_robots_txt_without_deadlock() -> None:
    routes = default_routes()
    routes["http://town-b.example/robots.txt"] = (
        200, {"Content-Type": "text/plain"}, "User-agent: *\nDisallow: /wire/\n",
    )  # fmt: skip
    routes[f"{A}/news/council-statement"] = (
        302, {"Location": "http://town-b.example/wire/water-notice-copy"}, b"",
    )  # fmt: skip
    result, site = collect_once(routes, max_concurrency=1, source=policy(discovery_endpoints=()))
    assert acquisition(result, "council-statement").fetch_status is FetchStatus.BLOCKED_BY_ROBOTS
    assert "/wire/water-notice-copy" not in site.paths()


def test_per_host_quota_holds_under_concurrency() -> None:
    routes = default_routes()
    links = "".join(f"<a href='/news/n{i}'>tap water {i}</a> " for i in range(30))
    routes[SEED] = page("Water notice", f"<p>{links}</p>")
    for i in range(30):
        routes[f"{A}/news/n{i}"] = page(f"n{i}", "<p>Tap water.</p>")
    source = policy(
        max_requests_per_host=5, min_request_interval_seconds=0.02, discovery_endpoints=()
    )
    _, site = collect_once(routes, source=source, max_concurrency=8)
    assert len(site.hits) == 5


def test_every_gzip_member_is_decoded_and_truncated_bodies_are_rejected() -> None:
    html = page("Council statement", "<p>First member.</p><p>HIDDEN member</p>").encode()
    headers = {"Content-Type": "text/html", "Content-Encoding": "gzip"}
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = (
        200, headers, gzip.compress(html[:-60]) + gzip.compress(html[-60:]),
    )  # fmt: skip
    routes[f"{A}/news/water-test-results"] = (200, headers, gzip.compress(html)[:-12])
    result, _ = collect_once(routes)
    whole = acquisition(result, "council-statement")
    assert whole.fetch_status is FetchStatus.FETCHED
    text = next(a.text for a in result.artifacts if a.version_id == whole.artifact_version_id)
    assert "First member." in text and "HIDDEN member" in text
    assert acquisition(result, "water-test-results").fetch_status is FetchStatus.NETWORK_ERROR


@pytest.mark.parametrize(
    "url",
    [f"{A}:0/news/x", f"{A}/news/..;/admin", f"{A}/news/..%3b/admin", f"{A}/news/.../x"],
)
def test_port_zero_and_dot_dot_like_segments_are_outside_the_policy(url: str) -> None:
    assert not policy().permits(url)


@pytest.mark.parametrize(
    "hosts",
    [
        {"a/b.test": "127.0.0.1:80"},
        {".example": "127.0.0.1:80"},
        {"example": "127.0.0.1:80"},
        {"town-a.example": "127.0.0.1:99999"},
        {"town-a.example": "127.0.0.1:0"},
        {"town-a.example": "127.0.0.1:²"},
        {"tоwn.example": "127.0.0.1:80"},
    ],
)
def test_fixture_map_rejects_malformed_names_and_ports(hosts: dict[str, str]) -> None:
    with pytest.raises(FixtureUnavailableError):
        fixture_boundary(hosts, environment="test")


def test_a_failing_adapter_is_a_coverage_limitation() -> None:
    class Broken:
        policy = policy()

        async def discover(self, context):
            raise RuntimeError("boom")

    async def scenario():
        from acq_support import request as build_request

        from civiscope_api.acquisition import collect

        site = Site()
        async with site.serve():
            return await collect(
                build_request(SEED, Broken.policy),
                sources={Broken.policy.policy_id: Broken()},
                boundary=site.boundary(),
            )

    result = asyncio.run(scenario())
    assert result.artifacts and result.status is RunStatus.PARTIAL
    assert any("discovery failed: RuntimeError" in c.detail for c in result.coverage_limitations)
