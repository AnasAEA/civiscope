"""Checkpoint worker: python -m civiscope_api.worker [--once]."""

import argparse
import asyncio
import logging
import time

import psycopg

from civiscope_api import checkpoint_store
from civiscope_api.acquisition.govuk import GOVUK_POLICY, collect_govuk_pilot
from civiscope_api.checkpoint_corpus import collect_corpus
from civiscope_api.contracts import AcquisitionRequest, AnalysisResult
from civiscope_api.investigation import RetrievalProvider
from civiscope_api.investigation.isolation import AnalysisFailed, AnalysisProcess, AnalysisTimeout
from civiscope_api.investigation.orchestration import (
    BASE_ANALYSIS_LIMITATION,
    assemble_investigation,
)
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION, _safe_method
from civiscope_api.investigation.retrieval import check_mode_available, provider_for_mode
from civiscope_api.settings import Settings, get_settings

logger = logging.getLogger(__name__)
COLLECTION_TIMEOUT_SECONDS = 15.0
LIVE_COLLECTION_TIMEOUT_SECONDS = 20.0
ANALYSIS_TIMEOUT_SECONDS = 10.0
FINISH_MARGIN_SECONDS = 5.0
# Starting the analysis process and loading a model happen before a job is claimed, so this
# limit is separate from the lease. A neural model loading from disk can take a while.
PREPARE_TIMEOUT_SECONDS = 180.0
# Retrieval runs in this child process. A timed-out child is killed, so it never holds the slot.
_ANALYSIS = AnalysisProcess()

RETRIEVAL_TIMEOUT_LIMITATION = (
    "Retrieval did not finish within its time limit and was stopped. Related material may exist "
    "that is not suggested here."
)
RETRIEVAL_SKIPPED_LIMITATION = (
    "Collection used most of the run's time, so retrieval was not started for this version."
)
RETRIEVAL_PROCESS_LIMITATION = (
    "The retrieval process stopped unexpectedly or returned an invalid result, so it was discarded."
)


def require_checkpoint(settings: Settings) -> None:
    if not settings.checkpoint_enabled or settings.checkpoint_environment not in (
        "development",
        "test",
    ):
        raise ValueError("checkpoint requires explicit development/test configuration")


def _fallback_investigation(result, provider: RetrievalProvider, reason: str):
    """Observed relationships only, saying why nothing is suggested."""
    fallback = AnalysisResult(
        method=_safe_method(provider),
        analysed_version_ids=tuple(artifact.version_id for artifact in result.artifacts),
        limitations=(BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION, reason),
    )
    return assemble_investigation(result, fallback)


async def _run_investigation(result, provider: RetrievalProvider, remaining_lease: float):
    """The machine version and, when retrieval did not run to the end, why."""
    if not result.artifacts:
        return None, None
    budget = min(ANALYSIS_TIMEOUT_SECONDS, remaining_lease - FINISH_MARGIN_SECONDS)
    if budget <= 0:
        logger.warning("Checkpoint retrieval skipped: insufficient lease remaining")
        reason = RETRIEVAL_SKIPPED_LIMITATION
        return _fallback_investigation(result, provider, reason), "skipped"
    try:
        version = await _ANALYSIS.investigate(result, provider, timeout=budget)
    except AnalysisTimeout:
        logger.warning("Checkpoint retrieval timed out after %.1fs; process stopped", budget)
        reason = RETRIEVAL_TIMEOUT_LIMITATION
        return _fallback_investigation(result, provider, reason), "timeout"
    except AnalysisFailed as error:
        logger.warning("Checkpoint retrieval process failed: %s", error)
        reason = RETRIEVAL_PROCESS_LIMITATION
        return _fallback_investigation(result, provider, reason), "process_failed"
    # investigate() itself falls back when the provider raises; the version says so.
    failed = version is not None and RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations
    return version, "provider_failed" if failed else None


async def _prepare_analysis(provider: RetrievalProvider) -> None:
    if _ANALYSIS.ready:
        return
    started = time.monotonic()
    try:
        await _ANALYSIS.prepare(provider, timeout=PREPARE_TIMEOUT_SECONDS)
    except (AnalysisTimeout, AnalysisFailed) as error:
        # Jobs still run; each version will say retrieval failed.
        logger.warning("Checkpoint analysis process not ready: %s", type(error).__name__)
        return
    logger.info("Checkpoint analysis process ready in %.2fs", time.monotonic() - started)


