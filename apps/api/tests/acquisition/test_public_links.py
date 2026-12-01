import asyncio
from copy import deepcopy
from pathlib import Path

import pytest
from acq_support import page, request

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.contracts import DiscoveryMethod, FetchStatus, RelationshipType
from civiscope_api.contracts.run_format import (
    RunResultFormat,
    in_format,
    stored_format,
    stored_payload,
)

SEED = "https://bulletin.civiscope-demo.org/articles/water"
EVIDENCE = "https://laboratory.civiscope-demo.org/articles/water"
SECRET = "https://laboratory.civiscope-demo.org/articles/water?token=dummy"
PRIVATE = "https://192.168.3.4/articles/water"
HOMEPAGE = "https://labs.civiscope-demo.org/"


def test_public_links_admit_an_anchored_public_origin_with_exact_provenance(monkeypatch):
    seen = []
    routes = {
        SEED: page(
            "District drinking water tests",
            (
                f'<p>The district publishes <a href="{EVIDENCE}">drinking water tests</a> '
                "twice a year.</p>"
                f'<p><a href="{SECRET}">drinking water tests</a> with a token.</p>'
                f'<p><a href="{PRIVATE}">drinking water tests</a> on a private host.</p>'
                f'<p><a href="{HOMEPAGE}">drinking water tests</a> homepage.</p>'
            ),
        ),
        EVIDENCE: page("Water analysis", "<p>School drinking water was tested in April.</p>"),
    }

    async def get(fetcher, url, *, internal_path=None, redirect_allowed=None, **_):
        assert fetcher._permitted(url, internal_path)
        seen.append(url)
        if internal_path:
            assert not redirect_allowed(EVIDENCE)
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        assert not redirect_allowed("https://redirect.civiscope-demo.org/articles/water")
        body = routes[url].encode()
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type="text/html",
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    adapter = PublicLinkSource.for_seed(SEED)
    run = asyncio.run(
        collect(
            request(
                SEED, adapter.policy, max_page_fetches=2, max_depth=1, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    assert seen == [
        "https://bulletin.civiscope-demo.org/robots.txt",
        SEED,
        "https://laboratory.civiscope-demo.org/robots.txt",
        EVIDENCE,
    ]
    assert run.budget.page_fetch_attempts == 2
    assert run.acquisitions[1].discovery_method is DiscoveryMethod.HYPERLINK
    assert run.acquisitions[1].discovery_parent_url == SEED
    (relationship,) = run.relationships
    assert relationship.relationship_type is RelationshipType.EXPLICIT_HYPERLINK
    (span,) = relationship.supporting_spans
    assert run.artifacts[0].supports(span)
    assert span.quote == "drinking water tests"
    bounds = [item.detail for item in run.coverage_limitations if item.code == "bounded_scope"]
    assert any("2 exact document URL(s) across 2 HTTPS origin(s)" in detail for detail in bounds)
    assert any(
        "laboratory.civiscope-demo.org: 1 admitted URL(s), 1 fetched" in detail for detail in bounds
    )
    capture = stored_payload(in_format(run, RunResultFormat.COMPATIBLE))
    assert stored_format(capture) == 1
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    from public_web_demo import validate_capture

    assert validate_capture(capture).run_id == run.run_id
    mismatched_run = deepcopy(capture)
    mismatched_run["artifacts"][1]["provenance"]["run_id"] = "run-another"
    with pytest.raises(ValueError, match="artifact provenance"):
        validate_capture(mismatched_run)
    mismatched_acquisition = deepcopy(capture)
    mismatched_acquisition["acquisitions"][1]["content_digest"] = "sha256:" + "1" * 64
    with pytest.raises(ValueError, match="artifact provenance"):
        validate_capture(mismatched_acquisition)
    mismatched_parent = deepcopy(capture)
    mismatched_parent["acquisitions"][1]["discovery_parent_url"] = EVIDENCE
    with pytest.raises(ValueError, match="captured parent"):
        validate_capture(mismatched_parent)
    # A version 1 capture keeps the seed-only scope wording and leaves DNS out of the HTTP total.
    historical = deepcopy(capture)
    old_policy = {"policy_id": "public-link-demo", "version": "1"}
    historical["request"]["source_policy"] = old_policy
    for item in (*historical["acquisitions"], *(a["provenance"] for a in historical["artifacts"])):
        item["source_policy"] = old_policy
    with pytest.raises(ValueError, match="collect it again"):
        validate_capture(historical)
