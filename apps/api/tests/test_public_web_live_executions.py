"""Capacity release for live collector executions, read through the real Run Admin API client.

The other live tests replace CloudRunJobs with a stand-in, so they never parse a Run response.
Here the gateway talks HTTP to a small Run API that answers with the execution resources recorded
from the live collector job (fixtures/cloud_run/recorded_executions.json). Run only keeps the end
state of an execution, so the in-between states (queued, running, cancelling) are derived from
those records in `in_progress` and are not recordings.
"""

import asyncio
import copy
import json
from contextlib import asynccontextmanager
from pathlib import Path
from time import time

import aiohttp
import httpx2
import pytest
from aiohttp import web

RECORDED = json.loads(
    (Path(__file__).parent / "fixtures" / "cloud_run" / "recorded_executions.json").read_text()
)
JOB = "projects/example/locations/europe-west9/jobs/collect"
KEY = "4" * 64
SEED = "https://bulletin.civiscope-demo.org/articles/nitrate"
API = "/v1/demo/jobs"
OWNER = "1" * 32


def recorded(case: str) -> dict:
    return copy.deepcopy(RECORDED[case]["execution"])


def in_progress(phase: str) -> dict:
    """An execution that has not ended yet, derived from the recorded pre-start cancellation."""
    execution = recorded("cancelled_before_start")
    conditions = {item["type"]: item for item in execution["conditions"]}
    del conditions["Completed"]["executionReason"]
    conditions["Completed"]["state"] = "CONDITION_RECONCILING"
    conditions["Started"]["state"] = "CONDITION_RECONCILING"
    execution.update(reconciling=True, generation="1", observedGeneration="1")
    if phase in ("running", "cancelling"):
        conditions["Started"]["state"] = "CONDITION_SUCCEEDED"
        execution.update(startTime="2026-12-02T00:51:53.000000Z", runningCount=1)
    if phase == "cancelling":
        conditions["Completed"]["executionReason"] = "CANCELLING"
        execution.update(generation="2", observedGeneration="2")
    return execution


def as_actor(actor: str) -> dict:
    return {"X-Live-Key": KEY, "X-Live-Actor": actor}


def participant(number: int) -> str:
    return f"{number + 2:032x}"


@pytest.fixture
def live_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_cloud
    import public_web_live

    return public_web_cloud, public_web_live


class FakeRun:
    """Answers the three Run Admin API v2 calls CloudRunJobs makes: run, get and cancel."""

    def __init__(self):
        self.phases: dict[str, str] = {}
        self.cancelled: list[str] = []

    def resource(self, name: str) -> dict:
        phase = self.phases[name]
        execution = recorded(phase) if phase in RECORDED else in_progress(phase)
        execution["name"] = name
        return execution

    async def handle(self, request: web.Request) -> web.Response:
        path = request.match_info["tail"]
        if request.method == "POST" and path == f"{JOB}:run":
            name = f"{JOB}/executions/collect-{len(self.phases) + 1}"
            self.phases[name] = "queued"
            return web.json_response({"name": "operations/run", "metadata": {"name": name}})
        if request.method == "POST" and path.removesuffix(":cancel") in self.phases:
            name = path.removesuffix(":cancel")
            self.cancelled.append(name)
            after = {"queued": "cancelled_before_start", "running": "cancelling"}
            self.phases[name] = after.get(self.phases[name], self.phases[name])
            return web.json_response(self.resource(name))
        if request.method == "GET" and path in self.phases:
            return web.json_response(self.resource(path))
        return web.json_response({"error": {"code": 404}}, status=404)


class StaticTokens:
    async def access_token(self) -> str:
        return "test-access-token"


@asynccontextmanager
async def run_api(monkeypatch, cloud):
    fake = FakeRun()
    app = web.Application()
    app.router.add_route("*", "/v2/{tail:.*}", fake.handle)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    monkeypatch.setattr(cloud, "RUN", f"http://127.0.0.1:{runner.addresses[0][1]}/v2")
    try:
        yield fake
    finally:
        await runner.cleanup()


@asynccontextmanager
async def gateway(live_modules, blobs, metadata):
    """One gateway instance: its own Run client and memory, over the shared stores."""
    cloud, hosted = live_modules
    async with aiohttp.ClientSession() as session:
        executions = cloud.CloudRunJobs(session, StaticTokens(), JOB, 120)
        live = hosted.LiveJobs(
            blobs, executions, None, 600, int(time()) + 600, metadata=metadata, slots=5
        )
        app = hosted.service()
        hosted.gateway_routes(app, lambda: live, KEY, JOB)
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://gateway") as client:
            yield live, client


async def stored(metadata, name: str) -> dict:
    data, _ = await metadata.read(name)
    return json.loads(data)


async def start(client, actor: str) -> httpx2.Response:
    return await client.post(API, headers=as_actor(actor), json={"mode": "live", "url": SEED})


