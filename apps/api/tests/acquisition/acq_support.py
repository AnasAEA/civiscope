"""A small synthetic site served on loopback for collector tests.

Everything here is invented test material on reserved ``.example`` hosts. It is a development
fixture only and does not replace the authored demonstration corpus.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from aiohttp import web

from civiscope_api.acquisition import FeedSource, FetchLimits, collect, fixture_boundary
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    DiscoveryEndpoint,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
)

NOW = datetime(2026, 11, 13, 10, 0, tzinfo=UTC)
A = "http://town-a.example"
B = "http://town-b.example"
SEED = f"{A}/news/water-notice"
SHARED = (
    "Synthetic wire copy: the Town A water service says routine tests on Tuesday found no "
    "contamination and that tap water remains safe to drink for all residents."
)

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]
Route = str | tuple[int, dict[str, str], bytes | str] | Handler


def page(title: str, body: str, *, head: str = "", lang: str = "en") -> str:
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        f'<meta name="civiscope-fixture" content="synthetic"><title>{title} | Town A</title>'
        f"{head}</head><body><nav><a href='/news/sports-day'>Sports</a></nav>"
        f"<article><h1>{title}</h1><p>Synthetic test page.</p>{body}</article>"
        "<footer>Synthetic fixture footer <a href='/news/footer-link'>Imprint</a></footer>"
        "</body></html>"
    )


FEED = f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Town A news (synthetic)</title>
<item><title>Water test results published for Town A</title>
  <link>{A}/news/water-test-results</link>
  <description>&lt;p&gt;Laboratory results for tap water tests.&lt;/p&gt;</description>
  <pubDate>Thu, 12 Nov 2026 09:00:00 +0100</pubDate></item>
<item><title>School sports day moved to Friday</title>
  <link>{A}/news/sports-day</link><description>Football and running.</description></item>
<item><title>Council statement on tap water</title><link>{A}/news/council-statement</link></item>
<item><title>Wire: Town A tap water safe, tests say</title>
  <link>{B}/wire/water-notice-copy</link></item>
</channel></rss>"""


def default_routes() -> dict[str, Route]:
    return {
        f"{A}/robots.txt": (
            200,
            {"Content-Type": "text/plain"},
            "User-agent: *\nDisallow: /news/private/\n",
        ),
        SEED: page(
            "Water notice",
            f"<p>{SHARED}</p>"
            "<p>The <a href='/news/council-statement'>council statement</a> gives details and "
            "an <a href='/news/lab-results-archive'>archive of water test results</a> exists.</p>"
            "<p>See also <a href='https://outside.example/blog'>an outside blog</a>, the "
            "<a href='/admin/login'>staff login</a> and a "
            "<a href='/news/private/memo'>private memo about water</a>.</p>",
            head=(
                '<meta property="article:published_time" content="2026-11-12T07:00:00+01:00">'
                '<link rel="alternate" type="application/rss+xml" href="/news/feed.xml">'
            ),
        ),
        f"{A}/news/council-statement": page(
            "Council statement on tap water",
            "<p>The council confirms that tap water tests were carried out on Tuesday.</p>"
            "<p>The <a href='/news/test-method'>water test method</a> is described separately.</p>",
        ),
        f"{A}/news/test-method": page(
            "Water test method",
            "<p>Samples of tap water are taken at six points.</p>"
            "<p><a href='/news/deep-page'>Further water sampling notes</a></p>",
            head='<meta name="date" content="2026-11-10">',
        ),
        f"{A}/news/deep-page": page("Deep page", "<p>Too deep to be collected.</p>"),
        f"{A}/news/feed.xml": (200, {"Content-Type": "application/rss+xml"}, FEED),
        f"{A}/news/water-test-results": page(
            "Water test results published for Town A",
            "<p>All tap water samples met the standard.</p>",
            head=(
                '<script type="application/ld+json">'
                '{"@type": "NewsArticle", "datePublished": "2026-11-12T08:00:00Z"}</script>'
            ),
        ),
        f"{A}/news/sports-day": page("School sports day", "<p>Football and running.</p>"),
        f"{A}/news/private/memo": page("Private memo", "<p>Must not be collected.</p>"),
        f"{B}/wire/water-notice-copy": page(
            "Wire: Town A tap water safe, tests say", f"<p>{SHARED}</p><p>Syndicated copy.</p>"
        ),
    }


