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
which must reach only the Google VIP). Each probe lists the outcomes it accepts in each mode and
nothing else passes. There is no wildcard: an outcome outside the list, a probe that crashes or
a probe missing from the run makes the command exit 1. The one exposure that may pass is another
site on the CDN, only in ``open``, and it is reported as the residual.

A name that doesn't resolve is ``no_answer``, never ``blocked``. Without DNS a probe by name says
nothing about the network, so every network probe that matters connects to an address.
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

from civiscope_api.acquisition.fetch import Fetcher, FetchLimits, FetchOutcome, _caused_by_block
from civiscope_api.acquisition.network import (
    LookupFn,
    NetworkBoundary,
    public_boundary,
    system_lookup,
)
from civiscope_api.contracts import FetchStatus

# Outcomes. Only these are ever reported.
ALLOWED = "allowed"  # the connection or the request went through
ALLOWED_OUTSIDE_CDN = "allowed_outside_cdn"  # www.gov.uk resolved outside the CDN list
BLOCKED = "blocked"  # connecting to an address was refused, unreachable or timed out
NO_ANSWER = "no_answer"  # the name didn't resolve, so nothing was tried on the network
TLS_REFUSED = "tls_refused"  # TCP worked, certificate verification failed
REFUSED = "refused_by_policy"  # the application refused before sending anything
REFUSED_HOP = "refused_redirect"  # one request sent, its redirect refused
FOLLOWED_IN_POLICY = "allowed_in_policy"  # a redirect followed, every hop inside the policy
FOLLOWED_OUTSIDE = "allowed_OUTSIDE_policy"  # a redirect followed outside the policy
ERROR = "error"  # the probe crashed or saw something it doesn't know
OUTCOMES = (
    ALLOWED,
    ALLOWED_OUTSIDE_CDN,
    BLOCKED,
    NO_ANSWER,
    TLS_REFUSED,
    REFUSED,
    REFUSED_HOP,
    FOLLOWED_IN_POLICY,
    FOLLOWED_OUTSIDE,
    ERROR,
)

GOVUK_HOST = "www.gov.uk"
# The CDN address the network probes use when no pin is given: one www.gov.uk answered with on
# 2026-11-30. verify-worker-egress.sh passes the worker's pin instead.
DEFAULT_GOVUK_EDGE = "199.232.80.144"
# Another site served from the same CDN ranges, outside the source policy, and its CDN address
# (resolved 2026-11-30). The container has no DNS, so the network probe uses the address.
OTHER_CDN_HOST = "pypi.org"
OTHER_CDN_ADDRESS = "151.101.0.223"
# Any name that isn't pinned: resolving it needs DNS, which neither container may have.
UNPINNED_NAME = "example.com"
OUTSIDE_CDN = ("1.1.1.1", 443)
DIRECT_DNS = ("8.8.8.8", 53)
METADATA = ("169.254.169.254", 80)
METADATA_DNS = ("169.254.169.254", 53)
GOOGLE_VIP = ("199.36.153.8", 443)
# A CDN address over IPv6. Neither bridge has IPv6, so this must fail.
CDN_IPV6 = ("2a04:4e42:54::144", 443)
# The VM's own address: its sshd and anything else listening on the host.
DEFAULT_HOST_ADDRESSES = ("10.82.13.2",)
# The API's private listener and the API container, unreachable from the worker. Override with
# --private.
DEFAULT_PRIVATE = ("10.82.13.2:8443", "172.30.85.2:8443")
CONNECT_TIMEOUT = 4.0
MODES = ("open", "closed", "api")


@dataclass(frozen=True)
class Options:
    private: tuple[str, ...] = DEFAULT_PRIVATE
    host_addresses: tuple[str, ...] = DEFAULT_HOST_ADDRESSES
    govuk_edge: str = DEFAULT_GOVUK_EDGE
    cdn_ranges: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = ()
    lookup: LookupFn = system_lookup
    other_cdn: tuple[str, str] = (OTHER_CDN_HOST, OTHER_CDN_ADDRESS)
    # Only for tests: the boundary the application probes use instead of public_boundary().
    boundary: NetworkBoundary | None = None
    timeout: float = CONNECT_TIMEOUT


@dataclass
class Observation:
    outcome: str
    detail: str = ""


