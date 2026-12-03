"""Tests for distributed Firestore-backed search quota and fail-closed fallback."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import SecretStr

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.web_search import PublicSearchSource, TavilySearchProvider
from civiscope_api.contracts import AcquisitionBudget, AcquisitionRequest, FetchStatus

SEED = "https://bulletin.civiscope-demo.org/articles/climate-2024"
LINKED = "https://independent.civiscope-demo.org/reports/climate-2024"


@pytest.fixture
def cloud_module(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_cloud

    return public_web_cloud


def _html(title: str, body: str) -> bytes:
    return (
        f"<!doctype html><html><head><title>{title}</title></head><body>{body}</body></html>"
    ).encode()


def test_hosted_quota_concurrent_atomic_debiting(cloud_module):
    """Independent Cloud Run executions racing on one Firestore doc never exceed caps."""
    base_store = cloud_module.MemoryStore()
    contention_events = 0

    class YieldingStore:
        """Yields between read and write to force real optimistic-concurrency races."""

        async def read(self, name: str):
            result = await base_store.read(name)
            await asyncio.sleep(0)
            return result

        async def write(self, name: str, data: bytes, *, generation: str) -> None:
            nonlocal contention_events
            await asyncio.sleep(0)
            try:
                await base_store.write(name, data, generation=generation)
            except FileExistsError:
                contention_events += 1
                raise

    store = YieldingStore()

    async def worker() -> str | None:
        # Each worker is a separate instance, like an independent Cloud Run execution.
        quota = cloud_module.HostedSearchQuota(
            store,
            max_per_investigation=2,
            max_global_daily=5,
            max_global_total=5,
            max_retries=20,
            retry_backoff=0.0,
            today_fn=lambda: "2026-12-03",
        )
        return await quota.try_consume(0)

    async def run():
        return await asyncio.gather(*(worker() for _ in range(10)))

    results = asyncio.run(run())
    granted = [r for r in results if r is None]
    denied = [r for r in results if r is not None]
    assert len(granted) == 5
    assert len(denied) == 5
    assert contention_events > 0

    raw, _ = asyncio.run(base_store.read(cloud_module.SEARCH_QUOTA_DOC))
    assert raw is not None
    state = json.loads(raw.decode("utf-8"))
    assert state == {"daily": {"2026-12-03": 5}, "total": 5}


def test_hosted_quota_persists_across_restarts_and_daily_rollover(cloud_module):
    store = cloud_module.MemoryStore()
    day = "2026-12-03"

    first = cloud_module.HostedSearchQuota(
        store,
        max_per_investigation=2,
        max_global_daily=2,
        max_global_total=3,
        retry_backoff=0.0,
        today_fn=lambda: day,
    )
    assert asyncio.run(first.try_consume(0)) is None
    assert asyncio.run(first.try_consume(1)) is None
    assert asyncio.run(first.try_consume(0)) == "global daily search quota exhausted"

    # Simulated restart: brand-new instance against the same persistent store.
    restarted = cloud_module.HostedSearchQuota(
        store,
        max_per_investigation=2,
        max_global_daily=2,
        max_global_total=3,
        retry_backoff=0.0,
        today_fn=lambda: day,
    )
    assert asyncio.run(restarted.try_consume(0)) == "global daily search quota exhausted"

    # Next day: daily cap resets, but lifetime cap (3) allows only one more debit.
    day = "2026-12-04"
    assert asyncio.run(restarted.try_consume(0)) is None
    assert asyncio.run(restarted.try_consume(0)) == "global lifetime search quota exhausted"


def test_hosted_quota_upfront_gateway_reserve_is_all_or_nothing(cloud_module):
    store = cloud_module.MemoryStore()
    quota = cloud_module.HostedSearchQuota(
        store,
        max_per_investigation=2,
        max_global_daily=3,
        max_global_total=10,
        retry_backoff=0.0,
        today_fn=lambda: "2026-12-03",
    )
    assert asyncio.run(quota.reserve(2)) is None
    # Only 1 daily credit remains, so reserving 2 must fail without debiting.
    assert asyncio.run(quota.reserve(2)) == "global daily search quota exhausted"
    raw, _ = asyncio.run(store.read(cloud_module.SEARCH_QUOTA_DOC))
    assert json.loads(raw.decode("utf-8")) == {"daily": {"2026-12-03": 2}, "total": 2}


def test_hosted_quota_fails_closed_on_backend_errors_and_corrupt_state(cloud_module):
    class OutageStore:
        async def read(self, name: str):
            raise cloud_module.CloudError("firestore read 503")

        async def write(self, name: str, data: bytes, *, generation: str) -> None:
            raise AssertionError("write should not be called after read failure")

    outage_quota = cloud_module.HostedSearchQuota(OutageStore(), retry_backoff=0.0)
    denied = asyncio.run(outage_quota.try_consume(0))
    assert denied is not None
    assert "unavailable" in denied

    corrupt_store = cloud_module.MemoryStore()
    asyncio.run(
        corrupt_store.write(cloud_module.SEARCH_QUOTA_DOC, b'{"total": -5}', generation="0")
    )
    corrupt_quota = cloud_module.HostedSearchQuota(corrupt_store, retry_backoff=0.0)
    assert asyncio.run(corrupt_quota.try_consume(0)) == "hosted search quota state invalid"

    class AlwaysContendedStore:
        async def read(self, name: str):
            return None, "0"

        async def write(self, name: str, data: bytes, *, generation: str) -> None:
            raise FileExistsError("firestore precondition")

    contended_quota = cloud_module.HostedSearchQuota(
        AlwaysContendedStore(), max_retries=3, retry_backoff=0.0
    )
    assert (
        asyncio.run(contended_quota.try_consume(0))
        == "hosted search quota contention limit reached"
    )


def test_collector_fails_closed_on_hosted_quota_outage_and_keeps_hyperlinks(
    cloud_module, monkeypatch
):
    """When Firestore quota is unreachable, search sends 0 calls and hyperlinks still succeed."""
    search_calls = 0
    routes = {
        SEED: _html(
            "Global temperature 2024",
            f"<p>Global temperature in 2024 reached 1.55 °C. "
            f'<a href="{LINKED}">Independent 2024 climate report</a>.</p>',
        ),
        LINKED: _html(
            "Independent report", "<p>Independent 2024 climate dataset confirmation.</p>"
        ),
    }

    async def fake_get(fetcher, url, *, internal_path=None, **_):
        nonlocal search_calls
        if url == "https://api.tavily.com/search":
            search_calls += 1
            raise AssertionError("search must not be called when hosted quota fails closed")
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = routes[url]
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

    class FailingFirestore:
        async def read(self, name: str):
            raise cloud_module.CloudError("firestore read 503")

        async def write(self, name: str, data: bytes, *, generation: str) -> None:
            raise cloud_module.CloudError("firestore commit 503")

    monkeypatch.setattr(Fetcher, "get", fake_get)
    quota = cloud_module.HostedSearchQuota(FailingFirestore(), retry_backoff=0.0)
    adapter = PublicSearchSource.for_seed_with_search(
        SEED,
        (TavilySearchProvider(api_key=SecretStr("tvly-fail-closed-test")),),
        max_queries=2,
        quota=quota,
    )
    run = asyncio.run(
        collect(
            AcquisitionRequest(
                run_id="hosted-quota-fail-closed-test",
                seed_url=SEED,
                source_policy=adapter.policy.ref,
                max_depth=1,
                budget=AcquisitionBudget(max_page_fetches=3, max_discovery_requests=2),
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert search_calls == 0
    assert run.budget.discovery_requests == 0
    assert {a.source_url for a in run.artifacts} == {SEED, LINKED}
    assert any("degraded gracefully" in lim.detail for lim in run.coverage_limitations)


def test_gateway_concurrent_dispatch_never_exceeds_global_search_quota(cloud_module, monkeypatch):
    """Concurrent gateway starts across replicas cannot exceed global Firestore search quota."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_live

    store = cloud_module.MemoryStore()
    dispatched: list[list[str]] = []

    class RecordingExecutions:
        def __init__(self) -> None:
            self.counter = 0

        async def start(self, args: list[str]) -> str:
            self.counter += 1
            dispatched.append(list(args))
            return (
                f"projects/example/locations/europe-west9/jobs/collect/executions/ex-{self.counter}"
            )

        async def get(self, name: str):
            return cloud_module.Execution(name, "running")

        async def cancel(self, name: str) -> None:
            return None

    executions = RecordingExecutions()

    async def noop_analyze(_payload):
        return {}

    async def start_from_replica(actor: str) -> dict:
        quota = cloud_module.HostedSearchQuota(
            store,
            max_per_investigation=2,
            max_global_daily=4,
            max_global_total=4,
            max_retries=20,
            retry_backoff=0.0,
            today_fn=lambda: "2026-12-03",
        )
        gateway = public_web_live.LiveJobs(
            store,
            executions,
            noop_analyze,
            limit=500,
            stop_at=int(1e12),
            metadata=store,
            slots=5,
            search_provider="tavily",
            search_quota=quota,
            search_allowance=2,
        )
        return await gateway.start(actor, SEED)

    actors = [f"{i}" * 32 for i in range(1, 5)]

    async def run():
        return await asyncio.gather(*(start_from_replica(actor) for actor in actors))

    summaries = asyncio.run(run())
    assert len(summaries) == 4
    assert len(dispatched) == 4

    with_search = [args for args in dispatched if len(args) == 8]
    hyperlink_only = [args for args in dispatched if len(args) == 6]
    assert len(with_search) == 2
    assert len(hyperlink_only) == 2
    assert all(args[6:] == ["tavily", "2"] for args in with_search)

    raw, _ = asyncio.run(store.read(cloud_module.SEARCH_QUOTA_DOC))
    assert raw is not None
    assert json.loads(raw.decode("utf-8")) == {"daily": {"2026-12-03": 4}, "total": 4}


