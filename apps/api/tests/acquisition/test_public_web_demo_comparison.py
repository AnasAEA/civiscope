import asyncio
from pathlib import Path

from acq_support import page, request

from civiscope_api.acquisition.collector import collect
from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.acquisition.network import public_boundary
from civiscope_api.acquisition.public_links import PublicLinkSource
from civiscope_api.claim_comparison.demo_controls import _NASA_URL
from civiscope_api.contracts import FetchStatus
from civiscope_api.contracts.run_format import RunResultFormat, in_format, stored_payload
from civiscope_api.gaps.contracts import ReferenceRole, RequestKind

SEED = "https://bulletin.civiscope-demo.org/articles/nitrate"
EVIDENCE = "https://laboratory.civiscope-demo.org/articles/nitrate"
CLAIM = "The laboratory measured 48 micrograms of nitrate in the river on July 2, 2026."


def capture(monkeypatch) -> dict:
    routes = {
        SEED: page(
            "River nitrate",
            f"<p>{CLAIM}</p>"
            f'<p>The <a href="{EVIDENCE}">laboratory nitrate results</a> are public.</p>',
        ),
        EVIDENCE: page(
            "Laboratory nitrate results",
            "<p>The laboratory measured 29 micrograms of nitrate in the river in July.</p>",
        ),
    }

    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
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
    return stored_payload(in_format(run, RunResultFormat.COMPATIBLE))


def test_demo_analysis_compares_each_claim_request_of_the_same_publication(monkeypatch):
    payload = capture(monkeypatch)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    from public_web_demo import analyze

    bundle = analyze(payload, [])
    requests = bundle["evidence_requests"]
    assert requests.rules.version == "4"
    claim_requests = [
        item for item in requests.requests if item.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    ]
    assert claim_requests

    comparisons = bundle["claim_comparisons"]
    assert comparisons.contract == "claim-comparison-1"
    assert comparisons.version_record_id == bundle["version_record_id"]
    assert comparisons.method.name == "civiscope-bounded-claim-comparison"
    assert [item.claim.request_id for item in comparisons.comparisons] == [
        item.request_id for item in claim_requests
    ]
    published = {ref.version_id for ref in bundle["machine_version"].artifacts}
    stored = {artifact["version_id"]: artifact["text"] for artifact in payload["artifacts"]}
    for claim_request, comparison in zip(claim_requests, comparisons.comparisons, strict=True):
        claim = next(
            ref for ref in claim_request.references if ref.role is ReferenceRole.CLAIM_PASSAGE
        )
        assert comparison.claim.text == claim.quote
        assert comparison.evidence
        for evidence in comparison.evidence:
            span = evidence.span
            assert span.artifact_version_id in published
            assert stored[span.artifact_version_id][span.start : span.end] == span.quote


def test_demo_dart_controls_are_emitted_with_the_rules_v4_requests(monkeypatch):
    async def get(fetcher, url, *, internal_path=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        body = page(
            "DART test capture",
            "<p>Since DART’s intentional collision with Dimorphos on Sept. 26, astronomers "
            "have measured its orbit. Now, the investigation team has confirmed the spacecraft’s "
            "impact altered Dimorphos’ orbit around Didymos by 32 minutes, shortening the orbit. "
            "This measurement has a margin of uncertainty of approximately plus or minus 2 "
            "minutes.</p>",
        ).encode()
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
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "evaluation"))
    from public_web_demo import analyze

    adapter = PublicLinkSource.for_seed(_NASA_URL)
    run = asyncio.run(
        collect(
            request(
                _NASA_URL, adapter.policy, max_page_fetches=1, max_depth=1, max_discovery_requests=0
            ),
            sources={adapter.policy.policy_id: adapter},
            boundary=public_boundary(),
        )
    )
    bundle = analyze(stored_payload(in_format(run, RunResultFormat.COMPATIBLE)), [])
    assert bundle["evidence_requests"].rules.version == "4"
    comparisons = bundle["claim_comparisons"]
    assert comparisons.version_record_id == bundle["version_record_id"]
    controls = [item for item in comparisons.comparisons if item.claim.request_id is None]
    assert [(item.claim.claim_id, item.status) for item in controls] == [
        ("demo-dart-seconds", "contradicts"),
        ("demo-dart-minutes", "supports"),
    ]
    for item in controls:
        (evidence,) = item.evidence
        assert evidence.uncertainty == "The source reports a margin of ±2 minutes."
        assert run.artifacts[0].supports(evidence.span)
