"""Exercise local HTTP intake -> durable worker -> corpus discovery -> private receipt.

Tokens are never logged.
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


payload = {
    "collection_id": "checkpoint-fixture",
    "submitted_url": "http://checkpoint.example/news/water-notice",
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
try:
    call(path)
except HTTPError as error:
    assert error.code == 401
else:
    raise AssertionError("Receipt was accessible without its token")

for _ in range(40):
    _, receipt = call(path, token=accepted["private_token"])
    if receipt["status"] not in ("queued", "running"):
        break
    time.sleep(0.5)
else:
    raise AssertionError("Worker did not complete before the smoke deadline")
assert receipt["status"] == "succeeded", receipt["failure_reason"]
assert receipt["machine_version"]["kind"] == "machine"
assert receipt["machine_version"]["fixture"] is True
machine = receipt["machine_version"]
pages = machine["pages"]
assert len(machine["artifact_version_ids"]) == len(pages) > 1, "the run stored a single page"
discovered = [page for page in pages if page["requested_url"] != payload["submitted_url"]]
assert discovered, "the run discovered nothing beyond the submitted URL"
assert {page["discovery_method"] for page in discovered} >= {"hyperlink", "feed"}
for page in discovered:
    assert page["discovered_from_url"] and page["depth"] >= 1
    assert page["requested_url"].startswith("http://checkpoint.example/news/")
    assert page["fetched_at"] and page["content_digest"].startswith("sha256:")
assert receipt["machine_version"]["coverage_limitations"]
investigation = receipt["investigation"]
assert investigation["generated_by"] == "machine"
assert investigation["run_id"] == machine["version_id"]
assert [ref["version_id"] for ref in investigation["artifacts"]] == machine["artifact_version_ids"]
assert len(investigation["chronology"]) == len(pages)
assert investigation["relationships"], "no observed relationship between the stored pages"
assert all(r["basis"] == "observed" for r in investigation["relationships"])
assert investigation["coverage_limitations"] and investigation["analysis_limitations"]
print(
    "Checkpoint passed: report -> Postgres job -> corpus discovery -> "
    f"{len(pages)} stored pages ({len(discovered)} discovered) -> "
    f"machine investigation version ({len(investigation['relationships'])} observed "
    "relationships) -> receipt"
)
