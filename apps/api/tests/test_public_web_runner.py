import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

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
