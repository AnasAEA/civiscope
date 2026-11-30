import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from acq_support import SEED, A, B, Site, page, policy, request

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.cross_domain import (
    FEDERAL_REGISTER_INDEX,
    CrossDomainSource,
    PublisherOrigin,
    source_overlap,
)
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.planner import JsonSearchIndex
from civiscope_api.contracts import FetchStatus, OriginRule, RelationshipType
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)
from civiscope_api.investigation.pipeline import investigate
from civiscope_api.investigation.retrieval import SeedAnchoredBM25

C = "http://town-c.example"
INDEX = "http://search.example/index"
SECOND_INDEX = "http://search.example/other"
ORIGINAL = "https://original.example/reports/2024-water"
TITLE = "2024 water samples tested for lead"
SHARED = (
    "The district published a written summary of the 2024 water sampling results on Monday "
    "and made the report available to residents affected by the notice."
)


def source(*indexes: JsonSearchIndex) -> CrossDomainSource:
    a, b = policy().allowed_origins
    c = OriginRule(scheme="http", host="town-c.example", path_prefixes=("/news",))
    index_rule = OriginRule(
        scheme="http", host="search.example", path_prefixes=("/index", "/other")
    )
    return CrossDomainSource(
        policy(allowed_origins=(a, b, c, index_rule), discovery_endpoints=()),
        (PublisherOrigin("Town", a), PublisherOrigin("Lab", b), PublisherOrigin("Registry", c)),
        indexes or (JsonSearchIndex(INDEX, max_results=10),),
    )


def results(*urls: str, date: str = "2024-01-01"):
    return (
        200,
        {"Content-Type": "application/json"},
        json.dumps(
            {"results": [{"title": TITLE, "link": url, "public_timestamp": date} for url in urls]}
        ),
    )


def run(routes, adapter=None, seed=SEED, **budget):
    adapter = adapter or source()

    async def scenario():
        site = Site(routes)
        async with site.serve():
            result = await collect(
                request(seed, adapter.policy, max_depth=1, max_retries_per_url=0, **budget),
                sources={adapter.policy.policy_id: adapter},
                boundary=site.boundary(
                    "town-a.example", "town-b.example", "town-c.example", "search.example"
                ),
            )
        return result, site

    return asyncio.run(scenario())


def test_one_run_acquires_and_attributes_two_other_publishers():
    lab, registry = f"{B}/wire/lab-results", f"{C}/news/registry"
    town = f"{A}/news/water-samples"
    external_link = f'<p>Read the <a href="{ORIGINAL}">original water test report</a>.</p>'
    result, site = run(
        {
            SEED: page(TITLE, "<p>We saw a notice about lead in the district water supply.</p>"),
            INDEX: results(town, lab, registry, INDEX),
            lab: page(
                "Laboratory water samples",
                f"<p>{SHARED}</p>{external_link}",
                head=('<meta property="article:published_time" content="2024-02-03">'),
            ),
            registry: page(
                "Registry water samples",
                f"<p>{SHARED}</p>{external_link}",
                head=(f'<link rel="canonical" href="{lab}">'),
            ),
        },
        max_page_fetches=3,
    )
    by_url = {artifact.source_url: artifact for artifact in result.artifacts}
    assert set(by_url) == {SEED, lab, registry}
    assert not any(hit.startswith(town) for hit in site.hits)
    assert result.budget.discovery_requests == 1
    assert source().publisher_for(lab) == "Lab"
    assert by_url[lab].declared_published_at.raw == "2024-02-03"
    assert by_url[registry].declared_published_at.source_field == "index:public_timestamp"
    assert result.acquisitions[1].discovery_parent_url.startswith(INDEX + "?")
    assert not any(e.hint for e in result.discovery_trace if e.method == "search_index")
    assert {item.kind for item in source_overlap(result)} == {
        "shared_passage",
        "canonical_target",
        "common_outbound_link",
    }
    stored = in_format(result, RunResultFormat.COMPATIBLE)
    assert stored_format(stored_payload(stored)) is RunResultFormat.COMPATIBLE
    version = investigate(stored, SeedAnchoredBM25())
    assert version is not None
    artifacts = {artifact.version_id: artifact for artifact in stored.artifacts}
    assert {item.kind for item in source_overlap(stored)} == {
        "shared_passage",
        "common_outbound_link",
    }
    assert {rel.relationship_type for rel in version.relationships} == {
        RelationshipType.TOPICAL_SIMILARITY,
        RelationshipType.SHARED_TEXT,
    }
    assert all(
        artifacts[span.artifact_version_id].supports(span)
        for rel in version.relationships
        for span in rel.supporting_spans
    )


