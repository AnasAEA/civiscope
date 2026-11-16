"""Checkpoint worker: python -m civiscope_api.worker [--once]."""

import argparse
import asyncio
import logging
import time

import psycopg

from civiscope_api import checkpoint_store
from civiscope_api.checkpoint_corpus import collect_corpus
from civiscope_api.contracts import AcquisitionRequest, AnalysisResult
from civiscope_api.investigation import RetrievalProvider, default_retrieval_provider
from civiscope_api.investigation.isolation import AnalysisFailed, AnalysisProcess, AnalysisTimeout
from civiscope_api.investigation.orchestration import (
    BASE_ANALYSIS_LIMITATION,
    assemble_investigation,
)
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION, _safe_method
from civiscope_api.settings import Settings, get_settings

logger = logging.getLogger(__name__)
COLLECTION_TIMEOUT_SECONDS = 15.0
ANALYSIS_TIMEOUT_SECONDS = 10.0
FINISH_MARGIN_SECONDS = 5.0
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
    if not result.artifacts:
        return None
    budget = min(ANALYSIS_TIMEOUT_SECONDS, remaining_lease - FINISH_MARGIN_SECONDS)
    if budget <= 0:
        logger.warning("Checkpoint retrieval skipped: insufficient lease remaining")
        return _fallback_investigation(result, provider, RETRIEVAL_SKIPPED_LIMITATION)
    try:
        return await _ANALYSIS.investigate(result, provider, timeout=budget)
    except AnalysisTimeout:
        logger.warning("Checkpoint retrieval timed out after %.1fs; process stopped", budget)
        return _fallback_investigation(result, provider, RETRIEVAL_TIMEOUT_LIMITATION)
    except AnalysisFailed as error:
        logger.warning("Checkpoint retrieval process failed: %s", error)
        return _fallback_investigation(result, provider, RETRIEVAL_PROCESS_LIMITATION)


async def run_once(settings: Settings, retrieval: RetrievalProvider | None = None) -> bool:
    require_checkpoint(settings)
    claimed_at = time.monotonic()
    job = checkpoint_store.claim(settings)
    if job is None:
        return False
    try:
        request = AcquisitionRequest.model_validate(job["request"])
        # Keep collection + analysis + finish margin inside the 30-second database lease.
        async with asyncio.timeout(COLLECTION_TIMEOUT_SECONDS):
            result = await collect_corpus(request, settings.checkpoint_environment)
        provider = retrieval or default_retrieval_provider()
        remaining = checkpoint_store.LEASE_SECONDS - (time.monotonic() - claimed_at)
        investigation = await _run_investigation(result, provider, remaining)
        if not checkpoint_store.finish(settings, job, result, investigation):
            logger.warning("Checkpoint lease expired before finish")
    except Exception as error:
        # Never expose request data, source contents, credentials or exception messages.
        logger.warning("Checkpoint execution failed: %s", type(error).__name__)
        checkpoint_store.retry_or_fail(settings, job)
    return True


async def serve(settings: Settings, once: bool = False) -> None:
    require_checkpoint(settings)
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
