"""Cloud Run entry points for the public-web investigation."""

import asyncio
import json
import os
import re
import sys
from contextlib import asynccontextmanager, suppress
from hashlib import sha256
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
from civiscope_api.acquisition.question_focus import QueryFocus, meaningful_question
from civiscope_api.acquisition.urls import normalize_url
from civiscope_api.acquisition.web_search import (
    DEFAULT_GLOBAL_DAILY_QUOTA,
    DEFAULT_GLOBAL_TOTAL_QUOTA,
    MAX_CLAIM_QUERIES,
)

ROOT = "/v1/demo"
STATE = "control.json"
PUBLIC_INDEX = "public-index.json"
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
MAX_PUBLIC_INDEX = 250
MAX_ACTOR_JOBS = 100
MAX_ACTOR_CONTRIBUTIONS = 200
ANALYSIS_TIMEOUT = 45
JOB_TIMEOUT = 120
ACTIVE = {"running", "cancelling"}
VISIBILITIES = ("private", "public_read", "public_open")
PUBLIC_VISIBILITIES = {"public_read", "public_open"}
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


def visibility_of(job: dict) -> str:
    value = job.get("visibility")
    return value if value in VISIBILITIES else "private"


def clean_label(value: object, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(422, "invalid_request")
    text = " ".join(value.split())
    if not text:
        return None
    if len(text) > limit:
        raise HTTPException(422, "invalid_request")
    return text


def directory_entry(job: dict, bundle: dict | None = None) -> dict:
    seed_url = job.get("seed_url") or job["url"]
    publisher = urlsplit(seed_url).hostname or ""
    existing = job.get("directory") or {}
    title = job.get("title") or existing.get("title")
    question = job.get("question") or existing.get("question")
    open_requests = existing.get("open_request_count", 0)
    claim_requests = existing.get("claim_request_count", 0)
    stored_articles = existing.get("stored_articles", 0)

    if bundle is not None:
        artifacts = (bundle.get("run_result") or {}).get("artifacts") or []
        stored_articles = len(artifacts)
        seed_artifact = next(
            (item for item in artifacts if item.get("source_url") == seed_url),
            artifacts[0] if artifacts else None,
        )
        if not title and seed_artifact:
            title = (seed_artifact.get("title") or "").strip() or None
        reqs = (bundle.get("evidence_requests") or {}).get("requests") or []
        open_reqs = [item for item in reqs if (item.get("gap") or {}).get("state") == "open"]
        open_requests = len(open_reqs)
        claim_open = [item for item in open_reqs if item.get("kind") == "claim_primary_evidence"]
        claim_requests = len(claim_open)
        if not question and claim_open:
            refs = claim_open[0].get("references") or []
            claim_ref = next((r for r in refs if r.get("role") == "claim_passage"), None)
            quote = (claim_ref or {}).get("quote") or claim_open[0].get("title")
            if isinstance(quote, str) and quote.strip():
                question = quote.strip()[:240]

    return {
        "id": job["id"],
        "visibility": visibility_of(job),
        "title": title or publisher or seed_url,
        "question": question,
        "seed_url": seed_url,
        "publisher": publisher,
        "status": job["state"],
        "latest_version": len(job["versions"]) or None,
        "open_request_count": open_requests,
        "claim_request_count": claim_requests,
        "stored_articles": stored_articles,
        "updated_at": job.get("finished_at") or job.get("started_at"),
        "published_at": job.get("published_at"),
    }


def public_contributor_label(job_id: str, owner: str, contributor: str | None) -> str | None:
    if not contributor:
        return None
    if contributor == owner:
        return "owner"
    digest = sha256(f"{job_id}:{contributor}".encode()).hexdigest()[:12]
    return f"contributor_{digest}"


def finished(job: dict, state: str, error: str | None = None) -> None:
    job.update(state=state, phase="finished", error=error, finished_at=time(), slot_held=False)


def summary(job: dict, actor: str | None = None) -> dict:
    phase = job["phase"]
    vis = visibility_of(job)
    is_owner = actor is not None and actor == job["owner"]
    is_member = is_owner or (actor is not None and actor in job["contributors"])
    saved_question = job.get("question")
    frozen = job.get("analysis_question")
    question_context = frozen or (
        {"question": saved_question, "question_ref": None} if saved_question else None
    )
    # Public readers already see the current submitted question. Only members can recover a
    # frozen question after the owner edits that wording.
    if not is_member and (
        vis not in PUBLIC_VISIBILITIES or (frozen and frozen["question"] != saved_question)
    ):
        question_context = None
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
        "visibility": vis,
        "can_manage_access": is_owner,
        "can_manage_visibility": is_owner,
        "can_contribute": actor is not None and (vis == "public_open" or is_member),
        "latest_version": len(job["versions"]) or None,
        "max_versions": MAX_VERSIONS,
        "max_contributors": MAX_PARTICIPANTS,
        "can_cancel": actor is not None and actor in (job["owner"], job["actor"]),
        "contributors": job["contributors"] if is_owner else [],
        "directory": job.get("directory") or directory_entry(job),
        "question_context": question_context,
        "versions": [
            {
                **{k: v for k, v in version.items() if k not in ("object", "contributed_by")},
                "contributed_by": public_contributor_label(
                    job["id"], job["owner"], version.get("contributed_by")
                ),
            }
            for version in job["versions"]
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
        question_findings: bool = False,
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
        self.question_findings = question_findings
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

    @staticmethod
    def _apply_public_index(index: dict, job: dict) -> dict:
        entries = index.setdefault("investigations", {})
        vis = visibility_of(job)
        if vis in PUBLIC_VISIBILITIES and bool(job.get("versions")):
            entries[job["id"]] = job.get("directory") or directory_entry(job)
            if len(entries) > MAX_PUBLIC_INDEX:
                ordered = sorted(
                    entries.items(),
                    key=lambda kv: kv[1].get("updated_at") or 0,
                    reverse=True,
                )
                index["investigations"] = dict(ordered[:MAX_PUBLIC_INDEX])
        else:
            entries.pop(job["id"], None)
        return index

    @staticmethod
    def _apply_actor_event(record: dict, event: dict) -> dict:
        jobs = record.setdefault("jobs", [])
        job_id = event["job_id"]
        if job_id in jobs:
            jobs.remove(job_id)
        jobs.append(job_id)
        if len(jobs) > MAX_ACTOR_JOBS:
            record["jobs"] = jobs[-MAX_ACTOR_JOBS:]
        if event.get("role") == "contributor" and event.get("request_id"):
            contribs = record.setdefault("contributions", [])
            op = event["operation"]
            ts = event.get("timestamp") or time()
            existing = next((c for c in contribs if c.get("operation") == op), None)
            entry = {
                "operation": op,
                "job_id": job_id,
                "evidence_request_id": event["request_id"],
                "submitted_url": event["url"],
                "outcome": event.get("outcome", "running"),
                "version": event.get("version"),
                "submitted_at": existing["submitted_at"] if existing else ts,
                "updated_at": ts,
            }
            if existing is not None:
                existing.update(entry)
            else:
                contribs.append(entry)
            if len(contribs) > MAX_ACTOR_CONTRIBUTIONS:
                record["contributions"] = contribs[-MAX_ACTOR_CONTRIBUTIONS:]
        return record

    async def change(
        self,
        job_id: str,
        update,
        *,
        capacity: bool = False,
        sync_public: bool = False,
        actor_event: dict | None = None,
    ):
        if not ACTOR.fullmatch(job_id):
            raise HTTPException(404, "unknown_job")
        job_name = f"job-{job_id}"
        names = [job_name]
        if capacity:
            names.append(STATE)
        if sync_public:
            names.append(PUBLIC_INDEX)
        actor_doc = f"actor-{actor_event['actor']}" if actor_event else None
        if actor_doc:
            names.append(actor_doc)
        for attempt in range(8):
            snapshots = await asyncio.gather(*(self.metadata.read(name) for name in names))
            snap_map = dict(zip(names, snapshots, strict=True))
            job_data, job_generation = snap_map[job_name]
            control_data, generation = snap_map[STATE] if capacity else (None, "0")
            state = json.loads(control_data) if control_data else {"starts": [], "active": []}
            state["jobs"] = {job_id: json.loads(job_data)} if job_data else {}
            result = update(state)
            updated_job = state.pop("jobs").get(job_id)
            changes = {}
            if updated_job is not None and (data := encode(updated_job)) != job_data:
                changes[job_name] = (data, job_generation)
            if capacity and (data := encode(state)) != control_data:
                changes[STATE] = (data, generation)
            if sync_public and updated_job is not None:
                pub_data, pub_gen = snap_map[PUBLIC_INDEX]
                pub_index = json.loads(pub_data) if pub_data else {"investigations": {}}
                new_pub = encode(self._apply_public_index(pub_index, updated_job))
                if new_pub != pub_data:
                    changes[PUBLIC_INDEX] = (new_pub, pub_gen)
            if actor_doc and actor_event is not None:
                act_data, act_gen = snap_map[actor_doc]
                act_rec = json.loads(act_data) if act_data else {"jobs": [], "contributions": []}
                event = dict(actor_event)
                if callable(event.get("outcome")):
                    event["outcome"] = event["outcome"](updated_job)
                new_act = encode(self._apply_actor_event(act_rec, event))
                if new_act != act_data:
                    changes[actor_doc] = (new_act, act_gen)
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

    @staticmethod
    def can_read(job: dict, actor: str | None) -> dict:
        if visibility_of(job) in PUBLIC_VISIBILITIES:
            return job
        if actor is None or (actor != job["owner"] and actor not in job["contributors"]):
            raise HTTPException(404, "unknown_job")
        return job

    @staticmethod
    def can_contribute(job: dict, actor: str) -> dict:
        vis = visibility_of(job)
        if vis == "public_open":
            return job
        if actor == job["owner"] or actor in job["contributors"]:
            return job
        if vis == "public_read":
            raise HTTPException(403, "contributions_closed")
        raise HTTPException(404, "unknown_job")

    async def public_investigations(self, *, open_only: bool = False) -> list[dict]:
        raw, _ = await self.metadata.read(PUBLIC_INDEX)
        if not raw:
            return []
        entries = list((json.loads(raw).get("investigations") or {}).values())
        items = [
            item
            for item in entries
            if item.get("visibility") in PUBLIC_VISIBILITIES
            and (not open_only or (item.get("open_request_count") or 0) > 0)
        ]
        items.sort(key=lambda item: item.get("updated_at") or 0, reverse=True)
        return items

    async def actor_investigations(self, actor: str) -> list[dict]:
        raw, _ = await self.metadata.read(f"actor-{actor}")
        if not raw:
            return []
        job_ids = json.loads(raw).get("jobs") or []
        results = []
        for job_id in job_ids:
            try:
                job = await self.get(job_id)
                self.can_read(job, actor)
            except HTTPException:
                continue
            entry = dict(job.get("directory") or directory_entry(job))
            entry["role"] = "owner" if job["owner"] == actor else "contributor"
            entry["can_contribute"] = (
                visibility_of(job) == "public_open"
                or job["owner"] == actor
                or actor in job["contributors"]
            )
            results.append(entry)
        results.sort(key=lambda item: item.get("updated_at") or 0, reverse=True)
        return results

    async def actor_contributions(self, actor: str) -> list[dict]:
        raw, _ = await self.metadata.read(f"actor-{actor}")
        if not raw:
            return []
        contribs = list(json.loads(raw).get("contributions") or [])
        items = []
        for entry in contribs:
            accessible = False
            try:
                job = await self.get(entry["job_id"])
                self.can_read(job, actor)
                accessible = True
            except HTTPException:
                accessible = False
            items.append(
                {**{k: v for k, v in entry.items() if k != "operation"}, "accessible": accessible}
            )
        items.sort(key=lambda item: item.get("submitted_at") or 0, reverse=True)
        return items

    async def set_visibility(
        self,
        job_id: str,
        owner: str,
        visibility: str,
        *,
        title: str | None = None,
        question: str | None = None,
    ) -> dict:
        if visibility not in VISIBILITIES:
            raise HTTPException(422, "invalid_visibility")

        def update(control):
            job = self.can_read(self.job(control, job_id), owner)
            if job["owner"] != owner:
                raise HTTPException(403, "owner_required")
            if visibility in PUBLIC_VISIBILITIES and not job.get("versions"):
                raise HTTPException(409, "job_not_ready")
            job["visibility"] = visibility
            if title is not None:
                job["title"] = title
            if question is not None:
                job["question"] = question
            if visibility in PUBLIC_VISIBILITIES and not job.get("published_at"):
                job["published_at"] = time()
            job["directory"] = directory_entry(job)
            return job

        updated = await self.change(job_id, update, sync_public=True)
        return summary(updated, owner)

    async def reindex(self, job_id: str, *, apply: bool = False) -> dict:
        """List a finished public job the way publish() does, from its latest stored bundle.

        A job started public here but finished by an older gateway revision (one without the
        public index) has versions but no directory, so it never reached the index. This never
        changes visibility: a private job is refused. Without apply nothing is written.
        """
        job = await self.get(job_id)
        if visibility_of(job) not in PUBLIC_VISIBILITIES:
            raise HTTPException(409, "not_public")
        if job["phase"] != "finished" or not job["versions"]:
            raise HTTPException(409, "job_not_ready")
        latest = job["versions"][-1]["object"]
        bundle = json.loads(await self.bundle(latest))

        def update(control):
            current = self.job(control, job_id)
            if visibility_of(current) not in PUBLIC_VISIBILITIES:
                raise HTTPException(409, "not_public")
            if current["phase"] != "finished" or current["versions"][-1]["object"] != latest:
                raise HTTPException(409, "job_not_ready")
            if not current.get("published_at"):
                # The older revision never recorded when the first version went out.
                current["published_at"] = current.get("finished_at") or time()
            current["directory"] = directory_entry(current, bundle)
            return current

        if not apply:
            return update({"jobs": {job_id: json.loads(encode(job))}})["directory"]
        return (await self.change(job_id, update, sync_public=True))["directory"]

    async def access(self, job_id: str, owner: str, participant: str, grant: bool) -> dict:
        def update(control):
            job = self.can_read(self.job(control, job_id), owner)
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
        self,
        actor: str,
        url: str,
        job_id=None,
        request_id=None,
        version_record_id=None,
        *,
        visibility: str = "private",
        title: str | None = None,
        question: str | None = None,
    ) -> dict:
        if visibility not in VISIBILITIES:
            raise HTTPException(422, "invalid_visibility")
        existing = (
            self.can_contribute(await self.get(job_id), actor) if job_id is not None else None
        )
        if existing and existing["slot_held"]:
            existing = self.can_contribute(await self.refresh(existing), actor)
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
                current = self.can_contribute(self.job(state, job_id), actor)
                if len(current["versions"]) != version or current["slot_held"]:
                    raise HTTPException(409, "job_not_ready")
            else:
                current = {
                    "id": job_id,
                    "owner": actor,
                    "visibility": visibility,
                    "seed_url": url,
                    "title": title,
                    "question": question,
                    "published_at": None,
                    "contributors": [],
                    "versions": [],
                    "captures": [],
                    "addressed": [],
                }
                state["jobs"][job_id] = current
            if self.question_findings and "analysis_question" not in current:
                saved_question = current.get("question")
                current["analysis_question"] = (
                    {"question": saved_question, "question_ref": token_hex(16)}
                    if saved_question
                    else None
                )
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

        reserved = await self.change(
            job_id,
            reserve,
            capacity=True,
            actor_event={
                "actor": actor,
                "job_id": job_id,
                "role": "contributor" if existing else "owner",
                "operation": job_operation,
                "url": url,
                "request_id": request_id,
                "outcome": "running",
                "timestamp": now,
            },
        )
        analysis_question = reserved.get("analysis_question")
        focus = None
        if (
            not existing
            and analysis_question
            and meaningful_question(analysis_question["question"])
        ):
            focus = QueryFocus.from_question(analysis_question["question"])
        granted_provider: str | None = None
        granted_allowance = 0
        # Fail closed on missing or unavailable distributed quota; hyperlink-only stays active.
        if (
            focus is not None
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
        if focus is not None:
            # Task overrides are visible in Cloud Run. Only closed-vocabulary codes go here.
            collect_args.extend([granted_provider or "", str(granted_allowance), focus.argument()])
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

            failed_job = await self.change(
                job_id,
                rejected,
                capacity=True,
                actor_event={
                    "actor": actor,
                    "job_id": job_id,
                    "role": "contributor" if existing else "owner",
                    "operation": job_operation,
                    "url": url,
                    "request_id": request_id,
                    "outcome": lambda j: j["state"],
                },
            )
            return summary(failed_job, actor)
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

                await self.change(
                    job_id,
                    mark_unavailable,
                    actor_event={
                        "actor": job["actor"],
                        "job_id": job_id,
                        "role": "contributor",
                        "operation": operation,
                        "url": job["url"],
                        "request_id": job["request_id"],
                        "outcome": "failed",
                    },
                )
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

        analysis_question = job.get("analysis_question")
        if analysis_question:
            payload["question_context"] = analysis_question
        bundle = await self.analyze_bundle(payload)
        if bundle.get("format") != 1:
            raise CloudError("analysis did not produce format 1")
        machine = bundle.get("machine_version")
        if analysis_question and machine:
            findings = bundle.get("question_findings") or {}
            if (
                findings.get("question_ref") != analysis_question["question_ref"]
                or findings.get("version_record_id") != bundle.get("version_record_id")
                or findings.get("machine_version_id") != machine["machine_version_id"]
            ):
                raise CloudError("question findings do not match the publication")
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
                current.setdefault("seed_url", job["url"])
                current["captures"].append(capture_name)
                current["addressed"] = addressed
                record = {
                    "version": len(runs),
                    "version_record_id": bundle["version_record_id"],
                    "machine_version_id": machine["machine_version_id"],
                    "evidence_request_id": job["request_id"],
                    "submitted_url": job["url"] if job["request_id"] else None,
                    "contributed_by": job["actor"],
                    "created_at": time(),
                    "object": bundle_name,
                }
                # Which question retrieval produced this version. Its findings all say method
                # version "1", so without this two releases could not be told apart.
                if method := (bundle.get("question_retrieval") or {}).get("method"):
                    record["question_retrieval_method"] = method
                current["versions"].append(record)
                if visibility_of(current) in PUBLIC_VISIBILITIES and not current.get(
                    "published_at"
                ):
                    current["published_at"] = time()
            current["result"] = bundle_name
            status = "complete" if run.status.value == "complete" else "partial"
            finished(
                current, status if machine else "failed", None if machine else "seed_unavailable"
            )
            current["directory"] = directory_entry(current, bundle if machine else None)
            # Publication finishes first. Release the slot only after Run reports task termination.
            current["slot_held"] = True
            return current

        await self.change(
            job_id,
            publish,
            sync_public=True,
            actor_event={
                "actor": job["actor"],
                "job_id": job_id,
                "role": "contributor" if job["request_id"] else "owner",
                "operation": operation,
                "url": job["url"],
                "request_id": job["request_id"],
                "outcome": "published" if machine else "failed",
                "version": len(runs) if machine else None,
            },
        )

    async def cancel(self, actor: str, job_id: str) -> dict:
        def mark(control):
            job = self.can_read(self.job(control, job_id), actor)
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
    async def caller_actor(request: Request, *, required: bool = True) -> str | None:
        # IAM admits the web and the collector. Only the web has this second credential.
        if not compare_digest(request.headers.get("x-live-key", "").encode(), key.encode()):
            raise HTTPException(403, "invalid_caller")
        principal = request.headers.get("x-live-actor", "")
        if not principal:
            if required:
                raise HTTPException(403, "invalid_caller")
            await live().admit()
            return None
        if not ACTOR.fullmatch(principal):
            raise HTTPException(403, "invalid_caller")
        await live().admit()
        return principal

    async def actor(request: Request) -> str:
        who = await caller_actor(request, required=True)
        assert who is not None
        return who

    async def status(request: Request, job_id: str) -> tuple[dict, str | None]:
        who = await caller_actor(request, required=False)
        return live().can_read(await live().get(job_id), who), who

    @app.get(f"{ROOT}/replays")
    async def replays(request: Request):
        await actor(request)
        return {"replays": []}

    @app.get(f"{ROOT}/public/investigations")
    async def public_investigations(request: Request, open_only: bool = False):
        await caller_actor(request, required=False)
        return {"investigations": await live().public_investigations(open_only=open_only)}

    @app.get(f"{ROOT}/me/investigations")
    async def my_investigations(request: Request):
        who = await actor(request)
        return {"investigations": await live().actor_investigations(who)}

    @app.get(f"{ROOT}/me/contributions")
    async def my_contributions(request: Request):
        who = await actor(request)
        return {"contributions": await live().actor_contributions(who)}

    @app.post(f"{ROOT}/jobs", status_code=202)
    async def start(request: Request):
        who = await actor(request)
        body = await read_json(request, 4096)
        allowed_keys = {"mode", "url", "visibility", "title", "question"}
        if (
            not set(body.keys()).issubset(allowed_keys)
            or "mode" not in body
            or "url" not in body
            or body["mode"] != "live"
        ):
            raise HTTPException(422, "invalid_request")
        visibility = body.get("visibility", "private")
        if not isinstance(visibility, str) or visibility not in VISIBILITIES:
            raise HTTPException(422, "invalid_visibility")
        return await live().start(
            who,
            checked_url(body["url"]),
            visibility=visibility,
            title=clean_label(body.get("title"), 160),
            question=clean_label(body.get("question"), 280),
        )

    @app.get(f"{ROOT}/jobs/{{job_id}}")
    async def job(request: Request, job_id: str):
        record, who = await status(request, job_id)
        return summary(await live().refresh(record), who)

    @app.delete(f"{ROOT}/jobs/{{job_id}}", status_code=202)
    async def cancel(request: Request, job_id: str):
        return await live().cancel(await actor(request), job_id)

    @app.post(f"{ROOT}/jobs/{{job_id}}/visibility")
    async def visibility(request: Request, job_id: str):
        who = await actor(request)
        body = await read_json(request, 4096)
        if (
            not set(body.keys()).issubset({"visibility", "title", "question"})
            or "visibility" not in body
        ):
            raise HTTPException(422, "invalid_request")
        vis = body["visibility"]
        if not isinstance(vis, str) or vis not in VISIBILITIES:
            raise HTTPException(422, "invalid_visibility")
        return await live().set_visibility(
            job_id,
            who,
            vis,
            title=clean_label(body.get("title"), 160),
            question=clean_label(body.get("question"), 280),
        )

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
                question_findings=os.environ.get("LIVE_QUESTION_FINDINGS") == "1",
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
                    encode(
                        payload["capture"]
                        if command == "analyze" and "question_context" not in payload
                        else payload
                    )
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


def _collect_optimized_from_env() -> bool:
    """Explicit opt-in for #173 optimized collection (default off)."""
    return os.environ.get("LIVE_COLLECTOR_OPTIMIZED") == "1"


async def collect_task(
    job_id: str,
    operation: str,
    nonce: str,
    url: str,
    mode: str,
    search_provider: str | None = None,
    search_allowance: str = "0",
    question_focus: str | None = None,
) -> None:
    origin = configured_origin("LIVE_GATEWAY_ORIGIN")
    effective_provider, effective_allowance = _effective_search_grant(
        mode, search_provider, search_allowance
    )
    acquire_kwargs: dict[str, object] = {
        "investigation_id": f"demo-{job_id}",
        "single_page": mode == "single",
        "optimized": _collect_optimized_from_env(),
    }
    if question_focus is not None and mode == "seed":
        acquire_kwargs["question_focus"] = QueryFocus.from_argument(question_focus)
    if effective_provider is not None:
        acquire_kwargs["search_provider"] = effective_provider
        acquire_kwargs["search_allowance"] = effective_allowance
    capture = await acquire(checked_url(url), **acquire_kwargs)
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
    if command != "collect" or len(args) not in (5, 7, 8):
        raise SystemExit(
            "expected collect with job, operation, nonce, seed URL, mode"
            " [and optional search provider + allowance + focus codes]"
        )
    asyncio.run(collect_task(*args))