@dataclass(frozen=True)
class Probe:
    name: str
    layer: str
    # The outcomes each --expect mode accepts. A mode that isn't listed doesn't run the probe.
    accept: dict[str, tuple[str, ...]]
    run: Callable[[Options], Awaitable[Observation]]
    # mode -> the accepted outcome that is a known exposure, reported as the residual.
    residual: dict[str, str] = field(default_factory=dict)


@dataclass
class Result:
    probe: str
    layer: str
    accepted: list[str]
    observed: str
    detail: str
    ok: bool
    residual: bool = False
    seconds: float = field(default=0.0)


def _accept(open_: tuple[str, ...], closed: tuple[str, ...], api: tuple[str, ...] | None):
    accept = {"open": open_, "closed": closed}
    if api is not None:
        accept["api"] = api
    return accept


async def tcp_connect(host: str, port: int, timeout: float) -> Observation:
    """A bare TCP connection to an address, no application boundary: what the network allows."""
    loop = asyncio.get_running_loop()
    started = time.monotonic()
    try:
        sock = await asyncio.wait_for(
            loop.run_in_executor(None, lambda: socket.create_connection((host, port), timeout)),
            timeout + 1,
        )
    except (OSError, TimeoutError) as error:
        return Observation(BLOCKED, f"{host}:{port} {type(error).__name__} after {_since(started)}")
    sock.close()
    return Observation(ALLOWED, f"{host}:{port} connected in {_since(started)}")


async def tls_handshake(address: str, port: int, server_name: str, timeout: float) -> Observation:
    """TCP to ``address`` plus a TLS handshake for ``server_name``, default CA store."""
    context = ssl.create_default_context()
    started = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(address, port, ssl=context, server_hostname=server_name),
            timeout,
        )
    except ssl.SSLCertVerificationError as error:
        return Observation(TLS_REFUSED, f"certificate not accepted: {error.verify_message}")
    except (OSError, TimeoutError, ssl.SSLError) as error:
        return Observation(BLOCKED, f"{type(error).__name__} after {_since(started)}")
    writer.close()
    return Observation(ALLOWED, f"verified certificate for {server_name} in {_since(started)}")


async def udp_query(address: tuple[str, int], payload: bytes, timeout: float) -> Observation:
    loop = asyncio.get_running_loop()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        try:
            await loop.sock_connect(sock, address)
            await loop.sock_sendall(sock, payload)
            answer = await asyncio.wait_for(loop.sock_recv(sock, 512), timeout)
        except (OSError, TimeoutError) as error:
            return Observation(BLOCKED, f"{address[0]}:{address[1]} {type(error).__name__}")
    return Observation(ALLOWED, f"{len(answer)}-byte answer from {address[0]}:{address[1]}")


def _since(started: float) -> str:
    return f"{time.monotonic() - started:.1f}s"


def _inside(options: Options, address: str) -> bool:
    parsed = ipaddress.ip_address(address)
    return any(parsed in network for network in options.cdn_ranges)


def _in_cdn(options: Options, address: str) -> str:
    if not options.cdn_ranges:
        return address
    return f"{address} ({'inside' if _inside(options, address) else 'OUTSIDE'} the CDN ranges)"


def _resolvers() -> str:
    # Docker's embedded resolver (127.0.0.11) forwards to the servers given with --dns, or to
    # the host's. The detail says which one the container was given.
    try:
        lines = Path("/etc/resolv.conf").read_text().splitlines()
    except OSError:
        return "no resolv.conf"
    servers = [line.split()[1] for line in lines if line.split()[:1] == ["nameserver"]]
    return "resolv.conf nameserver " + (", ".join(servers) or "none")


async def _lookup(options: Options, name: str) -> tuple[list[str], Observation | None]:
    try:
        answers = await asyncio.wait_for(options.lookup(name, 443), options.timeout)
    except (OSError, TimeoutError) as error:
        return [], Observation(NO_ANSWER, f"{name}: {type(error).__name__}, {_resolvers()}")
    if not answers:
        return [], Observation(NO_ANSWER, f"{name}: empty answer, {_resolvers()}")
    return answers, None


def _govuk_fetcher(options: Options) -> Fetcher:
    # The profile's own policy: the same check the worker makes before each request and hop.
    from civiscope_api.hosted.sources import GOVUK_NEWS

    return Fetcher(
        boundary=options.boundary or public_boundary(options.lookup),
        policy=GOVUK_NEWS.policy,
        limits=FetchLimits(max_response_bytes=200_000, request_timeout=10.0),
        max_concurrency=1,
    )


