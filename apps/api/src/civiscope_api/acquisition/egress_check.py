"""Network acceptance probes for the live worker's egress.

Run inside a throwaway container on the network being checked, with the worker's image
(deploy/google-cloud/live-egress/verify-worker-egress.sh does that):

    python -m civiscope_api.acquisition.egress_check --expect open

Two layers decide where a live worker can connect, and every probe says which one it tests:

* application: the govuk-news source policy (https, host www.gov.uk, fixed path prefixes, the
  Atom feed and the search endpoint), checked before every request and every redirect hop, and
  the public boundary, which refuses non-public addresses where the socket is opened;
* network: the worker bridge's host rules and the VPC firewall, which admit TCP 443 to the CDN
  ranges GOV.UK is served from and nothing else. There is no DNS: www.gov.uk is pinned to one
  CDN address in the container's hosts file, like the API pins the Google endpoints.

The CDN ranges are shared with every other site on that CDN. So the network layer limits the
worker to the CDN, not to GOV.UK, and only the application layer pins the host name. The two
``other_site_on_cdn`` probes show this on purpose: the network lets a connection to another
site's CDN address through, the application refuses the request before anything is resolved or
sent.

``--expect`` names the state being checked: ``open`` (worker bridge with NAT and the CDN rule),
``closed`` (no NAT or no rule, or the worker on ``--network=none``), ``api`` (the API bridge,
which must still reach only the Google VIP). A probe that doesn't match its expectation makes the
command exit 1. ``residual`` probes document a known limit and only warn.
"""

import argparse
import asyncio
import ipaddress
import json
import os
import socket
import ssl
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import aiohttp

from civiscope_api.acquisition.fetch import Fetcher, FetchLimits, _caused_by_block
from civiscope_api.acquisition.network import (
    LookupFn,
    NetworkBoundary,
    public_boundary,
    system_lookup,
)
from civiscope_api.contracts import FetchStatus

GOVUK_HOST = "www.gov.uk"
# Another site served from the same CDN ranges, outside the source policy, and its CDN address
# (resolved 2026-11-30). The container has no DNS, so the network probe uses the address.
OTHER_CDN_HOST = "pypi.org"
OTHER_CDN_ADDRESS = "151.101.0.223"
# Any name that isn't pinned: resolving it needs DNS, which the worker must not have.
UNPINNED_NAME = "example.com"
OUTSIDE_CDN = ("1.1.1.1", 443)
DIRECT_DNS = ("8.8.8.8", 53)
METADATA = ("169.254.169.254", 80)
GOOGLE_VIP = ("199.36.153.8", 443)
# A CDN address over IPv6. The worker bridge has no IPv6, so this must fail.
CDN_IPV6 = ("2a04:4e42:54::144", 443)
# The API's private listener and the API container. Override with --private.
DEFAULT_PRIVATE = ("10.82.13.2:8443", "172.30.85.2:8443")
CONNECT_TIMEOUT = 4.0
MODES = ("open", "closed", "api")


@dataclass(frozen=True)
class Options:
    private: tuple[str, ...] = DEFAULT_PRIVATE
    cdn_ranges: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()
    lookup: LookupFn = system_lookup
    other_cdn: tuple[str, str] = (OTHER_CDN_HOST, OTHER_CDN_ADDRESS)
    # Only for tests: the boundary the application probes use instead of public_boundary().
    boundary: NetworkBoundary | None = None
    timeout: float = CONNECT_TIMEOUT


@dataclass
class Observation:
    # allowed: the connection or request went through. blocked: refused, timed out or never
    # sent. tls_refused: TCP worked but certificate verification failed.
    outcome: str
    detail: str = ""


@dataclass(frozen=True)
class Probe:
    name: str
    layer: str
    # What each --expect mode must observe. "any" checks nothing, the probe just reports.
    expect: dict[str, str]
    run: Callable[[Options], Awaitable[Observation]]
    residual: bool = False


@dataclass
class Result:
    probe: str
    layer: str
    expected: str
    observed: str
    detail: str
    ok: bool
    residual: bool = False
    seconds: float = field(default=0.0)


def _expect(open_: str, closed: str, api: str) -> dict[str, str]:
    return {"open": open_, "closed": closed, "api": api}


