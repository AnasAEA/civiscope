"""Checkpoint worker: python -m civiscope_api.worker [--once]."""

import argparse
import asyncio
import logging
import time
from datetime import UTC, datetime

import psycopg

from civiscope_api import checkpoint_store, reassembly
from civiscope_api.acquisition.govuk import (
    GOVUK_POLICY,
    collect_govuk_pilot,
    is_isolated_live_pilot_schema,
)
from civiscope_api.checkpoint_corpus import collect_corpus
from civiscope_api.contracts import AcquisitionRequest, AnalysisResult, RunResultFormat, in_format
from civiscope_api.hosted import environment as database_environment
from civiscope_api.hosted.config import check_mode
from civiscope_api.hosted.sources import collect_hosted, profile_for_policy
from civiscope_api.investigation import RetrievalProvider
from civiscope_api.investigation.isolation import AnalysisFailed, AnalysisProcess, AnalysisTimeout
from civiscope_api.investigation.orchestration import (
    BASE_ANALYSIS_LIMITATION,
    assemble_investigation,
)
from civiscope_api.investigation.pipeline import RETRIEVAL_FAILED_LIMITATION, _safe_method
from civiscope_api.investigation.retrieval import (
    check_mode_available,
    provider_for_mode,
    with_anchor,
)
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
    if settings.hosted_api_enabled:
        # Hosted worker: same refusals as the hosted API (no checkpoint, demo or pilot), and a
        # live worker's own (no receipt key, the cutoff). Runs before every claim too.
        check_mode(settings, role="worker")
        if settings.hosted_access_mode != "read_write":
            # Closed and read-only deployments run no worker: nothing is collected or applied.
            raise ValueError(
                f"the hosted worker only runs in read_write mode, not {settings.hosted_access_mode}"
            )
        return
    if not settings.checkpoint_enabled or settings.checkpoint_environment not in (
        "development",
        "test",
    ):
        raise ValueError("checkpoint requires explicit development/test configuration")
    if settings.live_pilot_enabled:
        if not is_isolated_live_pilot_schema(settings.live_pilot_schema):
            raise ValueError("live pilot worker requires an isolated live_pilot_schema")
        if settings.development_identity_enabled:
            raise ValueError("live pilot worker cannot share a process with development identity")


def _fallback_investigation(
    result, provider: RetrievalProvider, reason: str, previous, rejected=frozenset()
):
    """Observed relationships only, saying why nothing is suggested."""
    fallback = AnalysisResult(
        method=_safe_method(provider),
        analysed_version_ids=tuple(artifact.version_id for artifact in result.artifacts),
        limitations=(BASE_ANALYSIS_LIMITATION, RETRIEVAL_FAILED_LIMITATION, reason),
    )
    return assemble_investigation(
        result, fallback, previous=previous, rejected_relationship_ids=rejected
    )


async def _run_investigation(
    result, provider: RetrievalProvider, remaining_lease: float, previous=None, rejected=frozenset()
):
    """The machine version and, when retrieval did not run to the end, why.

    ``previous`` is the version current at claim time: the new version lists what changed.
    ``rejected`` are relationship IDs reviewers rejected; they are left out of the version.
    """
    if not result.artifacts:
        return None, None
    budget = min(ANALYSIS_TIMEOUT_SECONDS, remaining_lease - FINISH_MARGIN_SECONDS)
    fallback = (result, provider)
    if budget <= 0:
        logger.warning("Checkpoint retrieval skipped: insufficient lease remaining")
        reason = RETRIEVAL_SKIPPED_LIMITATION
        return _fallback_investigation(*fallback, reason, previous, rejected), "skipped"
    try:
        version = await _ANALYSIS.investigate(
            result, provider, timeout=budget, previous=previous, rejected_relationship_ids=rejected
        )
    except AnalysisTimeout:
        logger.warning("Checkpoint retrieval timed out after %.1fs; process stopped", budget)
        reason = RETRIEVAL_TIMEOUT_LIMITATION
        return _fallback_investigation(*fallback, reason, previous, rejected), "timeout"
    except AnalysisFailed as error:
        logger.warning("Checkpoint retrieval process failed: %s", error)
        reason = RETRIEVAL_PROCESS_LIMITATION
        return _fallback_investigation(*fallback, reason, previous, rejected), "process_failed"
    # investigate() itself falls back when the provider raises; the version says so.
    failed = version is not None and RETRIEVAL_FAILED_LIMITATION in version.analysis_limitations
    return version, "provider_failed" if failed else None


async def _reassembled(
    result, provider: RetrievalProvider, remaining_lease: float, job: dict, settings: Settings
):
    """The union's version (#38): BM25 anchored on the investigation's own seed page (decision
    B), reviewer rejections applied, compared with the version current at claim time."""
    manifest = job["assembly_manifest"]
    rejected = frozenset(manifest["rejected_relationship_ids"])
    previous = checkpoint_store.previous_version(settings, job)
    anchor = manifest["anchor_version_id"]
    if result.artifacts and anchor is None:
        analysis = reassembly.unanchored_analysis(result, provider)
        version = assemble_investigation(
            result, analysis, previous=previous, rejected_relationship_ids=rejected
        )
        return version, "no_anchor"
    anchored = with_anchor(provider, anchor) if anchor else provider
    return await _run_investigation(result, anchored, remaining_lease, previous, rejected)


