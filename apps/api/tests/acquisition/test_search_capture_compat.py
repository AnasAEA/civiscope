import json
from copy import deepcopy
from pathlib import Path

import pytest
from semantic_doubles import fake_comparator

from civiscope_api.claim_comparison import semantic
from civiscope_api.contracts import DiscoveryMethod
from civiscope_api.gaps.contracts import ReferenceRole, RequestKind

# Format-1 captures emitted by the hosted collector against stub publisher and index responses.
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "search_capture"


@pytest.fixture
def demo(monkeypatch, pytestconfig):
    monkeypatch.syspath_prepend(str(Path(pytestconfig.rootpath) / "evaluation"))
    import public_web_demo

    return public_web_demo


@pytest.fixture(params=["deterministic", "semantic"])
def profile(monkeypatch, request):
    monkeypatch.setenv(semantic.PROFILE_ENV, request.param)
    monkeypatch.setattr(semantic, "comparator_from_env", fake_comparator)
    return request.param


def _capture(name):
    return json.loads((FIXTURES / f"{name}.json").read_bytes())


def _check_citations(bundle, profile):
    if profile == "semantic":
        assert bundle["comparison_profile"]["used"] == "semantic"
    else:
        assert "comparison_profile" not in bundle
    output = bundle["claim_comparisons"]
    requests = {
        item.request_id: next(
            ref for ref in item.references if ref.role is ReferenceRole.CLAIM_PASSAGE
        )
        for item in bundle["evidence_requests"].requests
        if item.kind is RequestKind.CLAIM_PRIMARY_EVIDENCE
    }
    assert requests
    assert output.version_record_id == bundle["version_record_id"]
    assert (
        bundle["evidence_requests"].machine_version_id
        == bundle["machine_version"].machine_version_id
    )
    artifacts = {item["version_id"]: item["text"] for item in bundle["run_result"]["artifacts"]}
    seen = set()
    for comparison in output.comparisons:
        claim = comparison.claim
        if claim.request_id:
            anchor = requests[claim.request_id]
            assert claim.span.artifact_version_id == anchor.artifact_version_id
            assert (claim.span.start, claim.span.end, claim.span.quote) == (
                anchor.span.start,
                anchor.span.end,
                anchor.quote,
            )
            seen.add(claim.request_id)
        for span in (claim.span, *(evidence.span for evidence in comparison.evidence)):
            assert artifacts[span.artifact_version_id][span.start : span.end] == span.quote
    assert seen == requests.keys()


@pytest.mark.parametrize(
    "name, version, discovery_requests, index_origin",
    [
        ("legacy-contribution", "2", 0, None),
        ("govuk-index", "2-govuk-index", 1, "https://www.gov.uk/api/search.json?"),
        ("search-success", "2-search", 1, "https://api.tavily.com/search"),
        ("search-failed", "2-search", 1, None),
    ],
)
def test_analyzer_accepts_supported_captures(
    demo, profile, name, version, discovery_requests, index_origin
):
    payload = _capture(name)
    run = demo.validate_capture(payload)
    assert run.request.source_policy.version == version
    assert run.budget.discovery_requests == discovery_requests
    assert all(
        artifact.provenance.source_policy == run.request.source_policy for artifact in run.artifacts
    )
    search_results = [
        item for item in run.acquisitions if item.discovery_method is DiscoveryMethod.SEARCH_INDEX
    ]
    if index_origin is not None:
        (result,) = search_results
        assert result.discovery_parent_url.startswith(index_origin)
    else:
        assert search_results == []
    seed = next(
        artifact for artifact in run.artifacts if artifact.source_url == run.request.seed_url
    )
    bundle = demo.analyze(payload, [(seed.source_url, seed.text)])
    assert bundle["format"] == 1
    assert bundle["run_result"] == payload
    assert bundle["review_spans"][0]["span"].quote == seed.text
    _check_citations(bundle, profile)


@pytest.mark.parametrize("name", ["search-success", "search-failed"])
def test_search_v1_accepts_legacy_v2_contribution(demo, profile, name):
    initial = _capture(name)
    contribution = _capture("legacy-contribution")
    v1 = demo.analyze(initial, [])
    snapshot = deepcopy(v1)
    v2 = demo.reassemble(
        {
            "initial_run": initial,
            "contributions": [{"run": contribution}],
            "previous_version": v1["machine_version"].model_dump(mode="json"),
            "previous_evidence_requests": v1["evidence_requests"].model_dump(mode="json"),
            "previous_version_record_id": v1["version_record_id"],
            "version_number": 2,
        }
    )
    assert v1 == snapshot
    assert (
        v2["machine_version"].changes.previous_version_id
        == v1["machine_version"].machine_version_id
    )
    assert v2["version_record_id"] != v1["version_record_id"]
    assert v2["evidence_requests"].applied_revision == 2
    contributed = contribution["artifacts"][0]
    assert contributed in v2["run_result"]["artifacts"]
    assert {ref.version_id for ref in v1["machine_version"].artifacts} < {
        ref.version_id for ref in v2["machine_version"].artifacts
    }
    _check_citations(v1, profile)
    _check_citations(v2, profile)


@pytest.mark.parametrize("version", ["", "1-search", "3-search", "2-search-other"])
def test_analyzer_rejects_malformed_or_unsupported_policy(demo, version):
    payload = _capture("search-success")
    payload["request"]["source_policy"]["version"] = version
    with pytest.raises(ValueError):
        demo.validate_capture(payload)


@pytest.mark.parametrize("location", ["request", "acquisition", "artifact"])
def test_analyzer_rejects_mismatched_policy_provenance(demo, location):
    payload = _capture("search-success")
    if location == "request":
        payload["request"]["source_policy"]["policy_id"] = "foreign-policy"
    elif location == "acquisition":
        payload["acquisitions"][0]["source_policy"]["version"] = "2"
    else:
        payload["artifacts"][0]["provenance"]["source_policy"]["version"] = "2"
    with pytest.raises(
        ValueError, match="public-link-demo|does not belong|provenance does not match"
    ):
        demo.validate_capture(payload)
