import asyncio
import hashlib
import json
from dataclasses import replace
from pathlib import Path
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
from civiscope_api.acquisition.fetch import FetchLimits
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.planner import JsonSearchIndex
from civiscope_api.contracts import AcquisitionBudget, FetchStatus, OriginRule, RelationshipType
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


def run(routes, adapter=None, seed=SEED, *, fetch_limits=None, **budget):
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
                fetch_limits=fetch_limits,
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
        max_discovery_requests=1,
    )
    by_url = {artifact.source_url: artifact for artifact in result.artifacts}
    assert set(by_url) == {SEED, lab, registry}
    assert not any(hit.startswith(town) for hit in site.hits)
    assert result.budget.discovery_requests == 1
    assert source().publisher_for(lab) == "Lab"
    assert by_url[lab].declared_published_at.raw == "2024-02-03"
    assert by_url[registry].declared_published_at is None
    assert result.acquisitions[1].discovery_parent_url.startswith(INDEX + "?")
    assert {e.hint for e in result.discovery_trace if e.method == "search_index"} == {
        "Search index timestamp (index:public_timestamp): 2024-01-01"
    }
    assert {item.kind for item in source_overlap(result)} == {
        "shared_passage",
        "canonical_target",
        "common_outbound_link",
    }
    stored = in_format(result, RunResultFormat.COMPATIBLE)
    assert stored_format(stored_payload(stored)) is RunResultFormat.COMPATIBLE
    assert stored.discovery_trace == result.discovery_trace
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


@pytest.mark.parametrize(
    "first_outcome",
    ["unavailable", "robots", "off_topic", "copied", "canonical", "undated", "later", "earlier"],
)
def test_followup_depends_on_acquired_coverage(first_outcome):
    from aiohttp import web

    lab = f"{B}/wire/lab-results"
    registry = f"{C}/news/registry"
    seed_text = (
        "The district checked drinking water for lead. The report lists results for school "
        "water samples at four sites in the district."
    )
    useful_text = (
        "The laboratory tested drinking water samples at each district school and found lead "
        "in water from four sites, as described in the results."
    )

    def declared(day):
        return f'<meta property="article:published_time" content="{day}">'

    async def search(req):
        url = lab if "2024" in req.query["q"].split() else registry
        return web.json_response(
            {"results": [{"link": url, "title": TITLE, "public_timestamp": "2023-01-01"}]}
        )

    first_document = {
        "unavailable": (503, {}, ""),
        "robots": page(TITLE, f"<p>{useful_text}</p>", head=declared("2024-01-02")),
        "off_topic": page(
            TITLE, "<p>An athletics club won an international competition this weekend.</p>"
        ),
        "copied": page(TITLE, f"<p>{seed_text}</p>", head=declared("2024-01-02")),
        "canonical": page(
            TITLE,
            f"<p>{useful_text}</p>",
            head=declared("2024-01-02") + f'<link rel="canonical" href="{SEED}">',
        ),
        "undated": page(TITLE, f"<p>{useful_text}</p>"),
        "later": page(TITLE, f"<p>{useful_text}</p>", head=declared("2024-12-01")),
        "earlier": page(TITLE, f"<p>{useful_text}</p>", head=declared("2024-01-02")),
    }[first_outcome]
    routes = {
        SEED: page(TITLE, f"<p>{seed_text}</p>", head=declared("2024-06-01")),
        INDEX: search,
        lab: first_document,
        registry: page(TITLE, f"<p>{useful_text}</p>", head=declared("2024-02-01")),
    }
    if first_outcome == "robots":
        routes[f"{B}/robots.txt"] = (
            200,
            {"Content-Type": "text/plain"},
            "User-agent: *\nDisallow: /wire",
        )
    result, site = run(routes, max_page_fetches=3, max_discovery_requests=2)
    if first_outcome == "earlier":
        assert result.budget.discovery_requests == 1
        assert [artifact.source_url for artifact in result.artifacts] == [SEED, lab]
    else:
        assert result.budget.discovery_requests == 2
        first_check = f"{B}/robots.txt" if first_outcome == "robots" else lab
        second_search = [
            index for index, hit in enumerate(site.hits) if hit.startswith(INDEX + "?")
        ][1]
        assert site.hits.index(first_check) < second_search < site.hits.index(registry)
        assert result.artifacts[-1].source_url == registry
        assert result.artifacts[-1].declared_published_at.raw == "2024-02-01"


