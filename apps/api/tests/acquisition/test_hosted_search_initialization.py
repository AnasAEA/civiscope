import asyncio
import json
from pathlib import Path

import pytest
from acq_support import page

from civiscope_api.acquisition.fetch import Fetcher, FetchOutcome
from civiscope_api.contracts import DiscoveryMethod, FetchStatus

SEED = "https://bulletin.civiscope-demo.org/articles/nitrate"
LINK = "https://laboratory.civiscope-demo.org/articles/nitrate"
RESULT = "https://www.gov.uk/government/news/river-nitrate-monitoring"
TAVILY = "https://api.tavily.com/search"
CLAIM = "The laboratory measured 48 micrograms of nitrate in the river on July 2, 2026."


def stub_transport(monkeypatch, *, provider_status):
    calls = []
    pages = {
        SEED: page("River nitrate", f'<p>{CLAIM}</p><p><a href="{LINK}">Lab results</a>.</p>'),
        LINK: page(
            "Laboratory nitrate results", "<p>The lab recorded 29 micrograms of nitrate.</p>"
        ),
        RESULT: page(
            "River nitrate monitoring",
            "<p>Independent monitoring recorded 31 micrograms of nitrate on July 2, 2026.</p>",
        ),
    }

    async def get(self, url, *, internal_path=None, method="GET", json_body=None, **_):
        if internal_path:
            return FetchOutcome(FetchStatus.HTTP_ERROR, url, http_status=404, requests_made=1)
        calls.append(url)
        content_type = "text/html"
        if url == TAVILY:
            assert method == "POST"
            assert json_body["search_depth"] == "basic"
            if provider_status != 200:
                return FetchOutcome(
                    FetchStatus.HTTP_ERROR, url, http_status=provider_status, requests_made=1
                )
            content_type = "application/json"
            body = json.dumps(
                {
                    "results": [
                        {"url": RESULT, "title": "River nitrate monitoring", "content": CLAIM}
                    ]
                }
            ).encode()
        else:
            body = pages[url].encode()
        return FetchOutcome(
            FetchStatus.FETCHED,
            url,
            final_url=url,
            http_status=200,
            content_type=content_type,
            body=body,
            requests_made=1,
            bytes_received=len(body),
        )

    monkeypatch.setattr(Fetcher, "get", get)
    return calls


@pytest.fixture
def demo(monkeypatch, pytestconfig):
    monkeypatch.syspath_prepend(str(Path(pytestconfig.rootpath) / "evaluation"))
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY_FILE", raising=False)
    import public_web_demo

    return public_web_demo


@pytest.mark.parametrize(
    "credential", ["missing", "empty", "absent-file", "denied-file", "bad-text"]
)
def test_hosted_tavily_initialization_falls_back_to_links(demo, monkeypatch, tmp_path, credential):
    secret = tmp_path / "tavily"
    if credential == "empty":
        monkeypatch.setenv("TAVILY_API_KEY", "  ")
        secret.write_text("\n")
    if credential == "denied-file":
        secret.write_text("test-only")

        def denied(*args, **kwargs):
            raise PermissionError("unreadable secret")

        monkeypatch.setattr(Path, "read_text", denied)
    if credential == "bad-text":
        secret.write_bytes(b"\xff")
    if credential != "missing":
        monkeypatch.setenv("TAVILY_API_KEY_FILE", str(secret))
    calls = stub_transport(monkeypatch, provider_status=503)
    payload = asyncio.run(demo.acquire(SEED, search_provider="tavily", search_allowance=1))
    run = demo.validate_capture(payload)
    assert set(calls) == {SEED, LINK}
    assert run.request.source_policy.version == "2"
    assert run.budget.discovery_requests == 0
    assert {artifact.source_url for artifact in run.artifacts} == {SEED, LINK}
    with pytest.raises(ValueError, match="TAVILY_API_KEY or TAVILY_API_KEY_FILE is required"):
        asyncio.run(demo.acquire(SEED, search_provider="tavily"))


@pytest.mark.parametrize("provider_status", [200, 503])
def test_hosted_tavily_dispatch_keeps_search_policy(demo, monkeypatch, tmp_path, provider_status):
    secret = tmp_path / "tavily"
    secret.write_text("test-only\n")
    monkeypatch.setenv("TAVILY_API_KEY_FILE", str(secret))
    calls = stub_transport(monkeypatch, provider_status=provider_status)
    payload = asyncio.run(demo.acquire(SEED, search_provider="tavily", search_allowance=1))
    run = demo.validate_capture(payload)
    assert calls.count(TAVILY) == 1
    assert run.request.source_policy.version == "2-search"
    assert run.budget.discovery_requests == 1
    assert "test-only" not in json.dumps(payload)
    if provider_status == 200:
        (result,) = [item for item in run.acquisitions if item.requested_url == RESULT]
        assert result.discovery_method is DiscoveryMethod.SEARCH_INDEX
        assert result.discovery_parent_url == TAVILY
    else:
        assert {artifact.source_url for artifact in run.artifacts} == {SEED, LINK}
