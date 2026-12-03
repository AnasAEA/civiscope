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
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import inf
from urllib.parse import urlsplit, urlunsplit

import aiohttp
import yarl

from civiscope_api.acquisition.interstitial import (
    MAX_INSPECTED_BYTES,
    Interstitial,
    InterstitialKind,
    classify_interstitial,
)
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
_SLOW_DOWN_HTTP = frozenset({429, 503})
_INSPECTED_ERRORS = frozenset({403, 429, 503})
"""Error answers whose small HTML body is read to tell an access check from a plain error."""
_CHUNK = 65_536
MAX_RETRY_AFTER_SECONDS = 30.0
"""A server that asks for a longer pause is not retried in this run."""
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 8.0
MAX_HOST_INTERVAL_SECONDS = 30.0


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
    retry_after: float | None = None
    """Seconds the server asked us to wait (Retry-After on 429 or 503), when it said so."""
    note: str | None = None
    """What the fetcher noticed about a fetched body, for the extraction failure message."""
    content_language: str | None = None
    requests_made: int = 0
    attempts_started: int = 0
    bytes_received: int = 0

    @property
    def ok(self) -> bool:
        return self.status is FetchStatus.FETCHED


@dataclass
class HttpDispatch:
    deadline: float | None = None
    monotonic: Callable[[], float] = time.monotonic
    sent: int = 0
    attempted: int = 0

    def trace(self) -> aiohttp.TraceConfig:
        trace = aiohttp.TraceConfig()

        async def headers_sent(_session, context, _params):
            dispatch = context.trace_request_ctx or self
            if dispatch.deadline is not None and dispatch.monotonic() >= dispatch.deadline:
                raise TimeoutError
            dispatch.sent += 1

        trace.on_request_headers_sent.append(headers_sent)
        return trace