def test_gateway_repeated_dispatch_after_rejection_and_missing_quota_fails_closed(
    cloud_module, monkeypatch
):
    """A rejected start never refunds/replays quota; missing quota fails closed to links."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_live

    store = cloud_module.MemoryStore()
    dispatched: list[list[str]] = []
    reject_next = True

    class FlakyExecutions:
        async def start(self, args: list[str]) -> str:
            nonlocal reject_next
            dispatched.append(list(args))
            if reject_next:
                reject_next = False
                raise cloud_module.RunRejected("run refused the request (403)")
            return "projects/example/locations/europe-west9/jobs/collect/executions/ex-2"

        async def get(self, name: str):
            return cloud_module.Execution(name, "running")

        async def cancel(self, name: str) -> None:
            return None

    async def noop_analyze(_payload):
        return {}

    quota = cloud_module.HostedSearchQuota(
        store,
        max_per_investigation=2,
        max_global_daily=2,
        max_global_total=2,
        retry_backoff=0.0,
        today_fn=lambda: "2026-12-03",
    )
    gateway = public_web_live.LiveJobs(
        store,
        FlakyExecutions(),
        noop_analyze,
        limit=500,
        stop_at=int(1e12),
        metadata=store,
        slots=5,
        search_provider="tavily",
        search_quota=quota,
        search_allowance=2,
    )

    first = asyncio.run(gateway.start("a" * 32, SEED))
    assert first["state"] == "failed"
    assert dispatched[0][6:] == ["tavily", "2"]

    # Repeated dispatch sees exhausted global cap (2/2) and degrades to hyperlink-only.
    second = asyncio.run(gateway.start("b" * 32, SEED))
    assert second["state"] == "running"
    assert len(dispatched[1]) == 6

    # Missing quota object also fails closed even if search_provider is configured.
    no_quota_dispatched: list[list[str]] = []

    class CaptureExecutions:
        async def start(self, args: list[str]) -> str:
            no_quota_dispatched.append(list(args))
            return "projects/example/locations/europe-west9/jobs/collect/executions/ex-3"

        async def get(self, name: str):
            return cloud_module.Execution(name, "running")

        async def cancel(self, name: str) -> None:
            return None

    no_quota_gateway = public_web_live.LiveJobs(
        cloud_module.MemoryStore(),
        CaptureExecutions(),
        noop_analyze,
        limit=500,
        stop_at=int(1e12),
        slots=5,
        search_provider="tavily",
        search_quota=None,
        search_allowance=2,
    )
    asyncio.run(no_quota_gateway.start("c" * 32, SEED))
    assert len(no_quota_dispatched[0]) == 6


def test_collector_retry_and_duplicate_task_guards_disable_search(monkeypatch):
    """Retried or fanned-out Cloud Run tasks cannot double-spend a reserved search allowance."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_live

    monkeypatch.setenv("CLOUD_RUN_TASK_ATTEMPT", "0")
    monkeypatch.setenv("CLOUD_RUN_TASK_INDEX", "0")
    assert public_web_live._effective_search_grant("seed", "tavily", "2") == ("tavily", 2)
    assert public_web_live._effective_search_grant("single", "tavily", "2") == (None, 0)
    assert public_web_live._effective_search_grant("seed", "tavily", "0") == (None, 0)

    monkeypatch.setenv("CLOUD_RUN_TASK_ATTEMPT", "1")
    assert public_web_live._effective_search_grant("seed", "tavily", "2") == (None, 0)

    monkeypatch.setenv("CLOUD_RUN_TASK_ATTEMPT", "0")
    monkeypatch.setenv("CLOUD_RUN_TASK_INDEX", "1")
    assert public_web_live._effective_search_grant("seed", "tavily", "2") == (None, 0)


def test_hosted_search_env_config_enforces_200_call_ceiling(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_live

    monkeypatch.delenv("LIVE_SEARCH_PROVIDER", raising=False)
    assert public_web_live._search_config_from_env() == (None, 0, 0, 0)

    monkeypatch.setenv("LIVE_SEARCH_PROVIDER", "tavily")
    monkeypatch.setenv("LIVE_SEARCH_ALLOWANCE", "2")
    monkeypatch.setenv("LIVE_SEARCH_DAILY_QUOTA", "50")
    monkeypatch.setenv("LIVE_SEARCH_TOTAL_QUOTA", "200")
    assert public_web_live._search_config_from_env() == ("tavily", 2, 50, 200)

    monkeypatch.setenv("LIVE_SEARCH_TOTAL_QUOTA", "201")
    with pytest.raises(ValueError, match="200"):
        public_web_live._search_config_from_env()

    monkeypatch.setenv("LIVE_SEARCH_TOTAL_QUOTA", "100")
    monkeypatch.setenv("LIVE_SEARCH_DAILY_QUOTA", "101")
    with pytest.raises(ValueError, match="100"):
        public_web_live._search_config_from_env()
