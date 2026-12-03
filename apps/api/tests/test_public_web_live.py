"""Contract checks for the hosted gateway and the existing publication pipeline."""

import asyncio
import json
import os
from pathlib import Path
from time import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_public_web_runner import _html_page, _synthetic_capture

OWNER = "1" * 32
MEMBER = "2" * 32
STRANGER = "3" * 32
KEY = "4" * 64
JOB = "projects/example/locations/europe-west9/jobs/collect"
API = "/v1/demo/jobs"
SEED = "https://bulletin.civiscope-demo.org/articles/nitrate"
SOURCE = "https://laboratory.civiscope-demo.org/articles/nitrate"


def headers(actor):
    return {"X-Live-Key": KEY, "X-Live-Actor": actor}


@pytest.fixture
def live_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evaluation"))
    import public_web_cloud
    import public_web_live

    return public_web_cloud, public_web_live


def test_acl_restart_and_real_v1_to_v2(live_modules, monkeypatch):
    from public_web_demo import analyze, reassemble

    cloud, hosted = live_modules

    class TestExecution:
        args = None
        outcome = "running"
        count = 0

        async def start(self, args):
            self.args = args
            self.outcome = "running"
            self.count += 1
            return f"{JOB}/executions/collect-{self.count}"

        async def get(self, name):
            return cloud.Execution(name, self.outcome)

        async def cancel(self, name):
            self.outcome = "cancelled"

    async def publication(payload):
        if image := os.environ.get("LIVE_RELEASE_ANALYZER_IMAGE"):
            process = await asyncio.create_subprocess_exec(
                "docker",
                "run",
                "--rm",
                "-i",
                "--network",
                "none",
                "--entrypoint",
                "python",
                image,
                "-c",
                """
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from public_web_live import ANALYSIS_TIMEOUT

assert ANALYSIS_TIMEOUT == 45
request = Request(
    "http://127.0.0.1:8080/analyze",
    data=sys.stdin.buffer.read(),
    headers={"Content-Type": "application/json"},
)
with subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "public_web_live:analyzer_from_env",
     "--factory", "--port", "8080", "--no-access-log"],
    stdout=sys.stderr,
) as server:
    try:
        for attempt in range(100):
            try:
                with socket.create_connection(("127.0.0.1", 8080), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.1)
        with urlopen(request, timeout=50) as response:
            sys.stdout.buffer.write(response.read())
    finally:
        server.terminate()
""",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
            )
            data, _ = await process.communicate(hosted.encode(payload))
            assert process.returncode == 0
            bundle = json.loads(data)
            assert (
                bundle.get("comparison_profile", {}).get("used", "deterministic") == "deterministic"
            )
            version = 1 if "capture" in payload else 2
            print(f"Deployed deterministic analyzer published V{version} in isolation.")
            return bundle

        bundle = analyze(payload["capture"], []) if "capture" in payload else reassemble(payload)
        return json.loads(hosted.encode(bundle))

    store = cloud.MemoryStore()
    execution = TestExecution()
    state = hosted.LiveJobs(store, execution, publication, 3, int(time()) + 600)
    app = hosted.service()
    hosted.gateway_routes(app, lambda: state, KEY, JOB)

    def publish(client, capture, *, nonce=None):
        _, job_id, operation, reserved_nonce, _, _ = execution.args
        return client.post(
            f"/internal/capture/{job_id}",
            headers={
                "X-Live-Operation": operation,
                "X-Live-Nonce": nonce or reserved_nonce,
                "X-Live-Execution": f"collect-{execution.count}",
            },
            json=capture,
        )

    with TestClient(app) as client:
        assert client.get("/v1/demo/replays").status_code == 403
        created = client.post(API, headers=headers(OWNER), json={"mode": "live", "url": SEED})
        assert created.status_code == 202
        job_id = created.json()["id"]
        assert created.json()["can_manage_access"]
        endpoint = f"{API}/{job_id}"
        assert (
            client.post(
                API, headers=headers(MEMBER), json={"mode": "live", "url": SEED}
            ).status_code
            == 429
        )
        seed = _synthetic_capture(
            monkeypatch,
            SEED,
            {
                SEED: _html_page(
                    "River nitrate",
                    "<p>The laboratory measured 48 micrograms of nitrate in the river "
                    "on July 2, 2026.</p>",
                )
            },
            f"demo-{job_id}",
        )
        assert publish(client, seed, nonce="0" * 64).status_code == 403
        assert publish(client, seed).status_code == 204
        assert client.get(endpoint, headers=headers(OWNER)).json()["slot_held"]
        execution.outcome = "succeeded"
        assert not client.get(endpoint, headers=headers(OWNER)).json()["slot_held"]

        # A fresh gateway has no in-memory state and still sees the same immutable version.
        state = hosted.LiveJobs(store, execution, publication, 3, int(time()) + 600)
        original = client.get(f"{endpoint}/versions/1", headers=headers(OWNER))
        assert original.status_code == 200
        v1 = original.json()
        claim = next(
            r for r in v1["evidence_requests"]["requests"] if r["kind"] == "claim_primary_evidence"
        )
        contribution = {
            "url": SOURCE,
            "evidence_request_id": claim["request_id"],
            "version_record_id": v1["version_record_id"],
        }
        for suffix in (
            "",
            "/result",
            "/versions",
            "/versions/1",
            f"/versions/{v1['version_record_id']}",
        ):
            assert client.get(endpoint + suffix, headers=headers(STRANGER)).status_code == 404
        assert client.delete(endpoint, headers=headers(STRANGER)).status_code == 404
        assert (
            client.post(
                f"{endpoint}/contribute", headers=headers(STRANGER), json=contribution
            ).status_code
            == 404
        )
        acl = {"action": "grant", "participant": MEMBER}
        assert (
            client.post(f"{endpoint}/access", headers=headers(OWNER), json=acl).status_code == 200
        )
        assert client.get(endpoint, headers=headers(MEMBER)).status_code == 200
        assert not client.get(endpoint, headers=headers(MEMBER)).json()["can_manage_access"]
        assert (
            client.post(f"{endpoint}/access", headers=headers(MEMBER), json=acl).status_code == 403
        )

        started = client.post(f"{endpoint}/contribute", headers=headers(MEMBER), json=contribution)
        assert started.status_code == 202, started.text
        assert execution.args[-1] == "single"
        source = _synthetic_capture(
            monkeypatch,
            SOURCE,
            {
                SOURCE: _html_page(
                    "Laboratory nitrate results",
                    "<p>The laboratory measured 29 micrograms of nitrate in the river "
                    "on July 2, 2026.</p>",
                )
            },
            f"demo-{job_id}",
        )
        published = publish(client, source)
        assert published.status_code == 204, published.text
        execution.outcome = "succeeded"
        assert client.get(endpoint, headers=headers(MEMBER)).json()["latest_version"] == 2
        assert (
            client.get(f"{endpoint}/versions/1", headers=headers(OWNER)).content == original.content
        )
        v2 = client.get(f"{endpoint}/result", headers=headers(MEMBER)).json()
        updated = next(
            r for r in v2["evidence_requests"]["requests"] if r["request_id"] == claim["request_id"]
        )
        assert updated["candidate"]["state"] == "received"
        assert updated["gap"]["state"] == "open"
        assert v2["claim_comparisons"]["version_record_id"] == v2["version_record_id"]
        stale = client.post(f"{endpoint}/contribute", headers=headers(MEMBER), json=contribution)
        assert stale.status_code == 409 and stale.json()["detail"] == "stale_version"
        acl["action"] = "revoke"
        assert (
            client.post(f"{endpoint}/access", headers=headers(OWNER), json=acl).status_code == 200
        )
        assert client.get(f"{endpoint}/versions/2", headers=headers(MEMBER)).status_code == 404

        started = client.post(API, headers=headers(OWNER), json={"mode": "live", "url": SEED})
        ending = f"{API}/{started.json()['id']}"
        assert client.delete(ending, headers=headers(OWNER)).status_code == 202
        assert client.get(ending, headers=headers(OWNER)).json()["state"] == "cancelled"
        state = hosted.LiveJobs(store, execution, publication, 3, int(time()) + 600)
        failed = client.post(API, headers=headers(OWNER), json={"mode": "live", "url": SEED})
        assert failed.status_code == 429 and failed.json()["detail"] == "run_budget_exhausted"
        assert execution.count == 3