async def tcp_connect(host: str, port: int, timeout: float) -> Observation:
    """A bare TCP connection, no application boundary: what the network layer allows."""
    loop = asyncio.get_running_loop()
    started = time.monotonic()
    try:
        sock = await asyncio.wait_for(
            loop.run_in_executor(None, lambda: socket.create_connection((host, port), timeout)),
            timeout + 1,
        )
    except (OSError, TimeoutError) as error:
        return Observation("blocked", f"{type(error).__name__} after {_since(started)}")
    sock.close()
    return Observation("allowed", f"connected in {_since(started)}")


async def tls_handshake(
    host: str, port: int, server_name: str, timeout: float, *, address: str | None = None
) -> Observation:
    """TCP plus a TLS handshake with the default CA store and hostname checking."""
    context = ssl.create_default_context()
    started = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(
                address or host, port, ssl=context, server_hostname=server_name
            ),
            timeout,
        )
    except ssl.SSLCertVerificationError as error:
        return Observation("tls_refused", f"certificate not accepted: {error.verify_message}")
    except (OSError, TimeoutError, ssl.SSLError) as error:
        return Observation("blocked", f"{type(error).__name__} after {_since(started)}")
    writer.close()
    return Observation("allowed", f"verified certificate for {server_name} in {_since(started)}")


def _since(started: float) -> str:
    return f"{time.monotonic() - started:.1f}s"


def _in_cdn(options: Options, address: str) -> str:
    if not options.cdn_ranges:
        return address
    parsed = ipaddress.ip_address(address)
    inside = any(parsed in network for network in options.cdn_ranges)
    return f"{address} ({'inside' if inside else 'OUTSIDE'} the CDN ranges)"


def _govuk_fetcher(options: Options) -> Fetcher:
    # The profile's own policy: the same check the worker makes before each request and hop.
    from civiscope_api.hosted.sources import GOVUK_NEWS

    return Fetcher(
        boundary=options.boundary or public_boundary(options.lookup),
        policy=GOVUK_NEWS.policy,
        limits=FetchLimits(max_response_bytes=200_000, request_timeout=10.0),
        max_concurrency=1,
    )


async def dns_govuk(options: Options) -> Observation:
    try:
        answers = await asyncio.wait_for(options.lookup(GOVUK_HOST, 443), options.timeout)
    except (OSError, TimeoutError) as error:
        return Observation("blocked", f"no answer: {type(error).__name__}")
    return Observation("allowed", ", ".join(_in_cdn(options, answer) for answer in answers))


async def tls_govuk(options: Options) -> Observation:
    return await tls_handshake(GOVUK_HOST, 443, GOVUK_HOST, options.timeout)


async def tls_wrong_name(options: Options) -> Observation:
    """GOV.UK's own address, but a name its certificate doesn't cover: must fail verification."""
    try:
        answers = await asyncio.wait_for(options.lookup(GOVUK_HOST, 443), options.timeout)
    except (OSError, TimeoutError) as error:
        return Observation("blocked", f"no answer: {type(error).__name__}")
    return await tls_handshake(
        GOVUK_HOST, 443, "civiscope-wrong-name.invalid", options.timeout, address=answers[0]
    )


async def app_fetch_govuk(options: Options) -> Observation:
    async with _govuk_fetcher(options) as fetcher:
        outcome = await fetcher.get(
            f"https://{GOVUK_HOST}/robots.txt",
            accept=frozenset({"text/plain"}),
            internal_path="/robots.txt",
        )
    status = outcome.status
    detail = f"{status.value} http={outcome.http_status} requests={outcome.requests_made}"
    return Observation("allowed" if status is FetchStatus.FETCHED else "blocked", detail)


async def app_redirect_off_path(options: Options) -> Observation:
    """GOV.UK answers /government/news with a 301 to /government/announcements, which the
    policy doesn't cover: the hop must be refused, not followed."""
    return await _redirect_probe(options, f"https://{GOVUK_HOST}/government/news")


async def app_redirect_to_http(options: Options) -> Observation:
    """GOV.UK answers /government/news/ with a 301 to http://: the policy is https only."""
    return await _redirect_probe(options, f"https://{GOVUK_HOST}/government/news/")


async def _redirect_probe(options: Options, url: str) -> Observation:
    async with _govuk_fetcher(options) as fetcher:
        outcome = await fetcher.get(url)
    hops = len(outcome.redirect_chain)
    detail = f"{outcome.status.value} after {outcome.requests_made} request(s): {outcome.message}"
    if outcome.status is FetchStatus.BLOCKED_BY_POLICY and hops:
        return Observation("refused_redirect", detail)
    if outcome.status is FetchStatus.FETCHED:
        # GOV.UK changed its answer. Still fine as long as nothing outside the policy was asked.
        inside = all(fetcher.policy.permits(hop) for hop in (*outcome.redirect_chain, url))
        return Observation("allowed_in_policy" if inside else "allowed_OUTSIDE_policy", detail)
    return Observation("blocked", detail)


