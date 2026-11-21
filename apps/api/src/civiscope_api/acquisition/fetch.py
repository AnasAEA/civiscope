"""Bounded HTTP GET through a network boundary.

Only GET exists. No cookies, credentials, proxies, JavaScript or automatic redirects: each redirect
hop is checked against the source policy and then against the network boundary like a new request.
"""

import asyncio
import time
import zlib
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import aiohttp
import yarl

from civiscope_api.acquisition.network import (
    BlockedDestinationError,
    NetworkBoundary,
    parse_ip_literal,
)
from civiscope_api.acquisition.urls import host_of, normalize_url
from civiscope_api.contracts import FetchStatus, SourcePolicy

USER_AGENT = "CiviscopeCollector/0.1 (student research prototype; bounded low-volume collection)"
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
FEED_TYPES = frozenset(
    {"application/rss+xml", "application/atom+xml", "application/xml", "text/xml"}
)
TEXT_TYPES = frozenset({"text/plain"})
JSON_TYPES = frozenset({"application/json"})
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_RETRYABLE_HTTP = frozenset({429, 500, 502, 503, 504})
_CHUNK = 65_536


@dataclass(frozen=True)
class FetchLimits:
    max_response_bytes: int = 2_000_000
    connect_timeout: float = 5.0
    read_timeout: float = 10.0
    request_timeout: float = 20.0
    max_redirects: int = 5


@dataclass(frozen=True)
class FetchOutcome:
    status: FetchStatus
    requested_url: str
    final_url: str | None = None
    http_status: int | None = None
    content_type: str | None = None
    content_encoding: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    body: bytes | None = None
    redirect_chain: tuple[str, ...] = ()
    message: str | None = None
    retryable: bool = False
    requests_made: int = 0
    bytes_received: int = 0

    @property
    def ok(self) -> bool:
        return self.status is FetchStatus.FETCHED


class _TooLargeError(Exception):
    pass


class _UnsupportedEncodingError(Exception):
    pass


class _Inflater:
    """Incremental gzip/zlib decoding with a hard output bound.

    Every member of a multi-member gzip body is decoded, as browsers do, so content cannot hide
    behind the first member. A body that ends mid-stream is an error, not a short document.
    """

    def __init__(self) -> None:
        # wbits 47 auto-detects gzip and zlib framing.
        self._stream = zlib.decompressobj(wbits=47)

    def feed(self, chunk: bytes, room: int) -> bytes:
        output = bytearray()
        data = chunk
        while data:
            if self._stream.eof:
                self._stream = zlib.decompressobj(wbits=47)
            output += self._stream.decompress(data, room - len(output) + 1)
            if len(output) > room or self._stream.unconsumed_tail:
                raise _TooLargeError
            data = self._stream.unused_data if self._stream.eof else b""
        return bytes(output)

    def finish(self) -> None:
        if not self._stream.eof:
            raise zlib.error("compressed body ended before the end of the stream")


def _decoder(encoding: str) -> _Inflater | None:
    """Return a bounded decoder, or None for an identity body."""
    encoding = encoding.strip().lower()
    if encoding in ("", "identity"):
        return None
    if encoding not in ("gzip", "x-gzip", "deflate"):
        raise _UnsupportedEncodingError(encoding)
    return _Inflater()


