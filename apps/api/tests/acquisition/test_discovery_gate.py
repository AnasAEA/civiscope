"""The discovery gate: the production default and the evaluation settings used for #39."""

import asyncio

from acq_support import NOW, SEED, A, B, Site, default_routes, policy
from acq_support import request as build_request

from civiscope_api.acquisition import FeedSource, collect
from civiscope_api.acquisition.collector import (
    DEFAULT_GATE,
    MIN_DISCOVERY_RELEVANCE,
    DiscoveryGate,
    lexical_scorer,
)
from civiscope_api.contracts import (
    CoverageLimitationCode,
    DiscoveryMethod,
    FrontierDecision,
    InvestigationRunResult,
)

SPORTS = f"{A}/news/sports-day"
RESULTS = f"{A}/news/water-test-results"
COUNCIL = f"{A}/news/council-statement"


def collect_with(gate: DiscoveryGate | None, routes=None, **budget) -> InvestigationRunResult:
    async def scenario() -> InvestigationRunResult:
        site = Site(routes)
        source = policy()
        options = {} if gate is None else {"gate": gate}
        async with site.serve():
            return await collect(
                build_request(SEED, source, **budget),
                sources={source.policy_id: FeedSource(source)},
                boundary=site.boundary(),
                now=lambda: NOW,
                **options,
            )

    return asyncio.run(scenario())


def trace_rows(result: InvestigationRunResult) -> list[tuple]:
    return [
        (e.url, e.method, e.depth, e.decision, e.relevance_score) for e in result.discovery_trace
    ]


def decisions(result: InvestigationRunResult) -> dict[str, FrontierDecision]:
    return {event.url: event.decision for event in result.discovery_trace}


def fetched(result: InvestigationRunResult) -> list[str]:
    return [a.requested_url for a in result.acquisitions]


def test_default_gate_is_the_lexical_gate_at_the_production_threshold() -> None:
    assert DiscoveryGate(MIN_DISCOVERY_RELEVANCE, lexical_scorer, 0, None) == DEFAULT_GATE
    assert MIN_DISCOVERY_RELEVANCE == 0.2
    default, explicit = collect_with(None), collect_with(DiscoveryGate())
    assert trace_rows(default) == trace_rows(explicit)
    assert fetched(default) == fetched(explicit)
    assert decisions(default)[SPORTS] is FrontierDecision.SKIPPED_LOW_RELEVANCE


def test_explore_admits_the_best_feed_item_under_the_threshold() -> None:
    result = collect_with(DiscoveryGate(explore=1))
    assert decisions(result)[SPORTS] is FrontierDecision.ENQUEUED
    assert SPORTS in fetched(result)
    # one decision per URL, and the score kept is the ordering score, under the threshold
    urls = [event.url for event in result.discovery_trace]
    assert len(urls) == len(set(urls))
    sports = next(e for e in result.discovery_trace if e.url == SPORTS)
    assert sports.relevance_score < MIN_DISCOVERY_RELEVANCE
    assert CoverageLimitationCode.RELEVANCE_FILTER not in {
        limitation.code for limitation in result.coverage_limitations
    }


def test_explore_ranks_skipped_items_with_its_own_scorer() -> None:
    routes = default_routes()
    feed = routes[f"{A}/news/feed.xml"]
    extra = (
        "<item><title>Library opening hours</title><link>http://town-a.example/news/library"
        "</link></item></channel>"
    )
    routes[f"{A}/news/feed.xml"] = (feed[0], feed[1], feed[2].replace("</channel>", extra))

    def prefers_library(seed):
        return lambda candidate: 1.0 if candidate.url.endswith("/library") else 0.0

    by_lexical = collect_with(DiscoveryGate(explore=1), routes)
    by_other = collect_with(DiscoveryGate(explore=1, explore_scorer=prefers_library), routes)
    # both items score 0 lexically: discovery order decides, sports day comes first in the feed
    assert decisions(by_lexical)[SPORTS] is FrontierDecision.ENQUEUED
    assert decisions(by_lexical)[f"{A}/news/library"] is FrontierDecision.SKIPPED_LOW_RELEVANCE
    assert decisions(by_other)[f"{A}/news/library"] is FrontierDecision.ENQUEUED
    assert decisions(by_other)[SPORTS] is FrontierDecision.SKIPPED_LOW_RELEVANCE


def test_hyperlinks_are_never_gated() -> None:
    result = collect_with(DiscoveryGate(min_relevance=1.1))
    trace = {event.url: event for event in result.discovery_trace}
    assert trace[COUNCIL].method is DiscoveryMethod.HYPERLINK
    assert trace[COUNCIL].decision is FrontierDecision.ENQUEUED
    assert trace[RESULTS].decision is FrontierDecision.SKIPPED_LOW_RELEVANCE
    assert trace[f"{B}/wire/water-notice-copy"].decision is FrontierDecision.SKIPPED_LOW_RELEVANCE


def test_the_scorer_orders_the_frontier_under_a_tight_budget() -> None:
    def prefers_sports(seed):
        return lambda candidate: 1.0 if candidate.url == SPORTS else 0.0

    result = collect_with(
        DiscoveryGate(min_relevance=-1.0, scorer=prefers_sports), max_page_fetches=2
    )
    assert fetched(result) == [SEED, SPORTS]
    assert decisions(result)[RESULTS] is FrontierDecision.SKIPPED_BUDGET