def test_duplicate_indexes_keep_the_stronger_result_and_its_provenance():
    lab = f"{B}/wire/appendix"
    weak_results = {
        "results": [
            {
                "link": lab + "#section",
                "title": "Percentile distribution",
                "public_timestamp": "2023-01-01",
            }
        ],
    }
    result, site = run(
        {
            SEED: page(TITLE, "<p>Results from district drinking water tests.</p>"),
            INDEX: (200, {"Content-Type": "application/json"}, json.dumps(weak_results)),
            SECOND_INDEX: results(lab, date="2024-02-03"),
            lab: page("Water results", "<p>The district measured lead in water.</p>"),
        },
        source(
            JsonSearchIndex(INDEX, max_results=10), JsonSearchIndex(SECOND_INDEX, max_results=10)
        ),
        max_discovery_requests=2,
    )
    (event,) = [entry for entry in result.discovery_trace if entry.url == lab]
    assert event.decision == "enqueued"
    assert event.parent_url.startswith(SECOND_INDEX + "?")
    assert event.hint == "Search index timestamp (index:public_timestamp): 2024-02-03"
    assert result.acquisitions[-1].discovery_parent_url == event.parent_url
    assert result.artifacts[-1].declared_published_at is None
    assert site.hits.count(lab) == 1


@pytest.mark.parametrize("first_status", [200, 404])
def test_second_round_reranks_pending_duplicate_with_three_pages(first_status):
    from aiohttp import web

    lab = f"{B}/wire/lead"
    registry = f"{C}/news/appendix"
    alternate = f"{C}/news/directory"
    refused = f"{C}/private/lead"

    async def search(req):
        hits = [{"link": lab, "title": TITLE}, {"link": refused, "title": TITLE}]
        if "2024" in req.query["q"].split():
            hits.extend(
                [
                    {
                        "link": registry,
                        "title": "Lead chemical quarterly register",
                        "public_timestamp": "2024-01-01",
                    },
                    {"link": alternate, "title": "Water district lead directory"},
                ]
            )
        else:
            hits.append(
                {
                    "link": registry + "#table",
                    "title": TITLE,
                    "public_timestamp": "2024-02-02",
                }
            )
        return web.json_response({"results": hits})

    result, site = run(
        {
            SEED: page(TITLE, "<p>The district checked water samples in school reports.</p>"),
            INDEX: search,
            lab: (
                first_status,
                {"Content-Type": "text/html"},
                page("Sports", "<p>A short sports result.</p>"),
            ),
            registry: page("Water lead results", "<p>School samples were tested for lead.</p>"),
            alternate: page("Water directory", "<p>Water contacts for the district.</p>"),
        },
        max_page_fetches=3,
        max_discovery_requests=2,
    )
    assert [acq.requested_url for acq in result.acquisitions] == [SEED, lab, registry]
    assert result.budget.page_fetch_attempts == 3
    assert site.hits.count(lab) == 1
    assert site.hits.count(registry) == 1
    assert alternate not in site.hits and refused not in site.hits
    assert sum(entry.url == refused for entry in result.discovery_trace) == 1
    initial, winner = [entry for entry in result.discovery_trace if entry.url == registry]
    assert initial.relevance_score < winner.relevance_score
    assert initial.hint.endswith("2024-01-01")
    assert winner.hint == "Search index timestamp (index:public_timestamp): 2024-02-02"
    assert [hit for hit in site.hits if hit.startswith(INDEX + "?")] == [
        initial.parent_url,
        winner.parent_url,
    ]
    assert result.acquisitions[-1].discovery_parent_url == winner.parent_url
    assert result.artifacts[-1].provenance.discovery_method is winner.method


@pytest.mark.parametrize("max_rounds", [0, 1, 2])
def test_query_round_limit_controls_discovery(max_rounds):
    result, site = run(
        {
            SEED: page(TITLE, "<p>The district checked water samples in school reports.</p>"),
            INDEX: results(),
        },
        replace(source(), max_rounds=max_rounds),
        max_discovery_requests=4,
    )
    assert site.paths().count("/index") == max_rounds
    assert result.budget.discovery_requests == max_rounds


@pytest.mark.parametrize("max_redirects", [0, 1])
def test_manifest_document_redirect_limit_controls_collection(max_redirects):
    lab = f"{B}/wire/lead"
    report = f"{B}/wire/report"
    adapter = replace(source(), max_document_redirects=max_redirects)
    result, site = run(
        {
            SEED: page(TITLE, "<p>The district checked water samples in school reports.</p>"),
            INDEX: results(lab),
            lab: (302, {"Location": report}, ""),
            report: page("Water lead results", "<p>School samples were tested for lead.</p>"),
        },
        adapter,
        max_discovery_requests=1,
    )
    acquisition = result.acquisitions[-1]
    assert (
        adapter.approval_scope(result.request.budget)["transport"]["max_redirects"] == max_redirects
    )
    if max_redirects == 0:
        assert acquisition.fetch_status is FetchStatus.HTTP_ERROR
        assert acquisition.failure.message == "too many redirects"
        assert report not in site.hits
    else:
        assert acquisition.final_url == report
        assert site.hits.count(report) == 1


def test_cross_domain_rejects_transport_override_outside_approval_scope():
    adapter = replace(source(), max_document_redirects=0)
    with pytest.raises(ValueError, match="cross-domain fetch limits must match"):
        run({}, adapter, fetch_limits=FetchLimits(max_redirects=1))


