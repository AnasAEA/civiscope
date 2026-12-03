"""Cloud Run entry points for the public-web investigation."""

import asyncio
import json
import os
import re
import sys
from contextlib import asynccontextmanager, suppress
from hmac import compare_digest
from random import uniform
from secrets import token_hex
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from public_web_cloud import (
    CloudError,
    CloudRunJobs,
    Executions,
    FirestoreStore,
    GcsStore,
    HostedSearchQuota,
    MetadataStore,
    RunRejected,
    Store,
    Tokens,
)
from public_web_demo import acquire, validate_capture

from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.acquisition.web_search import (
    DEFAULT_GLOBAL_DAILY_QUOTA,
    DEFAULT_GLOBAL_TOTAL_QUOTA,
    MAX_CLAIM_QUERIES,
)

ROOT = "/v1/demo"
STATE = "control.json"
READ_BUDGET = "request-budget.json"
DOWNLOAD_BUDGET = "download-budget.json"
MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024 * 1024
MAX_REQUESTS = 64_000
MAX_CAPTURE = 6_000_000
MAX_BUNDLE = 16_000_000
MAX_ANALYSIS_INPUT = 24_000_000
MAX_VERSIONS = 6
MAX_PARTICIPANTS = 12
MAX_STARTS_PER_HOUR = 12
MAX_HOSTED_SEARCH_TOTAL_QUOTA = 200
ANALYSIS_TIMEOUT = 45
JOB_TIMEOUT = 120
ACTIVE = {"running", "cancelling"}
ACTOR = re.compile(r"[a-f0-9]{32}")
REQUEST_ID = re.compile(r"erq_[a-f0-9]+")
RUN_APP = re.compile(r"https://[a-z0-9][a-z0-9.-]*\.run\.app")
SUPPORTED_SEARCH_PROVIDERS = frozenset({"tavily", "brave", "keyless-open", "openalex", "wikipedia"})


def encode(value: dict) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, default=lambda item: item.model_dump(mode="json")
    ).encode()


async def read_json(request: Request, limit: int) -> dict:
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "expected_json")
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > limit:
            raise HTTPException(413, "request_too_large")
        body.extend(part)
    try:
        value = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(422, "invalid_request") from None
    if not isinstance(value, dict):
        raise HTTPException(422, "invalid_request")
    return value


async def response_bytes(response: aiohttp.ClientResponse, limit: int) -> bytes:
    try:
        await response.content.readexactly(limit + 1)
    except asyncio.IncompleteReadError as error:
        return error.partial
    raise CloudError("response exceeded its byte limit")


def configured_origin(name: str) -> str:
    origin = os.environ[name]
    if not RUN_APP.fullmatch(origin):
        raise ValueError(f"{name} must be a canonical run.app HTTPS origin")
    return origin


def checked_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 2048 or normalize_url(value) != value:
        raise HTTPException(422, "invalid_public_url")
    try:
        if urlsplit(value).port not in (None, 443):
            raise ValueError("unexpected HTTPS port")
        PublicLinkSource.for_seed(value)
    except ValueError:
        raise HTTPException(422, "invalid_public_url") from None
    return value


def finished(job: dict, state: str, error: str | None = None) -> None:
    job.update(state=state, phase="finished", error=error, finished_at=time(), slot_held=False)


def summary(job: dict, actor: str | None = None) -> dict:
    phase = job["phase"]
    return {
        "id": job["id"],
        "mode": job["mode"],
        "state": job["state"],
        "phase": phase,
        "progress": {"queued": 0, "collecting": 25, "analyzing": 75, "finished": 100}[phase],
        "elapsed_seconds": round((job.get("finished_at") or time()) - job["started_at"], 2),
        "has_result": bool(job.get("result")),
        "error": job.get("error"),
        "slot_held": job["slot_held"],
        "can_manage_access": actor == job["owner"],
        "latest_version": len(job["versions"]) or None,
        "max_versions": MAX_VERSIONS,
        "max_contributors": MAX_PARTICIPANTS,
        "can_cancel": actor in (job["owner"], job["actor"]),
        "contributors": job["contributors"] if actor == job["owner"] else [],
        "versions": [
            {k: v for k, v in version.items() if k != "object"} for version in job["versions"]
        ],
    }


