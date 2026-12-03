"""Cloud Storage, Cloud Run jobs and metadata tokens for the live plane, over REST.

Each backend has a local stand-in with the same methods, used by the tests and the local
rehearsal. Nothing here needs a key file: on Cloud Run the tokens come from the metadata server.
"""

import asyncio
import base64
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from random import uniform
from time import time
from typing import Literal, Protocol
from urllib.parse import quote

import aiohttp

from civiscope_api.acquisition.web_search import (
    DEFAULT_GLOBAL_DAILY_QUOTA,
    DEFAULT_GLOBAL_TOTAL_QUOTA,
    MAX_CLAIM_QUERIES,
)

METADATA = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default"
STORAGE = "https://storage.googleapis.com"
FIRESTORE = "https://firestore.googleapis.com/v1"
RUN = "https://run.googleapis.com/v2"


class CloudError(Exception):
    """A Google API call failed or answered something we can't use."""


class RunRejected(CloudError):
    """Cloud Run explicitly refused the request to start a task."""


class Tokens:
    """Short-lived access and identity tokens from the metadata server."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session
        self._access: tuple[str, float] | None = None
        self._identity: dict[str, tuple[str, float]] = {}

    async def access_token(self) -> str:
        if self._access and time() < self._access[1]:
            return self._access[0]
        async with self.session.get(
            f"{METADATA}/token",
            headers={"Metadata-Flavor": "Google"},
            timeout=aiohttp.ClientTimeout(total=3),
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                raise CloudError(f"metadata token {response.status}")
            body = await response.json()
        self._access = (body["access_token"], time() + int(body["expires_in"]) - 60)
        return self._access[0]

    async def identity_token(self, audience: str) -> str:
        cached = self._identity.get(audience)
        if cached and time() < cached[1]:
            return cached[0]
        async with self.session.get(
            f"{METADATA}/identity",
            params={"audience": audience},
            headers={"Metadata-Flavor": "Google"},
            timeout=aiohttp.ClientTimeout(total=3),
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                raise CloudError(f"metadata identity {response.status}")
            token = (await response.text()).strip()
        self._identity[audience] = (token, jwt_claims(token).get("exp", 0) - 60)
        return token


def jwt_claims(token: str) -> dict:
    """The payload of a JWT, without checking the signature.

    Used only to cache tokens from the metadata server. Cloud Run verifies callers at ingress.
    """
    parts = token.split(".")
    if len(parts) != 3 or len(token) > 8192:
        return {}
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, UnicodeDecodeError):
        return {}
    return claims if isinstance(claims, dict) else {}


class Store(Protocol):
    async def read(self, name: str) -> tuple[bytes | None, str]: ...
    async def write(self, name: str, data: bytes, *, generation: str) -> None: ...


class GcsStore:
    """One private bucket through the Cloud Storage JSON API."""

    def __init__(self, session: aiohttp.ClientSession, tokens: Tokens, bucket: str) -> None:
        self.session, self.tokens, self.bucket = session, tokens, bucket

    async def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self.tokens.access_token()}"}

    async def read(self, name: str) -> tuple[bytes | None, str]:
        # The XML API documents the generation response header on a media read.
        url = f"{STORAGE}/{self.bucket}/{quote(name, safe='/')}"
        async with self.session.get(
            url,
            headers=await self._headers(),
            timeout=aiohttp.ClientTimeout(total=5),
            allow_redirects=False,
        ) as response:
            if response.status == 404:
                return None, "0"
            generation = response.headers.get("x-goog-generation", "")
            if response.status != 200 or not generation.isdecimal():
                raise CloudError(f"storage read {response.status}")
            return await response.read(), generation

    async def write(self, name: str, data: bytes, *, generation: str) -> None:
        async with self.session.post(
            f"{STORAGE}/upload/storage/v1/b/{self.bucket}/o",
            params={"uploadType": "media", "name": name, "ifGenerationMatch": generation},
            data=data,
            headers=await self._headers() | {"Content-Type": "application/json"},
            timeout=aiohttp.ClientTimeout(total=8),
            allow_redirects=False,
        ) as response:
            if response.status == 412:
                raise FileExistsError(name)
            if response.status != 200:
                raise CloudError(f"storage write {response.status}")


class MetadataStore(Store, Protocol):
    async def commit(self, changes: dict[str, tuple[bytes, str]]) -> None: ...


class FirestoreStore:
    """Compare Firestore update times and commit the job and capacity together."""

    def __init__(self, session: aiohttp.ClientSession, tokens: Tokens, project: str) -> None:
        self.session = session
        self.tokens = tokens
        self.documents = f"projects/{project}/databases/(default)/documents"

    async def request(self, method: str, resource: str, body: dict | None = None):
        async with self.session.request(
            method,
            f"{FIRESTORE}/{resource}",
            json=body,
            headers={"Authorization": f"Bearer {await self.tokens.access_token()}"},
            timeout=aiohttp.ClientTimeout(total=5),
            allow_redirects=False,
        ) as response:
            payload = await response.json(content_type=None)
            return response.status, payload

    async def read(self, name: str) -> tuple[bytes | None, str]:
        code, result = await self.request("GET", f"{self.documents}/live/{name}")
        if code == 404:
            return None, "0"
        if code != 200:
            raise CloudError(f"firestore read {code}")
        revision = result["updateTime"]
        return base64.b64decode(result["fields"]["value"]["bytesValue"]), revision

    async def write(self, name: str, data: bytes, *, generation: str) -> None:
        await self.commit({name: (data, generation)})

    async def commit(self, changes: dict[str, tuple[bytes, str]]) -> None:
        writes = []
        for name, (data, generation) in changes.items():
            writes.append(
                {
                    "update": {
                        "name": f"{self.documents}/live/{name}",
                        "fields": {"value": {"bytesValue": base64.b64encode(data).decode()}},
                    },
                    "currentDocument": (
                        {"updateTime": generation} if generation != "0" else {"exists": False}
                    ),
                }
            )
        if not writes:
            return
        code, result = await self.request("POST", f"{self.documents}:commit", {"writes": writes})
        if code == 409 or result.get("error", {}).get("status") == "FAILED_PRECONDITION":
            raise FileExistsError("firestore precondition")
        if code != 200:
            raise CloudError(f"firestore commit {code}")


class MemoryStore:
    """Generation checks with the same contract as the bucket, for local tests."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def read(self, name: str) -> tuple[bytes | None, str]:
        return self.objects.get(name, (None, "0"))

    async def write(self, name: str, data: bytes, *, generation: str) -> None:
        await self.commit({name: (data, generation)})

    async def commit(self, changes: dict[str, tuple[bytes, str]]) -> None:
        for name, (_, generation) in changes.items():
            _, current = self.objects.get(name, (None, "0"))
            if current != generation:
                raise FileExistsError(name)
        for name, (data, generation) in changes.items():
            self.objects[name] = (data, str(int(generation) + 1))


