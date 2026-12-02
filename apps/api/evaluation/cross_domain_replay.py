"""Replay public evidence excerpts through the collector and BM25, using loopback only."""

import asyncio
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from html import escape
from statistics import median
from time import perf_counter
from urllib.parse import urlsplit

from aiohttp import web

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.cross_domain import (
    CrossDomainSource,
    PublisherOrigin,
    source_overlap,
)
from civiscope_api.acquisition.network import fixture_boundary
from civiscope_api.acquisition.planner import JsonSearchIndex
from civiscope_api.contracts import AcquisitionBudget, AcquisitionRequest, OriginRule, SourcePolicy
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)
from civiscope_api.investigation.pipeline import investigate
from civiscope_api.investigation.retrieval import SeedAnchoredBM25

SEED = "http://citizen.test/report/seed"
INDEX = "http://catalog.test/search"
SECOND_INDEX = "http://other-catalog.test/search"
SHARED_OZONE = (
    "shows that international efforts that curbed ozone-destroying chemicals are working."
)


@dataclass(frozen=True)
class Evidence:
    publisher: str
    url: str
    date: str | None
    title: str
    quote: str
    reading: str
    shared_passage: str | None = None
    context_quote: str | None = None


@dataclass(frozen=True)
class Investigation:
    name: str
    title: str
    lead: str
    search_word: str
    evidence: tuple[Evidence, ...]
    robots_refusal: str | None = None
    index_failure: bool = False


CASES = (
    Investigation(
        "temperature",
        "2024 global temperature crossed the pre-industrial warming threshold in every dataset",
        "The claim concerns an annual warming estimate against the 1850–1900 baseline. "
        "What do the international estimates and uncertainty margins say?",
        "temperature",
        (
            Evidence(
                "Copernicus C3S (ECMWF)",
                "https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level",
                "2025-01-10",
                "2024 global temperature and pre-industrial warming",
                "This is equivalent to 1.60°C above an estimate of the 1850-1900 temperature "
                "designated to be the pre-industrial level.",
                "ERA5 estimate above 1.5°C.",
            ),
            Evidence(
                "WMO",
                "https://public.wmo.int/files/state-of-global-climate-2024-glance",
                "2025-03-19",
                "2024 global temperature and pre-industrial baseline",
                "It confirms that 2024 was the warmest year on record, with a global "
                "temperature of 1.55 ± 0.13 °C above the pre-industrial baseline.",
                "Synthesis includes ERA5 and GISTEMP. The uncertainty range crosses 1.5°C.",
            ),
            Evidence(
                "NASA",
                "https://science.nasa.gov/earth/earth-observatory/2024-was-the-warmest-year-on-record-153806/",
                "2025-01-11",
                "2024 global temperature and warming estimate",
                "NASA scientists further estimate Earth in 2024 was about 1.47 degrees Celsius "
                "(2.65 degrees Fahrenheit) warmer than the 1850–1900 average.",
                "The GISTEMP point estimate is below 1.5°C, contrary to the claim.",
            ),
        ),
    ),
    Investigation(
        "ozone",
        "2024 Antarctic ozone hole ranks seventh smallest across the full satellite record",
        "The claim uses the whole satellite record starting in 1979. Check whether the "
        "ranking instead starts when ozone recovery began and which groups produced it.",
        "ozone",
        (
            Evidence(
                "NASA",
                "https://www.nasa.gov/earth/climate-change/ozone-layer/nasa-noaa-rank-2024-ozone-hole-as-7th-smallest-since-recovery-began/",
                "2024-10-30",
                "2024 Antarctic ozone hole joint NASA and NOAA release",
                "ranked the seventh smallest since recovery began in 1992",
                "Seventh in the recovery era beginning in 1992.",
                SHARED_OZONE,
            ),
            Evidence(
                "NOAA",
                "https://www.noaa.gov/news-release/2024-antarctic-ozone-hole-ranks-7th-smallest-since-recovery-began",
                "2024-10-30",
                "2024 Antarctic ozone hole joint NOAA and NASA release",
                "this year's hole ranked 20th-smallest in area across 45 years of observations.",
                "The joint report gives 20th for the full satellite record beginning in 1979.",
                SHARED_OZONE,
                context_quote=(
                    "1979, when scientists started tracking Antarctic ozone levels "
                    "with satellite data"
                ),
            ),
            Evidence(
                "Australian Bureau of Meteorology",
                "https://www.bom.gov.au/climate/current/annual/aus/2024/",
                None,
                "2024 Antarctic ozone hole since 2019",
                "The 2024 Antarctic ozone hole was the smallest since 2019",
                "Different time window. The statement explicitly uses NASA satellite measurements.",
            ),
            Evidence(
                "NOAA",
                "https://www.noaa.gov/news-release/2023-ozone-hole-ranks-12th-largest-on-record",
                "2023-11-01",
                "2023 Antarctic ozone hole satellite record size rank",
                "ranks as the 12th largest since 1979",
                "Wrong year and statistic for the 2024 claim. High vocabulary overlap.",
            ),
        ),
    ),
    Investigation(
        "coal",
        "Last UK coal power station Ratcliffe closed in 2025",
        "The claim gives the date for ending electricity generation at Ratcliffe-on-Soar. "
        "Look for the operator record and other dated statements about the final shutdown.",
        "coal",
        (
            Evidence(
                "Uniper",
                "https://www.uniper.energy/united-kingdom/power-plants-united-kingdom/ratcliffe-soar",
                None,
                "Ratcliffe UK last coal power station closed",
                "closed its doors for the final time on 30 September 2024",
                "Operator record directly contradicts 2025. Page date unavailable in the excerpt.",
            ),
            Evidence(
                "UK Parliament",
                "https://questions-statements.parliament.uk/written-statements/detail/2024-11-14/hlws215",
                "2024-11-14",
                "Ratcliffe UK last coal power station closure",
                "At the end of September 2024, Great Britain’s last coal fired electricity "
                "power plant, Ratcliffe-on-Soar, closed after over 50 years in service.",
                "The minister reported the closure in a statement to Parliament.",
            ),
            Evidence(
                "Rushcliffe Borough Council",
                "https://www.rushcliffe.gov.uk/planning-growth/planning-policy/ratcliffe-local-development-order/",
                None,
                "Ratcliffe UK last coal power station development",
                "The power station closed in September 2024 in line with government policy "
                "to end coal-fired power generation.",
                "Injected robots refusal. This excerpt should be absent from the collected run.",
            ),
            Evidence(
                "Uniper",
                "https://www.uniper.energy/news/uniper-accelerates-coal-phase-out-in-the-uk-one-unit-of-the-coal-fired-power-plant-in-ratcliffe-on-soar-will-be-shut-down-early",
                None,
                "Uniper Ratcliffe coal power station early closure of one unit",
                "Uniper will close one of the four 500 MW units of the Ratcliffe hard "
                "coal-fired power plant as early as the end of September 2022",
                "A plan for one unit. Misleading if read as the closure date of the entire plant.",
            ),
        ),
        robots_refusal="Rushcliffe Borough Council",
        index_failure=True,
    ),
)


