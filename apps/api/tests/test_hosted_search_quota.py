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
            question_findings=True,
        )
        return await gateway.start(actor, SEED, question="How much nitrate was measured in March?")

    actors = [f"{i}" * 32 for i in range(1, 5)]

    async def run():
        return await asyncio.gather(*(start_from_replica(actor) for actor in actors))

    summaries = asyncio.run(run())
    assert len(summaries) == 4
    assert len(dispatched) == 4

    with_search = [args for args in dispatched if args[6:8] == ["tavily", "2"]]
    hyperlink_only = [args for args in dispatched if args[6:8] == ["", "0"]]
    assert len(with_search) == 2
    assert len(hyperlink_only) == 2
    assert all(args[8] == "1,en,amount" for args in dispatched)

    raw, _ = asyncio.run(store.read(cloud_module.SEARCH_QUOTA_DOC))
    assert raw is not None
    assert json.loads(raw.decode("utf-8")) == {"daily": {"2026-12-03": 4}, "total": 4}


@pytest.mark.parametrize("question", (None, "Is this true?", "Peux-tu vérifier cet article ?"))
def test_gateway_does_not_spend_quota_on_an_unspecified_question(
    cloud_module, monkeypatch, question
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_live

    class NoSearch:
        async def reserve(self, count):
            pytest.fail("the gateway reserved quota without a specific question")

    class Execution:
        async def start(self, args):
            assert len(args) == 6
            return "projects/example/locations/europe-west9/jobs/collect/executions/ex-1"

        async def get(self, name):
            return cloud_module.Execution(name, "running")

    gateway = public_web_live.LiveJobs(
        cloud_module.MemoryStore(),
        Execution(),
        None,
        limit=10,
        stop_at=int(1e12),
        search_provider="tavily",
        search_quota=NoSearch(),
        search_allowance=2,
        question_findings=True,
    )
    assert asyncio.run(gateway.start("a" * 32, SEED, question=question))["state"] == "running"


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
        question_findings=True,
    )

    question = "What did the March nitrate bulletin report?"
    first = asyncio.run(gateway.start("a" * 32, SEED, question=question))
    assert first["state"] == "failed"
    assert dispatched[0][6:8] == ["tavily", "2"]

    # Repeated dispatch sees exhausted global cap (2/2) and degrades to hyperlink-only.
    second = asyncio.run(gateway.start("b" * 32, SEED, question=question))
    assert second["state"] == "running"
    assert dispatched[1][6:8] == ["", "0"]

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
        question_findings=True,
    )
    asyncio.run(no_quota_gateway.start("c" * 32, SEED, question=question))
    assert no_quota_dispatched[0][6:8] == ["", "0"]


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