@dataclass
class Fetcher:
    """One HTTP session for one run. Use as an async context manager."""

    boundary: NetworkBoundary
    policy: SourcePolicy
    limits: FetchLimits = field(default_factory=FetchLimits)
    user_agent: str = USER_AGENT
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    max_concurrency: int = 3

    def __post_init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._host_requests: Counter[str] = Counter()
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._host_last: dict[str, float] = {}
        self._gate = asyncio.Semaphore(self.max_concurrency)

    async def __aenter__(self) -> "Fetcher":
        self._session = aiohttp.ClientSession(
            connector=self.boundary.connector(limit=self.max_concurrency),
            cookie_jar=aiohttp.DummyCookieJar(),
            auto_decompress=False,
            trust_env=False,
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
        )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._session is not None:
            await self._session.close()

    def requests_to(self, host: str) -> int:
        return self._host_requests[host]

    async def get(
        self,
        url: str,
        *,
        accept: frozenset[str] = HTML_TYPES,
        deadline: float | None = None,
        internal_path: str | None = None,
        hop_allowed: Callable[[str], Awaitable[bool]] | None = None,
        gated: bool = True,
    ) -> FetchOutcome:
        """Fetch ``url`` or explain why not. Never raises for a failure of the remote side.

        ``internal_path`` lets the collector fetch one fixed well-known path (robots.txt) on an
        origin the policy already allows, even when that path is outside the policy's prefixes.
        ``hop_allowed`` is asked about every redirect target (the robots.txt check); the caller
        checks the first URL itself. ``gated=False`` skips the concurrency gate for a request made
        on behalf of one that already holds it.
        """
        if not gated:
            return await self._get(url, accept, deadline, internal_path, hop_allowed)
        async with self._gate:
            return await self._get(url, accept, deadline, internal_path, hop_allowed)

    async def _get(
        self,
        url: str,
        accept: frozenset[str],
        deadline: float | None,
        internal_path: str | None,
        hop_allowed: Callable[[str], Awaitable[bool]] | None,
    ) -> FetchOutcome:
        chain: list[str] = []
        requests_made = 0
        current = url

        def stop(status: FetchStatus, message: str, **extra: object) -> FetchOutcome:
            return FetchOutcome(
                status=status,
                requested_url=url,
                redirect_chain=tuple(chain),
                message=message,
                requests_made=requests_made,
                **extra,  # type: ignore[arg-type]
            )

        while True:
            hop = "redirect target" if chain else "URL"
            normal = normalize_url(current)
            if normal is None:
                return stop(FetchStatus.BLOCKED_BY_POLICY, f"{hop} is not a valid http(s) URL")
            current = normal
            if not self._permitted(current, internal_path):
                return stop(FetchStatus.BLOCKED_BY_POLICY, f"{hop} is outside the source policy")
            host = host_of(current)
            if not _parsers_agree(current):
                return stop(FetchStatus.BLOCKED_BY_POLICY, f"{hop} is ambiguous and was refused")
            if parse_ip_literal(host) is not None:
                return stop(FetchStatus.BLOCKED_DESTINATION, f"{hop} uses an IP-literal host")
            if chain and hop_allowed is not None and not await hop_allowed(current):
                return stop(
                    FetchStatus.BLOCKED_BY_ROBOTS, "redirect target is disallowed by robots.txt"
                )
            turn = await self._wait_turn(host, deadline)
            if turn == "quota":
                return stop(FetchStatus.BLOCKED_BY_POLICY, "per-host request quota reached")
            if turn == "deadline":
                return stop(FetchStatus.TIMEOUT, "time budget exhausted before the request")
            requests_made += 1
            outcome = await self._request(current, accept, deadline)
            if isinstance(outcome, str):  # a redirect location
                chain.append(current)
                if len(chain) > self.limits.max_redirects:
                    return stop(FetchStatus.HTTP_ERROR, "too many redirects")
                current = normalize_url(outcome, base=current) or outcome
                continue
            return FetchOutcome(
                **{
                    **outcome.__dict__,
                    "requested_url": url,
                    "redirect_chain": tuple(chain),
                    "requests_made": requests_made,
                }
            )

    def _permitted(self, url: str, internal_path: str | None) -> bool:
        if self.policy.permits(url):
            return True
        if internal_path is None:
            return False
        parts = urlsplit(url)
        if parts.path != internal_path or parts.query:
            return False
        # Same origin as an allowed rule: test the rule against its own first prefix there.
        return any(
            rule.permits(urlunsplit((parts.scheme, parts.netloc, rule.path_prefixes[0], "", "")))
            for rule in self.policy.allowed_origins
        )

    async def _wait_turn(self, host: str, deadline: float | None) -> str:
        """Space out requests to one host and count them: "ok", "quota" or "deadline".

        The quota is checked and taken under the host lock, so concurrent requests cannot both
        pass the check before either is counted.
        """
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._host_last.get(host)
            if last is not None:
                wait = self.policy.min_request_interval_seconds - (self.monotonic() - last)
                if wait > 0:
                    if deadline is not None and self.monotonic() + wait >= deadline:
                        return "deadline"
                    await self.sleep(wait)
            if deadline is not None and self.monotonic() >= deadline:
                return "deadline"
            if self._host_requests[host] >= self.policy.max_requests_per_host:
                return "quota"
            self._host_requests[host] += 1
            self._host_last[host] = self.monotonic()
            return "ok"

    async def _request(
        self, url: str, accept: frozenset[str], deadline: float | None
    ) -> FetchOutcome | str:
        assert self._session is not None, "use Fetcher as an async context manager"
        total = self.limits.request_timeout
        if deadline is not None:
            total = min(total, max(deadline - self.monotonic(), 0.001))
        timeout = aiohttp.ClientTimeout(
            total=total,
            connect=min(self.limits.connect_timeout, total),
            sock_read=min(self.limits.read_timeout, total),
        )

        def failed(status: FetchStatus, message: str, **extra: object) -> FetchOutcome:
            return FetchOutcome(status=status, requested_url=url, message=message, **extra)  # type: ignore[arg-type]

        try:
            async with self._session.get(
                url,
                allow_redirects=False,
                timeout=timeout,
                headers={"Accept": ", ".join(sorted(accept)) + ", */*;q=0.1"},
            ) as response:
                status = response.status
                if status in _REDIRECTS:
                    location = response.headers.get("Location")
                    if not location:
                        return failed(FetchStatus.HTTP_ERROR, f"HTTP {status} without Location")
                    return location
                if status in (401, 403, 407):
                    return failed(
                        FetchStatus.LOGIN_REQUIRED,
                        f"HTTP {status}: access requires authorisation; not attempted",
                        http_status=status,
                    )
                if status != 200:
                    return failed(
                        FetchStatus.HTTP_ERROR,
                        f"HTTP {status}",
                        http_status=status,
                        retryable=status in _RETRYABLE_HTTP,
                    )
                content_type = response.headers.get("Content-Type")
                media_type = (content_type or "").split(";", 1)[0].strip().lower()
                if media_type not in accept:
                    return failed(
                        FetchStatus.UNSUPPORTED_CONTENT,
                        f"unsupported content type: {media_type or 'none declared'}"[:200],
                        http_status=status,
                    )
                encoding = response.headers.get("Content-Encoding", "")
                body, received = await self._read_body(response, encoding)
                return FetchOutcome(
                    status=FetchStatus.FETCHED,
                    requested_url=url,
                    final_url=url,
                    http_status=status,
                    content_type=_clip(content_type),
                    content_encoding=_clip(encoding) or None,
                    etag=_clip(response.headers.get("ETag")),
                    last_modified=_clip(response.headers.get("Last-Modified")),
                    body=body,
                    bytes_received=received,
                )
        except _TooLargeError:
            limit = self.limits.max_response_bytes
            return failed(FetchStatus.RESPONSE_TOO_LARGE, f"response exceeds {limit} bytes")
        except _UnsupportedEncodingError as error:
            return failed(
                FetchStatus.UNSUPPORTED_CONTENT, f"unsupported content encoding: {error}"[:200]
            )
        except zlib.error:
            return failed(FetchStatus.NETWORK_ERROR, "response body could not be decompressed")
        except TimeoutError:
            return failed(FetchStatus.TIMEOUT, f"no complete response within {total:.1f}s")
        except Exception as error:
            if _caused_by_block(error):
                return failed(
                    FetchStatus.BLOCKED_DESTINATION,
                    "destination is outside the network boundary; nothing was sent",
                )
            retryable = isinstance(error, aiohttp.ClientError | OSError)
            # Anything else from the transport is still a failure of this fetch, not of the run.
            return failed(FetchStatus.NETWORK_ERROR, type(error).__name__, retryable=retryable)

    async def _read_body(
        self, response: aiohttp.ClientResponse, encoding: str
    ) -> tuple[bytes, int]:
        limit = self.limits.max_response_bytes
        declared = response.headers.get("Content-Length", "")
        if declared.isdigit() and int(declared) > limit:
            raise _TooLargeError
        decode = _decoder(encoding)
        output = bytearray()
        received = 0
        async for chunk in response.content.iter_chunked(_CHUNK):
            received += len(chunk)
            if received > limit:
                raise _TooLargeError
            if decode is None:
                output += chunk
            else:
                output += decode.feed(chunk, limit - len(output))
            if len(output) > limit:
                raise _TooLargeError
        if decode is not None:
            decode.finish()
        return bytes(output), received


def _parsers_agree(url: str) -> bool:
    """The policy check and the HTTP client must read the same host and port from the URL."""
    parts = urlsplit(url)
    try:
        seen = yarl.URL(url)
    except ValueError:
        return False
    default = 443 if parts.scheme == "https" else 80
    return seen.host == parts.hostname and seen.port == (parts.port or default)


def _clip(value: str | None) -> str | None:
    return value[:500] if value else None


def _caused_by_block(error: BaseException) -> bool:
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if isinstance(current, BlockedDestinationError):
            return True
        if isinstance(current, BaseExceptionGroup) and any(
            _caused_by_block(inner) for inner in current.exceptions
        ):
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False