class LiveJobs:
    def __init__(
        self,
        store: Store,
        executions: Executions,
        analyze_bundle,
        limit: int,
        stop_at: int,
        *,
        metadata: MetadataStore | None = None,
        slots: int = 1,
        search_provider: str | None = None,
        search_quota: HostedSearchQuota | None = None,
        search_allowance: int = MAX_CLAIM_QUERIES,
    ):
        self.store = store
        self.metadata = metadata if metadata is not None else store
        self.slots = slots
        self.executions = executions
        self.analyze_bundle = analyze_bundle
        self.limit = limit
        self.stop_at = stop_at
        if search_provider is not None and search_provider not in SUPPORTED_SEARCH_PROVIDERS:
            raise ValueError(f"unsupported live search provider: {search_provider}")
        if not 0 <= search_allowance <= MAX_CLAIM_QUERIES:
            raise ValueError(f"search_allowance must be between 0 and {MAX_CLAIM_QUERIES}")
        self.search_provider = search_provider
        self.search_quota = search_quota
        self.search_allowance = search_allowance
        self.remaining_requests = 0
        self.budget_exhausted = False
        self.budget_lock = asyncio.Lock()

    async def admit(self) -> None:
        async with self.budget_lock:
            if time() >= self.stop_at:
                raise HTTPException(503, "live_window_closed")
            if self.budget_exhausted:
                raise HTTPException(429, "request_budget_exhausted")
            if not self.remaining_requests:
                for _ in range(8):
                    raw, generation = await self.metadata.read(READ_BUDGET)
                    used = json.loads(raw)["reserved"] if raw else 0
                    if used >= MAX_REQUESTS:
                        self.budget_exhausted = True
                        raise HTTPException(429, "request_budget_exhausted")
                    available = min(128, MAX_REQUESTS - used)
                    try:
                        await self.metadata.write(
                            READ_BUDGET,
                            encode({"reserved": used + available}),
                            generation=generation,
                        )
                    except FileExistsError:
                        continue
                    self.remaining_requests = available
                    break
                else:
                    raise HTTPException(503, "state_busy")
            self.remaining_requests -= 1

    async def control(self) -> dict:
        data, _ = await self.metadata.read(STATE)
        return json.loads(data) if data else {"starts": [], "active": []}

    async def get(self, job_id: str) -> dict:
        if not ACTOR.fullmatch(job_id):
            raise HTTPException(404, "unknown_job")
        data, _ = await self.metadata.read(f"job-{job_id}")
        if data is None:
            raise HTTPException(404, "unknown_job")
        return json.loads(data)

    async def change(self, job_id: str, update, *, capacity: bool = False):
        if not ACTOR.fullmatch(job_id):
            raise HTTPException(404, "unknown_job")
        job_name = f"job-{job_id}"
        names = (job_name, STATE) if capacity else (job_name,)
        for attempt in range(8):
            snapshots = await asyncio.gather(*(self.metadata.read(name) for name in names))
            job_data, job_generation = snapshots[0]
            control_data, generation = snapshots[1] if capacity else (None, "0")
            state = json.loads(control_data) if control_data else {"starts": [], "active": []}
            state["jobs"] = {job_id: json.loads(job_data)} if job_data else {}
            result = update(state)
            updated_job = state.pop("jobs").get(job_id)
            changes = {}
            if updated_job is not None and (data := encode(updated_job)) != job_data:
                changes[job_name] = (data, job_generation)
            if capacity and (data := encode(state)) != control_data:
                changes[STATE] = (data, generation)
            try:
                await self.metadata.commit(changes)
            except FileExistsError:
                await asyncio.sleep(uniform(0.01, 0.035) * (attempt + 1))
                continue
            return result
        raise HTTPException(503, "state_busy")

    async def bundle(self, name: str) -> bytes:
        data, _ = await self.store.read(name)
        if data is None:
            raise CloudError("missing stored bundle")
        return data

    async def download(self, name: str) -> Response:
        data = await self.bundle(name)
        for _ in range(8):
            raw, generation = await self.metadata.read(DOWNLOAD_BUDGET)
            used = json.loads(raw)["bytes"] if raw else 0
            if len(data) + used > MAX_DOWNLOAD_BYTES:
                raise HTTPException(429, "download_budget_exhausted")
            try:
                await self.metadata.write(
                    DOWNLOAD_BUDGET, encode({"bytes": used + len(data)}), generation=generation
                )
            except FileExistsError:
                continue
            return Response(data, media_type="application/json")
        raise HTTPException(503, "state_busy")

    @staticmethod
    def job(control: dict, job_id: str) -> dict:
        if not ACTOR.fullmatch(job_id) or job_id not in control["jobs"]:
            raise HTTPException(404, "unknown_job")
        return control["jobs"][job_id]

    @staticmethod
    def allowed(job: dict, actor: str) -> dict:
        if actor != job["owner"] and actor not in job["contributors"]:
            raise HTTPException(404, "unknown_job")
        return job

    async def access(self, job_id: str, owner: str, participant: str, grant: bool) -> dict:
        def update(control):
            job = self.allowed(self.job(control, job_id), owner)
            if job["owner"] != owner:
                raise HTTPException(403, "owner_required")
            members = job["contributors"]
            if grant and participant not in members and participant != owner:
                if len(members) >= MAX_PARTICIPANTS:
                    raise HTTPException(409, "participant_limit")
                members.append(participant)
            elif not grant and participant in members:
                members.remove(participant)
            return {"contributors": members}

        return await self.change(job_id, update)

    async def refresh(self, job: dict) -> dict:
        if not job["slot_held"] or not job.get("execution"):
            return job
        execution = await self.executions.get(job["execution"])
        if not execution.done:
            return job

        def release(control):
            current = self.job(control, job["id"])
            if current["operation"] == job["operation"] and current["slot_held"]:
                if current["state"] == "cancelling":
                    finished(current, "cancelled")
                elif current["state"] in ACTIVE:
                    stage = "analyzing" if current["phase"] == "analyzing" else "collecting"
                    finished(current, "failed", current.get("error") or f"{stage}_failed")
                current["slot_held"] = False
                control["active"].remove(current["id"])
            return current

        return await self.change(job["id"], release, capacity=True)

    async def reap(self, job_id: str) -> None:
        # A concurrent poll can release capacity while another request checks it.
        with suppress(aiohttp.ClientError, TimeoutError, CloudError):
            await self.refresh(await self.get(job_id))

    async def start(
        self, actor: str, url: str, job_id=None, request_id=None, version_record_id=None
    ) -> dict:
        existing = self.allowed(await self.get(job_id), actor) if job_id is not None else None
        if existing and existing["slot_held"]:
            existing = self.allowed(await self.refresh(existing), actor)
        control = await self.control()
        if len(control["active"]) >= self.slots:
            await asyncio.gather(*(self.reap(active) for active in control["active"]))
        version = len(existing["versions"]) if existing else 0
        if existing:
            if not version or version >= MAX_VERSIONS or existing["slot_held"]:
                raise HTTPException(409, "job_not_ready")
            latest = existing["versions"][-1]
            if str(latest["version_record_id"]) != version_record_id:
                raise HTTPException(409, "stale_version")
            published = json.loads(await self.bundle(latest["object"]))
            requests = (published.get("evidence_requests") or {}).get("requests", [])
            match = next((item for item in requests if item.get("request_id") == request_id), None)
            if match is None:
                raise HTTPException(404, "unknown_evidence_request")
            if (match.get("gap") or {}).get("state") != "open":
                raise HTTPException(409, "evidence_request_not_open")
            if url in {item["source_url"] for item in published["run_result"]["artifacts"]}:
                raise HTTPException(409, "source_already_present")
        else:
            job_id = uuid4().hex

        job_operation = token_hex(16)
        nonce = token_hex(32)
        now = time()

        def reserve(state):
            if now >= self.stop_at - JOB_TIMEOUT:
                raise HTTPException(503, "live_window_closed")
            if len(state["starts"]) >= self.limit:
                raise HTTPException(429, "run_budget_exhausted")
            if (
                sum(who == actor and at > now - 3600 for who, at in state["starts"])
                >= MAX_STARTS_PER_HOUR
            ):
                raise HTTPException(429, "actor_rate_limit", headers={"Retry-After": "3600"})
            if len(state["active"]) >= self.slots:
                raise HTTPException(429, "capacity", headers={"Retry-After": "5"})
            if existing:
                current = self.allowed(self.job(state, job_id), actor)
                if len(current["versions"]) != version or current["slot_held"]:
                    raise HTTPException(409, "job_not_ready")
            else:
                current = {
                    "id": job_id,
                    "owner": actor,
                    "contributors": [],
                    "versions": [],
                    "captures": [],
                    "addressed": [],
                }
                state["jobs"][job_id] = current
            current.update(
                actor=actor,
                operation=job_operation,
                nonce=nonce,
                state="running",
                mode="contribute" if existing else "live",
                execution=None,
                url=url,
                request_id=request_id,
                phase="queued",
                started_at=now,
                finished_at=None,
                slot_held=True,
                error=None,
            )
            state["active"].append(job_id)
            state["starts"].append([actor, now])
            return current

        reserved = await self.change(job_id, reserve, capacity=True)
        granted_provider: str | None = None
        granted_allowance = 0
        # Fail closed on missing or unavailable distributed quota; hyperlink-only stays active.
        if (
            not existing
            and self.search_provider
            and self.search_allowance > 0
            and self.search_quota is not None
        ):
            denied = await self.search_quota.reserve(self.search_allowance)
            if denied is None:
                granted_provider = self.search_provider
                granted_allowance = self.search_allowance
        collect_args = [
            "collect",
            job_id,
            job_operation,
            nonce,
            url,
            "single" if existing else "seed",
        ]
        if granted_provider and granted_allowance > 0:
            collect_args.extend([granted_provider, str(granted_allowance)])
        try:
            execution = await self.executions.start(collect_args)
        except RunRejected:

            def rejected(state):
                job = self.job(state, job_id)
                if job["operation"] == job_operation and not job["execution"]:
                    if job["state"] == "cancelling":
                        finished(job, "cancelled")
                    else:
                        finished(job, "failed", "collecting_failed")
                    state["active"].remove(job_id)
                return job

            return summary(await self.change(job_id, rejected, capacity=True), actor)
        except (aiohttp.ClientError, TimeoutError, ValueError, CloudError):
            # A timed-out start may still create a billable execution. Never replay it.
            return summary(reserved, actor)

        def record(state):
            job = self.job(state, job_id)
            if job["operation"] == job_operation:
                job["execution"] = execution
                job["search_provider"] = granted_provider
                job["search_allowance"] = granted_allowance
                if job["phase"] == "queued":
                    job["phase"] = "collecting"
            return job

        recorded = await self.change(job_id, record)
        if recorded["state"] == "cancelling":
            with suppress(aiohttp.ClientError, TimeoutError, CloudError):
                await self.executions.cancel(execution)
        return summary(recorded, actor)

    async def callback(
        self, job_id: str, nonce: str, operation: str, execution: str, capture: dict
    ):
        def accept(state):
            job = self.job(state, job_id)
            if not compare_digest(job["nonce"], nonce) or job["operation"] != operation:
                raise HTTPException(403, "invalid_callback")
            if job["state"] != "running" or job["phase"] == "analyzing":
                raise HTTPException(409, "job_not_ready")
            if job["execution"] and job["execution"] != execution:
                raise HTTPException(403, "invalid_execution")
            job.update(phase="analyzing", execution=execution)
            return job

        job = await self.change(job_id, accept)
        run = validate_capture(capture)
        if run.request.seed_url != job["url"] or run.request.investigation_id != f"demo-{job_id}":
            raise HTTPException(422, "capture_mismatch")
        saved = await asyncio.gather(*(self.bundle(name) for name in job["captures"]))
        runs = [json.loads(data) for data in saved] + [capture]
        addressed = [*job["addressed"]]
        if job["request_id"]:
            if not run.artifacts:

                def mark_unavailable(state):
                    current = self.job(state, job_id)
                    if current["operation"] == operation and current["state"] == "running":
                        current["error"] = "seed_unavailable"

                await self.change(job_id, mark_unavailable)
                raise HTTPException(422, "seed_unavailable")
            addressed.append({"request_id": job["request_id"], "submitted_url": job["url"]})
            previous = json.loads(await self.bundle(job["versions"][-1]["object"]))
            payload = {
                "runs": runs,
                "addressed": addressed,
                "version_number": len(runs),
                "previous_evidence_requests": previous["evidence_requests"],
                "previous_version": previous["machine_version"],
                "previous_version_record_id": previous["version_record_id"],
            }
        else:
            payload = {"capture": capture}

        bundle = await self.analyze_bundle(payload)
        if bundle.get("format") != 1:
            raise CloudError("analysis did not produce format 1")
        machine = bundle.get("machine_version")
        if job["request_id"] and not machine:
            raise CloudError("contribution did not produce a version")
        capture_name = f"data/{job_id}/{operation}/capture.json"
        bundle_name = f"data/{job_id}/{operation}/bundle.json"
        await self.store.write(capture_name, encode(capture), generation="0")
        await self.store.write(bundle_name, encode(bundle), generation="0")

        def publish(state):
            current = self.job(state, job_id)
            if current["operation"] != operation or current["state"] != "running":
                raise HTTPException(409, "job_not_ready")
            if machine:
                current["captures"].append(capture_name)
                current["addressed"] = addressed
                current["versions"].append(
                    {
                        "version": len(runs),
                        "version_record_id": bundle["version_record_id"],
                        "machine_version_id": machine["machine_version_id"],
                        "evidence_request_id": job["request_id"],
                        "submitted_url": job["url"] if job["request_id"] else None,
                        "object": bundle_name,
                    }
                )
            current["result"] = bundle_name
            status = "complete" if run.status.value == "complete" else "partial"
            finished(
                current, status if machine else "failed", None if machine else "seed_unavailable"
            )
            # Publication finishes first. Release the slot only after Run reports task termination.
            current["slot_held"] = True

        await self.change(job_id, publish)

    async def cancel(self, actor: str, job_id: str) -> dict:
        def mark(control):
            job = self.allowed(self.job(control, job_id), actor)
            if actor not in (job["owner"], job["actor"]):
                raise HTTPException(403, "cannot_cancel")
            if job["state"] in ACTIVE:
                job["state"] = "cancelling"
            return job

        job = await self.change(job_id, mark)
        if job["state"] == "cancelling" and job["execution"]:
            job = await self.refresh(job)
            if job["state"] == "cancelling":
                await self.executions.cancel(job["execution"])
        return summary(job, actor)


