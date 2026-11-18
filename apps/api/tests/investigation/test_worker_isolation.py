"""The worker's analysis process: hung, crashed and cancelled retrieval cannot block later jobs."""

import asyncio
import multiprocessing
import threading
import time
from uuid import uuid4

import pytest
from retrieval_doubles import FirstPassages, KillsItsProcess, NeverReturns, Sleeps

from civiscope_api import checkpoint_store, worker
from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus, load_corpus
from civiscope_api.investigation import NoRetrieval
from civiscope_api.investigation.isolation import (
    AnalysisFailed,
    AnalysisProcess,
    AnalysisTimeout,
    _check_analysis,
)
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION, analyze
from civiscope_api.settings import Settings

SETTINGS = Settings(
    _env_file=None,
    database_url="postgresql://local:placeholder@127.0.0.1:1/local",
    checkpoint_enabled=True,
    checkpoint_environment="test",
)


def collected():
    request = acquisition_request(str(uuid4()), str(uuid4()), load_corpus().seed_urls[0])
    return asyncio.run(collect_corpus(request, "test"))


@pytest.fixture
def jobs(monkeypatch):
    """Stand-in queue: every claim returns a fresh job, every finish is recorded."""
    finished = []

    def claim(_settings):
        request = acquisition_request(str(uuid4()), str(uuid4()), load_corpus().seed_urls[0])
        return {"request": request.model_dump(mode="json")}

    monkeypatch.setattr(checkpoint_store, "claim", claim)
    monkeypatch.setattr(checkpoint_store, "finish", lambda *args: finished.append(args) or True)
    monkeypatch.setattr(worker, "ANALYSIS_TIMEOUT_SECONDS", 1.0)
    yield finished
    worker._ANALYSIS.stop()


def last_version(finished):
    return finished[-1][3]


def test_a_provider_that_never_returns_is_killed_and_the_next_job_still_runs(jobs):
    started = time.monotonic()
    assert asyncio.run(worker.run_once(SETTINGS, NeverReturns())) is True
    assert time.monotonic() - started < 8
    hung = last_version(jobs)
    assert {r.basis for r in hung.relationships} == {"observed"}
    assert RETRIEVAL_FAILED_LIMITATION in hung.analysis_limitations
    assert worker.RETRIEVAL_TIMEOUT_LIMITATION in hung.analysis_limitations
    assert worker._ANALYSIS.process is None  # killed, not left running in the background

    assert asyncio.run(worker.run_once(SETTINGS, FirstPassages())) is True
    healthy = last_version(jobs)
    assert "machine_inferred" in {r.basis for r in healthy.relationships}
    assert not {worker.RETRIEVAL_TIMEOUT_LIMITATION, RETRIEVAL_FAILED_LIMITATION} & set(
        healthy.analysis_limitations
    )


def test_repeated_timeouts_do_not_pile_up_processes_or_threads(jobs):
    asyncio.run(worker.run_once(SETTINGS, FirstPassages()))  # warm up the default thread pool
    threads_before = threading.active_count()
    killed = []
    for _ in range(3):
        asyncio.run(worker.run_once(SETTINGS, NeverReturns()))
        killed.append(last_version(jobs))
    assert all(worker.RETRIEVAL_TIMEOUT_LIMITATION in v.analysis_limitations for v in killed)
    assert multiprocessing.active_children() == []
    assert threading.active_count() <= threads_before + 1
    asyncio.run(worker.run_once(SETTINGS, FirstPassages()))
    assert len(multiprocessing.active_children()) == 1


def test_a_crashed_analysis_process_is_replaced(jobs):
    assert asyncio.run(worker.run_once(SETTINGS, KillsItsProcess())) is True
    crashed = last_version(jobs)
    assert worker.RETRIEVAL_PROCESS_LIMITATION in crashed.analysis_limitations
    assert asyncio.run(worker.run_once(SETTINGS, FirstPassages())) is True
    assert "machine_inferred" in {r.basis for r in last_version(jobs).relationships}


