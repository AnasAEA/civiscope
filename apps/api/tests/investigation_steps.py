"""#38 test helpers: an investigation's jobs, one step at a time, analysed in this process.

The real worker (``worker.run_once``) analyses in a child process; these helpers do the same steps
in-process so a test can claim several jobs and finish them in the order it wants. They call the
product functions (claim, contribute, union_for, finish); nothing here writes rows directly.
"""

import asyncio
from uuid import uuid4

from fastapi.testclient import TestClient
from retrieval_doubles import FirstPassages
from test_checkpoint import submission

from civiscope_api import checkpoint_store, reassembly
from civiscope_api.checkpoint_corpus import collect_corpus
from civiscope_api.contracts import AcquisitionRequest, ReportSubmission
from civiscope_api.investigation import NoRetrieval, assemble_investigation, investigate
from civiscope_api.investigation.pipeline import analyze
from civiscope_api.investigation.retrieval import with_anchor
from civiscope_api.main import create_app

FIRST_PASSAGES = FirstPassages()
NO_RETRIEVAL = NoRetrieval()

# Registered, in-policy pages of the internal family (decision C). The seed run collects 4 pages,
# not EXTRA (its feed item shares too little vocabulary with the seed), so EXTRA is new evidence.
EXTRA = "http://checkpoint.example/news/market-day-programme"
KNOWN = "http://checkpoint.example/news/water-lab-method"  # already collected by the seed run


def post_report(database) -> dict:
    response = TestClient(create_app(database)).post("/reports", json=submission())
    assert response.status_code == 202
    return response.json()


def investigation_of(database, accepted: dict):
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            "SELECT report_id FROM receipts WHERE id = %s", (accepted["receipt_id"],)
        ).fetchone()["report_id"]


def contribute(database, investigation_id, url, *, key=None, attribution=None):
    """Add a page to an investigation through the product path, in its own transaction."""
    report = ReportSubmission.model_validate(
        submission(submitted_url=url, idempotency_key=key or f"contribution-{uuid4()}")
    )
    with checkpoint_store.connection(database) as conn:
        return checkpoint_store.contribute(
            conn,
            investigation_id,
            report,
            database.receipt_signing_key.get_secret_value(),
            attribution=attribution,
        )


def claim(database, kind=None) -> dict | None:
    job = checkpoint_store.claim(database)
    if kind is not None:
        assert job is not None and job["kind"] == kind, job and job["kind"]
    return job


def collect(database, job, retrieval=NO_RETRIEVAL) -> bool:
    """A contribution job: collect, build its own receipt version, finish."""
    result = asyncio.run(collect_corpus(AcquisitionRequest.model_validate(job["request"]), "test"))
    return checkpoint_store.finish(database, job, result, investigate(result, retrieval))


def assemble(database, job, retrieval=FIRST_PASSAGES, *, compare=True):
    """A reassemble job's union and version, as the worker builds them (anchor, rejections)."""
    manifest = job["assembly_manifest"]
    union = checkpoint_store.union_for(database, job)
    if not union.artifacts:
        return union, None
    previous = checkpoint_store.previous_version(database, job) if compare else None
    anchor = manifest["anchor_version_id"]
    if anchor is None:
        analysis = reassembly.unanchored_analysis(union, retrieval)
    else:
        analysis = analyze(union, with_anchor(retrieval, anchor))
    version = assemble_investigation(
        union,
        analysis,
        previous=previous,
        rejected_relationship_ids=manifest["rejected_relationship_ids"],
    )
    return union, version


def reassemble(database, job, retrieval=FIRST_PASSAGES) -> bool:
    union, version = assemble(database, job, retrieval)
    return checkpoint_store.finish(database, job, union, version)


def step(database, retrieval=FIRST_PASSAGES) -> dict | None:
    """Claim the next job and process it; the job, or None if nothing was claimable."""
    job = checkpoint_store.claim(database)
    if job is None:
        return None
    if job["kind"] == "reassemble":
        assert reassemble(database, job, retrieval) is True
    else:
        assert collect(database, job) is True
    return job


def settle(database, retrieval=FIRST_PASSAGES) -> list[dict]:
    """Process jobs until none is claimable."""
    jobs = []
    while (job := step(database, retrieval)) is not None:
        jobs.append(job)
    return jobs


def history(database, investigation_id):
    with checkpoint_store.connection(database) as conn:
        investigation = conn.execute(
            "SELECT * FROM investigations WHERE id = %s", (investigation_id,)
        ).fetchone()
        records = conn.execute(
            "SELECT * FROM machine_versions WHERE investigation_id = %s ORDER BY sequence",
            (investigation_id,),
        ).fetchall()
    return investigation, records


def job_row(database, job):
    with checkpoint_store.connection(database) as conn:
        return conn.execute(
            "SELECT * FROM investigation_jobs WHERE id = %s", (job["id"],)
        ).fetchone()


def first_version(database, retrieval=FIRST_PASSAGES):
    """Post a report, collect it and publish V1. Returns (investigation_id, reassemble job)."""
    accepted = post_report(database)
    investigation_id = investigation_of(database, accepted)
    assert collect(database, claim(database, "contribution")) is True
    job = claim(database, "reassemble")
    assert reassemble(database, job, retrieval) is True
    return investigation_id, job