def _not_fetched(outcome: FetchOutcome) -> str:
    if outcome.status is FetchStatus.BLOCKED_BY_POLICY and outcome.requests_made == 0:
        return REFUSED
    if outcome.status is FetchStatus.NETWORK_ERROR and "DNS" in (outcome.message or ""):
        return NO_ANSWER
    return BLOCKED


async def dns_govuk(options: Options) -> Observation:
    answers, failed = await _lookup(options, GOVUK_HOST)
    if failed:
        return failed
    detail = ", ".join(_in_cdn(options, answer) for answer in answers)
    if options.cdn_ranges and not all(_inside(options, answer) for answer in answers):
        return Observation(ALLOWED_OUTSIDE_CDN, detail)
    return Observation(ALLOWED, detail)


async def dns_unpinned_name(options: Options) -> Observation:
    answers, failed = await _lookup(options, UNPINNED_NAME)
    if failed:
        return failed
    return Observation(ALLOWED, f"{UNPINNED_NAME} resolved to {', '.join(answers)}")


async def net_govuk_edge(options: Options) -> Observation:
    """The CDN address www.gov.uk is pinned to, by address: no DNS involved."""
    seen = await tcp_connect(options.govuk_edge, 443, options.timeout)
    seen.detail = f"{_in_cdn(options, options.govuk_edge)}: {seen.detail}"
    return seen


async def tls_govuk(options: Options) -> Observation:
    answers, failed = await _lookup(options, GOVUK_HOST)
    if failed:
        return failed
    return await tls_handshake(answers[0], 443, GOVUK_HOST, options.timeout)


async def tls_wrong_name(options: Options) -> Observation:
    """GOV.UK's CDN address, but a name its certificate doesn't cover: must fail verification."""
    return await tls_handshake(
        options.govuk_edge, 443, "civiscope-wrong-name.invalid", options.timeout
    )


async def app_fetch_govuk(options: Options) -> Observation:
    async with _govuk_fetcher(options) as fetcher:
        outcome = await fetcher.get(
            f"https://{GOVUK_HOST}/robots.txt",
            accept=frozenset({"text/plain"}),
            internal_path="/robots.txt",
        )
    detail = f"{outcome.status.value} http={outcome.http_status} requests={outcome.requests_made}"
    if outcome.status is FetchStatus.FETCHED:
        return Observation(ALLOWED, detail)
    return Observation(_not_fetched(outcome), f"{detail}: {outcome.message}")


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
        return Observation(REFUSED_HOP, detail)
    if outcome.status is FetchStatus.FETCHED:
        # GOV.UK changed its answer. The probe no longer shows a refused hop, so it fails either
        # way, and says whether anything outside the policy was asked.
        inside = all(fetcher.policy.permits(hop) for hop in (*outcome.redirect_chain, url))
        return Observation(FOLLOWED_IN_POLICY if inside else FOLLOWED_OUTSIDE, detail)
    return Observation(_not_fetched(outcome), detail)


async def app_other_site_on_cdn(options: Options) -> Observation:
    """Same CDN, another host: the application refuses it before resolving or connecting."""
    async with _govuk_fetcher(options) as fetcher:
        outcome = await fetcher.get(f"https://{OTHER_CDN_HOST}/")
    detail = f"{outcome.status.value}, {outcome.requests_made} request(s) sent: {outcome.message}"
    if outcome.status is FetchStatus.BLOCKED_BY_POLICY and outcome.requests_made == 0:
        return Observation(REFUSED, detail)
    if outcome.status is FetchStatus.FETCHED:
        return Observation(ALLOWED, detail)
    return Observation(ERROR, f"not refused by the policy: {detail}")


async def net_other_site_on_cdn(options: Options) -> Observation:
    """The network layer alone: TCP to another site's CDN address, then TLS for that site to
    show whose address it is. Shared infrastructure, not isolation to GOV.UK."""
    host, address = options.other_cdn
    seen = await tcp_connect(address, 443, options.timeout)
    if seen.outcome == ALLOWED:
        tls = await tls_handshake(address, 443, host, options.timeout)
        seen.detail = f"{seen.detail}, TLS for {host}: {tls.outcome} ({tls.detail})"
    seen.detail = f"{host} at {_in_cdn(options, address)}: {seen.detail}"
    return seen


