"""Retry-After, backoff and per-host pacing stay inside the run's budgets."""

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
from acq_support import NOW, SEED, A, Site, default_routes, page, policy
from acq_support import request as build_request
from aiohttp import web

from civiscope_api.acquisition import FeedSource, collect, extract
from civiscope_api.acquisition.fetch import Fetcher, _retry_after
from civiscope_api.contracts import (
    CoverageLimitationCode,
    ExtractionStatus,
    FetchStatus,
    RunStatus,
)


class Clock:
    """A monotonic clock that only moves when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.now += seconds
        await asyncio.sleep(0)


def answers(*responses):
    """A route that gives each response in turn, then repeats the last one."""
    queue = list(responses)

    async def handler(_request: web.Request) -> web.Response:
        status, headers, body = queue.pop(0) if len(queue) > 1 else queue[0]
        return web.Response(status=status, headers=headers, text=body)

    return handler


OK = (200, {"Content-Type": "text/html"}, page("Water notice", "<p>Tap water is safe.</p>"))


def run(routes, clock: Clock, **budget):
    async def scenario():
        site = Site(routes)
        async with site.serve():
            source = policy()
            result = await collect(
                build_request(SEED, source, **budget),
                sources={source.policy_id: FeedSource(source)},
                boundary=site.boundary(),
                now=lambda: NOW,
                monotonic=clock.monotonic,
                sleep=clock.sleep,
            )
            return result, site

    return asyncio.run(scenario())


def seed_only(seed_route):
    routes = default_routes()
    routes[SEED] = seed_route
    return routes


def test_retry_after_seconds_is_waited_before_the_retry() -> None:
    clock = Clock()
    route = answers((429, {"Retry-After": "3"}, "slow down"), OK)
    result, site = run(seed_only(route), clock, max_depth=0, max_retries_per_url=1)
    seed = result.acquisitions[0]
    assert seed.fetch_status is FetchStatus.FETCHED and seed.response.attempts == 2
    assert result.budget.retries == 1
    assert clock.sleeps == [3.0]
    assert site.paths().count("/news/water-notice") == 2


def test_retry_after_as_an_http_date_uses_the_server_clock() -> None:
    clock = Clock()
    server_now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    headers = {
        "Date": format_datetime(server_now, usegmt=True),
        "Retry-After": format_datetime(server_now + timedelta(seconds=5), usegmt=True),
    }
    route = answers((503, headers, "maintenance"), OK)
    result, _ = run(seed_only(route), clock, max_depth=0, max_retries_per_url=1)
    assert result.acquisitions[0].fetch_status is FetchStatus.FETCHED
    assert clock.sleeps == [5.0]


def test_a_long_retry_after_is_not_waited_for() -> None:
    clock = Clock()
    route = answers((429, {"Retry-After": "120"}, "slow down"), OK)
    result, site = run(seed_only(route), clock, max_depth=0, max_retries_per_url=2)
    seed = result.acquisitions[0]
    assert seed.fetch_status is FetchStatus.HTTP_ERROR
    assert "server asked to wait 120s; not retried, the pause is too long" in seed.failure.message
    assert site.paths().count("/news/water-notice") == 1
    assert result.budget.retries == 0 and clock.sleeps == []


def test_a_pause_past_the_time_budget_is_not_waited_for() -> None:
    clock = Clock()
    route = answers((503, {"Retry-After": "20"}, "maintenance"), OK)
    result, site = run(
        seed_only(route), clock, max_depth=0, max_retries_per_url=2, max_elapsed_seconds=10
    )
    seed = result.acquisitions[0]
    assert seed.fetch_status is FetchStatus.HTTP_ERROR
    assert "not retried, no time left to wait" in seed.failure.message
    assert site.paths().count("/news/water-notice") == 1


def test_without_retry_after_the_backoff_doubles() -> None:
    clock = Clock()
    error = (500, {}, "error")
    route = answers(error, error, OK)
    result, _ = run(seed_only(route), clock, max_depth=0, max_retries_per_url=2)
    assert result.acquisitions[0].fetch_status is FetchStatus.FETCHED
    assert result.budget.retries == 2
    assert clock.sleeps == [1.0, 2.0]


def test_a_slow_down_holds_back_the_whole_host() -> None:
    clock = Clock()
    routes = default_routes()
    routes[f"{A}/news/council-statement"] = answers((429, {"Retry-After": "4"}, "slow down"))

    async def scenario():
        site = Site(routes)
        async with (
            site.serve(),
            Fetcher(
                boundary=site.boundary(),
                policy=policy(),
                monotonic=clock.monotonic,
                sleep=clock.sleep,
            ) as fetcher,
        ):
            first = await fetcher.get(f"{A}/news/council-statement")
            wait = fetcher.wait_before_next(f"{A}/news/sports-day")
            interval = fetcher.interval_for("town-a.example")
            other_host = fetcher.wait_before_next("http://town-b.example/wire/x")
            await fetcher.get(f"{A}/news/sports-day")
            return first, wait, interval, other_host

    first, wait, interval, other_host = asyncio.run(scenario())
    assert first.status is FetchStatus.HTTP_ERROR and first.retry_after == 4.0
    assert wait == pytest.approx(4.0)
    assert interval == 1.0  # the policy asked for 0 s; after a 429 we space requests out
    assert other_host == 0.0
    assert clock.sleeps == [4.0]


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"Retry-After": "7"}, 7.0),
        ({"Retry-After": " 0 "}, 0.0),
        ({"Retry-After": "99999999"}, 86_400.0),
        ({"Retry-After": "soon"}, None),
        ({"Retry-After": "-5"}, None),
        ({}, None),
        (
            {
                "Date": "Sun, 29 Nov 2026 12:00:00 GMT",
                "Retry-After": "Sun, 29 Nov 2026 11:59:00 GMT",
            },
            0.0,
        ),
    ],
)
def test_retry_after_parsing(headers, expected) -> None:
    assert _retry_after(headers) == expected


# --- partial documents -------------------------------------------------------------------------


def test_text_cut_at_the_limit_is_stored_as_partial(monkeypatch) -> None:
    monkeypatch.setattr(extract, "MAX_TEXT_CHARS", 300)
    routes = seed_only(page("Water notice", "<p>Tap water is safe to drink.</p>" * 40))
    result, _ = run(routes, Clock(), max_depth=0)
    seed = result.acquisitions[0]
    assert seed.extraction_status is ExtractionStatus.PARTIAL
    assert seed.artifact_version_id is not None
    assert "the rest of the page was not extracted" in seed.failure.message
    assert len(result.artifacts[0].text) < 400
    assert result.status is RunStatus.PARTIAL
    details = [
        item.detail
        for item in result.coverage_limitations
        if item.code is CoverageLimitationCode.EXTRACTION_FAILURES
    ]
    assert details == [
        "1 document(s) were stored only in part: what is missing from them was not read."
    ]


def test_text_under_the_limit_is_not_partial() -> None:
    result, _ = run(seed_only(OK), Clock(), max_depth=0)
    assert result.acquisitions[0].extraction_status is ExtractionStatus.EXTRACTED
    assert result.acquisitions[0].failure is None
