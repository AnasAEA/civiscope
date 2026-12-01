import asyncio
import json
import time
from copy import deepcopy
from pathlib import Path
from threading import Event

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
        retry_entered: asyncio.Event | None = None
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
                    "machine_version": {**IDENTITY, "machine_version_id": "mv-v1"},
                    "version_record_id": "vr-v1",
                    "evidence_requests": {"rules": {"version": "4"}, "requests": []},
                }
            ).encode()

        async def docker(self, *args):
            if self.hold_retry is not None and not self.hold_retry.is_set():
                assert self.retry_entered is not None
                self.retry_entered.set()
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

        # Hold the retry-cleanup task mid-flight so a second DELETE arrives while it is running.
        runner.allow_cleanup = True
        loop_ready = asyncio.Event()
        release = asyncio.Event()
        runner.retry_entered = loop_ready
        runner.hold_retry = release

        first = client.delete(f"{API}/{job_id}")
        assert first.status_code == 202 and first.json()["state"] == "cancelling"
        second = client.delete(f"{API}/{job_id}")
        assert second.status_code == 202 and second.json()["state"] == "cancelling"

        runner.hold_retry = None
        release.set()
        recovered = finish(client, job_id, "partial")
        assert not recovered["slot_held"]
        assert recovered["error"] is None
        assert recovered["has_result"]
        assert client.get(f"{API}/{job_id}/result").json()["version_record_id"] == "vr-v1"


def _html_page(title: str, body: str) -> str:
    return (
        f"<!doctype html><html><head><title>{title}</title></head>"
        f"<body><main>{body}</main></body></html>"
    )