def policy(**overrides: object) -> SourcePolicy:
    values: dict[str, object] = {
        "policy_id": "synthetic-towns",
        "version": "test-1",
        "description": "Synthetic fixture sites for collector tests (not real sources).",
        "reuse_purpose": "Authored test material.",
        "allowed_origins": (
            OriginRule(scheme="http", host="town-a.example", path_prefixes=("/news",)),
            OriginRule(scheme="http", host="town-b.example", path_prefixes=("/wire",)),
        ),
        "discovery_endpoints": (DiscoveryEndpoint(url=f"{A}/news/feed.xml"),),
        "min_request_interval_seconds": 0.0,
    }
    values.update(overrides)
    return SourcePolicy(**values)


class Site:
    """Serves routes keyed by ``http://host/path`` and records every request it receives."""

    def __init__(self, routes: dict[str, Route] | None = None) -> None:
        self.routes = default_routes() if routes is None else routes
        self.requests: list[web.Request] = []
        self.port = 0

    @property
    def hits(self) -> list[str]:
        return [f"http://{r.headers.get('Host', '')}{r.path_qs}" for r in self.requests]

    def paths(self) -> list[str]:
        return [request.path for request in self.requests]

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        self.requests.append(request)
        host = request.headers.get("Host", "").split(":")[0]
        route = self.routes.get(f"http://{host}{request.path}")
        if route is None:
            return web.Response(status=404, text="synthetic not found")
        if isinstance(route, str):
            return web.Response(text=route, content_type="text/html", charset="utf-8")
        if isinstance(route, tuple):
            status, headers, body = route
            payload = body.encode() if isinstance(body, str) else body
            return web.Response(status=status, headers=headers, body=payload)
        return await route(request)

    @asynccontextmanager
    async def serve(self, host: str = "127.0.0.1") -> AsyncIterator["Site"]:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._handle)
        runner = web.AppRunner(app, handle_signals=False, shutdown_timeout=0.1)
        await runner.setup()
        site = web.TCPSite(runner, host, self.port)
        await site.start()
        self.port = runner.addresses[0][1]
        try:
            yield self
        finally:
            await runner.cleanup()

    def boundary(self, *hosts: str):
        names = hosts or ("town-a.example", "town-b.example")
        return fixture_boundary(dict.fromkeys(names, f"127.0.0.1:{self.port}"), environment="test")


def request(seed: str = SEED, source: SourcePolicy | None = None, **budget: object):
    max_depth = budget.pop("max_depth", 2)
    return AcquisitionRequest(
        run_id="run-test",
        investigation_id="case-test",
        seed_url=seed,
        source_policy=(source or policy()).ref,
        max_depth=max_depth,
        budget=AcquisitionBudget(**budget),
    )


async def run_collector(
    site: Site,
    seed: str = SEED,
    *,
    source: SourcePolicy | None = None,
    limits: FetchLimits | None = None,
    **budget: object,
) -> InvestigationRunResult:
    source = source or policy()
    return await collect(
        request(seed, source, **budget),
        sources={source.policy_id: FeedSource(source)},
        boundary=site.boundary(),
        fetch_limits=limits,
        now=lambda: NOW,
    )


def collect_once(routes: dict[str, Route] | None = None, seed: str = SEED, **options: object):
    """Serve the site, run the collector once and return (result, site)."""

    async def scenario() -> tuple[InvestigationRunResult, Site]:
        site = Site(routes)
        async with site.serve():
            return await run_collector(site, seed, **options), site

    return asyncio.run(scenario())