Outcome = Literal["running", "succeeded", "failed", "cancelled"]

# Execution reasons after which Cloud Run never runs a task of that execution again. The others
# (CANCELLING, JOB_STATUS_SERVICE_POLLING_ERROR, DELAYED_START_PENDING, ...) are transient or
# unclear, so their execution keeps its capacity slot.
FINAL_EXECUTION_REASONS: dict[str, Outcome] = {
    "CANCELLED": "cancelled",
    "NON_ZERO_EXIT_CODE": "failed",
}


def execution_outcome(execution: dict) -> Outcome:
    """Reads one Run Admin API v2 execution resource.

    Anything that is not clearly over counts as running, so the caller keeps its slot.
    """
    if execution.get("completionTime"):
        if execution.get("succeededCount", 0) >= 1:
            return "succeeded"
        if execution.get("cancelledCount", 0) >= 1:
            return "cancelled"
        return "failed"
    # An execution cancelled before its task started NEVER gets a completionTime or any task
    # count (civiscope-live-collect-5p88z). Its Completed condition is the only end state Run
    # records, so trust it only when Run says it has finished reconciling the latest spec.
    conditions = execution.get("conditions") or ()
    completed = [item for item in conditions if item.get("type") == "Completed"]
    if len(completed) != 1:
        return "running"
    condition = completed[0]
    generation = execution.get("generation")
    if (
        condition.get("state") == "CONDITION_FAILED"
        and condition.get("executionReason") in FINAL_EXECUTION_REASONS
        and not execution.get("reconciling")
        and not execution.get("runningCount")
        and generation is not None
        and execution.get("observedGeneration") == generation
    ):
        return FINAL_EXECUTION_REASONS[condition["executionReason"]]
    return "running"


@dataclass(frozen=True)
class Execution:
    name: str
    outcome: Outcome

    @property
    def done(self) -> bool:
        return self.outcome != "running"


class Executions(Protocol):
    async def start(self, args: list[str]) -> str: ...

    async def get(self, name: str) -> Execution: ...

    async def cancel(self, name: str) -> None: ...


