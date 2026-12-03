"""Focused verification for M1 (DNS session reuse/caching) and M2 (robots pacing + Crawl-delay)."""

import asyncio
import sys
from contextlib import suppress
from pathlib import Path

import pytest
from acq_support import page, request

from civiscope_api.acquisition.collector import AcquisitionOptions, collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import BlockedDestinationError, public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.contracts import FetchStatus
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload


def _load_pilot_dns():
    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluation")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    from pilot_dns import PublicDnsLookup

    return PublicDnsLookup


def test_concurrent_same_host_requests_preserve_document_interval():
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

    async def exercise() -> list[str]:
        assert await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=True) == "ok"
        return await asyncio.gather(
            fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False),
            fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False),
            fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False),
        )

    assert asyncio.run(exercise()) == ["ok", "ok", "ok"]
    assert sleeps == [0.25, 2.5, 2.5]


def test_crawl_delay_exceeding_budget_skips_without_clamping_or_sleeping():
    clock = [100.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    seed = "https://bulletin.civiscope-demo.org/articles/water"
    adapter = PublicLinkSource.for_seed(seed)
    fetcher = Fetcher(
        boundary=public_boundary(),
        policy=adapter.policy,
        monotonic=lambda: clock[0],
        sleep=fake_sleep,
        robots_pacing_seconds=0.25,
    )

    async def exercise() -> FetchOutcome:
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", 122.0, is_robots=True) == "ok"
        )
        # Publisher asks for 60s (> MAX_HOST_INTERVAL_SECONDS=30 and > 22s remaining budget)
        fetcher.note_crawl_delay("bulletin.civiscope-demo.org", 60.0)
        assert fetcher.interval_for("bulletin.civiscope-demo.org") == 60.0
        return await fetcher.get(seed, deadline=122.0)

    outcome = asyncio.run(exercise())
    assert outcome.status is FetchStatus.BLOCKED_BY_ROBOTS
    assert outcome.message is not None
    assert "Crawl-delay (60s) exceeds remaining time budget" in outcome.message
    assert outcome.requests_made == 0
    assert sleeps == []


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
        fetcher.note_crawl_delay("bulletin.civiscope-demo.org", 4.0)
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False) == "ok"
        )
        fetcher._slow_down("bulletin.civiscope-demo.org", 6.0)
        assert (
            await fetcher._wait_turn("bulletin.civiscope-demo.org", None, is_robots=False) == "ok"
        )

    asyncio.run(exercise())
    assert sleeps == [4.0, 8.0]


@pytest.mark.parametrize(
    "robots_outcome",
    [
        FetchOutcome(
            FetchStatus.HTTP_ERROR,
            "https://bulletin.civiscope-demo.org/robots.txt",
            http_status=500,
            requests_made=1,
        ),
        FetchOutcome(
            FetchStatus.ACCESS_CHECK,
            "https://bulletin.civiscope-demo.org/robots.txt",
            http_status=403,
            message="access check",
            requests_made=1,
        ),
    ],
)
def test_robots_failures_stay_fail_closed_with_robots_pacing(monkeypatch, robots_outcome):
    seed = "https://bulletin.civiscope-demo.org/articles/water"
    seen = []

    async def get(fetcher, url, *, internal_path=None, **_):
        seen.append(url)
        if internal_path == "/robots.txt":
            return robots_outcome
        raise AssertionError("document must not be fetched after robots failure")

    monkeypatch.setattr(Fetcher, "get", get)
    adapter = PublicLinkSource.for_seed(seed)
    run = asyncio.run(
        collect(
            request(
                seed, adapter.policy, max_page_fetches=2, max_depth=0, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
            options=AcquisitionOptions(robots_pacing_seconds=0.25),
        )
    )
    assert seen == ["https://bulletin.civiscope-demo.org/robots.txt"]
    assert run.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_ROBOTS


def test_robots_crawl_delay_in_collector_enforces_skip_on_tight_budget(monkeypatch):
    seed = "https://bulletin.civiscope-demo.org/articles/water"
    clock = [100.0]

    async def fake_request(self, url, accept, dispatch):
        if url.endswith("/robots.txt"):
            body = b"User-agent: *\nCrawl-delay: 45\n"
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
        raise AssertionError("seed should be skipped before network request")

    monkeypatch.setattr(Fetcher, "_request", fake_request)
    adapter = PublicLinkSource.for_seed(seed)
    run = asyncio.run(
        collect(
            request(
                seed,
                adapter.policy,
                max_page_fetches=2,
                max_depth=0,
                max_discovery_requests=0,
                max_elapsed_seconds=22,
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
            monotonic=lambda: clock[0],
            options=AcquisitionOptions(robots_pacing_seconds=0.25),
        )
    )
    assert run.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_ROBOTS
    assert run.acquisitions[0].failure is not None
    assert "Crawl-delay (45s) exceeds remaining time budget" in run.acquisitions[0].failure.message


def test_pilot_dns_single_flight_cancellation_and_ttl(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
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
            now[0] = 105.0
            assert await dns("EXAMPLE.ORG", 443) == ["93.184.216.34"]
            assert calls == 1
            now[0] = 111.0
            assert await dns("example.org", 443) == ["93.184.216.34"]
            assert calls == 2

    asyncio.run(exercise())


@pytest.mark.parametrize("private_ip", ["169.254.169.254", "127.0.0.1", "::1"])
def test_pilot_dns_cached_private_ips_still_blocked_by_boundary(monkeypatch, private_ip):
    PublicDnsLookup = _load_pilot_dns()

    async def fake_lookup(self, host: str, timeout: float) -> list[str]:
        return [private_ip]

    monkeypatch.setattr(PublicDnsLookup, "lookup", fake_lookup)
    dns = PublicDnsLookup(1e12, reuse_session=True, cache_hosts=True)
    boundary = public_boundary(lookup=dns)

    async def exercise() -> None:
        async with dns:
            for _ in range(2):
                with pytest.raises(BlockedDestinationError):
                    await boundary.resolver.resolve("metadata.example.org", 443)

    asyncio.run(exercise())


def test_m1_m2_preserves_format_1_capture_and_artifact_identity(monkeypatch):
    seed = "https://bulletin.civiscope-demo.org/articles/water"
    body = page("Water notice", "<p>Municipal water quality test passed.</p>").encode()

    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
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
    adapter = PublicLinkSource.for_seed(seed)
    base_run = asyncio.run(
        collect(
            request(
                seed, adapter.policy, max_page_fetches=2, max_depth=0, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    opt_run = asyncio.run(
        collect(
            request(
                seed, adapter.policy, max_page_fetches=2, max_depth=0, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
            options=AcquisitionOptions(robots_pacing_seconds=0.25),
        )
    )
    assert base_run.artifacts[0].version_id == opt_run.artifacts[0].version_id
    capture = stored_payload(in_format(opt_run, RunResultFormat.COMPATIBLE))
    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluation")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    from public_web_demo import validate_capture

    assert validate_capture(capture).run_id == opt_run.run_id
