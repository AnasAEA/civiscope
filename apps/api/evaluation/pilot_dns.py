"""Authenticated DNS lookup for a pilot machine whose local resolver synthesizes addresses."""

import asyncio
import json
from math import inf
from time import monotonic

import aiohttp

from civiscope_api.acquisition.fetch import HttpDispatch, single_attempt_session
from civiscope_api.acquisition.network import public_boundary

DNS_ENDPOINT = "https://1.1.1.1/dns-query"
MAX_DNS_BYTES = 65_536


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
        self._cache: dict[str, tuple[float, asyncio.Future[list[str]]]] = {}

    @property
    def requests_made(self) -> int:
        return self.dispatch.sent

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> "PublicDnsLookup":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def __call__(self, host: str, port: int) -> list[str]:
        deadline = self.dispatch.deadline
        assert deadline is not None
        now = self._monotonic()
        total = min(4.0, deadline - now)
        if total <= 0:
            raise TimeoutError("collection deadline reached before DNS lookup")
        key = host.lower().rstrip(".")
        if not self._cache_hosts:
            return await self.lookup(host, total)
        entry = self._cache.get(key)
        if entry is not None and (entry[0] <= now or (entry[1].done() and entry[1].cancelled())):
            self._cache.pop(key, None)
            entry = None
        if entry is None:
            future = asyncio.ensure_future(self.lookup(host, total))
            future.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
            expires_at = min(deadline, now + self._cache_ttl_seconds)
            entry = (expires_at, future)
            self._cache[key] = entry
        _, future = entry
        try:
            return list(await asyncio.shield(future))
        except Exception:
            if self._cache.get(key) is entry:
                self._cache.pop(key, None)
            raise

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

        ipv4, ipv6 = await asyncio.gather(records(1), records(28))
        return ipv4 + ipv6

    async def lookup(self, host: str, timeout: float) -> list[str]:
        # Use the fixed public resolver with normal TLS and socket destination checks. The collector
        # validates every address it returns as usual, including the entire AAAA answer.
        if self._reuse_session:
            if self._session is None:
                self._session = self._new_session()
            return await self._query(self._session, host, timeout)
        async with self._new_session(timeout) as session:
            return await self._query(session, host, timeout)
