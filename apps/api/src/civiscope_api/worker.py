"""Checkpoint worker: python -m civiscope_api.worker [--once]."""

import argparse
import asyncio
import logging

import psycopg

from civiscope_api import checkpoint_store
from civiscope_api.checkpoint_corpus import collect_corpus
from civiscope_api.contracts import AcquisitionRequest
from civiscope_api.investigation import (
    RetrievalProvider,
    default_retrieval_provider,
    investigate,
)
from civiscope_api.settings import Settings, get_settings

logger = logging.getLogger(__name__)


def require_checkpoint(settings: Settings) -> None:
    if not settings.checkpoint_enabled or settings.checkpoint_environment not in (
        "development",
        "test",
    ):
        raise ValueError("checkpoint requires explicit development/test configuration")


async def run_once(settings: Settings, retrieval: RetrievalProvider | None = None) -> bool:
    require_checkpoint(settings)
    job = checkpoint_store.claim(settings)
    if job is None:
        return False
    try:
        request = AcquisitionRequest.model_validate(job["request"])
        # Deadline is below the 30-second lease; no database lock spans collection.
        async with asyncio.timeout(15):
            result = await collect_corpus(request, settings.checkpoint_environment)
        # Pure computation on what was collected; no network and no model call.
        investigation = investigate(result, retrieval or default_retrieval_provider())
        checkpoint_store.finish(settings, job, result, investigation)
    except Exception as error:
        # Never expose request data, source contents, credentials or exception messages.
        logger.warning("Checkpoint execution failed: %s", type(error).__name__)
        checkpoint_store.retry_or_fail(settings, job)
    return True


async def serve(settings: Settings, once: bool = False) -> None:
    require_checkpoint(settings)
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