class CloudRunJobs:
    """Executions of one Cloud Run job through the Run Admin API v2."""

    def __init__(
        self, session: aiohttp.ClientSession, tokens: Tokens, job: str, timeout_seconds: int
    ) -> None:
        # job is the full name: projects/P/locations/R/jobs/J
        self.session, self.tokens, self.job = session, tokens, job
        self.timeout_seconds = timeout_seconds

    async def _call(self, method: str, url: str, body: dict | None = None) -> dict:
        async with self.session.request(
            method,
            url,
            json=body,
            headers={"Authorization": f"Bearer {await self.tokens.access_token()}"},
            timeout=aiohttp.ClientTimeout(total=7),
            allow_redirects=False,
        ) as response:
            if (
                method == "POST"
                and url.endswith(":run")
                and response.status in (400, 401, 403, 404)
            ):
                raise RunRejected(f"run refused the request ({response.status})")
            payload = await response.json(content_type=None)
            if not 200 <= response.status < 300 or not isinstance(payload, dict):
                raise CloudError(f"run {method} {response.status}")
            return payload

    async def start(self, args: list[str]) -> str:
        operation = await self._call(
            "POST",
            f"{RUN}/{self.job}:run",
            {
                "overrides": {
                    "containerOverrides": [{"args": args}],
                    "taskCount": 1,
                    "timeout": f"{self.timeout_seconds}s",
                }
            },
        )
        name = operation.get("metadata", {}).get("name", "")
        parts = name.split("/")
        expected = self.job.split("/")
        if (
            len(parts) != 8
            or parts[0] != "projects"
            or parts[2:6] != expected[2:6]
            or parts[6] != "executions"
            or not re.fullmatch(r"[a-z0-9-]{1,63}", parts[7])
        ):
            raise CloudError("run did not name the execution")
        return f"{self.job}/executions/{parts[7]}"

    async def get(self, name: str) -> Execution:
        return Execution(name, execution_outcome(await self._call("GET", f"{RUN}/{name}")))

    async def cancel(self, name: str) -> None:
        await self._call("POST", f"{RUN}/{name}:cancel", {})


SEARCH_QUOTA_DOC = "search-quota.json"


def _parse_quota_state(raw: bytes | None) -> tuple[int, dict[str, int]]:
    if raw is None:
        return 0, {}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("quota state must be a JSON object")
    total = data.get("total", 0)
    daily_raw = data.get("daily", {})
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise ValueError("quota total must be a non-negative integer")
    if not isinstance(daily_raw, dict):
        raise ValueError("quota daily map must be a JSON object")
    daily: dict[str, int] = {}
    for day, count in daily_raw.items():
        if (
            not isinstance(day, str)
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 0
        ):
            raise ValueError("quota daily entry must map day string to non-negative integer")
        daily[day] = count
    return total, daily


class HostedSearchQuota:
    """Distributed search quota backed by Firestore transactional preconditions.

    Reuses the existing Store / FirestoreStore contract (updateTime / exists=false atomic commit)
    so independent Cloud Run instances and restarts share one global daily + lifetime budget.
    Fails closed on any backend, parse, or contention error so search degrades to hyperlink-only
    acquisition rather than running uncounted.
    """

    def __init__(
        self,
        store: Store,
        *,
        document: str = SEARCH_QUOTA_DOC,
        max_per_investigation: int = MAX_CLAIM_QUERIES,
        max_global_daily: int = DEFAULT_GLOBAL_DAILY_QUOTA,
        max_global_total: int = DEFAULT_GLOBAL_TOTAL_QUOTA,
        max_retries: int = 8,
        retry_backoff: float = 0.02,
        today_fn: Callable[[], str] | None = None,
    ) -> None:
        self.store = store
        self.document = document
        self.max_per_investigation = max_per_investigation
        self.max_global_daily = max_global_daily
        self.max_global_total = max_global_total
        self.max_retries = max(1, max_retries)
        self.retry_backoff = max(0.0, retry_backoff)
        self._today = today_fn or (lambda: datetime.now(UTC).strftime("%Y-%m-%d"))

    async def reserve(self, count: int = 1) -> str | None:
        """Atomically debit `count` provider requests. Returns a denial reason or None."""
        if count <= 0:
            return "invalid search quota debit count"
        if count > self.max_per_investigation:
            return "per-investigation search quota reached"
        today = self._today()
        for attempt in range(self.max_retries):
            try:
                raw, generation = await self.store.read(self.document)
            except Exception as error:
                return f"hosted search quota unavailable ({type(error).__name__})"
            try:
                total, daily = _parse_quota_state(raw)
            except (UnicodeDecodeError, ValueError):
                return "hosted search quota state invalid"
            if total + count > self.max_global_total:
                return "global lifetime search quota exhausted"
            if daily.get(today, 0) + count > self.max_global_daily:
                return "global daily search quota exhausted"
            daily[today] = daily.get(today, 0) + count
            payload = json.dumps({"total": total + count, "daily": daily}, sort_keys=True).encode(
                "utf-8"
            )
            try:
                await self.store.write(self.document, payload, generation=generation)
                return None
            except FileExistsError:
                if attempt + 1 < self.max_retries and self.retry_backoff > 0:
                    await asyncio.sleep(uniform(self.retry_backoff * 0.5, self.retry_backoff * 1.5))
                continue
            except Exception as error:
                return f"hosted search quota unavailable ({type(error).__name__})"
        return "hosted search quota contention limit reached"

    async def try_consume(self, investigation_used: int) -> str | None:
        """SearchQuota protocol adapter for per-query debiting."""
        if investigation_used >= self.max_per_investigation:
            return "per-investigation search quota reached"
        return await self.reserve(1)