@pytest.mark.parametrize(
    ("case", "outcome"),
    [
        ("cancelled_before_start", "cancelled"),
        ("cancelled_while_running", "cancelled"),
        ("succeeded", "succeeded"),
        ("failed", "failed"),
    ],
)
def test_recorded_run_states(live_modules, case, outcome):
    cloud, _ = live_modules
    assert cloud.execution_outcome(recorded(case)) == outcome


def condition(execution: dict, kind: str) -> dict:
    return next(item for item in execution["conditions"] if item["type"] == kind)


def still_reconciling(execution):
    execution["reconciling"] = True


def task_still_running(execution):
    execution["runningCount"] = 1


def cancelling(execution):
    condition(execution, "Completed").update(
        state="CONDITION_RECONCILING", executionReason="CANCELLING"
    )


def failed_while_cancelling(execution):
    condition(execution, "Completed")["executionReason"] = "CANCELLING"


def status_polling_error(execution):
    condition(execution, "Completed")["executionReason"] = "JOB_STATUS_SERVICE_POLLING_ERROR"


def deleted(execution):
    condition(execution, "Completed")["executionReason"] = "DELETED"


def no_execution_reason(execution):
    completed = condition(execution, "Completed")
    del completed["executionReason"]
    completed["reason"] = "CONTAINER_MISSING"


def pending(execution):
    condition(execution, "Completed")["state"] = "CONDITION_PENDING"


def cancel_not_observed(execution):
    execution["observedGeneration"] = "1"


def no_generation(execution):
    del execution["generation"], execution["observedGeneration"]


def no_completed_condition(execution):
    execution["conditions"] = [c for c in execution["conditions"] if c["type"] != "Completed"]


def two_completed_conditions(execution):
    execution["conditions"].append({"type": "Completed", "state": "CONDITION_RECONCILING"})


def no_conditions(execution):
    del execution["conditions"]


@pytest.mark.parametrize(
    "change",
    [
        still_reconciling,
        task_still_running,
        cancelling,
        failed_while_cancelling,
        status_polling_error,
        deleted,
        no_execution_reason,
        pending,
        cancel_not_observed,
        no_generation,
        no_completed_condition,
        two_completed_conditions,
        no_conditions,
    ],
)
def test_unclear_execution_without_completion_time_keeps_running(live_modules, change):
    cloud, _ = live_modules
    execution = recorded("cancelled_before_start")
    change(execution)
    assert cloud.execution_outcome(execution) == "running"


@pytest.mark.parametrize("phase", ["queued", "running", "cancelling"])
def test_executions_in_progress_keep_running(live_modules, phase):
    cloud, _ = live_modules
    assert cloud.execution_outcome(in_progress(phase)) == "running"


def test_pre_start_cancellation_releases_its_slot(live_modules, monkeypatch):
    cloud, _ = live_modules

    async def check():
        blobs, metadata = cloud.MemoryStore(), cloud.MemoryStore()
        async with (
            run_api(monkeypatch, cloud) as run,
            gateway(live_modules, blobs, metadata) as (
                _,
                client,
            ),
        ):
            started = await start(client, OWNER)
            assert started.status_code == 202, started.text
            job_id = started.json()["id"]
            cancel = await client.delete(f"{API}/{job_id}", headers=as_actor(OWNER))
            assert cancel.status_code == 202
            assert (cancel.json()["state"], cancel.json()["slot_held"]) == ("cancelling", True)

            # The same shape as civiscope-live-collect-5p88z and its stale reservation.
            (execution,) = run.cancelled
            assert run.phases[execution] == "cancelled_before_start"
            assert "completionTime" not in run.resource(execution)
            stale = await stored(metadata, f"job-{job_id}")
            assert (stale["state"], stale["phase"], stale["slot_held"]) == (
                "cancelling",
                "collecting",
                True,
            )
            assert (await stored(metadata, "control.json"))["active"] == [job_id]

            released = (await client.get(f"{API}/{job_id}", headers=as_actor(OWNER))).json()
            assert (released["state"], released["phase"], released["slot_held"]) == (
                "cancelled",
                "finished",
                False,
            )
            control = await stored(metadata, "control.json")
            assert control["active"] == []
            assert [actor for actor, _ in control["starts"]] == [OWNER]
            assert run.cancelled == [execution]

    asyncio.run(check())


def test_running_cancellation_keeps_its_slot_until_run_has_stopped_it(live_modules, monkeypatch):
    cloud, _ = live_modules

    async def check():
        blobs, metadata = cloud.MemoryStore(), cloud.MemoryStore()
        async with (
            run_api(monkeypatch, cloud) as run,
            gateway(live_modules, blobs, metadata) as (
                _,
                client,
            ),
        ):
            job_id = (await start(client, OWNER)).json()["id"]
            (execution,) = run.phases
            run.phases[execution] = "running"
            assert (await client.delete(f"{API}/{job_id}", headers=as_actor(OWNER))).json()[
                "slot_held"
            ]
            assert run.phases[execution] == "cancelling"
            for _ in range(3):
                polled = (await client.get(f"{API}/{job_id}", headers=as_actor(OWNER))).json()
                assert (polled["state"], polled["slot_held"]) == ("cancelling", True)

            # At capacity a start reaps every reservation, and still must not take this one.
            for number in range(4):
                assert (await start(client, participant(number))).status_code == 202
            refused = await start(client, participant(4))
            assert (refused.status_code, refused.json()["detail"]) == (429, "capacity")
            assert job_id in (await stored(metadata, "control.json"))["active"]

            run.phases[execution] = "cancelled_while_running"
            released = (await client.get(f"{API}/{job_id}", headers=as_actor(OWNER))).json()
            assert (released["state"], released["slot_held"]) == ("cancelled", False)
            assert (await start(client, participant(4))).status_code == 202

    asyncio.run(check())