def gateway_routes(app: FastAPI, live, key: str, job_resource: str) -> None:
    async def actor(request: Request) -> str:
        # IAM admits the web and the collector. Only the web has this second credential.
        principal = request.headers.get("x-live-actor", "")
        if not compare_digest(
            request.headers.get("x-live-key", "").encode(), key.encode()
        ) or not ACTOR.fullmatch(principal):
            raise HTTPException(403, "invalid_caller")
        await live().admit()
        return principal

    async def status(request: Request, job_id: str) -> tuple[dict, str]:
        who = await actor(request)
        return live().allowed(await live().get(job_id), who), who

    @app.get(f"{ROOT}/replays")
    async def replays(request: Request):
        await actor(request)
        return {"replays": []}

    @app.post(f"{ROOT}/jobs", status_code=202)
    async def start(request: Request):
        who = await actor(request)
        body = await read_json(request, 4096)
        if body.keys() != {"mode", "url"} or body["mode"] != "live":
            raise HTTPException(422, "invalid_request")
        return await live().start(who, checked_url(body["url"]))

    @app.get(f"{ROOT}/jobs/{{job_id}}")
    async def job(request: Request, job_id: str):
        record, who = await status(request, job_id)
        return summary(await live().refresh(record), who)

    @app.delete(f"{ROOT}/jobs/{{job_id}}", status_code=202)
    async def cancel(request: Request, job_id: str):
        return await live().cancel(await actor(request), job_id)

    @app.post(f"{ROOT}/jobs/{{job_id}}/contribute", status_code=202)
    async def contribute(request: Request, job_id: str):
        who = await actor(request)
        body = await read_json(request, 4096)
        if body.keys() != {"url", "evidence_request_id", "version_record_id"}:
            raise HTTPException(422, "invalid_request")
        request_id = body["evidence_request_id"]
        if (
            not isinstance(request_id, str)
            or len(request_id) > 64
            or not REQUEST_ID.fullmatch(request_id)
        ):
            raise HTTPException(422, "invalid_request")
        record = body["version_record_id"]
        if not isinstance(record, str) or not re.fullmatch(r"[a-f0-9-]{36}", record):
            raise HTTPException(422, "invalid_request")
        return await live().start(who, checked_url(body["url"]), job_id, request_id, record)

    @app.post(f"{ROOT}/jobs/{{job_id}}/access")
    async def access(request: Request, job_id: str):
        who = await actor(request)
        body = await read_json(request, 4096)
        member = body.get("participant")
        action = body.get("action")
        if (
            not isinstance(member, str)
            or not ACTOR.fullmatch(member)
            or action not in ("grant", "revoke")
        ):
            raise HTTPException(422, "invalid_participant")
        return await live().access(job_id, who, member, action == "grant")

    @app.get(f"{ROOT}/jobs/{{job_id}}/result")
    async def result(request: Request, job_id: str):
        record, _ = await status(request, job_id)
        if not record.get("result"):
            raise HTTPException(409, record.get("error") or "job_not_ready")
        return await live().download(record["result"])

    @app.get(f"{ROOT}/jobs/{{job_id}}/versions")
    async def versions(request: Request, job_id: str):
        job_record, who = await status(request, job_id)
        record = summary(job_record, who)
        return {
            "job_id": job_id,
            "latest_version": record["latest_version"],
            "max_versions": record["max_versions"],
            "versions": record["versions"],
        }

    @app.get(f"{ROOT}/jobs/{{job_id}}/versions/{{version_ref}}")
    async def version(request: Request, job_id: str, version_ref: str):
        record, _ = await status(request, job_id)
        for item in record["versions"]:
            if version_ref in (str(item["version"]), item["version_record_id"]):
                return await live().download(item["object"])
        raise HTTPException(404, "unknown_version")

    @app.post("/internal/capture/{job_id}", status_code=204)
    async def callback(request: Request, job_id: str):
        operation = request.headers.get("x-live-operation", "")
        nonce = request.headers.get("x-live-nonce", "")
        execution = request.headers.get("x-live-execution", "")
        if (
            not ACTOR.fullmatch(operation)
            or not re.fullmatch(r"[a-f0-9]{64}", nonce)
            or not re.fullmatch(r"[a-z0-9-]{1,63}", execution)
        ):
            raise HTTPException(403, "invalid_callback")
        # Reject unauthenticated callers before reading the potentially large payload.
        record = await live().get(job_id)
        if not compare_digest(record["nonce"], nonce) or record["operation"] != operation:
            raise HTTPException(403, "invalid_callback")
        try:
            await live().callback(
                job_id,
                nonce,
                operation,
                f"{job_resource}/executions/{execution}",
                await read_json(request, MAX_CAPTURE),
            )
        except ValueError:
            raise HTTPException(422, "invalid_capture") from None
        return Response(status_code=204)