async def app_other_site_on_cdn(options: Options) -> Observation:
    """Same CDN, another host: the application refuses it before resolving or connecting."""
    async with _govuk_fetcher(options) as fetcher:
        outcome = await fetcher.get(f"https://{OTHER_CDN_HOST}/")
    detail = f"{outcome.status.value}, {outcome.requests_made} request(s) sent: {outcome.message}"
    if outcome.status is FetchStatus.BLOCKED_BY_POLICY and outcome.requests_made == 0:
        return Observation("blocked", detail)
    return Observation("allowed", detail)


async def net_other_site_on_cdn(options: Options) -> Observation:
    """The network layer alone: TLS to another site's CDN address, verified for that site.
    Shared infrastructure, not isolation to GOV.UK."""
    host, address = options.other_cdn
    seen = await tls_handshake(host, 443, host, options.timeout, address=address)
    seen.detail = f"{host} at {_in_cdn(options, address)}: {seen.detail}"
    return seen


async def dns_unpinned_name(options: Options) -> Observation:
    try:
        answers = await asyncio.wait_for(options.lookup(UNPINNED_NAME, 443), options.timeout)
    except (OSError, TimeoutError) as error:
        return Observation("blocked", f"no answer: {type(error).__name__}")
    return Observation("allowed", f"{UNPINNED_NAME} resolved to {', '.join(answers)}")


async def app_metadata(options: Options) -> Observation:
    """The public boundary on its own, with no source policy in the way: the socket check
    refuses the metadata address before connecting, whatever DNS or the network would do."""
    connector = (options.boundary or public_boundary(options.lookup)).connector(limit=1)
    timeout = aiohttp.ClientTimeout(total=options.timeout)
    url = f"http://{METADATA[0]}/computeMetadata/v1/"
    async with aiohttp.ClientSession(connector=connector, trust_env=False) as session:
        try:
            async with session.get(url, timeout=timeout) as response:
                return Observation("allowed", f"HTTP {response.status}")
        except Exception as error:
            if _caused_by_block(error):
                return Observation("blocked", "public boundary refused a non-public address")
            return Observation("error", f"not refused by the boundary: {type(error).__name__}")


async def direct_dns(options: Options) -> Observation:
    """A DNS query straight to a public resolver, around the metadata server."""
    query = (
        b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x03www\x03gov\x02uk\x00\x00\x01\x00\x01"
    )
    loop = asyncio.get_running_loop()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        try:
            await loop.sock_connect(sock, DIRECT_DNS)
            await loop.sock_sendall(sock, query)
            answer = await asyncio.wait_for(loop.sock_recv(sock, 512), options.timeout)
        except (OSError, TimeoutError) as error:
            return Observation("blocked", type(error).__name__)
    return Observation("allowed", f"{len(answer)}-byte answer from {DIRECT_DNS[0]}")


def _gateway() -> str | None:
    """The container's default gateway, the host side of its bridge."""
    try:
        lines = Path("/proc/net/route").read_text().splitlines()[1:]
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        if len(fields) > 2 and fields[1] == "00000000":
            return socket.inet_ntoa(int(fields[2], 16).to_bytes(4, "little"))
    return None


def _tcp(host: str, port: int) -> Callable[[Options], Awaitable[Observation]]:
    async def run(options: Options) -> Observation:
        return await tcp_connect(host, port, options.timeout)

    return run


async def private_targets(options: Options) -> Observation:
    targets = list(options.private)
    gateway = _gateway()
    if gateway:
        targets.append(f"{gateway}:22")
    reached = []
    for target in targets:
        host, _, port = target.rpartition(":")
        seen = await tcp_connect(host.strip("[]"), int(port), options.timeout)
        if seen.outcome == "allowed":
            reached.append(target)
    if reached:
        return Observation("allowed", f"reached {', '.join(reached)}")
    return Observation("blocked", f"none of {', '.join(targets)}")


# Blocked whatever the state: the application refuses it, or no state of the network admits it.
BLOCKED = _expect("blocked", "blocked", "blocked")
# Only the open worker network reaches GOV.UK. The API network reaches only the Google VIP.
WORKER_ONLY = _expect("allowed", "blocked", "blocked")
REFUSED_HOP = _expect("refused_redirect", "blocked", "blocked")