def html(title: str, date: str | None, *paragraphs: str | None) -> str:
    meta = f'<meta property="article:published_time" content="{date}">' if date else ""
    body = "".join(f"<p>{escape(text)}</p>" for text in paragraphs if text)
    return f"<title>{escape(title)}</title>{meta}<main>{body}</main>"


async def replay(case: Investigation) -> dict:
    documents = {}
    for index, evidence in enumerate(case.evidence):
        slug = urlsplit(evidence.url).path.strip("/").rsplit("/", 1)[-1]
        documents[f"http://publisher-{index}.test/articles/{slug}"] = evidence
    publishers = [
        PublisherOrigin(
            "Replay submitter",
            OriginRule(scheme="http", host="citizen.test", path_prefixes=("/report",)),
        )
    ]
    publishers += [
        PublisherOrigin(
            evidence.publisher,
            OriginRule(scheme="http", host=urlsplit(url).hostname, path_prefixes=("/articles",)),
        )
        for url, evidence in documents.items()
    ]
    indexes = (
        JsonSearchIndex(INDEX, max_results=10),
        JsonSearchIndex(SECOND_INDEX, max_results=10),
    )
    index_rules = tuple(
        OriginRule(
            scheme="http", host=urlsplit(index.endpoint).hostname, path_prefixes=("/search",)
        )
        for index in indexes
    )
    policy = SourcePolicy(
        policy_id="cross-domain-replay",
        version="replay-1",
        description="Loopback excerpt replay",
        reuse_purpose="Public excerpts for local evaluation only.",
        allowed_origins=(*[item.rule for item in publishers], *index_rules),
        min_request_interval_seconds=0,
    )
    source = CrossDomainSource(policy, tuple(publishers), indexes)
    queries = []

    async def serve(req: web.Request) -> web.Response:
        url = f"http://{req.host}{req.path}"
        if req.path == "/robots.txt":
            disallow = any(
                urlsplit(key).netloc == req.host and evidence.publisher == case.robots_refusal
                for key, evidence in documents.items()
            )
            return web.Response(
                text=f"User-agent: *\nDisallow: {'/articles' if disallow else ''}\n"
            )
        if url in {INDEX, SECOND_INDEX}:
            query = req.query["q"]
            queries.append((req.host, query))
            if url == SECOND_INDEX and case.index_failure:
                return web.Response(status=503, text="Injected catalog outage")
            if case.name == "coal" and "2025" in query.split():
                return web.json_response({"results": []})
            found = [
                {"link": key, "title": value.title, "public_timestamp": value.date}
                for n, (key, value) in enumerate(documents.items())
                if case.search_word in query.split()
                and (case.index_failure or n % 2 == (url == SECOND_INDEX))
            ]
            return web.json_response({"results": found})
        if url == SEED:
            return web.Response(
                text=html(case.title, "2026-11-30", case.lead), content_type="text/html"
            )
        if evidence := documents.get(url):
            return web.Response(
                text=html(
                    evidence.title,
                    evidence.date,
                    evidence.context_quote,
                    evidence.quote,
                    evidence.shared_passage,
                ),
                content_type="text/html",
            )
        return web.Response(status=404)

    app = web.Application()
    app.router.add_get("/{path:.*}", serve)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        boundary = fixture_boundary(
            {rule.host: f"127.0.0.1:{runner.addresses[0][1]}" for rule in policy.allowed_origins},
            environment="test",
        )
        request = AcquisitionRequest(
            run_id=f"replay-{case.name}",
            investigation_id=f"replay-{case.name}",
            seed_url=SEED,
            source_policy=policy.ref,
            max_depth=1,
            budget=AcquisitionBudget(
                max_page_fetches=6,
                max_discovery_requests=4,
                max_elapsed_seconds=5,
                max_retries_per_url=0,
            ),
        )
        run = await collect(
            request,
            sources={policy.policy_id: source},
            boundary=boundary,
            now=lambda: datetime(2026, 11, 30, tzinfo=UTC),
        )
    finally:
        await runner.cleanup()

    stored = in_format(run, RunResultFormat.COMPATIBLE)
    started = perf_counter()
    version = investigate(stored, SeedAnchoredBM25())
    analysis_seconds = perf_counter() - started
    assert version is not None
    artifacts = {artifact.version_id: artifact for artifact in stored.artifacts}
    acquisitions = {
        item.artifact_version_id: item for item in stored.acquisitions if item.artifact_version_id
    }
    reviewed = []
    for artifact in stored.artifacts:
        evidence = documents.get(artifact.source_url)
        if evidence is None:
            continue
        start = artifact.text.index(evidence.quote)
        span = artifact.span(start, start + len(evidence.quote))
        assert artifact.supports(span)
        context = {}
        if evidence.context_quote:
            start = artifact.text.index(evidence.context_quote)
            context_span = artifact.span(start, start + len(evidence.context_quote))
            assert artifact.supports(context_span)
            context["context_span"] = context_span
        reviewed.append(
            {
                "publisher": source.publisher_for(artifact.source_url),
                "public_url": evidence.url,
                "replay_url": artifact.source_url,
                "reading": evidence.reading,
                "source_date": artifact.declared_published_at,
                "span": span,
                **context,
                "provenance": artifact.provenance,
                "search_parent": acquisitions[artifact.version_id].discovery_parent_url,
            }
        )
    assert all(
        artifacts[span.artifact_version_id].supports(span)
        for rel in version.relationships
        for span in rel.supporting_spans
    )
    return {
        "case": case.name,
        "claim": case.title,
        "queries": queries,
        "budget": run.budget,
        "analysis_seconds": round(analysis_seconds, 4),
        "format": stored_format(stored_payload(stored)),
        "evidence": reviewed,
        "overlap": [asdict(item) for item in source_overlap(stored)],
        "machine_relationships": [
            {
                "type": rel.relationship_type,
                "other": artifacts[rel.target_version_id].source_url,
                "spans": rel.supporting_spans,
            }
            for rel in version.relationships
        ],
        "failures": [
            {"url": item.requested_url, "status": item.fetch_status, "detail": item.failure}
            for item in run.acquisitions
            if item.failure
        ],
        "coverage_limitations": run.coverage_limitations,
    }


async def main() -> None:
    records = [await replay(case) for case in CASES]
    print(
        json.dumps(
            {
                "mode": "loopback excerpt replay with hand-selected index candidates",
                "cases": records,
                "median_acquisition_seconds": median(
                    item["budget"].elapsed_seconds for item in records
                ),
                "paid_provider_spend_usd": 0,
            },
            default=lambda item: item.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
