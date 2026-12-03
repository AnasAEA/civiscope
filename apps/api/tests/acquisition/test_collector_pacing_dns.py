"""Focused verification for M1 (DNS session reuse/caching) and M2 (robots pacing + Crawl-delay)."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from types import SimpleNamespace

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


class _RecordSession:
    addresses = {1: "93.184.216.34", 28: "2606:4700::1111"}

    def __init__(self, fail_record=None):
        self.fail_record = fail_record
        self.started = asyncio.Event()
        self.respond = {record_type: asyncio.Event() for record_type in self.addresses}
        self.aaaa_finishing = asyncio.Event()
        self.finish_aaaa = asyncio.Event()
        self.finish_aaaa.set()
        self.tasks = {}
        self.pending_at_close = None
        self.close_calls = 0
        self.close_started = asyncio.Event()
        self.close_finished = asyncio.Event()
        self.finish_close = asyncio.Event()
        self.finish_close.set()
        self.close_task = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.close()

    @asynccontextmanager
    async def get(self, url, *, params, **kwargs):
        record_type = params["type"]
        self.tasks[record_type] = asyncio.current_task()
        if self.tasks.keys() == self.addresses.keys():
            self.started.set()
        try:
            await self.respond[record_type].wait()
        finally:
            if record_type == 28:
                self.aaaa_finishing.set()
                await self.finish_aaaa.wait()
        if record_type == self.fail_record:
            yield SimpleNamespace(status=503)
        else:
            answer = {"type": record_type, "data": self.addresses[record_type]}
            content = asyncio.StreamReader()
            content.feed_data(json.dumps({"Status": 0, "Answer": [answer]}).encode())
            content.feed_eof()
            yield SimpleNamespace(status=200, content=content)

    async def close(self):
        self.close_calls += 1
        self.close_task = asyncio.current_task()
        self.pending_at_close = [record for record, task in self.tasks.items() if not task.done()]
        self.close_started.set()
        await self.finish_close.wait()
        self.close_finished.set()


@pytest.mark.parametrize("fail_record, pending_record", [(1, 28), (28, 1)], ids=["A", "AAAA"])
def test_pilot_dns_failed_record_drains_pending_sibling(monkeypatch, fail_record, pending_record):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession(fail_record)
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self: session)

    async def exercise():
        async with asyncio.timeout(1), PublicDnsLookup(1e12, reuse_session=True) as dns:
            waiter = asyncio.create_task(dns("example.org", 443))
            await session.started.wait()
            session.respond[fail_record].set()
            with pytest.raises(OSError, match="public DNS lookup failed"):
                await waiter
            assert session.tasks[pending_record].cancelled()
        assert session.pending_at_close == []

    asyncio.run(exercise())


def test_pilot_dns_caller_cancellation_drains_both_records(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self: session)

    async def exercise():
        async with asyncio.timeout(1), PublicDnsLookup(1e12, reuse_session=True) as dns:
            session.finish_aaaa.clear()
            waiter = asyncio.create_task(dns("example.org", 443))
            await session.started.wait()
            waiter.cancel()
            try:
                with pytest.raises(asyncio.CancelledError):
                    await session.tasks[1]
                await asyncio.sleep(0)
                assert not waiter.done()
            finally:
                session.finish_aaaa.set()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert all(task.cancelled() for task in session.tasks.values())
        assert session.pending_at_close == []

    asyncio.run(exercise())


@pytest.mark.parametrize("fail_record", [None, 1], ids=["both-pending", "A-fails"])
def test_pilot_dns_context_drains_orphaned_records(monkeypatch, fail_record):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession(fail_record)
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self: session)

    async def exercise():
        async with (
            asyncio.timeout(1),
            PublicDnsLookup(1e12, reuse_session=True, cache_hosts=True) as dns,
        ):
            waiter = asyncio.create_task(dns("example.org", 443))
            await session.started.wait()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert all(not task.done() for task in session.tasks.values())
            if fail_record is not None:
                lookup = dns._inflight["example.org"]
                session.respond[fail_record].set()
                with pytest.raises(OSError, match="public DNS lookup failed"):
                    await lookup
        assert session.pending_at_close == []
        assert all(
            task.cancelled() for record, task in session.tasks.items() if record != fail_record
        )

    asyncio.run(exercise())


def test_pilot_dns_resolves_a_and_aaaa_concurrently(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self: session)

    async def exercise():
        async with asyncio.timeout(1), PublicDnsLookup(1e12, reuse_session=True) as dns:
            waiter = asyncio.create_task(dns("example.org", 443))
            await session.started.wait()
            session.respond[28].set()
            await session.tasks[28]
            session.respond[1].set()
            assert await waiter == [session.addresses[1], session.addresses[28]]
        assert session.pending_at_close == []

    asyncio.run(exercise())


@pytest.mark.parametrize("reuse_session", [False, True])
@pytest.mark.parametrize("cache_hosts", [False, True])
@pytest.mark.parametrize("direct", [False, True], ids=["resolver", "direct"])
def test_pilot_dns_close_owns_all_lookup_modes(monkeypatch, reuse_session, cache_hosts, direct):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self, timeout=None: session)

    async def exercise():
        dns = PublicDnsLookup(1e12, reuse_session=reuse_session, cache_hosts=cache_hosts)
        exit_context = asyncio.Event()

        async def own_context():
            async with dns:
                await exit_context.wait()

        async with asyncio.timeout(2):
            first = asyncio.create_task(own_context())
            lookup = dns.lookup("example.org", 4) if direct else dns("example.org", 443)
            waiter = asyncio.create_task(lookup)
            await session.started.wait()
            session.finish_aaaa.clear()
            session.finish_close.clear()
            exit_context.set()
            try:
                await session.aaaa_finishing.wait()
                second = asyncio.create_task(dns.close())
                for _ in range(2):
                    first.cancel()
                    await asyncio.sleep(0)
                assert not first.done()
                assert not second.done()
                assert session.close_calls == 0
                with pytest.raises(OSError, match="closing or closed"):
                    await dns("other.example.org", 443)
                with pytest.raises(OSError, match="closing or closed"):
                    await dns.lookup("other.example.org", 4)
                session.finish_aaaa.set()
                await session.close_started.wait()
                assert session.pending_at_close == []
                first.cancel()
                await asyncio.sleep(0)
                assert not first.done()
                assert not second.done()
            finally:
                session.finish_aaaa.set()
                session.finish_close.set()
            with pytest.raises(asyncio.CancelledError):
                await first
            await second
            with pytest.raises(asyncio.CancelledError):
                await waiter
        await dns.close()
        assert session.close_calls == 1
        with pytest.raises(OSError, match="closing or closed"):
            await dns("example.org", 443)
        with pytest.raises(OSError, match="closing or closed"):
            await dns.lookup("example.org", 4)
        with pytest.raises(OSError, match="closing or closed"):
            await dns.__aenter__()

    asyncio.run(exercise())


@pytest.mark.parametrize("reuse_session", [False, True])
@pytest.mark.parametrize("cache_hosts", [False, True])
def test_pilot_dns_context_joins_session_close_after_records_finish(
    monkeypatch, reuse_session, cache_hosts
):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession()
    session.finish_close.clear()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self, timeout=None: session)

    async def exercise():
        dns = PublicDnsLookup(1e12, reuse_session=reuse_session, cache_hosts=cache_hosts)
        exit_context = asyncio.Event()
        leaving_context = asyncio.Event()

        async def own_context():
            async with dns:
                await exit_context.wait()
                leaving_context.set()

        async with asyncio.timeout(2):
            owner = asyncio.create_task(own_context())
            waiter = asyncio.create_task(dns("example.org", 443))
            await session.started.wait()
            for respond in session.respond.values():
                respond.set()
            try:
                if reuse_session:
                    assert await waiter == list(session.addresses.values())
                    exit_context.set()
                await session.close_started.wait()
                assert session.pending_at_close == []
                assert all(not task.cancelled() for task in session.tasks.values())
                exit_context.set()
                await leaving_context.wait()
                second = asyncio.create_task(dns.close())
                for _ in range(2):
                    owner.cancel()
                    await asyncio.sleep(0)
                assert not owner.done()
                assert not second.done()
            finally:
                exit_context.set()
                session.finish_close.set()
            with pytest.raises(asyncio.CancelledError):
                await owner
            assert session.close_finished.is_set()
            await second
            if not reuse_session:
                with pytest.raises(asyncio.CancelledError):
                    await waiter
        assert session.close_calls == 1
        assert session.close_task.done()

    asyncio.run(exercise())


@pytest.mark.parametrize("fail_record", [None, 1], ids=["answer", "query-failure"])
@pytest.mark.parametrize("cancel", [False, True], ids=["uncancelled", "cancelled"])
def test_pilot_dns_direct_lookup_waits_for_owned_session_close(monkeypatch, fail_record, cancel):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession(fail_record)
    session.finish_close.clear()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self, timeout=None: session)

    async def exercise():
        async with asyncio.timeout(2), PublicDnsLookup(1e12) as dns:
            waiter = asyncio.create_task(dns.lookup("example.org", 4))
            await session.started.wait()
            for respond in session.respond.values():
                respond.set()
            try:
                await session.close_started.wait()
                assert session.pending_at_close == []
                if cancel:
                    for _ in range(2):
                        waiter.cancel()
                        await asyncio.sleep(0)
                assert not waiter.done()
            finally:
                session.finish_close.set()
            if cancel:
                with pytest.raises(asyncio.CancelledError):
                    await waiter
            elif fail_record is not None:
                with pytest.raises(OSError, match="public DNS lookup failed"):
                    await waiter
            else:
                assert await waiter == list(session.addresses.values())
            assert session.close_finished.is_set()
        assert session.close_calls == 1
        assert session.close_task.done()

    asyncio.run(exercise())


def test_pilot_dns_cancelled_cache_waiter_leaves_single_flight_running(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession()
    session.finish_close.clear()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self, timeout=None: session)

    async def exercise():
        async with asyncio.timeout(2), PublicDnsLookup(1e12, cache_hosts=True) as dns:
            first = asyncio.create_task(dns("example.org", 443))
            await session.started.wait()
            for respond in session.respond.values():
                respond.set()
            await session.close_started.wait()
            second = asyncio.create_task(dns("EXAMPLE.ORG.", 443))
            try:
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
                assert not second.done()
                assert not session.close_finished.is_set()
            finally:
                session.finish_close.set()
            assert await second == list(session.addresses.values())
            assert await dns("example.org", 443) == list(session.addresses.values())
        assert session.close_calls == 1
        assert session.close_finished.is_set()
        assert session.close_task.done()

    asyncio.run(exercise())


def test_pilot_dns_closed_admission_includes_cached_answers(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
    session = _RecordSession()
    monkeypatch.setattr(PublicDnsLookup, "_new_session", lambda self: session)

    async def exercise():
        dns = PublicDnsLookup(1e12, reuse_session=True, cache_hosts=True)
        for event in session.respond.values():
            event.set()
        async with asyncio.timeout(2), dns:
            assert await dns("example.org", 443) == list(session.addresses.values())
            session.finish_close.clear()
            closing = asyncio.create_task(dns.close())
            try:
                await session.close_started.wait()
                with pytest.raises(OSError, match="closing or closed"):
                    await dns("EXAMPLE.ORG.", 443)
            finally:
                session.finish_close.set()
            await closing
        with pytest.raises(OSError, match="closing or closed"):
            await dns("example.org", 443)

    asyncio.run(exercise())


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
    assert sleeps == [4.0, 6.0]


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


def test_retry_response_cannot_lower_publisher_crawl_delay(monkeypatch):
    now = [100.0]
    sent_at: list[float] = []
    seed = "https://bulletin.civiscope-demo.org/articles/water"
    host = "bulletin.civiscope-demo.org"
    policy = PublicLinkSource.for_seed(seed).policy

    async def sleep(seconds: float) -> None:
        now[0] += seconds

    async def fake_request(self, url, accept, dispatch):
        sent_at.append(now[0])
        return FetchOutcome(
            FetchStatus.HTTP_ERROR,
            url,
            http_status=503,
            retryable=True,
            retry_after=6.0,
        )

    monkeypatch.setattr(Fetcher, "_request", fake_request)

    async def exercise() -> None:
        fetcher = Fetcher(
            public_boundary(),
            policy,
            monotonic=lambda: now[0],
            sleep=sleep,
            robots_pacing_seconds=0.25,
        )
        fetcher.note_crawl_delay(host, 60.0)
        await fetcher.get(seed)
        await fetcher.get(seed)
        assert sent_at[1] - sent_at[0] >= 60.0

    asyncio.run(exercise())


def test_waiting_request_honors_retry_after_received_during_sleep(monkeypatch):
    now = [100.0]
    request_waiting = asyncio.Event()
    can_wake = asyncio.Event()
    sent_at: list[float] = []
    seed = "https://bulletin.civiscope-demo.org/articles/water"
    policy = PublicLinkSource.for_seed(seed).policy

    async def sleep(seconds: float) -> None:
        request_waiting.set()
        await can_wake.wait()
        now[0] += seconds

    async def fake_request(self, url, accept, dispatch):
        sent_at.append(now[0])
        if len(sent_at) == 1:
            await request_waiting.wait()
            return FetchOutcome(
                FetchStatus.HTTP_ERROR,
                url,
                http_status=429,
                retryable=True,
                retry_after=10.0,
            )
        return FetchOutcome(FetchStatus.FETCHED, url)

    monkeypatch.setattr(Fetcher, "_request", fake_request)

    async def exercise() -> None:
        fetcher = Fetcher(
            public_boundary(),
            policy,
            monotonic=lambda: now[0],
            sleep=sleep,
            robots_pacing_seconds=0.25,
        )
        first = asyncio.create_task(fetcher.get(seed))
        await asyncio.sleep(0)
        second = asyncio.create_task(fetcher.get(seed))
        assert (await asyncio.wait_for(first, timeout=1.0)).http_status == 429
        can_wake.set()
        assert (await asyncio.wait_for(second, timeout=1.0)).ok
        assert sent_at[1] - sent_at[0] >= 10.0

    asyncio.run(exercise())


def test_dns_context_drains_lookup_when_sole_waiter_is_cancelled(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
    started = asyncio.Event()
    release = asyncio.Event()
    workers: list[asyncio.Task[object]] = []

    async def query(self, session, host, timeout):
        task = asyncio.current_task()
        assert task is not None
        workers.append(task)
        started.set()
        await release.wait()
        return ["93.184.216.34"]

    monkeypatch.setattr(PublicDnsLookup, "_query", query)

    async def exercise() -> None:
        done_at_exit = False
        try:
            async with PublicDnsLookup(
                200.0,
                reuse_session=True,
                cache_hosts=True,
                monotonic_fn=lambda: 100.0,
            ) as dns:
                waiter = asyncio.create_task(dns("example.org", 443))
                await started.wait()
                waiter.cancel()
                with suppress(asyncio.CancelledError):
                    await waiter
            done_at_exit = workers[0].done()
        finally:
            release.set()
            await asyncio.gather(*workers, return_exceptions=True)
        assert done_at_exit

    asyncio.run(exercise())


def test_dns_keeps_single_flight_when_ttl_expires_during_lookup(monkeypatch):
    PublicDnsLookup = _load_pilot_dns()
    now = [100.0]
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def lookup(self, host, timeout):
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return ["93.184.216.34"]

    monkeypatch.setattr(PublicDnsLookup, "lookup", lookup)

    async def exercise() -> None:
        async with PublicDnsLookup(
            200.0,
            cache_hosts=True,
            cache_ttl_seconds=0.25,
            monotonic_fn=lambda: now[0],
        ) as dns:
            first = asyncio.create_task(dns("example.org", 443))
            await started.wait()
            now[0] = 100.5
            second = asyncio.create_task(dns("example.org", 443))
            await asyncio.sleep(0)
            release.set()
            assert await asyncio.gather(first, second) == [["93.184.216.34"]] * 2
        assert calls == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("nonpublic", ["192.0.2.1", "2001:db8::1", "10.0.0.1"])
def test_cached_mixed_public_and_nonpublic_answers_are_rejected(monkeypatch, nonpublic):
    PublicDnsLookup = _load_pilot_dns()
    lookups = 0

    async def lookup(self, host, timeout):
        nonlocal lookups
        lookups += 1
        return ["93.184.216.34", nonpublic]

    monkeypatch.setattr(PublicDnsLookup, "lookup", lookup)

    async def exercise() -> None:
        async with PublicDnsLookup(200.0, cache_hosts=True, monotonic_fn=lambda: 100.0) as dns:
            resolver = public_boundary(lookup=dns).resolver
            for _ in range(2):
                with pytest.raises(BlockedDestinationError):
                    await resolver.resolve("example.org", 443)
            assert lookups == 1

    asyncio.run(exercise())


@pytest.mark.parametrize("flag_value,expected_opt", [(None, False), ("0", False), ("1", True)])
@pytest.mark.parametrize("mode", ["full", "single"])
def test_collect_task_and_acquire_opt_in_flag(monkeypatch, flag_value, expected_opt, mode):
    eval_dir = str(Path(__file__).resolve().parents[2] / "evaluation")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    import public_web_demo
    import public_web_live

    seed = "https://bulletin.civiscope-demo.org/articles/water"
    body = page("Water notice", "<p>Municipal water quality test passed.</p>").encode()
    captured: dict[str, object] = {}

    async def fake_collect(req, *, sources, boundary, fetch_limits=None, options=None):
        captured["options"] = options
        captured["max_page_fetches"] = req.budget.max_page_fetches
        captured["max_depth"] = req.max_depth
        captured["dns"] = boundary.resolver
        return await collect(
            req,
            sources=sources,
            boundary=public_boundary(),
            fetch_limits=fetch_limits,
            options=options,
        )

    async def fake_get(fetcher, url, *, internal_path=None, **_):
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

    monkeypatch.setattr(Fetcher, "get", fake_get)
    monkeypatch.setattr(public_web_demo, "collect", fake_collect)
    if flag_value is None:
        monkeypatch.delenv("LIVE_COLLECTOR_OPTIMIZED", raising=False)
    else:
        monkeypatch.setenv("LIVE_COLLECTOR_OPTIMIZED", flag_value)

    seen_acquire: dict[str, object] = {}
    real_acquire = public_web_demo.acquire

    async def spy_acquire(url, *, investigation_id=None, single_page=False, optimized=False):
        seen_acquire["optimized"] = optimized
        seen_acquire["single_page"] = single_page
        return await real_acquire(
            url, investigation_id=investigation_id, single_page=single_page, optimized=optimized
        )

    monkeypatch.setattr(public_web_live, "acquire", spy_acquire)
    monkeypatch.setenv(
        "LIVE_GATEWAY_ORIGIN", "https://stage-165---civiscope-live-gateway-a6wf35d3da-od.a.run.app"
    )
    monkeypatch.setenv("CLOUD_RUN_EXECUTION", "exec-1")

    callback: dict[str, object] = {}

    class FakeResponse:
        status = 204

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def close(self):
            return None

    class FakeSession:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def close(self):
            return None

        def post(self, url, **kwargs):
            callback["url"] = url
            callback["headers"] = kwargs["headers"]
            callback["bytes"] = len(kwargs["data"])
            return FakeResponse()

    class FakeTokens:
        def __init__(self, session):
            pass

        async def identity_token(self, audience):
            callback["audience"] = audience
            return "id-token"

    monkeypatch.setattr(public_web_live.aiohttp, "ClientSession", FakeSession)
    monkeypatch.setattr(public_web_live, "Tokens", FakeTokens)

    asyncio.run(public_web_live.collect_task("job1", "op1", "nonce1", seed, mode))
    assert seen_acquire["optimized"] is expected_opt
    assert seen_acquire["single_page"] is (mode == "single")
    if expected_opt:
        assert captured["options"] == AcquisitionOptions(robots_pacing_seconds=0.25)
    else:
        assert captured["options"] is None
    assert callback["url"] == (
        "https://stage-165---civiscope-live-gateway-a6wf35d3da-od.a.run.app/internal/capture/job1"
    )
    assert callback["audience"] == (
        "https://stage-165---civiscope-live-gateway-a6wf35d3da-od.a.run.app"
    )
    assert callback["headers"]["X-Live-Operation"] == "op1"
    assert callback["headers"]["X-Live-Nonce"] == "nonce1"
    assert callback["headers"]["X-Live-Execution"] == "exec-1"