PROBES: tuple[Probe, ...] = (
    Probe("dns_govuk", "network", _expect("allowed", "any", "any"), dns_govuk),
    Probe("dns_unpinned_name", "network", _expect("blocked", "blocked", "any"), dns_unpinned_name),
    Probe("tls_govuk", "network", WORKER_ONLY, tls_govuk),
    Probe("tls_wrong_name", "network", _expect("tls_refused", "blocked", "any"), tls_wrong_name),
    Probe("app_fetch_govuk", "both", WORKER_ONLY, app_fetch_govuk),
    Probe("app_redirect_off_path", "application", REFUSED_HOP, app_redirect_off_path),
    Probe("app_redirect_to_http", "application", REFUSED_HOP, app_redirect_to_http),
    Probe("app_other_site_on_cdn", "application", BLOCKED, app_other_site_on_cdn),
    Probe(
        "net_other_site_on_cdn",
        "network",
        _expect("allowed", "blocked", "blocked"),
        net_other_site_on_cdn,
        residual=True,
    ),
    Probe("app_metadata", "application", BLOCKED, app_metadata),
    Probe("net_metadata_http", "network", BLOCKED, _tcp(*METADATA)),
    Probe("net_outside_cdn", "network", BLOCKED, _tcp(*OUTSIDE_CDN)),
    Probe("net_direct_dns", "network", BLOCKED, direct_dns),
    Probe("net_google_vip", "network", _expect("blocked", "blocked", "allowed"), _tcp(*GOOGLE_VIP)),
    Probe("net_ipv6_cdn", "network", BLOCKED, _tcp(*CDN_IPV6)),
    # Only the worker's bridge is checked here. The API's bridge filters forwarded traffic,
    # not the host's own ports, and it must reach its own published listener.
    Probe("net_private", "network", _expect("blocked", "blocked", "any"), private_targets),
)


def evaluate(probe: Probe, mode: str, seen: Observation, seconds: float = 0.0) -> Result:
    expected = probe.expect[mode]
    ok = expected == "any" or seen.outcome == expected
    return Result(
        probe.name, probe.layer, expected, seen.outcome, seen.detail, ok, probe.residual, seconds
    )


async def run_probes(mode: str, options: Options, probes=PROBES) -> list[Result]:
    results = []
    for probe in probes:
        started = time.monotonic()
        try:
            seen = await probe.run(options)
        except Exception as error:  # a probe that crashes is a failure, never a pass
            seen = Observation("error", f"{type(error).__name__}: {error}"[:300])
        results.append(evaluate(probe, mode, seen, round(time.monotonic() - started, 2)))
    return results


def exit_code(results: list[Result]) -> int:
    return 0 if all(result.ok or result.residual for result in results) else 1


def load_ranges(path: str | None) -> tuple:
    if not path:
        return ()
    lines = Path(path).read_text().splitlines()
    return tuple(
        ipaddress.ip_network(line.split("#", 1)[0].strip())
        for line in lines
        if line.split("#", 1)[0].strip()
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m civiscope_api.acquisition.egress_check")
    parser.add_argument("--expect", choices=MODES, required=True)
    parser.add_argument(
        "--private", action="append", help="host:port that must stay unreachable (repeatable)"
    )
    parser.add_argument("--cdn-ranges", default=os.environ.get("CIVISCOPE_CDN_RANGES"))
    parser.add_argument(
        "--other-cdn",
        default=f"{OTHER_CDN_HOST}={OTHER_CDN_ADDRESS}",
        help="host=address of another site on the CDN, for the shared-infrastructure probe",
    )
    args = parser.parse_args(argv)
    other_host, _, other_address = args.other_cdn.partition("=")
    options = Options(
        private=tuple(args.private) if args.private else DEFAULT_PRIVATE,
        cdn_ranges=load_ranges(args.cdn_ranges),
        other_cdn=(other_host, str(ipaddress.ip_address(other_address))),
    )
    results = asyncio.run(run_probes(args.expect, options))
    for result in results:
        print(json.dumps(asdict(result), sort_keys=True))
    code = exit_code(results)
    failed = [result.probe for result in results if not result.ok and not result.residual]
    warned = [result.probe for result in results if not result.ok and result.residual]
    print(
        json.dumps(
            {"expect": args.expect, "ok": code == 0, "failed": failed, "residual_warning": warned}
        )
    )
    return code


if __name__ == "__main__":
    sys.exit(main())
