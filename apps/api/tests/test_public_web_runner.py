import asyncio
import json
import time
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.contracts import AcquisitionBudget, AcquisitionRequest, FetchStatus
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload

URL = "https://public.wmo.int/news/public-article"
ORIGIN = "http://127.0.0.1:3018"
API = "/v1/demo/jobs"
IDENTITY = {"run_id": "run-captured", "investigation_id": "demo-captured"}


def captured_run(status):
    return json.dumps({"status": status, "request": IDENTITY}).encode()


def finish(client, job_id, state):
    for _ in range(100):
        result = client.get(f"{API}/{job_id}").json()
        if result["phase"] == "finished" and result["state"] == state:
            assert result["progress"] == 100
            return result
        time.sleep(0.01)
    raise AssertionError(f"job did not reach {state}: {result}")


def test_job_contract_bounds_cancellation_replay_and_unavailable_seed(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_runner import JobCancelled, Runner, create_app

    class FixtureRunner(Runner):
        async def command(self, job, stage, *args, input_data=b"", timeout):
            job.phase = stage
            if stage == "collecting":
                if args[-1].endswith("/unavailable"):
                    return captured_run("blocked")
                await job.cancel.wait()
                raise JobCancelled
            return json.dumps(
                {
                    "format": 1,
                    "run_result": json.loads(input_data),
                    "machine_version": None if input_data == captured_run("blocked") else IDENTITY,
                    "evidence_requests": {"rules": {"version": "4"}},
                }
            ).encode()

    runner = FixtureRunner({"wmo": captured_run("partial")}, 1, "test")
    with TestClient(create_app(runner, ORIGIN), base_url="http://127.0.0.1:8765") as client:
        assert client.get("/v1/demo/replays").json() == {"replays": ["wmo"]}
        assert client.post(API, json={"mode": "live", "url": URL + "?token=x"}).status_code == 422
        assert (
            client.post(API, json={"mode": "replay", "replay": "private/file"}).status_code == 404
        )
        assert (
            client.post(
                API, json={"mode": "live", "url": URL}, headers={"Origin": "https://elsewhere.org"}
            ).status_code
            == 403
        )
        response = client.post(API, json={"mode": "live", "url": URL})
        assert response.status_code == 202
        live = response.json()["id"]
        assert client.post(API, json={"mode": "replay", "replay": "wmo"}).status_code == 429
        assert client.get(f"{API}/{live}/result").status_code == 409
        assert client.delete(f"{API}/{live}").status_code == 202
        assert not finish(client, live, "cancelled")["slot_held"]
        replay = client.post(API, json={"mode": "replay", "replay": "wmo"}).json()["id"]
        assert finish(client, replay, "partial")["has_result"]
        assert client.get(f"{API}/{replay}/result").json()["format"] == 1
        failed = client.post(API, json={"mode": "live", "url": URL + "/unavailable"}).json()["id"]
        outcome = finish(client, failed, "failed")
        assert outcome["error"] == "seed_unavailable" and outcome["has_result"]
        assert client.get(f"{API}/{failed}/result").json()["run_result"]["status"] == "blocked"


def test_cancel_holds_slot_until_exact_resources_are_verified_absent(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_runner import JobCancelled, Runner, create_app

    unrelated = "civiscope-demo-unrelated"

    class FailedCleanupRunner(Runner):
        docker_available = False
        leave_resources = True
        containers = {unrelated}
        networks = {unrelated}
        removals = []

        async def command(self, job, stage, *args, input_data=b"", timeout):
            name = f"civiscope-demo-{job.id}-{stage}"
            job.resources.add(name)
            self.containers.add(name)
            self.networks.add(name)
            await job.cancel.wait()
            raise JobCancelled

        async def docker(self, *args):
            if not self.docker_available:
                return None
            resources = self.containers if args[0] == "container" else self.networks
            if args[1] == "ls":
                return "\n".join(sorted(resources)).encode()
            self.removals.append(args[-1])
            if not self.leave_resources:
                resources.discard(args[-1])
            return b""

    runner = FailedCleanupRunner({"wmo": captured_run("partial")}, 1, "test")
    with TestClient(create_app(runner, ORIGIN), base_url="http://127.0.0.1:8765") as client:
        job = client.post(API, json={"mode": "live", "url": URL}).json()["id"]
        name = f"civiscope-demo-{job}-collecting"
        assert client.delete(f"{API}/{job}").status_code == 202
        outcome = finish(client, job, "failed")
        assert outcome["error"] == "cleanup_unverified" and outcome["slot_held"]
        assert client.post(API, json={"mode": "replay", "replay": "wmo"}).status_code == 429
        runner.docker_available = True
        assert client.delete(f"{API}/{job}").status_code == 202
        assert finish(client, job, "failed")["slot_held"]
        assert runner.removals == [name, name]
        runner.leave_resources = False
        assert client.delete(f"{API}/{job}").status_code == 202
        assert not finish(client, job, "cancelled")["slot_held"]
        assert runner.removals == [name, name, name, name]
        assert runner.containers == runner.networks == {unrelated}


def test_repeated_delete_during_cleanup_retry_preserves_finished_result(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_runner import Runner, create_app

    class RetryCleanupRunner(Runner):
        allow_cleanup = False
        hold_retry: asyncio.Event | None = None
        containers = set()
        networks = set()

        async def command(self, job, stage, *args, input_data=b"", timeout):
            name = f"civiscope-demo-{job.id}-{stage}"
            job.resources.add(name)
            self.containers.add(name)
            self.networks.add(name)
            return json.dumps(
                {
                    "format": 1,
                    "run_result": json.loads(input_data),
                    "machine_version": IDENTITY,
                    "evidence_requests": {"rules": {"version": "4"}},
                }
            ).encode()

        async def docker(self, *args):
            if self.hold_retry is not None and not self.hold_retry.is_set():
                await self.hold_retry.wait()
            resources = self.containers if args[0] == "container" else self.networks
            if args[1] == "ls":
                return "\n".join(sorted(resources)).encode()
            if self.allow_cleanup:
                resources.discard(args[-1])
            return b""

    runner = RetryCleanupRunner({"wmo": captured_run("partial")}, 1, "test")
    with TestClient(create_app(runner, ORIGIN), base_url="http://127.0.0.1:8765") as client:
        job_id = client.post(API, json={"mode": "replay", "replay": "wmo"}).json()["id"]
        failed = finish(client, job_id, "failed")
        assert failed["error"] == "cleanup_unverified" and failed["slot_held"]
        assert failed["has_result"]

        runner.allow_cleanup = True
        release = asyncio.Event()
        runner.hold_retry = release
        assert client.delete(f"{API}/{job_id}").status_code == 202
        assert client.delete(f"{API}/{job_id}").status_code == 202
        runner.hold_retry = None
        release.set()

        recovered = finish(client, job_id, "partial")
        assert not recovered["slot_held"]
        assert recovered["error"] is None
        assert recovered["has_result"]
        assert client.get(f"{API}/{job_id}/result").json()["format"] == 1


def test_load_replays_rejects_policy_v1_and_accepts_policy_v2(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_runner import load_replays

    seed = "https://bulletin.civiscope-demo.org/articles/water"

    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = (
            b"<!doctype html><html><head><title>Water</title></head>"
            b"<body><main><p>Public water report.</p></main></body></html>"
        )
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
    req = AcquisitionRequest(
        run_id="run-v2check",
        investigation_id="demo-v2check",
        seed_url=seed,
        source_policy=adapter.policy.ref,
        max_depth=0,
        budget=AcquisitionBudget(
            max_page_fetches=1,
            max_discovery_requests=0,
            max_elapsed_seconds=22,
            max_concurrency=1,
            max_retries_per_url=0,
            max_response_bytes=1_000_000,
        ),
    )
    run = asyncio.run(
        collect(req, sources={adapter.policy.policy_id: adapter}, boundary=public_boundary())
    )
    v2_capture = stored_payload(in_format(run, RunResultFormat.COMPATIBLE))
    v2_path = tmp_path / "v2.json"
    v2_path.write_text(json.dumps(v2_capture))
    assert "current" in load_replays([f"current={v2_path}"])

    v1_capture = deepcopy(v2_capture)
    old_policy = {"policy_id": "public-link-demo", "version": "1"}
    v1_capture["request"]["source_policy"] = old_policy
    for item in (*v1_capture["acquisitions"], *(a["provenance"] for a in v1_capture["artifacts"])):
        item["source_policy"] = old_policy
    v1_path = tmp_path / "v1.json"
    v1_path.write_text(json.dumps(v1_capture))
    with pytest.raises(ValueError, match="replay legacy: .*collect it again"):
        load_replays([f"legacy={v1_path}"])
