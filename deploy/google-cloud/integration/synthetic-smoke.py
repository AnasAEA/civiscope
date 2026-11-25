"""Verify staging compute with one training fixture and a disposable database."""

import asyncio
import json
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from civiscope_api import worker
from civiscope_api.settings import get_settings

BASE = "http://127.0.0.1:8000"


def call(path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body else None
    request = Request(BASE + path, data=data, headers=headers)
    try:
        with urlopen(request, timeout=4) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, None


def verify():
    for _ in range(30):
        try:
            if call("/ready")[0] == 200:
                break
        except URLError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("API readiness timed out")

    body = {
        "collection_id": "checkpoint-fixture",
        "submitted_url": "http://eco-lanceur.example/scandale_boue_bleue.html",
        "contributor": {"session_ref": "synthetic-infrastructure-rehearsal"},
        "idempotency_key": str(uuid4()),
    }
    status, accepted = call("/reports", body=body)
    assert status == 202 and call("/reports", body=body) == (202, accepted)
    path = f"/receipts/{accepted['receipt_id']}"
    assert call(path)[0] == 401 and call(path, token="incorrect")[0] == 404

    async def drain():
        assert await worker.run_once(get_settings())
        assert await worker.run_once(get_settings())
        assert not await worker.run_once(get_settings())

    asyncio.run(drain())
    status, receipt = call(path, token=accepted["private_token"])
    assert status == 200 and receipt["status"] == "succeeded"
    assert receipt["machine_version"]["fixture"] is True
    investigation = receipt["investigation"]
    texts = {}
    for artifact in investigation["artifacts"]:
        version_id = artifact["version_id"]
        endpoint = f"{path}/artifacts/{version_id}"
        assert call(endpoint)[0] == 401 and call(endpoint, token="incorrect")[0] == 404
        _, evidence = call(endpoint, token=accepted["private_token"])
        texts[version_id] = evidence["text"]
    for relationship in investigation["relationships"]:
        for span in relationship["supporting_spans"]:
            assert texts[span["artifact_version_id"]][span["start"] : span["end"]] == span["quote"]
    assert len(texts) > 1 and investigation["relationships"]
    print(f"Synthetic rehearsal passed with {len(texts)} stored artifacts and exact spans.")


def main():
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    api = [sys.executable, "-m", "uvicorn", "civiscope_api.main:create_app", "--factory"]
    server = subprocess.Popen([*api, "--host", "127.0.0.1", "--no-access-log"])
    try:
        verify()
    finally:
        worker._ANALYSIS.stop()
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
