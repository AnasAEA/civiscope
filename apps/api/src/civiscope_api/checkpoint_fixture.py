"""One authored development fixture. Neither the route nor the boundary is request-controlled."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web

from civiscope_api.acquisition import FeedSource, collect, fixture_boundary
from civiscope_api.contracts import (
    AcquisitionBudget,
    AcquisitionRequest,
    InvestigationRunResult,
    OriginRule,
    SourcePolicy,
)

COLLECTION_ID = "checkpoint-fixture"
SEED_URL = "http://checkpoint.example/news/water-notice"
POLICY = SourcePolicy(
    policy_id="checkpoint-fixture",
    version="2026-11-16",
    description="Synthetic local checkpoint page; no live sources.",
    reuse_purpose="Authored synthetic development fixture.",
    allowed_origins=(
        OriginRule(scheme="http", host="checkpoint.example", path_prefixes=("/news",)),
    ),
    min_request_interval_seconds=0,
)


def acquisition_request(job_id: str, report_id: str) -> AcquisitionRequest:
    return AcquisitionRequest(
        run_id=job_id,
        investigation_id=report_id,
        seed_url=SEED_URL,
        source_policy=POLICY.ref,
        max_depth=0,
        budget=AcquisitionBudget(
            max_page_fetches=1,
            max_discovery_requests=0,
            max_elapsed_seconds=10,
            max_response_bytes=100_000,
            max_concurrency=1,
            max_retries_per_url=0,
        ),
    )


@asynccontextmanager
async def fixture_server() -> AsyncIterator[int]:
    async def robots(_: web.Request) -> web.Response:
        return web.Response(text="User-agent: *\nAllow: /news/\n")

    async def page(_: web.Request) -> web.Response:
        return web.Response(
            body=Path(__file__).with_name("fixtures").joinpath("water-notice.html").read_bytes(),
            content_type="text/html",
        )

    app = web.Application()
    app.router.add_get("/robots.txt", robots)
    app.router.add_get("/news/water-notice", page)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()


async def collect_fixture(request: AcquisitionRequest, environment: str) -> InvestigationRunResult:
    if environment not in ("development", "test"):
        raise ValueError("checkpoint fixtures are unavailable in hosted environments")
    if request != acquisition_request(request.run_id, request.investigation_id):
        raise ValueError("checkpoint request differs from trusted fixture configuration")
    async with fixture_server() as port:
        return await collect(
            request,
            sources={POLICY.policy_id: FeedSource(POLICY)},
            boundary=fixture_boundary(
                {"checkpoint.example": f"127.0.0.1:{port}"}, environment=environment
            ),
        )
