"""The network boundary: which destinations a connection may reach.

Two boundaries exist and they share no switch:

* the public boundary connects only to globally routable addresses;
* the fixture boundary connects only to the loopback targets of an explicit host map, and only
  outside hosted environments. The one hosted exception is ``hosted_rehearsal_boundary``: the
  same loopback-only boundary, for a hosted rehearsal that switched fixture collection on.

Both are enforced where the socket is created, on the address the connection will really use. A
host name is therefore never validated against one DNS answer and connected using another.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

import aiohttp
from aiohttp.abc import AbstractResolver

from civiscope_api.contracts import ConnectorKind

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
LookupFn = Callable[[str, int], Awaitable[list[str]]]

_NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
FIXTURE_HOST_SUFFIXES = (".example", ".test")
FIXTURE_ENVIRONMENTS = ("development", "test")
_FIXTURE_NAME = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


class BlockedDestinationError(Exception):
    """The destination is outside the network boundary. Nothing was sent to it."""


class FixtureUnavailableError(Exception):
    """The fixture boundary was requested where it must not exist."""


def is_public_address(address: IPAddress) -> bool:
    """True only for addresses on the public internet.

    IPv6 forms that embed an IPv4 address are judged by the embedded address or refused outright,
    so ``::ffff:127.0.0.1`` and NAT64/6to4/Teredo encodings cannot smuggle a private destination.
    """
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return is_public_address(address.ipv4_mapped)
        if address.sixtofour is not None or address.teredo is not None:
            return False
        if any(address in network for network in _NAT64) or address.is_site_local:
            return False
    return address.is_global and not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def parse_ip_literal(host: str) -> IPAddress | None:
    """Return the address if ``host`` is an IP literal in any form the socket layer accepts."""
    candidate = host.strip("[]").split("%", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        pass
    try:
        # Legacy forms such as 2130706433, 0x7f.1 or 127.1 are accepted by inet_aton.
        return ipaddress.IPv4Address(socket.inet_aton(candidate))
    except (OSError, ValueError):
        return None


async def system_lookup(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


def _resolve_result(host: str, address: IPAddress, port: int) -> dict[str, Any]:
    return {
        "hostname": host,
        "host": str(address),
        "port": port,
        "family": socket.AF_INET6 if address.version == 6 else socket.AF_INET,
        "proto": 0,
        "flags": socket.AI_NUMERICHOST,
    }


class _PublicResolver(AbstractResolver):
    """Resolves once per connection and refuses the host if any answer is non-public."""

    def __init__(self, lookup: LookupFn) -> None:
        self._lookup = lookup

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[dict[str, Any]]:
        answers = await self._lookup(host, port)
        if not answers:
            raise OSError(f"no address found for {host}")
        results = []
        for answer in answers:
            address = ipaddress.ip_address(answer.split("%", 1)[0])
            if not is_public_address(address):
                raise BlockedDestinationError("host resolves to a non-public address")
            results.append(_resolve_result(host, address, port))
        return results

    async def close(self) -> None:
        return None


class _StaticResolver(AbstractResolver):
    """Maps fictional host names to fixed local targets. Performs no DNS query at all."""

    def __init__(self, hosts: Mapping[str, tuple[IPAddress, int]]) -> None:
        self._hosts = dict(hosts)

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[dict[str, Any]]:
        target = self._hosts.get(host.lower().rstrip("."))
        if target is None:
            raise BlockedDestinationError("host is not part of the fixture ecosystem")
        return [_resolve_result(host, target[0], target[1])]

    async def close(self) -> None:
        return None


@dataclass(frozen=True)
class NetworkBoundary:
    """A resolver plus the final say on every address a socket is opened to."""

    kind: ConnectorKind
    resolver: AbstractResolver
    address_allowed: Callable[[IPAddress, int], bool]

    def _socket_factory(self, addr_info: tuple[Any, ...]) -> socket.socket:
        family, kind, proto, _, sockaddr = addr_info
        address = ipaddress.ip_address(str(sockaddr[0]).split("%", 1)[0])
        if not self.address_allowed(address, int(sockaddr[1])):
            raise BlockedDestinationError("connection target is outside the network boundary")
        return socket.socket(family, kind, proto)

    def connector(self, *, limit: int = 8) -> aiohttp.TCPConnector:
        """A connector whose every connection passes through this boundary.

        The DNS cache is off so each new connection is resolved and checked afresh.
        """
        return aiohttp.TCPConnector(
            resolver=self.resolver,
            use_dns_cache=False,
            socket_factory=self._socket_factory,
            limit=limit,
        )


def public_boundary(lookup: LookupFn = system_lookup) -> NetworkBoundary:
    """Boundary for real sources. There is no option to admit private addresses."""
    return NetworkBoundary(
        kind=ConnectorKind.PUBLIC,
        resolver=_PublicResolver(lookup),
        address_allowed=lambda address, _port: is_public_address(address),
    )


def fixture_boundary(hosts: Mapping[str, str], *, environment: str) -> NetworkBoundary:
    """Boundary for the authored fictional ecosystem served on this machine.

    ``hosts`` maps a reserved host name to ``"127.0.0.1:port"``. It must come from trusted
    developer configuration. The boundary refuses to exist in a hosted environment, accepts only
    reserved ``.example``/``.test`` names and only loopback targets, and reaches nothing else.
    """
    if environment not in FIXTURE_ENVIRONMENTS:
        raise FixtureUnavailableError(
            "the fixture connector is only available in development and test environments"
        )
    return _loopback_boundary(hosts)


def hosted_rehearsal_boundary(
    hosts: Mapping[str, str],
    *,
    environment: str,
    access_mode: str,
    release_stage: str,
    fixture_collection: bool,
) -> NetworkBoundary:
    """The fixture boundary for the hosted ``rehearsal-fixture`` profile (hosted/sources.py).

    Same rules as ``fixture_boundary``: reserved names, loopback targets, nothing else, and the
    runs it collects are marked ``fixture``. Only who may build it differs: a hosted read-write
    deployment in the rehearsal stage that switched fixture collection on. The public boundary
    has no switch and doesn't change.
    """
    if not (
        environment == "hosted"
        and access_mode == "read_write"
        and release_stage == "rehearsal"
        and fixture_collection is True
    ):
        raise FixtureUnavailableError(
            "hosted fixture collection needs a read-write rehearsal with fixture collection on"
        )
    return _loopback_boundary(hosts)


def _loopback_boundary(hosts: Mapping[str, str]) -> NetworkBoundary:
    """Only through the two gated constructors above."""
    targets: dict[str, tuple[IPAddress, int]] = {}
    for name, target in hosts.items():
        host = name.lower()
        if not (_FIXTURE_NAME.fullmatch(host) and host.endswith(FIXTURE_HOST_SUFFIXES)):
            raise FixtureUnavailableError(f"fixture host must use a reserved name: {name}")
        literal, _, port = target.rpartition(":")
        address = parse_ip_literal(literal)
        valid_port = port.isascii() and port.isdecimal() and 1 <= int(port) <= 65535
        if address is None or not address.is_loopback or not valid_port:
            raise FixtureUnavailableError(f"fixture target must be a loopback address: {name}")
        targets[host] = (address, int(port))
    if not targets:
        raise FixtureUnavailableError("the fixture connector needs at least one host")
    allowed = set(targets.values())
    return NetworkBoundary(
        kind=ConnectorKind.FIXTURE,
        resolver=_StaticResolver(targets),
        address_allowed=lambda address, port: (address, port) in allowed,
    )