def _log_metrics(job, result, investigation, timings: dict[str, float], fallback) -> None:
    """One line per job, without URLs, text or tokens."""
    pages = [a for a in result.acquisitions if a.artifact_version_id is not None]
    relationships = investigation.relationships if investigation else ()
    inferred = sum(1 for r in relationships if r.basis == "machine_inferred")
    logger.info(
        "Checkpoint job %s %s: pages=%d discovery=%s observed=%d inferred=%d "
        "acquisition=%.3fs analysis=%.3fs total=%.3fs lease_left=%.1fs fallback=%s",
        job.get("id"),
        result.status.value,
        len(pages),
        ",".join(sorted({a.discovery_method.value for a in pages})),
        len(relationships) - inferred,
        inferred,
        timings["acquisition"],
        timings["analysis"],
        timings["total"],
        timings["lease_left"],
        fallback or "none",
    )


async def _collect_job(request: AcquisitionRequest, settings: Settings):
    if request.source_policy == GOVUK_POLICY.ref:
        async with asyncio.timeout(LIVE_COLLECTION_TIMEOUT_SECONDS):
            return await collect_govuk_pilot(
                request,
                settings.checkpoint_environment,
                live_pilot_enabled=settings.live_pilot_enabled,
            )
    async with asyncio.timeout(COLLECTION_TIMEOUT_SECONDS):
        return await collect_corpus(request, settings.checkpoint_environment)


async def run_once(settings: Settings, retrieval: RetrievalProvider | None = None) -> bool:
    require_checkpoint(settings)
    provider = retrieval or provider_for_mode(settings.retrieval_mode)
    await _prepare_analysis(provider)
    claimed_at = time.monotonic()
    job = checkpoint_store.claim(settings)
    if job is None:
        return False
    try:
        request = AcquisitionRequest.model_validate(job["request"])
        # Keep collection + analysis + finish margin inside the 30-second database lease.
        result = await _collect_job(request, settings)
        collected_at = time.monotonic()
        remaining = checkpoint_store.LEASE_SECONDS - (collected_at - claimed_at)
        investigation, fallback = await _run_investigation(result, provider, remaining)
        analysed_at = time.monotonic()
        if checkpoint_store.finish(settings, job, result, investigation):
            finished_at = time.monotonic()
            timings = {
                "acquisition": collected_at - claimed_at,
                "analysis": analysed_at - collected_at,
                "total": finished_at - claimed_at,
                "lease_left": checkpoint_store.LEASE_SECONDS - (finished_at - claimed_at),
            }
            _log_metrics(job, result, investigation, timings, fallback)
        else:
            logger.warning("Checkpoint lease expired before finish")
    except Exception as error:
        # Never expose request data, source contents, credentials or exception messages.
        logger.warning("Checkpoint execution failed: %s", type(error).__name__)
        checkpoint_store.retry_or_fail(settings, job)
    return True


async def serve(settings: Settings, once: bool = False) -> None:
    require_checkpoint(settings)
    try:
        check_mode_available(settings.retrieval_mode)
    except (RuntimeError, ValueError) as error:
        # An explicit refusal to start, not a silent switch to another mode.
        raise SystemExit(f"Checkpoint worker not started: {error}") from None
    logger.info("Checkpoint worker retrieval mode: %s", settings.retrieval_mode)
    try:
        await _serve_loop(settings, once)
    finally:
        _ANALYSIS.stop()


async def _serve_loop(settings: Settings, once: bool) -> None:
    while True:
        try:
            worked = await run_once(settings)
        except psycopg.Error as error:
            logger.warning("Checkpoint database unavailable: %s", type(error).__name__)
            if once:
                raise SystemExit(1) from None
            worked = False
        if once:
            return
        if not worked:
            await asyncio.sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local fixture checkpoint queue")
    parser.add_argument("--once", action="store_true", help="Process at most one available job")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(get_settings(), args.once))


if __name__ == "__main__":
    main()