def test_metered_requests_and_downloads_survive_restart(live_modules, monkeypatch):
    cloud, hosted = live_modules
    monkeypatch.setattr(hosted, "MAX_REQUESTS", 2)
    monkeypatch.setattr(hosted, "MAX_DOWNLOAD_BYTES", 3)
    store = cloud.MemoryStore()

    async def check():
        first = hosted.LiveJobs(store, None, None, 1, int(time()) + 600)
        await first.admit()
        await store.write("bundle", b"xx", generation="0")
        assert (await first.download("bundle")).body == b"xx"
        second = hosted.LiveJobs(store, None, None, 1, int(time()) + 600)
        with pytest.raises(HTTPException, match="request_budget_exhausted"):
            await second.admit()
        with pytest.raises(HTTPException, match="download_budget_exhausted"):
            await second.download("bundle")

    asyncio.run(check())


def test_five_simultaneous_jobs_across_gateway_replacements(live_modules):
    cloud, hosted = live_modules

    class TestExecution:
        def __init__(self):
            self.outcomes = {}

        async def start(self, args):
            execution = f"{JOB}/executions/collect-{args[1]}"
            self.outcomes[execution] = "running"
            return execution

        async def get(self, name):
            return cloud.Execution(name, self.outcomes[name])

        async def cancel(self, name):
            self.outcomes[name] = "cancelled"

    async def verify():
        blobs = cloud.MemoryStore()
        metadata = cloud.MemoryStore()
        execution = TestExecution()
        stop = int(time()) + 600

        def gateway():
            return hosted.LiveJobs(blobs, execution, None, 600, stop, metadata=metadata, slots=5)

        starts = await asyncio.gather(
            *(gateway().start(f"{i:032x}", SEED) for i in range(10)),
            return_exceptions=True,
        )
        admitted = [attempt for attempt in starts if isinstance(attempt, dict)]
        blocked = [attempt for attempt in starts if isinstance(attempt, HTTPException)]
        assert len(admitted) == 5
        assert [response.detail for response in blocked] == ["capacity"] * 5
        restart = gateway()
        assert len((await restart.control())["active"]) == 5
        first = await restart.get(admitted[0]["id"])
        await restart.cancel(first["owner"], first["id"])
        await restart.start(OWNER, SEED)
        control = await gateway().control()
        assert len(control["active"]) == 5
        assert len(control["starts"]) == 6
        assert len(execution.outcomes) == 6
        assert (await gateway().get(first["id"]))["state"] == "cancelled"
        assert not blobs.objects

    asyncio.run(verify())


