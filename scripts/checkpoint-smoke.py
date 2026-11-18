"""Exercise local HTTP intake -> durable worker -> corpus discovery -> retrieval -> private receipt.

Two reports: the internal Town A fixture (regression) and one training family from
data/synthetic, where the worker's BM25 mode must suggest at least one relationship. Tokens are
never logged.
"""

import argparse
import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

parser = argparse.ArgumentParser()
parser.add_argument("--api-url", default="http://127.0.0.1:8000")
args = parser.parse_args()

TOWN_A = "http://checkpoint.example/news/water-notice"
FAMILY = "http://eco-lanceur.example/scandale_boue_bleue.html"
NO_RETRIEVAL = "No retrieval method is installed."


def call(path, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        args.api_url + path,
        data=json.dumps(payload).encode() if payload else None,
        headers=headers,
    )
    with urlopen(request, timeout=3) as response:
        assert response.headers["Cache-Control"] == "no-store"
        return response.status, json.load(response)


def refused(path, token=None):
    try:
        call(path, token=token)
    except HTTPError as error:
        return error.code
    raise AssertionError(f"{path} was readable with token={'set' if token else 'none'}")


def report(submitted_url):
    payload = {
        "collection_id": "checkpoint-fixture",
        "submitted_url": submitted_url,
        "contributor": {
            "session_ref": "synthetic-smoke-session",
            "note": "Synthetic smoke report.",
        },
        "idempotency_key": f"smoke-{uuid4()}",
    }
    status, accepted = call("/reports", payload)
    assert status == 202
    assert call("/reports", payload)[1] == accepted
    path = f"/receipts/{accepted['receipt_id']}"
    assert refused(path) == 401

    for _ in range(40):
        _, receipt = call(path, token=accepted["private_token"])
        if receipt["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    else:
        raise AssertionError("Worker did not complete before the smoke deadline")
    assert receipt["status"] == "succeeded", receipt["failure_reason"]
    machine = receipt["machine_version"]
    assert machine["kind"] == "machine" and machine["fixture"] is True
    pages = machine["pages"]
    assert len(machine["artifact_version_ids"]) == len(pages) > 1, "the run stored a single page"
    discovered = [page for page in pages if page["requested_url"] != submitted_url]
    assert discovered, "the run discovered nothing beyond the submitted URL"
    assert {page["discovery_method"] for page in discovered} >= {"hyperlink", "feed"}
    for page in discovered:
        assert page["discovered_from_url"] and page["depth"] >= 1
        assert page["fetched_at"] and page["content_digest"].startswith("sha256:")
    investigation = receipt["investigation"]
    assert investigation["generated_by"] == "machine"
    assert investigation["run_id"] == machine["version_id"]
    assert [ref["version_id"] for ref in investigation["artifacts"]] == (
        machine["artifact_version_ids"]
    )
    assert len(investigation["chronology"]) == len(pages)
    assert any(r["basis"] == "observed" for r in investigation["relationships"])
    assert investigation["analysis_limitations"]

    # Every quoted span resolves in the text served to this receipt's token, and only to it.
    texts = {}
    for version_id in machine["artifact_version_ids"]:
        evidence = f"{path}/artifacts/{version_id}"
        assert refused(evidence) == 401
        assert refused(evidence, token="wrong") == 404
        texts[version_id] = call(evidence, token=accepted["private_token"])[1]["text"]
    for relationship in investigation["relationships"]:
        for span in relationship["supporting_spans"]:
            text = texts[span["artifact_version_id"]]
            assert text[span["start"] : span["end"]] == span["quote"], "span does not resolve"
    return pages, discovered, investigation


pages, discovered, investigation = report(TOWN_A)
for page in discovered:
    assert page["requested_url"].startswith("http://checkpoint.example/news/")
assert investigation["coverage_limitations"]
town = len(pages), len(discovered)

pages, discovered, investigation = report(FAMILY)
inferred = [r for r in investigation["relationships"] if r["basis"] == "machine_inferred"]
observed = len(investigation["relationships"]) - len(inferred)
assert inferred, "BM25 suggested nothing for the training family"
assert {r["method"]["name"] for r in inferred} == {"bm25s-lucene"}
assert {r["relationship_type"] for r in inferred} == {"topical_similarity"}
assert {r["score_semantics"] for r in inferred} == {"lexical_bm25"}
assert not any(NO_RETRIEVAL in text for text in investigation["analysis_limitations"])

print(
    f"Checkpoint passed: Town A {town[0]} pages ({town[1]} discovered); training family "
    f"{len(pages)} pages ({len(discovered)} discovered), {observed} observed and "
    f"{len(inferred)} BM25 relationships, every span resolved through the private evidence "
    "endpoint"
)