def test_repeated_reconciliation_across_restarted_gateways(live_modules, monkeypatch):
    cloud, _ = live_modules

    async def check():
        blobs, metadata = cloud.MemoryStore(), cloud.MemoryStore()
        async with run_api(monkeypatch, cloud):
            async with gateway(live_modules, blobs, metadata) as (_, client):
                job_id = (await start(client, OWNER)).json()["id"]
                await client.delete(f"{API}/{job_id}", headers=as_actor(OWNER))
            # That gateway is gone. The reservation only lives in the metadata store now.
            before = await stored(metadata, f"job-{job_id}")
            starts = (await stored(metadata, "control.json"))["starts"]

            async with (
                gateway(live_modules, blobs, metadata) as (first, _),
                gateway(live_modules, blobs, metadata) as (second, _),
                gateway(live_modules, blobs, metadata) as (third, client),
            ):
                # Every gateway loads the stale record before any of them releases it.
                gateways = [live for live in (first, second, third) for _ in range(3)]
                records = [await live.get(job_id) for live in gateways]
                results = await asyncio.gather(
                    *(live.refresh(job) for live, job in zip(gateways, records, strict=True))
                )
                assert {(job["state"], job["slot_held"]) for job in results} == {
                    ("cancelled", False)
                }
                assert len({job["finished_at"] for job in results}) == 1
                _, generation = await metadata.read(f"job-{job_id}")
                _, control_generation = await metadata.read("control.json")
                for _ in range(3):
                    polled = await client.get(f"{API}/{job_id}", headers=as_actor(OWNER))
                    assert polled.json()["state"] == "cancelled"
                assert (await metadata.read(f"job-{job_id}"))[1] == generation
                assert (await metadata.read("control.json"))[1] == control_generation

            after = await stored(metadata, f"job-{job_id}")
            control = await stored(metadata, "control.json")
            assert control == {"active": [], "starts": starts}
            history = ("owner", "contributors", "versions", "captures", "addressed", "execution")
            assert [after[field] for field in history] == [before[field] for field in history]

    asyncio.run(check())


def test_all_five_slots_after_a_pre_start_cancellation(live_modules, monkeypatch):
    cloud, _ = live_modules

    async def check():
        blobs, metadata = cloud.MemoryStore(), cloud.MemoryStore()
        async with (
            run_api(monkeypatch, cloud) as run,
            gateway(live_modules, blobs, metadata) as (
                _,
                client,
            ),
        ):
            # The live check: one job cancelled before its task started and never polled again.
            stale = (await start(client, OWNER)).json()["id"]
            await client.delete(f"{API}/{stale}", headers=as_actor(OWNER))
            for number in range(4):
                assert (await start(client, participant(number))).status_code == 202
            assert len((await stored(metadata, "control.json"))["active"]) == 5

            # The fifth start finds capacity full, reaps the cancelled reservation and gets in.
            fifth = await start(client, participant(4))
            assert fifth.status_code == 202, fifth.text
            sixth = await start(client, participant(5))
            assert (sixth.status_code, sixth.json()["detail"]) == (429, "capacity")
            control = await stored(metadata, "control.json")
            assert len(control["active"]) == 5 and stale not in control["active"]
            assert (await stored(metadata, f"job-{stale}"))["state"] == "cancelled"

            # Cancel all five, some before their task started and some while it runs.
            jobs = list(control["active"])
            running = [name for name, phase in run.phases.items() if phase == "queued"][::2]
            for name in running:
                run.phases[name] = "running"
            owners = {job: (await stored(metadata, f"job-{job}"))["owner"] for job in jobs}
            for job in jobs:
                cancel = await client.delete(f"{API}/{job}", headers=as_actor(owners[job]))
                assert cancel.json()["state"] == "cancelling"
            for job in jobs:
                await client.get(f"{API}/{job}", headers=as_actor(owners[job]))
            assert len((await stored(metadata, "control.json"))["active"]) == len(running)
            for name in running:
                run.phases[name] = "cancelled_while_running"
            for job in jobs:
                await client.get(f"{API}/{job}", headers=as_actor(owners[job]))
            assert (await stored(metadata, "control.json"))["active"] == []

            # All five slots come back, together.
            again = await asyncio.gather(*(start(client, participant(10 + n)) for n in range(6)))
            assert sorted(response.status_code for response in again) == [202] * 5 + [429]
            control = await stored(metadata, "control.json")
            assert len(control["active"]) == 5
            assert len(control["starts"]) == 1 + 5 + 5

    asyncio.run(check())