def _synthetic_capture(monkeypatch, seed_url: str, routes: dict[str, str], investigation_id: str):
    async def get(fetcher, url, *, internal_path=None, **_):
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
    adapter = PublicLinkSource.for_seed(seed_url)
    req = AcquisitionRequest(
        run_id=f"run-{abs(hash(seed_url)) & 0xFFFFFFFF:08x}",
        investigation_id=investigation_id,
        seed_url=seed_url,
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
    return stored_payload(in_format(run, RunResultFormat.COMPATIBLE))


def test_v1_to_v2_contribution_reassembles_and_preserves_v1_on_failure(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_demo import analyze, reassemble
    from public_web_runner import JobFailure, Runner, create_app

    seed = "https://bulletin.civiscope-demo.org/articles/nitrate"
    contrib = "https://laboratory.civiscope-demo.org/articles/nitrate"
    failing = "https://laboratory.civiscope-demo.org/articles/unavailable"
    inv_id = "demo-v1v2test"
    v1_run = _synthetic_capture(
        monkeypatch,
        seed,
        {
            seed: _html_page(
                "River nitrate",
                "<p>The laboratory measured 48 micrograms of nitrate in the river "
                "on July 2, 2026.</p>",
            )
        },
        inv_id,
    )
    v2_contrib_run = _synthetic_capture(
        monkeypatch,
        contrib,
        {
            contrib: _html_page(
                "Laboratory nitrate results",
                "<p>The laboratory measured 29 micrograms of nitrate in the river "
                "on July 2, 2026.</p>",
            )
        },
        inv_id,
    )
    cleanup_entered = Event()
    release_cleanup = Event()

    class ReassemblyRunner(Runner):
        fail_reassemble = False

        async def verify_cleanup(self, job):
            if len(job.versions) == 2:
                cleanup_entered.set()
                assert await asyncio.to_thread(release_cleanup.wait, 5)
            return True

        async def command(self, job, stage, *args, input_data=b"", timeout):
            job.phase = stage
            if stage == "collecting":
                url = args[1]
                if url == failing:
                    raise JobFailure("collecting_failed")
                assert "--investigation-id" in args and inv_id in args
                assert "--single-page" in args
                return json.dumps(v2_contrib_run).encode()
            if args[0] == "analyze":
                bundle = analyze(json.loads(input_data), [])
                return json.dumps(
                    bundle, default=lambda item: item.model_dump(mode="json")
                ).encode()
            if args[0] == "reassemble":
                if self.fail_reassemble:
                    raise JobFailure("analyzing_failed")
                bundle = reassemble(json.loads(input_data))
                return json.dumps(
                    bundle, default=lambda item: item.model_dump(mode="json")
                ).encode()
            raise AssertionError(f"unexpected command: {args}")

    runner = ReassemblyRunner({"nitrate": json.dumps(v1_run).encode()}, 1, "test")
    with TestClient(create_app(runner, ORIGIN), base_url="http://127.0.0.1:8765") as client:
        job_id = client.post(API, json={"mode": "replay", "replay": "nitrate"}).json()["id"]
        v1_status = finish(client, job_id, "complete")
        assert v1_status["latest_version"] == 1
        assert len(v1_status["versions"]) == 1
        v1_bytes = client.get(f"{API}/{job_id}/result").content
        v1_bundle = json.loads(v1_bytes)
        v1_record_id = v1_bundle["version_record_id"]
        claim_req = next(
            r
            for r in v1_bundle["evidence_requests"]["requests"]
            if r["kind"] == "claim_primary_evidence"
        )
        request_id = claim_req["request_id"]
        assert claim_req["gap"]["state"] == "open"
        assert claim_req["candidate"]["state"] == "none"
        assert v1_bundle["claim_comparisons"]["contract"] == "claim-comparison-1"

        # Validation checks on /contribute.
        assert (
            client.post(
                f"{API}/{job_id}/contribute",
                json={"url": contrib + "?token=x", "evidence_request_id": request_id},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"{API}/{job_id}/contribute",
                json={"url": contrib, "evidence_request_id": "erq_nonexistent"},
            ).status_code
            == 404
        )

        # Failed contribution collection must preserve V1 intact.
        bad = client.post(
            f"{API}/{job_id}/contribute",
            json={"url": failing, "evidence_request_id": request_id},
        )
        assert bad.status_code == 202
        failed_status = finish(client, job_id, "failed")
        assert failed_status["error"] == "collecting_failed"
        assert failed_status["latest_version"] == 1
        assert client.get(f"{API}/{job_id}/result").content == v1_bytes
        assert client.get(f"{API}/{job_id}/versions/1").content == v1_bytes

        # Failed V2 reassembly must also preserve V1 intact.
        runner.fail_reassemble = True
        bad_v2 = client.post(
            f"{API}/{job_id}/contribute",
            json={"url": contrib, "evidence_request_id": request_id},
        )
        assert bad_v2.status_code == 202
        failed_v2 = finish(client, job_id, "failed")
        assert failed_v2["error"] == "analyzing_failed"
        assert failed_v2["latest_version"] == 1
        assert client.get(f"{API}/{job_id}/result").content == v1_bytes
        runner.fail_reassemble = False

        # Successful contribution publishes V2 with candidate_received and open gap.
        ok = client.post(
            f"{API}/{job_id}/contribute",
            json={"url": contrib, "evidence_request_id": request_id},
        )
        assert ok.status_code == 202
        try:
            assert cleanup_entered.wait(5)
            late_cancel = client.delete(f"{API}/{job_id}")
            assert late_cancel.status_code == 202
            assert late_cancel.json()["slot_held"]
        finally:
            release_cleanup.set()
        v2_status = finish(client, job_id, "complete")
        assert v2_status["latest_version"] == 2
        assert len(v2_status["versions"]) == 2
        assert client.get(f"{API}/{job_id}/versions/1").content == v1_bytes
        assert client.get(f"{API}/{job_id}/versions/{v1_record_id}").content == v1_bytes

        v2_bundle = client.get(f"{API}/{job_id}/versions/2").json()
        assert client.get(f"{API}/{job_id}/result").json() == v2_bundle
        assert v2_bundle["version_record_id"] != v1_record_id
        assert len(v2_bundle["run_result"]["artifacts"]) == 2
        updated = next(
            r for r in v2_bundle["evidence_requests"]["requests"] if r["request_id"] == request_id
        )
        assert updated["gap"]["state"] == "open"
        assert updated["candidate"]["state"] == "received"
        (candidate,) = updated["candidate"]["items"]
        assert candidate["basis"] == "addressed" and candidate["collection"] == "stored"
        transitions = {
            t["request_id"]: t for t in v2_bundle["evidence_requests"]["comparison"]["transitions"]
        }
        assert transitions[request_id]["change"] == "candidate_received"
        assert v2_bundle["claim_comparisons"]["contract"] == "claim-comparison-1"
        assert v2_bundle["claim_comparisons"]["version_record_id"] == v2_bundle["version_record_id"]
        assert any(
            c["claim"]["request_id"] == request_id
            for c in v2_bundle["claim_comparisons"]["comparisons"]
        )


def test_load_replays_rejects_policy_v1_and_accepts_policy_v2(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_runner import load_replays

    seed = "https://bulletin.civiscope-demo.org/articles/water"
    v2_capture = _synthetic_capture(
        monkeypatch,
        seed,
        {seed: _html_page("Water", "<p>Public water report.</p>")},
        "demo-v2check",
    )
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


def test_v1_v2_v3_history_redirects_failed_contribution_and_exact_spans(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    from public_web_demo import analyze, reassemble
    from public_web_runner import Runner, create_app

    seed = "https://bulletin.civiscope-demo.org/articles/nitrate"
    redirect_submitted = "https://laboratory.civiscope-demo.org/articles/nitrate"
    redirect_final = "https://laboratory.civiscope-demo.org/articles/nitrate-final"
    missing_url = "https://archive.civiscope-demo.org/articles/nitrate-missing"
    third_url = "https://agency.civiscope-demo.org/articles/nitrate-audit"
    inv_id = "demo-v1v2v3"

    v1_run = _synthetic_capture(
        monkeypatch,
        seed,
        {
            seed: _html_page(
                "River nitrate",
                "<p>The laboratory measured 48 micrograms of nitrate in the river "
                "on July 2, 2026.</p>",
            )
        },
        inv_id,
    )

    async def get_redirect(fetcher, url, *, internal_path=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = _html_page(
            "Laboratory nitrate final",
            "<p>The laboratory measured 29 micrograms of nitrate in the river on July 2, 2026.</p>",
        ).encode()
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=redirect_final,
            redirect_chain=(redirect_submitted,),
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=2,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get_redirect)
    adapter_v2 = PublicLinkSource.for_seed(redirect_submitted)
    req_v2 = AcquisitionRequest(
        run_id="run-v2redirect",
        investigation_id=inv_id,
        seed_url=redirect_submitted,
        source_policy=adapter_v2.policy.ref,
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
    v2_run = stored_payload(
        in_format(
            asyncio.run(
                collect(
                    req_v2,
                    sources={adapter_v2.policy.policy_id: adapter_v2},
                    boundary=public_boundary(),
                )
            ),
            RunResultFormat.COMPATIBLE,
        )
    )

    async def get_missing(fetcher, url, *, internal_path=None, **_):
        return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)

    monkeypatch.setattr(Fetcher, "get", get_missing)
    adapter_v3 = PublicLinkSource.for_seed(missing_url)
    req_v3 = AcquisitionRequest(
        run_id="run-v3missing",
        investigation_id=inv_id,
        seed_url=missing_url,
        source_policy=adapter_v3.policy.ref,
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
    v3_failed_run = stored_payload(
        in_format(
            asyncio.run(
                collect(
                    req_v3,
                    sources={adapter_v3.policy.policy_id: adapter_v3},
                    boundary=public_boundary(),
                )
            ),
            RunResultFormat.COMPATIBLE,
        )
    )
    assert v3_failed_run["artifacts"] == []

    v3_valid_run = _synthetic_capture(
        monkeypatch,
        third_url,
        {
            third_url: _html_page(
                "Agency nitrate audit",
                "<p>The regional agency audited the river nitrate sample in July 2026.</p>",
            )
        },
        inv_id,
    )

    class MultiVersionRunner(Runner):
        async def command(self, job, stage, *args, input_data=b"", timeout):
            job.phase = stage
            if stage == "collecting":
                url = args[1]
                if url == redirect_submitted:
                    return json.dumps(v2_run).encode()
                if url == missing_url:
                    return json.dumps(v3_failed_run).encode()
                if url == third_url:
                    return json.dumps(v3_valid_run).encode()
                raise AssertionError(f"unexpected url: {url}")
            if args[0] == "analyze":
                bundle = analyze(json.loads(input_data), [])
                return json.dumps(
                    bundle, default=lambda item: item.model_dump(mode="json")
                ).encode()
            if args[0] == "reassemble":
                bundle = reassemble(json.loads(input_data))
                return json.dumps(
                    bundle, default=lambda item: item.model_dump(mode="json")
                ).encode()
            raise AssertionError(f"unexpected command: {args}")

    def assert_exact_spans(bundle: dict) -> None:
        stored = {a["version_id"]: a["text"] for a in bundle["run_result"]["artifacts"]}
        for req_item in bundle["evidence_requests"]["requests"]:
            for ref in req_item["references"]:
                if ref.get("span") is not None and ref.get("quote") is not None:
                    span = ref["span"]
                    assert (
                        stored[ref["artifact_version_id"]][span["start"] : span["end"]]
                        == (ref["quote"])
                    )
        for comp in bundle["claim_comparisons"]["comparisons"]:
            for ev in comp["evidence"]:
                span = ev["span"]
                assert (
                    stored[span["artifact_version_id"]][span["start"] : span["end"]]
                    == (span["quote"])
                )

    runner = MultiVersionRunner({"nitrate": json.dumps(v1_run).encode()}, 1, "test")
    with TestClient(create_app(runner, ORIGIN), base_url="http://127.0.0.1:8765") as client:
        job_id = client.post(API, json={"mode": "replay", "replay": "nitrate"}).json()["id"]
        finish(client, job_id, "complete")
        v1_bytes = client.get(f"{API}/{job_id}/versions/1").content
        v1 = json.loads(v1_bytes)
        claim_req = next(
            r for r in v1["evidence_requests"]["requests"] if r["kind"] == "claim_primary_evidence"
        )
        req_id = claim_req["request_id"]
        assert_exact_spans(v1)

        # V2: redirected contribution maps submitted URL to the stored redirected artifact.
        assert (
            client.post(
                f"{API}/{job_id}/contribute",
                json={"url": redirect_submitted, "evidence_request_id": req_id},
            ).status_code
            == 202
        )
        finish(client, job_id, "complete")
        v2_bytes = client.get(f"{API}/{job_id}/versions/2").content
        v2 = json.loads(v2_bytes)
        assert (
            v2["machine_version"]["changes"]["previous_version_id"]
            == v1["machine_version"]["machine_version_id"]
        )
        v2_req = next(r for r in v2["evidence_requests"]["requests"] if r["request_id"] == req_id)
        assert v2_req["gap"]["state"] == "open"
        assert v2_req["candidate"]["state"] == "received"
        (v2_cand,) = v2_req["candidate"]["items"]
        assert v2_cand["basis"] == "addressed" and v2_cand["collection"] == "stored"
        assert v2_cand["artifact_version_id"] == v2_run["artifacts"][0]["version_id"]
        assert_exact_spans(v2)

        # Zero-artifact contribution is rejected explicitly without modifying V1 or V2.
        assert (
            client.post(
                f"{API}/{job_id}/contribute",
                json={"url": missing_url, "evidence_request_id": req_id},
            ).status_code
            == 202
        )
        rejected = finish(client, job_id, "failed")
        assert rejected["error"] == "seed_unavailable"
        assert rejected["latest_version"] == 2
        assert len(rejected["versions"]) == 2
        assert client.get(f"{API}/{job_id}/result").content == v2_bytes
        assert client.get(f"{API}/{job_id}/versions/1").content == v1_bytes
        assert client.get(f"{API}/{job_id}/versions/2").content == v2_bytes

        # V3: valid second contribution chains from V2 while preserving V1 and V2 byte-for-byte.
        assert (
            client.post(
                f"{API}/{job_id}/contribute",
                json={"url": third_url, "evidence_request_id": req_id},
            ).status_code
            == 202
        )
        v3_status = finish(client, job_id, "complete")
        assert v3_status["latest_version"] == 3
        assert len(v3_status["versions"]) == 3
        assert client.get(f"{API}/{job_id}/versions/1").content == v1_bytes
        assert client.get(f"{API}/{job_id}/versions/2").content == v2_bytes
        assert client.get(f"{API}/{job_id}/versions/{v1['version_record_id']}").content == v1_bytes
        assert client.get(f"{API}/{job_id}/versions/{v2['version_record_id']}").content == v2_bytes

        v3 = client.get(f"{API}/{job_id}/versions/3").json()
        assert (
            v3["machine_version"]["changes"]["previous_version_id"]
            == (v2["machine_version"]["machine_version_id"])
        )
        assert v3["version_record_id"] != v2["version_record_id"]
        assert len(v3["run_result"]["artifacts"]) == 3
        v3_req = next(r for r in v3["evidence_requests"]["requests"] if r["request_id"] == req_id)
        assert v3_req["gap"]["state"] == "open"
        assert len(v3_req["candidate"]["items"]) == 2
        assert all(item["collection"] == "stored" for item in v3_req["candidate"]["items"])
        assert_exact_spans(v3)

        # Direct hosted reassemble payload rejects zero-artifact contributions too.
        with pytest.raises(ValueError, match="zero stored artifacts"):
            reassemble(
                {
                    "runs": [v1_run, v3_failed_run],
                    "addressed": [{"request_id": req_id, "submitted_url": missing_url}],
                    "previous_version": v1["machine_version"],
                    "previous_evidence_requests": v1["evidence_requests"],
                    "previous_version_record_id": v1["version_record_id"],
                    "version_number": 2,
                }
            )
