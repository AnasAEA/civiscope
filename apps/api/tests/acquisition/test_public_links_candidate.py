"""Unit and regression tests for opt-in public-web collector candidate improvements."""

import asyncio
from contextlib import suppress
from pathlib import Path

from acq_support import page, request

from civiscope_api.acquisition.collector import AcquisitionOptions, collect
from civiscope_api.acquisition.external import is_public_external_url
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.urls import site_key_of
from civiscope_api.contracts import FetchStatus


def test_site_key_groups_subdomains_and_multipart_suffixes():
    assert site_key_of("https://public.wmo.int/media/news/a") == "wmo.int"
    assert site_key_of("https://wmo.int/news/a") == "wmo.int"
    assert site_key_of("https://news.bbc.co.uk/story") == "bbc.co.uk"
    assert site_key_of("https://www.bbc.co.uk/story") == "bbc.co.uk"
    assert site_key_of("https://www.metoffice.gov.uk/news") == "metoffice.gov.uk"
    assert site_key_of("https://en.wikipedia.org/wiki/Test") == "wikipedia.org"


def test_safe_query_allowlist_admits_document_ids_and_refuses_secrets():
    doc_url = "https://archive.civiscope-demo.org/article?id=42&lang=en"
    secret_url = "https://archive.civiscope-demo.org/article?token=dummy"
    mixed_url = "https://archive.civiscope-demo.org/article?id=42&sig=abc"
    long_url = "https://archive.civiscope-demo.org/articles/" + "a" * 350

    assert not is_public_external_url(doc_url)
    assert not is_public_external_url(long_url)

    assert is_public_external_url(doc_url, allow_safe_query=True)
    assert is_public_external_url(long_url, allow_safe_query=True, max_length=1024)
    assert not is_public_external_url(secret_url, allow_safe_query=True)
    assert not is_public_external_url(mixed_url, allow_safe_query=True)
    assert not is_public_external_url("https://192.168.1.5/a?id=1", allow_safe_query=True)


def test_candidate_context_scoring_and_site_diversity(monkeypatch):
    seed = "https://public.example-news.org/articles/water-quality-2026"
    same_site_mirror = "https://www.example-news.org/articles/water-quality-2026"
    rfc_like = "https://standards.example-lab.org/spec/r6797"
    archived = "https://web.archive.org/web/snap/item-x9"
    secret = "https://standards.example-lab.org/spec/r6797?token=dummy"

    routes = {
        seed: page(
            "Regional water quality measurements 2026",
            (
                f'<p>Mirror copy <a href="{same_site_mirror}">water quality measurements</a>.</p>'
                f"<p>The regional water quality measurements follow "
                f'<a href="{rfc_like}">Spec 6797</a> '
                f'(<a href="{archived}">Archived</a>) and <a href="{secret}">Spec 6797</a>.</p>'
            ),
        ),
        rfc_like: page("Spec 6797", "<p>Water quality measurement standard 6797.</p>"),
    }
    seen = []

    async def get(fetcher, url, *, internal_path=None, **_):
        seen.append(url)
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
    adapter = PublicLinkSource.for_seed_candidate(seed)
    # Test admit_links directly against a clean seed vocabulary where "Spec 6797" and "Archived"
    # are not themselves seed terms: context scoring admits rfc_like while skipping archived,
    # same-site mirror, and secret query URLs.
    from civiscope_api.contracts import OutgoingLink, TextSpan

    parent_text = (
        "Mirror copy water quality measurements. "
        "The regional water quality measurements follow Spec 6797 (Archived) and Spec 6797."
    )
    vocab = frozenset({"regional", "water", "quality", "measurements"})
    spec_start = parent_text.index("Spec 6797")
    arch_start = parent_text.index("Archived")
    links = (
        OutgoingLink(
            url=same_site_mirror,
            anchor_text="water quality measurements",
            span=TextSpan(start=12, end=38),
            in_policy=False,
        ),
        OutgoingLink(
            url=rfc_like,
            anchor_text="Spec 6797",
            span=TextSpan(start=spec_start, end=spec_start + 9),
            in_policy=False,
        ),
        OutgoingLink(
            url=archived,
            anchor_text="Archived",
            span=TextSpan(start=arch_start, end=arch_start + 8),
            in_policy=False,
        ),
        OutgoingLink(
            url=secret,
            anchor_text="Spec 6797",
            span=TextSpan(start=spec_start, end=spec_start + 9),
            in_policy=False,
        ),
    )
    admitted_urls = [
        url for url, _ in adapter.admit_links(links, seed, vocab, {seed}, parent_text=parent_text)
    ]
    assert admitted_urls == [rfc_like]

    # Full collector run verifies mirror & secret exclusion end-to-end.
    run = asyncio.run(
        collect(
            request(
                seed, adapter.policy, max_page_fetches=2, max_depth=1, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
            options=AcquisitionOptions(
                robots_pacing_seconds=0.25, cross_host_duplicate_metadata=True
            ),
        )
    )
    fetched_urls = [a.source_url for a in run.artifacts]
    assert seed in fetched_urls
    assert rfc_like in fetched_urls
    assert same_site_mirror not in fetched_urls
    assert secret not in fetched_urls


def test_robots_pacing_preserves_document_to_document_interval():
    clock = [100.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    adapter = PublicLinkSource.for_seed("https://bulletin.civiscope-demo.org/articles/water")
    fetcher = Fetcher(
        boundary=public_boundary(),
        policy=adapter.policy,
        monotonic=lambda: clock[0],
        sleep=fake_sleep,
        robots_pacing_seconds=0.25,
    )

    async def exercise() -> None:
        assert await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=True) == "ok"
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False) == "ok"
        )
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False) == "ok"
        )

    asyncio.run(exercise())
    assert sleeps == [0.25, 2.5]