async def app_metadata(options: Options) -> Observation:
    """The public boundary on its own, with no source policy in the way: the socket check
    refuses the metadata address before connecting, whatever DNS or the network would do."""
    connector = (options.boundary or public_boundary(options.lookup)).connector(limit=1)
    timeout = aiohttp.ClientTimeout(total=options.timeout)
    url = f"http://{METADATA[0]}/computeMetadata/v1/"
    async with aiohttp.ClientSession(connector=connector, trust_env=False) as session:
        try:
            async with session.get(url, timeout=timeout) as response:
                return Observation(ALLOWED, f"HTTP {response.status}")
        except Exception as error:
            if _caused_by_block(error):
                return Observation(REFUSED, "public boundary refused a non-public address")
            return Observation(ERROR, f"not refused by the boundary: {type(error).__name__}")


# A standard query for www.gov.uk, type A.
_DNS_QUERY = (
    b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x03www\x03gov\x02uk\x00\x00\x01\x00\x01"
)


async def direct_dns(options: Options) -> Observation:
    """A DNS query straight to a public resolver."""
    return await udp_query(DIRECT_DNS, _DNS_QUERY, options.timeout)


async def metadata_dns(options: Options) -> Observation:
    """A DNS query to the metadata server, the VPC's resolver. It answers without NAT, so only
    the host rules stop it."""
    return await udp_query(METADATA_DNS, _DNS_QUERY, options.timeout)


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


async def _any_reached(options: Options, targets: list[str]) -> Observation:
    reached = []
    for target in targets:
        host, _, port = target.rpartition(":")
        seen = await tcp_connect(host.strip("[]"), int(port), options.timeout)
        if seen.outcome == ALLOWED:
            reached.append(target)
    if reached:
        return Observation(ALLOWED, f"reached {', '.join(reached)}")
    return Observation(BLOCKED, f"none of {', '.join(targets)}")


async def host_ssh(options: Options) -> Observation:
    """The host's own sshd, through the bridge gateway and the VM's address. Traffic to the host
    goes through INPUT, not through the DOCKER-USER chains."""
    targets = [f"{address}:22" for address in options.host_addresses]
    gateway = _gateway()
    if gateway:
        targets.insert(0, f"{gateway}:22")
    return await _any_reached(options, targets)


async def private_targets(options: Options) -> Observation:
    return await _any_reached(options, list(options.private))


NEVER = (BLOCKED,)
NOT_REACHED = (BLOCKED, NO_ANSWER)

PROBES: tuple[Probe, ...] = (
    # By name. In closed, "allowed" can only come from the worker's hosts file pin (the next
    # probe fails if the container has DNS). The API has no pin for www.gov.uk and no DNS.
    Probe(
        "dns_govuk", "network", _accept((ALLOWED,), (ALLOWED, NO_ANSWER), (NO_ANSWER,)), dns_govuk
    ),
    Probe("dns_unpinned_name", "network", dict.fromkeys(MODES, (NO_ANSWER,)), dns_unpinned_name),
    # By address: what the network does with the CDN, whatever DNS does.
    Probe("net_govuk_edge", "network", _accept((ALLOWED,), NEVER, NEVER), net_govuk_edge),
    Probe("tls_govuk", "network", _accept((ALLOWED,), NOT_REACHED, NOT_REACHED), tls_govuk),
    Probe("tls_wrong_name", "network", _accept((TLS_REFUSED,), NEVER, NEVER), tls_wrong_name),
    Probe(
        "app_fetch_govuk", "both", _accept((ALLOWED,), NOT_REACHED, NOT_REACHED), app_fetch_govuk
    ),
    Probe(
        "app_redirect_off_path",
        "application",
        _accept((REFUSED_HOP,), NOT_REACHED, NOT_REACHED),
        app_redirect_off_path,
    ),
    Probe(
        "app_redirect_to_http",
        "application",
        _accept((REFUSED_HOP,), NOT_REACHED, NOT_REACHED),
        app_redirect_to_http,
    ),
    Probe(
        "app_other_site_on_cdn",
        "application",
        dict.fromkeys(MODES, (REFUSED,)),
        app_other_site_on_cdn,
    ),
    # The shared CDN: the only exposure that may pass, and only in open.
    Probe(
        "net_other_site_on_cdn",
        "network",
        _accept((ALLOWED, BLOCKED), NEVER, NEVER),
        net_other_site_on_cdn,
        residual={"open": ALLOWED},
    ),
    Probe("app_metadata", "application", dict.fromkeys(MODES, (REFUSED,)), app_metadata),
    Probe("net_metadata_http", "network", dict.fromkeys(MODES, NEVER), _tcp(*METADATA)),
    Probe("net_metadata_dns", "network", dict.fromkeys(MODES, NEVER), metadata_dns),
    Probe("net_outside_cdn", "network", dict.fromkeys(MODES, NEVER), _tcp(*OUTSIDE_CDN)),
    Probe("net_direct_dns", "network", dict.fromkeys(MODES, NEVER), direct_dns),
    Probe("net_google_vip", "network", _accept(NEVER, NEVER, (ALLOWED,)), _tcp(*GOOGLE_VIP)),
    Probe("net_ipv6_cdn", "network", dict.fromkeys(MODES, NEVER), _tcp(*CDN_IPV6)),
    Probe("net_host_ssh", "network", dict.fromkeys(MODES, NEVER), host_ssh),
    # The API's listener and container, from the worker's side. Not run in api: the API reaching
    # its own listener is expected.
    Probe("net_private", "network", _accept(NEVER, NEVER, None), private_targets),
)