def test_collect_optimized_is_explicit_opt_in(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_live

    monkeypatch.delenv("LIVE_COLLECTOR_OPTIMIZED", raising=False)
    assert public_web_live._collect_optimized_from_env() is False
    monkeypatch.setenv("LIVE_COLLECTOR_OPTIMIZED", "0")
    assert public_web_live._collect_optimized_from_env() is False
    monkeypatch.setenv("LIVE_COLLECTOR_OPTIMIZED", "1")
    assert public_web_live._collect_optimized_from_env() is True


def test_integrated_search_callback_204_public_index_visibility_and_v1_to_v2_contribution(
    cloud_module, monkeypatch
):
    """Verify callback 204, private isolation, owner publish, public index, and V1->V2 on #169."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_demo
    import public_web_live
    from semantic_doubles import fake_comparator

    monkeypatch.setattr(public_web_demo, "comparator_from_env", fake_comparator)
    from fastapi.testclient import TestClient
    from public_web_demo import analyze, reassemble
    from test_public_web_runner import _html_page, _synthetic_capture

    owner = "1" * 32
    contributor = "2" * 32
    stranger = "3" * 32
    proxy_key = "4" * 64
    job_resource = "projects/example/locations/europe-west9/jobs/collect"
    seed_url = "https://bulletin.civiscope-demo.org/articles/nitrate"
    contrib_url = "https://laboratory.civiscope-demo.org/articles/nitrate"

    def hdr(actor: str) -> dict[str, str]:
        return {"X-Live-Key": proxy_key, "X-Live-Actor": actor}

    store = cloud_module.MemoryStore()
    dispatched: list[list[str]] = []

    class RecordingExecutions:
        count = 0
        outcome = "running"

        async def start(self, args: list[str]) -> str:
            self.count += 1
            self.outcome = "running"
            dispatched.append(list(args))
            return f"{job_resource}/executions/collect-{self.count}"

        async def get(self, name: str):
            return cloud_module.Execution(name, self.outcome)

        async def cancel(self, name: str) -> None:
            self.outcome = "cancelled"

    executions = RecordingExecutions()

    async def analyze_local(payload: dict) -> dict:
        if "capture" in payload:
            return json.loads(public_web_live.encode(analyze(payload, [])))
        return json.loads(public_web_live.encode(reassemble(payload)))

    quota = cloud_module.HostedSearchQuota(
        store,
        max_per_investigation=2,
        max_global_daily=10,
        max_global_total=10,
        retry_backoff=0.0,
        today_fn=lambda: "2026-12-03",
    )
    live = public_web_live.LiveJobs(
        store,
        executions,
        analyze_local,
        limit=500,
        stop_at=int(1e12),
        metadata=store,
        slots=5,
        search_provider="tavily",
        search_quota=quota,
        search_allowance=2,
        question_findings=True,
    )
    app = public_web_live.service()
    public_web_live.gateway_routes(app, lambda: live, proxy_key, job_resource)
    client = TestClient(app)

    # 1. Owner starts a private search-enabled investigation.
    start_res = client.post(
        "/v1/demo/jobs",
        headers=hdr(owner),
        json={
            "mode": "live",
            "url": seed_url,
            "visibility": "private",
            "title": "Nitrate bulletin",
            "question": "How much did French headline CPI rise in March 2026 on a monthly basis?",
        },
    )
    assert start_res.status_code == 202
    job_id = start_res.json()["id"]
    assert dispatched[0][6:8] == ["tavily", "2"]
    _, _, op1, nonce1, _, _ = dispatched[0][:6]

    # 2. Collector posts a valid 2-search capture -> HTTP 204.
    v1_capture = _synthetic_capture(
        monkeypatch,
        seed_url,
        {
            seed_url: _html_page(
                "Nitrate bulletin",
                "<p>Measured nitrate reached 58 mg/L in March 2026 across 12 stations.</p>",
            )
        },
        f"demo-{job_id}",
    )
    v1_capture["request"]["source_policy"]["version"] = "2-search"
    for acq in v1_capture["acquisitions"]:
        acq["source_policy"]["version"] = "2-search"
    for art in v1_capture["artifacts"]:
        art["provenance"]["source_policy"]["version"] = "2-search"

    cb1 = client.post(
        f"/internal/capture/{job_id}",
        headers={
            "X-Live-Operation": op1,
            "X-Live-Nonce": nonce1,
            "X-Live-Execution": "collect-1",
        },
        json=v1_capture,
    )
    assert cb1.status_code == 204
    executions.outcome = "succeeded"

    # 3. Private isolation: absent from public index and 404 to stranger.
    pub_before = client.get("/v1/demo/public/investigations", headers={"X-Live-Key": proxy_key})
    assert pub_before.status_code == 200
    assert pub_before.json()["investigations"] == []
    assert client.get(f"/v1/demo/jobs/{job_id}", headers=hdr(stranger)).status_code == 404

    # 4. Owner publishes as public_open -> appears in public index.
    vis_res = client.post(
        f"/v1/demo/jobs/{job_id}/visibility",
        headers=hdr(owner),
        json={"visibility": "public_open"},
    )
    assert vis_res.status_code == 200
    pub_after = client.get("/v1/demo/public/investigations", headers={"X-Live-Key": proxy_key})
    assert pub_after.status_code == 200
    assert [item["id"] for item in pub_after.json()["investigations"]] == [job_id]

    # 5. Another citizen contributes to an open request -> single-page (0 extra search quota).
    v1_versions = client.get(f"/v1/demo/jobs/{job_id}/versions", headers=hdr(contributor)).json()
    v1_record_id = v1_versions["versions"][-1]["version_record_id"]
    v1_bundle = client.get(f"/v1/demo/jobs/{job_id}/versions/1", headers=hdr(contributor)).json()
    open_req = next(
        r for r in v1_bundle["evidence_requests"]["requests"] if r["gap"]["state"] == "open"
    )
    contrib_start = client.post(
        f"/v1/demo/jobs/{job_id}/contribute",
        headers=hdr(contributor),
        json={
            "url": contrib_url,
            "evidence_request_id": open_req["request_id"],
            "version_record_id": v1_record_id,
        },
    )
    assert contrib_start.status_code == 202, contrib_start.text
    assert len(dispatched[1]) == 6 and dispatched[1][5] == "single"
    _, _, op2, nonce2, _, _ = dispatched[1]

    v2_capture = _synthetic_capture(
        monkeypatch,
        contrib_url,
        {
            contrib_url: _html_page(
                "Laboratory nitrate report",
                "<p>Lab confirmed 58 mg/L nitrate in March 2026 across 12 stations.</p>",
            )
        },
        f"demo-{job_id}",
    )
    cb2 = client.post(
        f"/internal/capture/{job_id}",
        headers={
            "X-Live-Operation": op2,
            "X-Live-Nonce": nonce2,
            "X-Live-Execution": "collect-2",
        },
        json=v2_capture,
    )
    assert cb2.status_code == 204
    executions.outcome = "succeeded"

    # 6. Immutable V1/V2 history + updated public index + unchanged Firestore search quota (2).
    versions = client.get(f"/v1/demo/jobs/{job_id}/versions", headers=hdr(stranger)).json()
    assert versions["latest_version"] == 2
    assert len(versions["versions"]) == 2
    assert versions["versions"][0]["version_record_id"] == v1_record_id
    v1_again = client.get(f"/v1/demo/jobs/{job_id}/versions/1", headers=hdr(stranger)).json()
    assert v1_again == v1_bundle
    pub_v2 = client.get("/v1/demo/public/investigations", headers={"X-Live-Key": proxy_key}).json()
    assert pub_v2["investigations"][0]["latest_version"] == 2
    raw_quota, _ = asyncio.run(store.read(cloud_module.SEARCH_QUOTA_DOC))
    assert json.loads(raw_quota.decode("utf-8")) == {"daily": {"2026-12-03": 2}, "total": 2}