async def _prepare_analysis(
    provider: RetrievalProvider, *, retrieval_mode: str = "unknown"
) -> tuple[float, str]:
    """Ensure the analysis child is warm; returns ``(prepare_seconds, prepare_status)``."""
    if _ANALYSIS.ready:
        return 0.0, "cached"
    started = time.monotonic()
    try:
        await _ANALYSIS.prepare(provider, timeout=PREPARE_TIMEOUT_SECONDS)
    except AnalysisTimeout:
        elapsed = time.monotonic() - started
        # Jobs still run; each version will say retrieval failed.
        logger.warning(
            "Checkpoint analysis process not ready: mode=%s prepare=%.3fs "
            "prepare_status=timeout child_restarts=%d",
            retrieval_mode,
            elapsed,
            _ANALYSIS.restarts,
        )
        return elapsed, "timeout"
    except AnalysisFailed:
        elapsed = time.monotonic() - started
        logger.warning(
            "Checkpoint analysis process not ready: mode=%s prepare=%.3fs "
            "prepare_status=failed child_restarts=%d",
            retrieval_mode,
            elapsed,
            _ANALYSIS.restarts,
        )
        return elapsed, "failed"
    elapsed = time.monotonic() - started
    logger.info(
        "Checkpoint analysis process ready: mode=%s prepare=%.3fs "
        "prepare_status=ready child_restarts=%d",
        retrieval_mode,
        elapsed,
        _ANALYSIS.restarts,
    )
    return elapsed, "ready"


_ALLOWED_RETRIEVAL_MODES = frozenset({"disabled", "bm25", "e5", "verified", "claims"})
_ALLOWED_JOB_KINDS = frozenset({"contribution", "reassemble"})
_ALLOWED_RUN_STATUSES = frozenset({"complete", "partial", "failed", "blocked"})
_ALLOWED_FALLBACKS = frozenset(
    {"none", "skipped", "timeout", "process_failed", "provider_failed", "no_anchor"}
)
_ALLOWED_PREPARE_STATUSES = frozenset({"cached", "ready", "timeout", "failed"})


def _bound_label(value: str | None, allowed: frozenset[str], *, default: str = "other") -> str:
    return value if value in allowed else default


def bounded_telemetry_labels(
    *,
    retrieval_mode: str,
    job_kind: str,
    run_status: str,
    fallback: str | None,
    prepare_status: str,
) -> dict[str, str]:
    """Low-cardinality label set enforced against fixed allowlists for metric backends.

    Any unexpected value is normalized to ``"other"`` so UUIDs (job_id, investigation_id),
    URLs, and method versions can never leak into metric labels.
    """
    return {
        "retrieval_mode": _bound_label(retrieval_mode, _ALLOWED_RETRIEVAL_MODES),
        "job_kind": _bound_label(job_kind, _ALLOWED_JOB_KINDS),
        "run_status": _bound_label(run_status, _ALLOWED_RUN_STATUSES),
        "fallback": _bound_label(fallback or "none", _ALLOWED_FALLBACKS),
        "prepare_status": _bound_label(prepare_status, _ALLOWED_PREPARE_STATUSES),
    }


def _log_metrics(
    job,
    result,
    investigation,
    timings: dict[str, float],
    fallback,
    *,
    retrieval_mode: str = "unknown",
    prepare_seconds: float = 0.0,
    prepare_status: str = "cached",
    child_restarts: int = 0,
) -> dict[str, str]:
    """One line per job, without URLs, text or tokens. Returns bounded metric labels."""
    # One per stored page: a union can hold the same page from several contributions.
    pages = list(
        {a.artifact_version_id: a for a in result.acquisitions if a.artifact_version_id}.values()
    )
    relationships = investigation.relationships if investigation else ()
    inferred = sum(1 for r in relationships if r.basis == "machine_inferred")
    labels = bounded_telemetry_labels(
        retrieval_mode=retrieval_mode,
        job_kind=str(job.get("kind") or "contribution"),
        run_status=result.status.value,
        fallback=fallback,
        prepare_status=prepare_status,
    )
    logger.info(
        "Checkpoint job %s %s: mode=%s kind=%s pages=%d discovery=%s observed=%d inferred=%d "
        "prepare=%.3fs prepare_status=%s child_restarts=%d "
        "acquisition=%.3fs analysis=%.3fs total=%.3fs lease_left=%.1fs fallback=%s",
        job.get("id"),
        labels["run_status"],
        labels["retrieval_mode"],
        labels["job_kind"],
        len(pages),
        ",".join(sorted({a.discovery_method.value for a in pages})),
        len(relationships) - inferred,
        inferred,
        prepare_seconds,
        labels["prepare_status"],
        child_restarts,
        timings["acquisition"],
        timings["analysis"],
        timings["total"],
        timings["lease_left"],
        labels["fallback"],
    )
    return labels