def service(lifespan=None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        try:
            response = await call_next(request)
        except (aiohttp.ClientError, TimeoutError, CloudError):
            response = JSONResponse({"detail": "live_backend_unavailable"}, status_code=503)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    return app


def _search_config_from_env() -> tuple[str | None, int, int, int]:
    """Validate optional hosted search configuration with a hard ceiling of 200 reserved calls."""
    search_provider = os.environ.get("LIVE_SEARCH_PROVIDER", "").strip() or None
    if search_provider is None:
        return None, 0, 0, 0
    if search_provider not in SUPPORTED_SEARCH_PROVIDERS:
        raise ValueError(f"unsupported live search provider: {search_provider}")
    search_allowance = int(os.environ.get("LIVE_SEARCH_ALLOWANCE", str(MAX_CLAIM_QUERIES)))
    if not 1 <= search_allowance <= MAX_CLAIM_QUERIES:
        raise ValueError(f"LIVE_SEARCH_ALLOWANCE must be between 1 and {MAX_CLAIM_QUERIES}")
    total_quota = int(os.environ.get("LIVE_SEARCH_TOTAL_QUOTA", str(DEFAULT_GLOBAL_TOTAL_QUOTA)))
    if not 1 <= total_quota <= MAX_HOSTED_SEARCH_TOTAL_QUOTA:
        raise ValueError(
            f"LIVE_SEARCH_TOTAL_QUOTA must be between 1 and {MAX_HOSTED_SEARCH_TOTAL_QUOTA}"
        )
    daily_quota = int(os.environ.get("LIVE_SEARCH_DAILY_QUOTA", str(DEFAULT_GLOBAL_DAILY_QUOTA)))
    if not 1 <= daily_quota <= total_quota:
        raise ValueError(f"LIVE_SEARCH_DAILY_QUOTA must be between 1 and {total_quota}")
    return search_provider, search_allowance, daily_quota, total_quota


def gateway_from_env() -> FastAPI:
    analyzer_origin = configured_origin("LIVE_ANALYZER_ORIGIN")
    resource = os.environ["LIVE_COLLECT_JOB"]
    key = os.environ["LIVE_PROXY_KEY"]
    limit = int(os.environ["LIVE_MAX_OPERATIONS"])
    stop_at = int(os.environ["LIVE_STOP_EPOCH"])
    slots = int(os.environ["LIVE_MAX_CONCURRENT"])
    if not re.fullmatch(r"[a-f0-9]{64}", key) or not 500 <= limit <= 750 or slots != 5:
        raise ValueError("invalid live proxy key or operation limit")
    search_provider, search_allowance, daily_quota, total_quota = _search_config_from_env()

    @asynccontextmanager
    async def lifespan(app):
        async with aiohttp.ClientSession(trust_env=False) as session:
            tokens = Tokens(session)

            async def analyze_bundle(payload):
                data = encode(payload)
                if len(data) > MAX_ANALYSIS_INPUT:
                    raise HTTPException(413, "analysis_too_large")
                async with session.post(
                    f"{analyzer_origin}/analyze",
                    data=data,
                    allow_redirects=False,
                    headers={
                        "Authorization": f"Bearer {await tokens.identity_token(analyzer_origin)}",
                        "Content-Type": "application/json",
                    },
                    timeout=aiohttp.ClientTimeout(total=60),
                ) as response:
                    if response.status != 200:
                        raise CloudError("analysis failed")
                    return json.loads(await response_bytes(response, MAX_BUNDLE))

            metadata = FirestoreStore(session, tokens, resource.split("/")[1])
            search_quota = (
                HostedSearchQuota(
                    metadata,
                    max_per_investigation=search_allowance,
                    max_global_daily=daily_quota,
                    max_global_total=total_quota,
                )
                if search_provider is not None
                else None
            )

            app.state.live = LiveJobs(
                GcsStore(session, tokens, os.environ["LIVE_BUCKET"]),
                CloudRunJobs(session, tokens, resource, JOB_TIMEOUT),
                analyze_bundle,
                limit,
                stop_at,
                metadata=metadata,
                slots=slots,
                search_provider=search_provider,
                search_quota=search_quota,
                search_allowance=search_allowance,
            )
            yield

    app = service(lifespan)
    gateway_routes(app, lambda: app.state.live, key, resource)
    return app


def analyzer_from_env() -> FastAPI:
    app = service()

    @app.post("/analyze")
    async def analyze_request(request: Request):
        payload = await read_json(request, MAX_ANALYSIS_INPUT)
        command = "analyze" if "capture" in payload else "reassemble"
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            os.path.join(os.path.dirname(__file__), "public_web_demo.py"),
            "--max-input-bytes",
            str(MAX_ANALYSIS_INPUT),
            command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(ANALYSIS_TIMEOUT):
                data, _ = await process.communicate(
                    encode(payload["capture"] if command == "analyze" else payload)
                )
        except TimeoutError:
            raise HTTPException(504, "analyzing_timeout") from None
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if process.returncode:
            raise HTTPException(422, "invalid_capture")
        if len(data) > MAX_BUNDLE:
            raise HTTPException(413, "analysis_too_large")
        return Response(data, media_type="application/json")

    return app


def _effective_search_grant(
    mode: str, search_provider: str | None, search_allowance: str
) -> tuple[str | None, int]:
    """Enforce reserved allowance and disable search on retries or duplicate task indices."""
    if mode != "seed" or not search_provider:
        return None, 0
    if search_provider not in SUPPORTED_SEARCH_PROVIDERS:
        raise ValueError(f"unsupported live search provider: {search_provider}")
    if not search_allowance.isdecimal():
        raise ValueError("search allowance must be a non-negative integer")
    allowance = min(MAX_CLAIM_QUERIES, int(search_allowance))
    if allowance <= 0:
        return None, 0
    # Cloud Run sets CLOUD_RUN_TASK_ATTEMPT > 0 on retries and CLOUD_RUN_TASK_INDEX > 0 on fan-out.
    # Fail closed on retries/duplicates so a single gateway reservation can never be spent twice.
    attempt = os.environ.get("CLOUD_RUN_TASK_ATTEMPT", "0")
    task_index = os.environ.get("CLOUD_RUN_TASK_INDEX", "0")
    if not attempt.isdecimal() or not task_index.isdecimal():
        return None, 0
    if int(attempt) > 0 or int(task_index) > 0:
        return None, 0
    return search_provider, allowance


async def collect_task(
    job_id: str,
    operation: str,
    nonce: str,
    url: str,
    mode: str,
    search_provider: str | None = None,
    search_allowance: str = "0",
) -> None:
    origin = configured_origin("LIVE_GATEWAY_ORIGIN")
    effective_provider, effective_allowance = _effective_search_grant(
        mode, search_provider, search_allowance
    )
    capture = await acquire(
        checked_url(url),
        investigation_id=f"demo-{job_id}",
        single_page=mode == "single",
        search_provider=effective_provider,
        search_allowance=effective_allowance if effective_provider else 0,
        optimized=True,
    )
    data = encode(capture)
    if len(data) > MAX_CAPTURE:
        raise CloudError("collection exceeds the capture limit")
    async with aiohttp.ClientSession(trust_env=False) as session:
        tokens = Tokens(session)
        async with session.post(
            f"{origin}/internal/capture/{job_id}",
            allow_redirects=False,
            data=data,
            timeout=aiohttp.ClientTimeout(total=80),
            headers={
                "Authorization": f"Bearer {await tokens.identity_token(origin)}",
                "Content-Type": "application/json",
                "X-Live-Operation": operation,
                "X-Live-Nonce": nonce,
                "X-Live-Execution": os.environ["CLOUD_RUN_EXECUTION"],
            },
        ) as response:
            if response.status != 204:
                raise CloudError(f"gateway callback {response.status}")


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    if command != "collect" or len(args) not in (5, 7):
        raise SystemExit(
            "expected collect with job, operation, nonce, seed URL, mode"
            " [and optional search provider + allowance]"
        )
    asyncio.run(collect_task(*args))
