"""Against real Postgres: access checks go no further than the run's own record of them.

The checkpoint corpus is served as usual for robots.txt, the feed and the seed page, and every
other HTML page answers HTTP 200 with a JavaScript check, as a front that starts checking after
the first page would. Before the interstitial classifier these checks were stored, published as
shared-text relationships and shown on the receipt. Needs CIVISCOPE_TEST_DATABASE_URL.
"""

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from aiohttp import web
from fastapi.testclient import TestClient
from test_checkpoint import SEED_URL, submission

from civiscope_api import checkpoint_corpus, checkpoint_store, worker
from civiscope_api.contracts import (
    FetchStatus,
    InvestigationRunResult,
    RunResultFormat,
    stored_format,
)
from civiscope_api.investigation.retrieval import SeedAnchoredBM25
from civiscope_api.main import create_app

sys.path.insert(0, str(Path(__file__).parent / "acquisition"))
from challenge_pages import interstitial, js_check  # noqa: E402

pytestmark = pytest.mark.integration

JS_TEXT = "Nous vérifions que votre navigateur peut accéder au site en toute sécurité."
JS_TITLE = "Un instant, s'il vous plaît"
NEEDS_FORMAT_2 = """
    SELECT count(*) AS n FROM investigation_jobs
    WHERE result ? 'document_metadata'
       OR jsonb_path_exists(result, '$.acquisitions[*] ? (@.fetch_status == "access_check"
                                                        || @.extraction_status == "partial")')
"""
"""The pre-rollback check of the contract doc: rows only format 2 can read."""


@asynccontextmanager
async def checking_corpus_server(requested=None, family=checkpoint_corpus.INTERNAL_FAMILY):
    manifest = checkpoint_corpus.load_corpus(family)
    documents = {(urlsplit(d.url).hostname, urlsplit(d.url).path): d for d in manifest.documents}
    check = interstitial(js_check)

    async def serve(request: web.Request) -> web.Response:
        host = request.host.rsplit(":", 1)[0]
        if requested is not None:
            requested.append(f"http://{host}{request.path}")
        if request.path == "/robots.txt":
            return web.Response(text=manifest.robots_txt)
        document = documents.get((host, request.path))
        if document is None:
            raise web.HTTPNotFound
        if document.content_type == "text/html" and document.url != SEED_URL:
            return await check(request)
        path = checkpoint_corpus._contained_file(family.directory, document.file)
        return web.Response(body=path.read_bytes(), content_type=document.content_type)

    app = web.Application()
    app.router.add_get("/{path:.*}", serve)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        yield runner.addresses[0][1]
    finally:
        await runner.cleanup()


@pytest.mark.parametrize("written", list(RunResultFormat))
def test_access_checks_are_recorded_but_never_stored_published_or_shown(
    database, monkeypatch, written
):
    monkeypatch.setattr(checkpoint_corpus, "corpus_server", checking_corpus_server)
    settings = database.model_copy(update={"run_result_format": int(written)})
    client = TestClient(create_app(settings))
    accepted = client.post("/reports", json=submission()).json()

    provider = SeedAnchoredBM25()
    assert asyncio.run(worker.run_once(settings, retrieval=provider)) is True  # contribution
    assert asyncio.run(worker.run_once(settings, retrieval=provider)) is True  # reassembly

    with checkpoint_store.connection(database) as conn:
        stored = conn.execute(
            "SELECT count(*) AS n FROM artifact_versions WHERE artifact->>'text' LIKE %s",
            (f"%{JS_TEXT}%",),
        ).fetchone()["n"]
        jobs = conn.execute(
            "SELECT kind, status FROM investigation_jobs ORDER BY created_at"
        ).fetchall()
        published = conn.execute(
            "SELECT version FROM machine_versions ORDER BY sequence DESC LIMIT 1"
        ).fetchone()["version"]
        contribution = conn.execute(
            "SELECT result FROM investigation_jobs WHERE kind = 'contribution'"
        ).fetchone()["result"]
        rows = [row["result"] for row in conn.execute("SELECT result FROM investigation_jobs")]
        needs_format_2 = conn.execute(NEEDS_FORMAT_2).fetchone()["n"]

    assert stored == 0
    # Not "succeeded" any more: the checked pages are failed fetches, so the run is partial.
    assert [(row["kind"], row["status"]) for row in jobs] == [
        ("contribution", "partial"),
        ("reassemble", "partial"),
    ]
    assert not [
        r
        for r in published["relationships"]
        if any(JS_TEXT in span["quote"] for span in r["supporting_spans"])
    ]

    receipt = client.get(
        f"/receipts/{accepted['receipt_id']}",
        headers={"Authorization": f"Bearer {accepted['private_token']}"},
    ).json()
    assert JS_TITLE not in receipt["machine_version"]["titles"]

    # Both rows are in the format the worker was told to write, and the SQL check agrees.
    assert [stored_format(row) for row in rows] == [written, written]
    assert needs_format_2 == (2 if written is RunResultFormat.CURRENT else 0)

    # The run still says what happened, so the gap is visible instead of silent. Format 1 has no
    # access_check value: the same records say "access check" in their failure detail.
    run = InvestigationRunResult.model_validate(contribution)
    if written is RunResultFormat.CURRENT:
        checked = [a for a in run.acquisitions if a.fetch_status is FetchStatus.ACCESS_CHECK]
    else:
        assert not [a for a in run.acquisitions if a.fetch_status is FetchStatus.ACCESS_CHECK]
        checked = [
            a
            for a in run.acquisitions
            if a.fetch_status is FetchStatus.LOGIN_REQUIRED and "access check" in a.failure.message
        ]
    assert checked, "the access checks are missing from the run record"
    assert all(a.artifact_version_id is None for a in checked)
