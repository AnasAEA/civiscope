"""Authenticated DNS lookup for a pilot machine whose local resolver synthesizes addresses."""

import asyncio
import json
from collections.abc import Coroutine
from enum import Enum, auto
from math import inf
from time import monotonic

import aiohttp

from civiscope_api.acquisition.fetch import HttpDispatch, single_attempt_session
from civiscope_api.acquisition.network import public_boundary

DNS_ENDPOINT = "https://1.1.1.1/dns-query"
MAX_DNS_BYTES = 65_536


class _State(Enum):
    OPEN = auto()
    CLOSING = auto()
    CLOSED = auto()


async def _finish_cleanup(cleanup: asyncio.Future) -> None:
    # Each shield can be cancelled by its caller. The cleanup itself must finish.
    cancellation = None
    while not cleanup.done():
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError as error:
            cancellation = error
        except Exception:
            break
    if cancellation is not None:
        if not cleanup.cancelled():
            cleanup.exception()
        raise cancellation
    cleanup.result()


class PublicDnsLookup:
    def __init__(
        self,
        deadline: float,
        *,
        reuse_session: bool = False,
        cache_hosts: bool = False,
        cache_ttl_seconds: float = 30.0,
        monotonic_fn=monotonic,
    ) -> None:
        self.dispatch = HttpDispatch(deadline, monotonic_fn)
        self._reuse_session = reuse_session
        self._cache_hosts = cache_hosts
        self._cache_ttl_seconds = max(0.0, cache_ttl_seconds)
        self._monotonic = monotonic_fn
        self._session: aiohttp.ClientSession | None = None
        self._inflight: dict[str, asyncio.Task[list[str]]] = {}
        self._completed: dict[str, tuple[float, list[str]]] = {}
        self._active_tasks: set[asyncio.Task[list[str]]] = set()
        self._state = _State.OPEN
        self._close_task: asyncio.Task[None] | None = None

    @property
    def requests_made(self) -> int:
        return self.dispatch.sent

    async def close(self) -> None:
        if self._close_task is None:
            self._state = _State.CLOSING
            self._close_task = asyncio.create_task(self._close())
        await _finish_cleanup(self._close_task)

    async def _close(self) -> None:
        try:
            tasks = tuple(self._active_tasks)
            for task in tasks:
                if not task.done() and not task.cancelling():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            self._inflight.clear()
            self._completed.clear()
            if self._session is not None:
                await self._session.close()
        finally:
            self._session = None
            self._state = _State.CLOSED

    def _require_open(self) -> None:
        if self._state is not _State.OPEN:
            raise OSError("public DNS lookup is closing or closed")

    async def __aenter__(self) -> "PublicDnsLookup":
        self._require_open()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def _run_cached_lookup(self, key: str, host: str, timeout: float) -> list[str]:
        deadline = self.dispatch.deadline
        assert deadline is not None
        try:
            ips = await self.lookup(host, timeout)
            expires_at = min(deadline, self._monotonic() + self._cache_ttl_seconds)
            self._completed[key] = (expires_at, list(ips))
            return list(ips)
        finally:
            current = asyncio.current_task()
            if self._inflight.get(key) is current:
                self._inflight.pop(key, None)

    async def __call__(self, host: str, port: int) -> list[str]:
        self._require_open()
        deadline = self.dispatch.deadline
        assert deadline is not None
        now = self._monotonic()
        total = min(4.0, deadline - now)
        if total <= 0:
            raise TimeoutError("collection deadline reached before DNS lookup")
        key = host.lower().rstrip(".")
        if not self._cache_hosts:
            return await self.lookup(host, total)
        cached = self._completed.get(key)
        if cached is not None:
            expires_at, ips = cached
            if expires_at > now:
                return list(ips)
            self._completed.pop(key, None)
        task = self._inflight.get(key)
        if task is None or task.done():
            task = self._start_lookup(self._run_cached_lookup(key, host, total))
            self._inflight[key] = task
        return list(await asyncio.shield(task))

    def _start_lookup(self, query: Coroutine[None, None, list[str]]) -> asyncio.Task[list[str]]:
        task = asyncio.create_task(query)
        self._active_tasks.add(task)
        task.add_done_callback(self._on_task_done)
        return task

    def _on_task_done(self, task: asyncio.Task[list[str]]) -> None:
        self._active_tasks.discard(task)
        if not task.cancelled():
            task.exception()

    def _new_session(self, timeout: float | None = None) -> aiohttp.ClientSession:
        return single_attempt_session(
            connector=public_boundary().connector(limit=4 if self._reuse_session else 2),
            trust_env=False,
            auto_decompress=False,
            timeout=(
                aiohttp.ClientTimeout(total=timeout, ceil_threshold=inf)
                if timeout is not None
                else aiohttp.ClientTimeout(total=None, ceil_threshold=inf)
            ),
            trace_configs=[self.dispatch.trace()],
            headers={"Accept": "application/dns-json", "Accept-Encoding": "identity"},
        )

    async def _query(self, session: aiohttp.ClientSession, host: str, timeout: float) -> list[str]:
        req_timeout = aiohttp.ClientTimeout(total=timeout, ceil_threshold=inf)

        async def records(record_type: int) -> list[str]:
            async with session.get(
                DNS_ENDPOINT,
                params={"name": host, "type": record_type},
                allow_redirects=False,
                timeout=req_timeout,
            ) as response:
                if response.status != 200:
                    raise OSError("public DNS lookup failed")
                try:
                    await response.content.readexactly(MAX_DNS_BYTES + 1)
                except asyncio.IncompleteReadError as error:
                    payload = json.loads(error.partial)
                else:
                    raise OSError("public DNS response exceeded the byte budget")
                if payload.get("Status") != 0:
                    raise OSError("public DNS returned an error")
                return [
                    item["data"]
                    for item in payload.get("Answer", [])
                    if item.get("type") == record_type
                ]

        tasks = [asyncio.create_task(records(record_type)) for record_type in (1, 28)]
        try:
            ipv4, ipv6 = await asyncio.gather(*tasks)
        except BaseException:
            # A failed record can leave its sibling running. Caller cancellation may
            # already have reached that sibling, so let its cleanup finish.
            for task in tasks:
                if not task.done() and not task.cancelling():
                    task.cancel()
            await _finish_cleanup(asyncio.gather(*tasks, return_exceptions=True))
            raise
        return ipv4 + ipv6

    async def lookup(self, host: str, timeout: float) -> list[str]:
        self._require_open()
        # A cache miss already runs inside an owned task.
        if asyncio.current_task() in self._active_tasks:
            return await self._lookup(host, timeout)
        task = self._start_lookup(self._lookup(host, timeout))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not task.done():
                if not task.cancelling():
                    task.cancel()
                await _finish_cleanup(asyncio.gather(task, return_exceptions=True))
            raise

    async def _lookup(self, host: str, timeout: float) -> list[str]:
        # Use the fixed public resolver with normal TLS and socket destination checks. The collector
        # validates every address it returns as usual, including the entire AAAA answer.
        if self._reuse_session:
            if self._session is None:
                self._session = self._new_session()
            return await self._query(self._session, host, timeout)
        session = self._new_session(timeout)
        try:
            return await self._query(session, host, timeout)
        finally:
            # Keep the lookup tracked until the connector has finished closing.
            await _finish_cleanup(asyncio.create_task(session.close()))