def test_followup_uses_lead_when_first_round_has_no_other_publisher():
    lab = f"{B}/wire/lab-results"
    captured = []

    async def search(req):
        from aiohttp import web

        query = req.query["q"]
        captured.append(query)
        return web.json_response(
            {"results": [{"title": TITLE, "link": lab}]} if "district" in query else {"results": []}
        )

    result, _ = run(
        {
            SEED: page(
                TITLE, "<p>The district checked drinking water and found a lead problem.</p>"
            ),
            INDEX: search,
            lab: page("Lab result", "<p>Lead was found at the southern sampling point.</p>"),
        },
        max_discovery_requests=2,
    )
    assert captured == [
        "water samples tested lead synthetic 2024",
        "water samples lead district drinking",
    ]
    assert result.artifacts[-1].source_url == lab
    assert result.budget.discovery_requests == 2


def test_redirect_and_robots_stay_inside_each_request_scope():
    lab, registry = f"{B}/wire/lab-results", f"{C}/news/registry"
    result, site = run(
        {
            SEED: page(TITLE, f'<p><a href="{INDEX}">search index</a></p>'),
            INDEX: results(lab, registry, INDEX),
            SECOND_INDEX: (302, {"Location": INDEX}, ""),
            lab: (302, {"Location": registry}, ""),
            f"{C}/robots.txt": (403, {"Content-Type": "text/plain"}, "forbidden"),
        },
        source(
            JsonSearchIndex(INDEX, max_results=10), JsonSearchIndex(SECOND_INDEX, max_results=10)
        ),
    )
    assert {item.requested_url: item.fetch_status for item in result.acquisitions} == {
        SEED: FetchStatus.FETCHED,
        lab: FetchStatus.BLOCKED_BY_POLICY,
        registry: FetchStatus.BLOCKED_BY_ROBOTS,
    }
    assert site.paths().count("/index") == 1
    assert "/news/registry" not in site.paths()
    detail = " ".join(item.detail for item in result.coverage_limitations)
    assert "redirect target is outside the request scope" in detail
    assert "?q=" not in detail


def test_index_is_not_a_seed():
    result, site = run({}, seed=INDEX)
    assert result.acquisitions[0].fetch_status is FetchStatus.BLOCKED_BY_POLICY
    assert not site.paths()


def test_public_connector_rejects_fixture_or_cleartext_origins():
    adapter = source()
    with pytest.raises(ValueError, match="public HTTPS"):
        asyncio.run(
            collect(
                request(SEED, adapter.policy),
                sources={adapter.policy.policy_id: adapter},
                boundary=public_boundary(),
            )
        )


def test_federal_register_mapping_uses_html_and_publication_date():
    index = FEDERAL_REGISTER_INDEX
    query = "ozone amendment 2024"
    url = index.url(query)
    assert parse_qs(urlsplit(url).query)["conditions[term]"] == [query]
    (candidate,) = index.parse(
        b'{"results":[{"html_url":"/documents/2024/notice",'
        b'"title":"Ozone rule","publication_date":"2024-02-03"}]}',
        url,
        strict=True,
    )
    assert candidate.url == "https://www.federalregister.gov/documents/2024/notice"
    assert candidate.declared_published_at.raw == "2024-02-03"
    with pytest.raises(ValueError, match="result list"):
        index.parse(b'{"message":"provider error"}', url, strict=True)