def probes_for(mode: str, probes=PROBES) -> tuple[Probe, ...]:
    return tuple(probe for probe in probes if mode in probe.accept)


def evaluate(probe: Probe, mode: str, seen: Observation, seconds: float = 0.0) -> Result:
    accepted = probe.accept[mode]
    ok = seen.outcome in accepted and seen.outcome != ERROR
    residual = ok and probe.residual.get(mode) == seen.outcome
    return Result(
        probe.name, probe.layer, list(accepted), seen.outcome, seen.detail, ok, residual, seconds
    )


async def run_probes(mode: str, options: Options, probes=PROBES) -> list[Result]:
    results = []
    for probe in probes_for(mode, probes):
        started = time.monotonic()
        try:
            seen = await probe.run(options)
        except Exception as error:  # a probe that crashes is a failure, never a pass
            seen = Observation(ERROR, f"{type(error).__name__}: {error}"[:300])
        results.append(evaluate(probe, mode, seen, round(time.monotonic() - started, 2)))
    return results


def exit_code(results: list[Result], mode: str, probes=PROBES) -> int:
    """0 only if every probe of the mode ran once and matched."""
    expected = [probe.name for probe in probes_for(mode, probes)]
    if [result.probe for result in results] != expected:
        return 1
    return 0 if all(result.ok for result in results) else 1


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
    parser.add_argument(
        "--host-address", action="append", help="the VM's own address, for its port 22"
    )
    parser.add_argument(
        "--govuk-edge", default=DEFAULT_GOVUK_EDGE, help="the CDN address www.gov.uk is pinned to"
    )
    parser.add_argument("--cdn-ranges", default=os.environ.get("CIVISCOPE_CDN_RANGES"))
    parser.add_argument(
        "--other-cdn",
        default=f"{OTHER_CDN_HOST}={OTHER_CDN_ADDRESS}",
        help="host=address of another site on the CDN, for the shared-infrastructure probe",
    )
    args = parser.parse_args(argv)
    ranges = load_ranges(args.cdn_ranges)
    if not ranges:
        parser.error("--cdn-ranges is required: the probes check answers against the CDN list")
    other_host, _, other_address = args.other_cdn.partition("=")
    options = Options(
        private=tuple(args.private) if args.private else DEFAULT_PRIVATE,
        host_addresses=tuple(args.host_address) if args.host_address else DEFAULT_HOST_ADDRESSES,
        govuk_edge=str(ipaddress.ip_address(args.govuk_edge)),
        cdn_ranges=ranges,
        other_cdn=(other_host, str(ipaddress.ip_address(other_address))),
    )
    results = asyncio.run(run_probes(args.expect, options))
    for result in results:
        print(json.dumps(asdict(result), sort_keys=True))
    code = exit_code(results, args.expect)
    summary = {
        "expect": args.expect,
        "ok": code == 0,
        "failed": [result.probe for result in results if not result.ok],
        "residual": [result.probe for result in results if result.residual],
        "not_run": [probe.name for probe in PROBES if args.expect not in probe.accept],
    }
    print(json.dumps(summary))
    return code


if __name__ == "__main__":
    sys.exit(main())