def test_effective_transport_and_round_changes_invalidate_approval_fingerprint():
    adapter = source()
    budget = AcquisitionBudget()

    def fingerprint(adapter, budget):
        summary = {"cross_domain": adapter.approval_scope(budget)}
        canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    original = fingerprint(adapter, budget)
    assert fingerprint(replace(adapter, max_rounds=1), budget) != original
    assert fingerprint(replace(adapter, max_document_redirects=0), budget) != original
    tighter_budget = budget.model_copy(update={"max_response_bytes": 2048})
    assert fingerprint(adapter, tighter_budget) != original
    assert adapter.approval_scope(tighter_budget)["transport"] == {
        "max_response_bytes": 2048,
        "connect_timeout": 5.0,
        "read_timeout": 10.0,
        "request_timeout": 20.0,
        "max_redirects": 5,
        "max_concurrency": budget.max_concurrency,
        "max_elapsed_seconds": budget.max_elapsed_seconds,
    }


def test_approval_scope_includes_every_index_and_the_publisher_map():
    indexes = (
        JsonSearchIndex(INDEX, max_results=10),
        JsonSearchIndex(SECOND_INDEX, max_results=10),
    )
    adapter = source(*indexes)
    budget = AcquisitionBudget()
    scope = adapter.approval_scope(budget)
    assert [index["parameters"]["endpoint"] for index in scope["indexes"]] == [INDEX, SECOND_INDEX]
    assert scope["policy"] == adapter.policy.model_dump(mode="json")
    assert scope["publishers"] == [
        {"name": publisher.publisher, "origin": publisher.rule.model_dump(mode="json")}
        for publisher in adapter.publishers
    ]
    assert scope["planner"]["max_rounds"] == 2
    assert scope["planner"]["follow_up_page_reserve"] == 1
    assert scope["redirects"]["search"] == "none"
    assert replace(adapter, indexes=indexes[::-1]).approval_scope(budget) != scope
    second = replace(indexes[1], date_key="changed_date")
    assert replace(adapter, indexes=(indexes[0], second)).approval_scope(budget) != scope
    town, lab, registry = adapter.publishers
    assert (
        replace(adapter, publishers=(town, lab, replace(registry, publisher="Lab"))).approval_scope(
            budget
        )
        != scope
    )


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
        max_discovery_requests=2,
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


def test_weak_index_hint_does_not_hide_a_link_from_the_seed():
    target = f"{B}/wire/appendix"
    body = json.dumps({"results": [{"title": "Percentile distribution", "link": target}]})
    result, _ = run(
        {
            SEED: page(TITLE, f'<p>Read the <a href="{target}">district lab report</a>.</p>'),
            INDEX: (200, {"Content-Type": "application/json"}, body),
            target: page("Water samples", "<p>The district measured lead in water.</p>"),
        },
        max_discovery_requests=1,
    )
    assert [
        (entry.method, entry.decision) for entry in result.discovery_trace if entry.url == target
    ] == [
        ("search_index", "skipped_low_relevance"),
        ("hyperlink", "enqueued"),
    ]
    assert any(artifact.source_url == target for artifact in result.artifacts)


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


def test_federal_register_mapping_keeps_index_date_separate():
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
    assert candidate.index_timestamp.raw == "2024-02-03"
    assert candidate.declared_published_at is None
    (malformed,) = index.parse(
        b'{"results":[{"html_url":"/documents/2024/notice",'
        b'"publication_date":"returned text, not a date"}]}',
        url,
        strict=True,
    )
    assert malformed.index_timestamp is None
    with pytest.raises(ValueError, match="result list"):
        index.parse(b'{"message":"provider error"}', url, strict=True)


def test_ozone_replay_preserves_rank_spans_and_joint_release_provenance(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from evaluation.cross_domain_replay import CASES, replay

    case = next(case for case in CASES if case.name == "ozone")
    report = asyncio.run(replay(case))
    joint = {
        evidence["publisher"]: evidence["span"]
        for evidence in report["evidence"]
        if "recovery-began" in evidence["public_url"]
    }
    assert "seventh" in joint["NASA"].quote and "1992" in joint["NASA"].quote
    assert "20th-smallest" in joint["NOAA"].quote and "45 years" in joint["NOAA"].quote
    start = next(
        evidence["context_span"]
        for evidence in report["evidence"]
        if evidence["span"] == joint["NOAA"]
    )
    assert start.quote.startswith("1979,") and start.quote.endswith("satellite data")
    assert start.artifact_version_id == joint["NOAA"].artifact_version_id
    (overlap,) = report["overlap"]
    assert overlap["kind"] == "shared_passage"
    assert set(overlap["version_ids"]) == {span.artifact_version_id for span in joint.values()}
    assert {rel["type"] for rel in report["machine_relationships"]} == {
        RelationshipType.SHARED_TEXT,
        RelationshipType.TOPICAL_SIMILARITY,
    }
    assert report["format"] is RunResultFormat.COMPATIBLE