def _lease_left(job: dict) -> float:
    """Seconds until the job's lease ends, by the wall clock (the database's, on the same VM)."""
    return (job["lease_until"] - datetime.now(UTC)).total_seconds()


async def _collect_job(request: AcquisitionRequest, settings: Settings, job: dict):
    if settings.hosted_api_enabled:
        # Only reviewed source profiles, over the public boundary, or loopback for the rehearsal
        # fixture (collect_hosted checks both).
        if profile_for_policy(request.source_policy) is None:
            raise ValueError("hosted worker refuses requests outside its source profiles")
        # Never fetch past the lease, which ends by HOSTED_LIVE_UNTIL for a live worker: a worker
        # held up between its claim and here gets less time, or none.
        seconds = min(LIVE_COLLECTION_TIMEOUT_SECONDS, _lease_left(job) - FINISH_MARGIN_SECONDS)
        if seconds <= 0:
            raise TimeoutError("no lease time left to collect in")
        async with asyncio.timeout(seconds):
            return await collect_hosted(request, settings)
    if request.source_policy == GOVUK_POLICY.ref:
        if not settings.live_pilot_enabled or not is_isolated_live_pilot_schema(
            settings.live_pilot_schema
        ):
            raise ValueError("the GOV.UK live pilot requires opt-in and an isolated schema")
        async with asyncio.timeout(LIVE_COLLECTION_TIMEOUT_SECONDS):
            return await collect_govuk_pilot(
                request,
                settings.checkpoint_environment,
                live_pilot_enabled=settings.live_pilot_enabled,
            )
    if settings.live_pilot_enabled:
        raise ValueError("live pilot worker refuses non-GOV.UK acquisition requests")
    async with asyncio.timeout(COLLECTION_TIMEOUT_SECONDS):
        return await collect_corpus(request, settings.checkpoint_environment)


async def run_once(settings: Settings, retrieval: RetrievalProvider | None = None) -> bool:
    require_checkpoint(settings)
    provider = retrieval or provider_for_mode(
        settings.retrieval_mode,
        passage_filter=settings.retrieval_passage_filter,
    )
    prepare_seconds, prepare_status = await _prepare_analysis(
        provider, retrieval_mode=settings.retrieval_mode
    )
    # The warm-up can take minutes: check again, so a worker past its cutoff exits here. The
    # claim enforces the cutoff on its own as well.
    require_checkpoint(settings)
    claimed_at = time.monotonic()
    job = checkpoint_store.claim(settings)
    if job is None:
        return False
    try:
        reassemble = job.get("kind") == "reassemble"
        if reassemble:
            # Nothing to collect: the union of the contributions' stored runs (decision A).
            result = checkpoint_store.union_for(settings, job)
        else:
            request = AcquisitionRequest.model_validate(job["request"])
            # Keep collection + analysis + finish margin inside the job's database lease.
            result = await _collect_job(request, settings, job)
            # Only a fresh run is put in the configured format; stored runs are never rewritten.
            result = in_format(result, RunResultFormat(settings.run_result_format))
        collected_at = time.monotonic()
        lease_seconds = checkpoint_store.lease_seconds_for(job)
        remaining = lease_seconds - (collected_at - claimed_at)
        if reassemble:
            investigation, fallback = await _reassembled(result, provider, remaining, job, settings)
        else:
            # The contribution's own receipt version: only what this run collected, no diff.
            investigation, fallback = await _run_investigation(result, provider, remaining)
        analysed_at = time.monotonic()
        if checkpoint_store.finish(settings, job, result, investigation):
            finished_at = time.monotonic()
            timings = {
                "acquisition": collected_at - claimed_at,
                "analysis": analysed_at - collected_at,
                "total": finished_at - claimed_at,
                "lease_left": lease_seconds - (finished_at - claimed_at),
            }
            _log_metrics(
                job,
                result,
                investigation,
                timings,
                fallback,
                retrieval_mode=settings.retrieval_mode,
                prepare_seconds=prepare_seconds,
                prepare_status=prepare_status,
                child_restarts=_ANALYSIS.restarts,
            )
        else:
            logger.warning("Checkpoint job not saved: lease expired or investigation changed")
    except Exception as error:
        # Never expose request data, source contents, credentials or exception messages.
        logger.warning("Checkpoint execution failed: %s", type(error).__name__)
        checkpoint_store.retry_or_fail(settings, job)
    return True


async def serve(settings: Settings, once: bool = False) -> None:
    require_checkpoint(settings)
    try:
        database_environment.check_at_startup(settings)
    except database_environment.DatabaseEnvironmentError as error:
        raise SystemExit(f"Checkpoint worker not started: {error}") from None
    try:
        check_mode_available(settings.retrieval_mode)
    except (RuntimeError, ValueError) as error:
        # An explicit refusal to start, not a silent switch to another mode.
        raise SystemExit(f"Checkpoint worker not started: {error}") from None
    logger.info(
        "Checkpoint worker retrieval mode: %s (passage_filter=%s)",
        settings.retrieval_mode,
        settings.retrieval_passage_filter,
    )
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
