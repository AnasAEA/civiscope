"""Authenticated DNS lookup for a pilot machine whose local resolver synthesizes addresses."""

import asyncio
import json

import aiohttp

from civiscope_api.acquisition.network import public_boundary

DNS_ENDPOINT = "https://1.1.1.1/dns-query"
MAX_DNS_BYTES = 65_536


async def public_dns_lookup(host: str, port: int) -> list[str]:
    # Use the fixed public resolver with normal TLS and socket destination checks. The collector
    # validates every address it returns as usual, including the entire AAAA answer.
    async with aiohttp.ClientSession(
        connector=public_boundary().connector(limit=2),
        trust_env=False,
        auto_decompress=False,
        timeout=aiohttp.ClientTimeout(total=4),
        headers={"Accept": "application/dns-json", "Accept-Encoding": "identity"},
    ) as session:

        async def records(record_type: int) -> list[str]:
            async with session.get(
                DNS_ENDPOINT, params={"name": host, "type": record_type}, allow_redirects=False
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