def test_retrieval_is_skipped_when_collection_used_up_the_lease(jobs, monkeypatch):
    monkeypatch.setattr(checkpoint_store, "LEASE_SECONDS", worker.FINISH_MARGIN_SECONDS)
    assert asyncio.run(worker.run_once(SETTINGS, FirstPassages())) is True
    skipped = last_version(jobs)
    assert worker.RETRIEVAL_SKIPPED_LIMITATION in skipped.analysis_limitations
    assert {r.basis for r in skipped.relationships} == {"observed"}


def test_a_cancelled_request_does_not_leak_its_answer_into_the_next_one():
    run = collected()
    analysis = AnalysisProcess()

    async def cancel_then_run():
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.5):
                await analysis.investigate(run, Sleeps(2), timeout=10)
        assert analysis.process is None
        return await analysis.investigate(run, FirstPassages(), timeout=10)

    try:
        version = asyncio.run(cancel_then_run())
    finally:
        analysis.stop()
    assert version.run_id == run.run_id
    assert "machine_inferred" in {r.basis for r in version.relationships}


def test_the_process_is_reused_between_healthy_jobs():
    run = collected()
    analysis = AnalysisProcess()
    try:
        asyncio.run(analysis.investigate(run, FirstPassages(), timeout=10))
        first_pid = analysis.process.pid
        asyncio.run(analysis.investigate(run, NoRetrieval(), timeout=10))
        assert analysis.process.pid == first_pid
        with pytest.raises(AnalysisTimeout):
            asyncio.run(analysis.investigate(run, NeverReturns(), timeout=0.5))
        assert analysis.process is None
    finally:
        analysis.stop()


def test_a_provider_that_cannot_be_sent_to_the_process_is_a_failure_not_a_hang():
    class Local(FirstPassages):
        pass

    analysis = AnalysisProcess()
    with pytest.raises(AnalysisFailed, match="provider_not_picklable"):
        asyncio.run(analysis.investigate(collected(), Local(), timeout=1))
    analysis.stop()


def test_the_parent_checks_every_suggestion_against_the_run_it_sent():
    run = collected()
    analysis = analyze(run, FirstPassages())
    _check_analysis(analysis, run)
    inferred = analysis.relationships[0]

    def with_relationship(relationship):
        return analysis.model_copy(update={"relationships": (relationship,)})

    span = inferred.supporting_spans[0]
    forged = inferred.model_copy(
        update={
            "supporting_spans": (
                span.model_copy(update={"quote": "x" * len(span.quote)}),
                *inferred.supporting_spans[1:],
            )
        }
    )
    with pytest.raises(AnalysisFailed, match="span_not_in_collected_text"):
        _check_analysis(with_relationship(forged), run)

    stranger = inferred.model_copy(update={"target_version_id": "av_not_collected"})
    with pytest.raises(AnalysisFailed, match="relationship_outside_the_run"):
        _check_analysis(with_relationship(stranger), run)

    observed = run.relationships[0]
    with pytest.raises(AnalysisFailed, match="observed_relationship"):
        _check_analysis(with_relationship(observed), run)

    other = analysis.model_copy(update={"analysed_version_ids": ("av_not_collected",)})
    with pytest.raises(AnalysisFailed, match="other_artifacts"):
        _check_analysis(other, run)


def test_the_version_is_assembled_by_the_parent_from_its_own_run():
    run = collected()
    analysis = AnalysisProcess()
    try:
        version = asyncio.run(analysis.investigate(run, FirstPassages(), timeout=10))
    finally:
        analysis.stop()
    assert version.run_id == run.run_id
    assert version.investigation_id == run.request.investigation_id
    observed = [r for r in version.relationships if r.basis == "observed"]
    assert observed == list(run.relationships)
    assert version.coverage_limitations == run.coverage_limitations
