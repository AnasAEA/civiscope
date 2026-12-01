import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

URL = "https://public.wmo.int/news/public-article"
ORIGIN = "http://127.0.0.1:3018"
API = "/v1/demo/jobs"


def test_job_contract_bounds_cancellation_replay_and_unavailable_seed(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_runner import JobCancelled, Runner, create_app

    class FixtureRunner(Runner):
        async def command(self, job, stage, *args, input_data=b"", timeout):
            job.phase = stage
            if stage == "collecting":
                if args[-1].endswith("/unavailable"):
                    return b"unavailable"
                await job.cancel.wait()
                raise JobCancelled
            return json.dumps(
                {
                    "format": 1,
                    "run_result": {
                        "status": "blocked" if input_data == b"unavailable" else "partial"
                    },
                    "machine_version": None if input_data == b"unavailable" else {},
                }
            ).encode()

    runner = FixtureRunner({"wmo": b"saved run"}, 1, "test")
    with TestClient(create_app(runner, ORIGIN), base_url="http://127.0.0.1:8765") as client:

        def finish(job_id, state):
            for _ in range(100):
                result = client.get(f"{API}/{job_id}").json()
                if result["phase"] == "finished":
                    assert result["state"] == state
                    assert result["progress"] == 100
                    return result
                time.sleep(0.01)
            raise AssertionError("job did not finish")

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
        finish(live, "cancelled")
        replay = client.post(API, json={"mode": "replay", "replay": "wmo"}).json()["id"]
        assert finish(replay, "partial")["has_result"]
        assert client.get(f"{API}/{replay}/result").json()["format"] == 1
        failed = client.post(API, json={"mode": "live", "url": URL + "/unavailable"}).json()["id"]
        outcome = finish(failed, "failed")
        assert outcome["error"] == "seed_unavailable" and outcome["has_result"]
        assert client.get(f"{API}/{failed}/result").json()["run_result"]["status"] == "blocked"