def test_pilot_dns_cache_deduplicates_per_host(monkeypatch):
    import sys

    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluation")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    from pilot_dns import PublicDnsLookup

    calls = 0

    async def fake_lookup(self, host: str, timeout: float) -> list[str]:
        nonlocal calls
        calls += 1
        return ["93.184.216.34"]

    monkeypatch.setattr(PublicDnsLookup, "lookup", fake_lookup)
    dns = PublicDnsLookup(1e12, reuse_session=True, cache_hosts=True)

    async def exercise() -> list[list[str]]:
        async with dns:
            return await asyncio.gather(
                dns("example.org", 443),
                dns("EXAMPLE.ORG", 443),
                dns("example.org", 443),
            )

    res = asyncio.run(exercise())
    assert calls == 1
    assert res == [["93.184.216.34"]] * 3


def test_pilot_dns_single_flight_cancellation_and_ttl(monkeypatch):
    import sys

    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluation")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    from pilot_dns import PublicDnsLookup

    now = [100.0]
    calls = 0
    gate = asyncio.Event()

    async def fake_lookup(self, host: str, timeout: float) -> list[str]:
        nonlocal calls
        calls += 1
        await gate.wait()
        return ["93.184.216.34"]

    monkeypatch.setattr(PublicDnsLookup, "lookup", fake_lookup)
    dns = PublicDnsLookup(
        200.0,
        reuse_session=True,
        cache_hosts=True,
        cache_ttl_seconds=10.0,
        monotonic_fn=lambda: now[0],
    )

    async def exercise() -> None:
        async with dns:
            t1 = asyncio.create_task(dns("example.org", 443))
            t2 = asyncio.create_task(dns("example.org", 443))
            await asyncio.sleep(0)
            t1.cancel()
            with suppress(asyncio.CancelledError):
                await t1
            gate.set()
            assert await t2 == ["93.184.216.34"]
            assert calls == 1
            # Still cached within TTL
            now[0] = 105.0
            assert await dns("example.org", 443) == ["93.184.216.34"]
            assert calls == 1
            # Expired past TTL triggers fresh lookup
            now[0] = 111.0
            assert await dns("example.org", 443) == ["93.184.216.34"]
            assert calls == 2

    asyncio.run(exercise())


def test_pilot_dns_cached_private_ip_still_blocked_by_boundary(monkeypatch):
    import sys

    import pytest

    from civiscope_api.acquisition.network import BlockedDestinationError

    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluation")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    from pilot_dns import PublicDnsLookup

    async def fake_lookup(self, host: str, timeout: float) -> list[str]:
        return ["169.254.169.254"]

    monkeypatch.setattr(PublicDnsLookup, "lookup", fake_lookup)
    dns = PublicDnsLookup(1e12, reuse_session=True, cache_hosts=True)
    boundary = public_boundary(lookup=dns)

    async def exercise() -> None:
        async with dns:
            for _ in range(2):
                with pytest.raises(BlockedDestinationError):
                    await boundary.resolver.resolve("metadata.example.org", 443)

    asyncio.run(exercise())


def test_crawl_delay_and_retry_after_override_robots_pacing():
    clock = [100.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(round(seconds, 3))
        clock[0] += seconds

    adapter = PublicLinkSource.for_seed("https://bulletin.civiscope-demo.org/articles/water")
    fetcher = Fetcher(
        boundary=public_boundary(),
        policy=adapter.policy,
        monotonic=lambda: clock[0],
        sleep=fake_sleep,
        robots_pacing_seconds=0.25,
    )

    async def exercise() -> None:
        assert await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=True) == "ok"
        # Publisher declares Crawl-delay: 4 in robots.txt
        fetcher.note_crawl_delay("bulletin.civiscope-demo.org", 4.0)
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False) == "ok"
        )
        # Server answers 429 with Retry-After: 6
        fetcher._slow_down("bulletin.civiscope-demo.org", 6.0)
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False) == "ok"
        )

    asyncio.run(exercise())
    # Crawl-delay: 4 forces 4.0s wait; 429 Retry-After: 6 doubles interval from 4.0s to 8.0s
    assert sleeps == [4.0, 8.0]