def test_public_directory_open_contributions_and_private_isolation(live_modules, monkeypatch):
    from public_web_demo import analyze, reassemble

    cloud, hosted = live_modules

    class TestExecution:
        args = None
        outcome = "running"
        count = 0

        async def start(self, args):
            self.args = args
            self.outcome = "running"
            self.count += 1
            return f"{JOB}/executions/collect-{self.count}"

        async def get(self, name):
            return cloud.Execution(name, self.outcome)

        async def cancel(self, name):
            self.outcome = "cancelled"

    async def publication(payload):
        bundle = analyze(payload["capture"], []) if "capture" in payload else reassemble(payload)
        return json.loads(hosted.encode(bundle))

    store = cloud.MemoryStore()
    execution = TestExecution()
    state = hosted.LiveJobs(store, execution, publication, 10, int(time()) + 600, slots=2)
    app = hosted.service()
    hosted.gateway_routes(app, lambda: state, KEY, JOB)
    anon = {"X-Live-Key": KEY}

    def publish_capture(client, capture):
        _, job_id, operation, reserved_nonce, _, _ = execution.args
        res = client.post(
            f"/internal/capture/{job_id}",
            headers={
                "X-Live-Operation": operation,
                "X-Live-Nonce": reserved_nonce,
                "X-Live-Execution": f"collect-{execution.count}",
            },
            json=capture,
        )
        assert res.status_code == 204, res.text
        execution.outcome = "succeeded"

    with TestClient(app) as client:
        # Anonymous cannot hit authenticated endpoints or start jobs
        assert client.get("/v1/demo/me/investigations", headers=anon).status_code == 403
        assert client.get("/v1/demo/me/contributions", headers=anon).status_code == 403
        assert client.post(API, headers=anon, json={"mode": "live", "url": SEED}).status_code == 403

        # Owner starts a private investigation (default visibility = private)
        created = client.post(API, headers=headers(OWNER), json={"mode": "live", "url": SEED})
        assert created.status_code == 202
        job_id = created.json()["id"]
        assert created.json()["visibility"] == "private"
        endpoint = f"{API}/{job_id}"

        # Cannot publish before a version exists
        assert (
            client.post(
                f"{endpoint}/visibility",
                headers=headers(OWNER),
                json={"visibility": "public_open"},
            ).status_code
            == 409
        )

        seed = _synthetic_capture(
            monkeypatch,
            SEED,
            {
                SEED: _html_page(
                    "River nitrate",
                    "<p>The laboratory measured 48 micrograms of nitrate in the river "
                    "on July 2, 2026.</p>",
                )
            },
            f"demo-{job_id}",
        )
        publish_capture(client, seed)
        assert not client.get(endpoint, headers=headers(OWNER)).json()["slot_held"]

        # Private job is invisible to anonymous/strangers and absent from the public directory
        assert client.get("/v1/demo/public/investigations", headers=anon).json() == {
            "investigations": []
        }
        for suffix in ("", "/result", "/versions", "/versions/1"):
            assert client.get(endpoint + suffix, headers=anon).status_code == 404
            assert client.get(endpoint + suffix, headers=headers(STRANGER)).status_code == 404
        assert (
            client.post(
                f"{endpoint}/visibility",
                headers=headers(STRANGER),
                json={"visibility": "public_open"},
            ).status_code
            == 404
        )

        # Owner publishes as public_read: readable anonymously, contributions closed to strangers
        pub_read = client.post(
            f"{endpoint}/visibility",
            headers=headers(OWNER),
            json={"visibility": "public_read", "title": "River nitrate study"},
        )
        assert pub_read.status_code == 200
        assert pub_read.json()["visibility"] == "public_read"

        directory = client.get("/v1/demo/public/investigations", headers=anon).json()[
            "investigations"
        ]
        assert len(directory) == 1
        assert directory[0]["id"] == job_id
        assert directory[0]["title"] == "River nitrate study"
        assert directory[0]["open_request_count"] >= 1
        assert "owner" not in directory[0] and "contributors" not in directory[0]

        anon_job = client.get(endpoint, headers=anon)
        assert anon_job.status_code == 200
        assert anon_job.json()["contributors"] == []
        assert not anon_job.json()["can_contribute"]
        assert client.get(f"{endpoint}/result", headers=anon).status_code == 200
        v1 = client.get(f"{endpoint}/versions/1", headers=anon).json()
        claim = next(
            r for r in v1["evidence_requests"]["requests"] if r["kind"] == "claim_primary_evidence"
        )
        contribution = {
            "url": SOURCE,
            "evidence_request_id": claim["request_id"],
            "version_record_id": v1["version_record_id"],
        }

        # Non-owner cannot change visibility on a public job (403) or contribute on public_read
        assert (
            client.post(
                f"{endpoint}/visibility",
                headers=headers(STRANGER),
                json={"visibility": "private"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"{endpoint}/contribute", headers=headers(STRANGER), json=contribution
            ).status_code
            == 403
        )

        # Owner opens to public_open: any registered citizen can contribute without an owner grant
        pub_open = client.post(
            f"{endpoint}/visibility",
            headers=headers(OWNER),
            json={"visibility": "public_open"},
        )
        assert pub_open.status_code == 200
        assert client.get(endpoint, headers=headers(STRANGER)).json()["can_contribute"]

        contrib_started = client.post(
            f"{endpoint}/contribute", headers=headers(STRANGER), json=contribution
        )
        assert contrib_started.status_code == 202, contrib_started.text
        source = _synthetic_capture(
            monkeypatch,
            SOURCE,
            {
                SOURCE: _html_page(
                    "Laboratory nitrate results",
                    "<p>The laboratory measured 29 micrograms of nitrate in the river "
                    "on July 2, 2026.</p>",
                )
            },
            f"demo-{job_id}",
        )
        publish_capture(client, source)
        assert not client.get(endpoint, headers=headers(STRANGER)).json()["slot_held"]

        # V2 published with pseudonymous attribution, immutable V1 preserved, directory updated
        v2_status = client.get(endpoint, headers=anon).json()
        assert v2_status["latest_version"] == 2
        assert v2_status["versions"][0]["contributed_by"] == "owner"
        assert v2_status["versions"][1]["contributed_by"].startswith("contributor_")
        assert STRANGER not in json.dumps(v2_status)
        assert OWNER not in json.dumps(v2_status)
        for forbidden in ("nonce", "operation", "execution", "object"):
            assert forbidden not in v2_status
            assert all(forbidden not in item for item in v2_status["versions"])
        assert client.get(f"{endpoint}/versions/1", headers=anon).json() == v1

        directory_v2 = client.get(
            "/v1/demo/public/investigations?open_only=true", headers=anon
        ).json()["investigations"]
        assert directory_v2[0]["latest_version"] == 2
        assert directory_v2[0]["stored_articles"] == 2

        # Personal history for owner and contributor
        owner_invs = client.get("/v1/demo/me/investigations", headers=headers(OWNER)).json()[
            "investigations"
        ]
        assert len(owner_invs) == 1 and owner_invs[0]["role"] == "owner"

        stranger_invs = client.get("/v1/demo/me/investigations", headers=headers(STRANGER)).json()[
            "investigations"
        ]
        assert len(stranger_invs) == 1 and stranger_invs[0]["role"] == "contributor"

        stranger_contribs = client.get(
            "/v1/demo/me/contributions", headers=headers(STRANGER)
        ).json()["contributions"]
        assert len(stranger_contribs) == 1
        assert stranger_contribs[0]["submitted_url"] == SOURCE
        assert stranger_contribs[0]["outcome"] == "published"
        assert stranger_contribs[0]["version"] == 2
        assert stranger_contribs[0]["accessible"] is True

        # Owner returns investigation to private: vanishes from directory, stranger loses access
        assert (
            client.post(
                f"{endpoint}/visibility",
                headers=headers(OWNER),
                json={"visibility": "private"},
            ).status_code
            == 200
        )
        assert client.get("/v1/demo/public/investigations", headers=anon).json() == {
            "investigations": []
        }
        assert client.get(endpoint, headers=anon).status_code == 404
        assert client.get(endpoint, headers=headers(STRANGER)).status_code == 404
        assert (
            client.get("/v1/demo/me/investigations", headers=headers(STRANGER)).json()[
                "investigations"
            ]
            == []
        )
        after_priv = client.get("/v1/demo/me/contributions", headers=headers(STRANGER)).json()[
            "contributions"
        ]
        assert after_priv[0]["accessible"] is False


def test_hardening_attribution_bounds_concurrency_and_quotas(live_modules, monkeypatch):
    cloud, hosted = live_modules
    monkeypatch.setattr(hosted, "MAX_PUBLIC_INDEX", 2)
    monkeypatch.setattr(hosted, "MAX_ACTOR_JOBS", 2)
    monkeypatch.setattr(hosted, "MAX_ACTOR_CONTRIBUTIONS", 2)
    monkeypatch.setattr(hosted, "MAX_STARTS_PER_HOUR", 2)

    # Pseudonymous contributor labels are stable within a job and unlinkable across jobs
    tag_a = hosted.public_contributor_label("a" * 32, OWNER, STRANGER)
    tag_b = hosted.public_contributor_label("b" * 32, OWNER, STRANGER)
    assert tag_a is not None and tag_b is not None
    assert tag_a.startswith("contributor_") and tag_b.startswith("contributor_")
    assert tag_a != tag_b
    assert STRANGER not in tag_a and STRANGER not in tag_b
    assert hosted.public_contributor_label("a" * 32, OWNER, OWNER) == "owner"

    # Bounded document growth for public index and actor history
    index: dict = {"investigations": {}}
    for idx in range(4):
        fake_job = {
            "id": f"{idx:032x}",
            "visibility": "public_open",
            "url": SEED,
            "state": "complete",
            "versions": [{"version": 1}],
            "started_at": 100 + idx,
            "finished_at": 200 + idx,
        }
        hosted.LiveJobs._apply_public_index(index, fake_job)
    assert len(index["investigations"]) == 2
    assert set(index["investigations"].keys()) == {f"{2:032x}", f"{3:032x}"}

    actor_rec: dict = {"jobs": [], "contributions": []}
    for idx in range(4):
        hosted.LiveJobs._apply_actor_event(
            actor_rec,
            {
                "job_id": f"{idx:032x}",
                "role": "contributor",
                "operation": f"op-{idx}",
                "url": SOURCE,
                "request_id": "erq_1234",
                "outcome": "published",
                "version": 2,
                "timestamp": 100 + idx,
            },
        )
    assert len(actor_rec["jobs"]) == 2
    assert len(actor_rec["contributions"]) == 2
    assert [c["operation"] for c in actor_rec["contributions"]] == ["op-2", "op-3"]

    # Atomic retry on Firestore commit conflict (FileExistsError) preserves consistency
    class FlakyStore(cloud.MemoryStore):
        def __init__(self):
            super().__init__()
            self.fail_once = True

        async def commit(self, changes):
            if self.fail_once and changes:
                self.fail_once = False
                raise FileExistsError("simulated concurrent write")
            await super().commit(changes)

    async def check_atomic_and_rate_limits():
        store = FlakyStore()

        class StubExec:
            async def start(self, args):
                return f"{JOB}/executions/e-{args[1]}"

            async def get(self, name):
                return cloud.Execution(name, "succeeded")

            async def cancel(self, name):
                return None

        live = hosted.LiveJobs(store, StubExec(), None, 10, int(time()) + 600, slots=5)
        first = await live.start(OWNER, SEED)
        assert not store.fail_once
        await live.start(OWNER, SEED)
        with pytest.raises(HTTPException) as exc:
            await live.start(OWNER, SEED)
        assert exc.value.status_code == 429 and exc.value.detail == "actor_rate_limit"
        assert len(await live.actor_investigations(OWNER)) == 2
        assert first["visibility"] == "private"

    asyncio.run(check_atomic_and_rate_limits())


def _directory_gateway(live_modules, monkeypatch):
    """A gateway on memory stores and a callback that publishes the nitrate page."""
    from public_web_demo import analyze, reassemble

    cloud, hosted = live_modules

    class TestExecution:
        args = None
        count = 0

        async def start(self, args):
            self.args = args
            self.count += 1
            return f"{JOB}/executions/collect-{self.count}"

        async def get(self, name):
            return cloud.Execution(name, "succeeded")

        async def cancel(self, name):
            return None

    async def publication(payload):
        bundle = analyze(payload["capture"], []) if "capture" in payload else reassemble(payload)
        return json.loads(hosted.encode(bundle))

    store = cloud.MemoryStore()
    execution = TestExecution()
    state = hosted.LiveJobs(store, execution, publication, 10, int(time()) + 600, slots=2)
    app = hosted.service()
    hosted.gateway_routes(app, lambda: state, KEY, JOB)

    def finish(client, job_id):
        _, _, operation, nonce, _, _ = execution.args
        page = _html_page(
            "River nitrate",
            "<p>The laboratory measured 48 micrograms of nitrate in the river on July 2, 2026.</p>",
        )
        capture = _synthetic_capture(monkeypatch, SEED, {SEED: page}, f"demo-{job_id}")
        res = client.post(
            f"/internal/capture/{job_id}",
            headers={
                "X-Live-Operation": operation,
                "X-Live-Nonce": nonce,
                "X-Live-Execution": f"collect-{execution.count}",
            },
            json=capture,
        )
        assert res.status_code == 204, res.text

    return hosted, store, state, app, finish


def _rewrite(hosted, store, name, change):
    data, generation = store.objects[name]
    value = change(json.loads(data))
    store.objects[name] = (hosted.encode(value), str(int(generation) + 1))


def _as_finished_by_older_gateway(hosted, store, job_id):
    """The state Firestore held on 2026-12-02 for jobs started public on the #165 gateway
    and finished by the e62c999 revision: versions but no directory and no index entry."""

    def strip(job):
        job.pop("directory", None)
        job["published_at"] = None
        for version in job["versions"]:
            version.pop("contributed_by", None)
            version.pop("created_at", None)
        return job

    def unlist(index):
        index["investigations"].pop(job_id, None)
        return index

    _rewrite(hosted, store, f"job-{job_id}", strip)
    _rewrite(hosted, store, hosted.PUBLIC_INDEX, unlist)


def test_a_public_job_finished_by_an_older_gateway_is_listed_after_reindex(
    live_modules, monkeypatch
):
    hosted, store, state, app, finish = _directory_gateway(live_modules, monkeypatch)
    anon = {"X-Live-Key": KEY}
    listing = "/v1/demo/public/investigations"

    with TestClient(app) as client:
        created = client.post(
            API,
            headers=headers(OWNER),
            json={"mode": "live", "url": SEED, "visibility": "public_open"},
        )
        job_id = created.json()["id"]
        finish(client, job_id)
        expected = client.get(listing, headers=anon).json()["investigations"][0]
        assert expected["open_request_count"] >= 1

        _as_finished_by_older_gateway(hosted, store, job_id)
        # What citizens saw: an empty directory, though the job is public by direct link.
        assert client.get(listing, headers=anon).json() == {"investigations": []}
        assert client.get(f"{listing}?open_only=true", headers=anon).json() == {
            "investigations": []
        }
        direct = client.get(f"{API}/{job_id}", headers=anon).json()
        assert direct["visibility"] == "public_open"
        assert direct["directory"]["open_request_count"] == 0

        before = dict(store.objects)
        preview = asyncio.run(state.reindex(job_id))
        assert store.objects == before
        assert preview["open_request_count"] == expected["open_request_count"]

        entry = asyncio.run(state.reindex(job_id, apply=True))
        listed = client.get(listing, headers=anon).json()["investigations"]
        assert [item["id"] for item in listed] == [job_id]
        for field in ("visibility", "title", "status", "open_request_count", "claim_request_count"):
            assert listed[0][field] == expected[field]
        assert listed[0]["stored_articles"] == expected["stored_articles"]
        assert entry["published_at"] == json.loads(store.objects[f"job-{job_id}"][0])["finished_at"]
        needs_evidence = client.get(f"{listing}?open_only=true", headers=anon).json()
        assert [item["id"] for item in needs_evidence["investigations"]] == [job_id]
        assert client.get(f"{API}/{job_id}", headers=headers(STRANGER)).json()["can_contribute"]

        # A second run finds nothing to change.
        after = dict(store.objects)
        asyncio.run(state.reindex(job_id, apply=True))
        assert store.objects == after


def test_reindex_never_publishes_a_private_job(live_modules, monkeypatch):
    hosted, store, state, app, finish = _directory_gateway(live_modules, monkeypatch)

    with TestClient(app) as client:
        job_id = client.post(
            API, headers=headers(OWNER), json={"mode": "live", "url": SEED}
        ).json()["id"]
        finish(client, job_id)
        _rewrite(hosted, store, f"job-{job_id}", lambda job: {**job, "directory": None})
        before = dict(store.objects)
        for apply in (False, True):
            with pytest.raises(HTTPException) as refused:
                asyncio.run(state.reindex(job_id, apply=apply))
            assert refused.value.detail == "not_public"
        assert store.objects == before
        assert client.get(f"{API}/{job_id}", headers={"X-Live-Key": KEY}).status_code == 404


def test_a_job_started_by_an_older_gateway_stays_private_when_finished_here(
    live_modules, monkeypatch
):
    hosted, store, state, app, finish = _directory_gateway(live_modules, monkeypatch)

    def as_started_by_older_gateway(job):
        for field in ("visibility", "title", "question", "published_at", "seed_url"):
            job.pop(field, None)
        return job

    with TestClient(app) as client:
        job_id = client.post(
            API, headers=headers(OWNER), json={"mode": "live", "url": SEED}
        ).json()["id"]
        _rewrite(hosted, store, f"job-{job_id}", as_started_by_older_gateway)
        finish(client, job_id)
        assert client.get("/v1/demo/public/investigations", headers={"X-Live-Key": KEY}).json() == {
            "investigations": []
        }
        assert client.get(f"{API}/{job_id}", headers={"X-Live-Key": KEY}).status_code == 404
        mine = client.get("/v1/demo/me/investigations", headers=headers(OWNER)).json()
        assert [(item["id"], item["visibility"]) for item in mine["investigations"]] == [
            (job_id, "private")
        ]