def single_attempt_session(**kwargs) -> aiohttp.ClientSession:
    session = aiohttp.ClientSession(**kwargs)
    # aiohttp's locked client can retry idempotent requests after a disconnect. Only the
    # collector may retry, after checking the remaining page, host and time budgets.
    session._retry_connection = False
    return session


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
    robots_pacing_seconds: float | None = None

    def __post_init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._host_requests: Counter[str] = Counter()
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._host_last: dict[str, float] = {}
        self._host_interval: dict[str, float] = {}
        self._host_crawl_delay: dict[str, float] = {}
        self._host_not_before: dict[str, float] = {}
        self._host_slowdowns: Counter[str] = Counter()
        self._checked_hosts: set[str] = set()
        self._gate = asyncio.Semaphore(self.max_concurrency)

    async def __aenter__(self) -> "Fetcher":
        self._session = single_attempt_session(
            connector=self.boundary.connector(limit=self.max_concurrency),
            cookie_jar=aiohttp.DummyCookieJar(),
            auto_decompress=False,
            trust_env=False,
            trace_configs=[HttpDispatch().trace()],
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
        )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._session is not None:
            await self._session.close()

    def requests_to(self, host: str) -> int:
        return self._host_requests[host]

    def interval_for(self, host: str) -> float:
        """The spacing between requests to ``host``: at least the publisher's Crawl-delay."""
        adaptive = self._host_interval.get(host, self.policy.min_request_interval_seconds)
        return max(adaptive, self._host_crawl_delay.get(host, 0.0))

    def wait_before_next(self, url: str) -> float:
        """Seconds before ``host`` may be asked again, counting a pause the server asked for."""
        host = host_of(url)
        now = self.monotonic()
        wait = self._host_not_before.get(host, now) - now
        last = self._host_last.get(host)
        if last is not None:
            wait = max(wait, self.interval_for(host) - (now - last))
        return max(wait, 0.0)

    def note_crawl_delay(self, host: str, delay_seconds: float) -> None:
        """Record a publisher's robots.txt Crawl-delay verbatim without clamping it down."""
        delay = float(delay_seconds)
        if delay <= 0:
            return
        self._host_crawl_delay[host] = max(self._host_crawl_delay.get(host, 0.0), delay)
        now = self.monotonic()
        if host in self._host_last:
            self._host_not_before[host] = max(self._host_not_before.get(host, 0.0), now + delay)

    def _slow_down(self, host: str, retry_after: float | None) -> None:
        """After a retryable failure: wait as asked or back off, and space later requests out."""
        self._host_slowdowns[host] += 1
        backoff = min(
            BACKOFF_BASE_SECONDS * 2 ** (self._host_slowdowns[host] - 1), BACKOFF_MAX_SECONDS
        )
        pause = backoff if retry_after is None else retry_after
        self._host_not_before[host] = max(
            self._host_not_before.get(host, 0.0), self.monotonic() + pause
        )
        adaptive = self._host_interval.get(host, self.policy.min_request_interval_seconds)
        self._host_interval[host] = min(max(adaptive * 2, 1.0), MAX_HOST_INTERVAL_SECONDS)

    async def get(
        self,
        url: str,
        *,
        accept: frozenset[str] = HTML_TYPES,
        deadline: float | None = None,
        internal_path: str | None = None,
        hop_allowed: Callable[[str], Awaitable[bool]] | None = None,
        gated: bool = True,
        redirect_allowed: Callable[[str], bool] | None = None,
        method: str = "GET",
        extra_headers: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> FetchOutcome:
        """Fetch ``url`` or explain why not. Never raises for a failure of the remote side.

        ``internal_path`` lets the collector fetch one fixed well-known path (robots.txt) on an
        origin the policy already allows, even when that path is outside the policy's prefixes.
        ``hop_allowed`` is asked about every redirect target (the robots.txt check); the caller
        checks the first URL itself. ``gated=False`` skips the concurrency gate for a request made
        on behalf of one that already holds it.
        ``redirect_allowed`` can narrow the policy for redirect targets.
        """
        dispatch = HttpDispatch(deadline, self.monotonic)
        chain: list[str] = []
        time_left = None if deadline is None else deadline - self.monotonic()
        try:
            async with asyncio.timeout(time_left):
                if not gated:
                    return await self._get(
                        url,
                        accept,
                        dispatch,
                        chain,
                        internal_path,
                        hop_allowed,
                        redirect_allowed,
                        method=method,
                        extra_headers=extra_headers,
                        json_body=json_body,
                    )
                async with self._gate:
                    return await self._get(
                        url,
                        accept,
                        dispatch,
                        chain,
                        internal_path,
                        hop_allowed,
                        redirect_allowed,
                        method=method,
                        extra_headers=extra_headers,
                        json_body=json_body,
                    )
        except TimeoutError:
            return FetchOutcome(
                FetchStatus.TIMEOUT,
                url,
                redirect_chain=tuple(chain),
                message="time budget exhausted during the request",
                requests_made=dispatch.sent,
                attempts_started=dispatch.attempted,
            )

    async def _get(
        self,
        url: str,
        accept: frozenset[str],
        dispatch: HttpDispatch,
        chain: list[str],
        internal_path: str | None,
        hop_allowed: Callable[[str], Awaitable[bool]] | None,
        redirect_allowed: Callable[[str], bool] | None,
        *,
        method: str = "GET",
        extra_headers: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> FetchOutcome:
        current = url
        deadline = dispatch.deadline

        def stop(status: FetchStatus, message: str, **extra: object) -> FetchOutcome:
            return FetchOutcome(
                status=status,
                requested_url=url,
                redirect_chain=tuple(chain),
                message=message,
                requests_made=dispatch.sent,
                attempts_started=dispatch.attempted,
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
            if chain and redirect_allowed is not None and not redirect_allowed(current):
                return stop(FetchStatus.BLOCKED_BY_POLICY, f"{hop} is outside the request scope")
            host = host_of(current)
            if not _parsers_agree(current):
                return stop(FetchStatus.BLOCKED_BY_POLICY, f"{hop} is ambiguous and was refused")
            if parse_ip_literal(host) is not None:
                return stop(FetchStatus.BLOCKED_DESTINATION, f"{hop} uses an IP-literal host")
            if chain and hop_allowed is not None and not await hop_allowed(current):
                return stop(
                    FetchStatus.BLOCKED_BY_ROBOTS, "redirect target is disallowed by robots.txt"
                )
            if host in self._checked_hosts:
                # The site is checking us: asking again would only add load and nothing can pass.
                return stop(
                    FetchStatus.ACCESS_CHECK,
                    "not requested: this host answered an earlier request in this run with an "
                    "access check",
                )
            turn = await self._wait_turn(host, deadline, is_robots=internal_path == "/robots.txt")
            if turn == "quota":
                return stop(FetchStatus.BLOCKED_BY_POLICY, "per-host request quota reached")
            if turn == "crawl_delay_budget":
                delay = self._host_crawl_delay[host]
                return stop(
                    FetchStatus.BLOCKED_BY_ROBOTS,
                    f"robots.txt Crawl-delay ({delay:g}s) exceeds remaining time budget",
                )
            if turn == "deadline":
                return stop(FetchStatus.TIMEOUT, "time budget exhausted before the request")
            dispatch.attempted += 1
            if method != "GET" or extra_headers is not None or json_body is not None:
                outcome = await self._request(
                    current,
                    accept,
                    dispatch,
                    method=method,
                    extra_headers=extra_headers,
                    json_body=json_body,
                )
            else:
                outcome = await self._request(current, accept, dispatch)
            if not isinstance(outcome, str):
                if outcome.status is FetchStatus.ACCESS_CHECK:
                    self._checked_hosts.add(host)
                elif outcome.retryable:
                    self._slow_down(host, outcome.retry_after)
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
                    "requests_made": dispatch.sent,
                    "attempts_started": dispatch.attempted,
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

    async def _wait_turn(
        self, host: str, deadline: float | None, *, is_robots: bool = False
    ) -> str:
        """Space out requests to one host and count them.

        Returns "ok", "quota", "crawl_delay_budget" or "deadline". The quota is checked and taken
        under the host lock, so concurrent requests cannot both pass the check before either is
        counted.
        """
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            while True:
                now = self.monotonic()
                wait = self._host_not_before.get(host, now) - now
                last = self._host_last.get(host)
                if last is not None:
                    wait = max(wait, self.interval_for(host) - (now - last))
                if wait <= 0:
                    break
                if deadline is not None and now + wait >= deadline:
                    crawl_delay = self._host_crawl_delay.get(host, 0.0)
                    if crawl_delay > 0 and now + crawl_delay >= deadline:
                        return "crawl_delay_budget"
                    return "deadline"
                await self.sleep(wait)
            if deadline is not None and self.monotonic() >= deadline:
                return "deadline"
            if self._host_requests[host] >= self.policy.max_requests_per_host:
                return "quota"
            self._host_requests[host] += 1
            now_after = self.monotonic()
            if (
                is_robots
                and self.robots_pacing_seconds is not None
                and host not in self._host_crawl_delay
            ):
                gap = max(0.0, self.interval_for(host) - self.robots_pacing_seconds)
                self._host_last[host] = now_after - gap
            else:
                self._host_last[host] = now_after
            return "ok"

    async def _request(
        self,
        url: str,
        accept: frozenset[str],
        dispatch: HttpDispatch,
        *,
        method: str = "GET",
        extra_headers: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> FetchOutcome | str:
        assert self._session is not None, "use Fetcher as an async context manager"
        total = self.limits.request_timeout
        if dispatch.deadline is not None:
            total = min(total, dispatch.deadline - self.monotonic())
        if total <= 0:
            return FetchOutcome(FetchStatus.TIMEOUT, url, message="time budget exhausted")
        timeout = aiohttp.ClientTimeout(
            total=total,
            connect=min(self.limits.connect_timeout, total),
            sock_read=min(self.limits.read_timeout, total),
            ceil_threshold=inf,
        )

        def failed(status: FetchStatus, message: str, **extra: object) -> FetchOutcome:
            return FetchOutcome(status=status, requested_url=url, message=message, **extra)  # type: ignore[arg-type]

        headers = {"Accept": ", ".join(sorted(accept)) + ", */*;q=0.1"}
        if extra_headers:
            headers.update(extra_headers)
        try:
            async with self._session.request(
                method,
                url,
                allow_redirects=False,
                timeout=timeout,
                trace_request_ctx=dispatch,
                headers=headers,
                json=json_body,
            ) as response:
                status = response.status
                if status in _REDIRECTS:
                    location = response.headers.get("Location")
                    if not location:
                        return failed(FetchStatus.HTTP_ERROR, f"HTTP {status} without Location")
                    return location
                content_type = response.headers.get("Content-Type")
                media_type = (content_type or "").split(";", 1)[0].strip().lower()
                encoding = response.headers.get("Content-Encoding", "")
                if status in (401, 407):
                    return failed(
                        FetchStatus.LOGIN_REQUIRED,
                        f"HTTP {status}: access requires authorisation; not attempted",
                        http_status=status,
                    )
                not_the_document = status != 200 or media_type not in accept
                inspect = status == 200 or status in _INSPECTED_ERRORS
                received = 0
                if not_the_document and inspect and media_type in HTML_TYPES:
                    # Read a small HTML answer: an access check here must not pass for a plain
                    # error, a missing feed or a site with no robots.txt.
                    found, body, received = await self._inspect(response, encoding)
                    if found is not None:
                        return _interstitial_outcome(
                            url, status, content_type, found, body, received
                        )
                if status == 403:
                    return failed(
                        FetchStatus.LOGIN_REQUIRED,
                        f"HTTP {status}: access requires authorisation; not attempted",
                        http_status=status,
                        bytes_received=received,
                    )
                if status != 200:
                    retry_after = (
                        _retry_after(response.headers) if status in _SLOW_DOWN_HTTP else None
                    )
                    waited = (
                        "" if retry_after is None else f"; server asked to wait {retry_after:.0f}s"
                    )
                    return failed(
                        FetchStatus.HTTP_ERROR,
                        f"HTTP {status}{waited}",
                        http_status=status,
                        retryable=status in _RETRYABLE_HTTP,
                        retry_after=retry_after,
                        bytes_received=received,
                    )
                if media_type not in accept:
                    return failed(
                        FetchStatus.UNSUPPORTED_CONTENT,
                        f"unsupported content type: {media_type or 'none declared'}"[:200],
                        http_status=status,
                        bytes_received=received,
                    )
                body, received = await self._read_body(response, encoding)
                found = classify_interstitial(body) if media_type in HTML_TYPES else None
                note = None
                if found is not None and (
                    found.kind is InterstitialKind.SIGN_IN or found.visible_chars > 0
                ):
                    return _interstitial_outcome(url, status, content_type, found, body, received)
                if found is not None:
                    # Nothing visible and a script: an access check or a script-only page. The
                    # extraction will find no text and says so; we cannot tell which it is.
                    note = f"the page only asks the client to act ({found.reason})"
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
                    note=note,
                    content_language=_clip(response.headers.get("Content-Language")),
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

    async def _inspect(
        self, response: aiohttp.ClientResponse, encoding: str
    ) -> tuple[Interstitial | None, bytes | None, int]:
        """Read and classify an HTML answer that is not the document. Never raises."""
        limit = min(self.limits.max_response_bytes, MAX_INSPECTED_BYTES)
        try:
            body, received = await self._read_body(response, encoding, limit=limit)
        except Exception:
            # Too large, badly encoded or cut off: report the status we already have.
            return None, None, 0
        return classify_interstitial(body), body, received

    async def _read_body(
        self, response: aiohttp.ClientResponse, encoding: str, *, limit: int | None = None
    ) -> tuple[bytes, int]:
        limit = self.limits.max_response_bytes if limit is None else limit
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


def _interstitial_outcome(
    url: str,
    http_status: int,
    content_type: str | None,
    found: Interstitial,
    body: bytes | None,
    received: int,
) -> FetchOutcome:
    if found.kind is InterstitialKind.SIGN_IN:
        status = FetchStatus.LOGIN_REQUIRED
        message = f"HTTP {http_status} sign-in page instead of the document ({found.reason})"
    else:
        status = FetchStatus.ACCESS_CHECK
        message = (
            f"HTTP {http_status} access check instead of the document ({found.reason}); "
            "not passed and not retried"
        )
    return FetchOutcome(
        status=status,
        requested_url=url,
        final_url=url,
        http_status=http_status,
        content_type=_clip(content_type),
        body=body,
        message=message[:500],
        bytes_received=received,
    )


def _retry_after(headers: "aiohttp.typedefs.LooseHeaders") -> float | None:
    """Seconds from a Retry-After header (delta-seconds or an HTTP date), or None."""
    value = (headers.get("Retry-After") or "").strip()  # type: ignore[union-attr]
    if not value:
        return None
    if value.isdigit():
        return min(float(value), 86_400.0)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        return None
    # Measured against the server's own clock when it sends one, so clock skew does not count.
    try:
        now = parsedate_to_datetime(headers.get("Date") or "")  # type: ignore[union-attr]
    except (TypeError, ValueError):
        now = None
    if now is None or now.tzinfo is None:
        now = datetime.now(UTC)
    return min(max((when - now).total_seconds(), 0.0), 86_400.0)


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
