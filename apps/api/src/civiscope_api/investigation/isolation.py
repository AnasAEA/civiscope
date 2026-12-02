"""Run retrieval in a child process that can be killed when it overruns.

A Python thread cannot be stopped from outside: cancelling the asyncio wait around it leaves the
thread running, and with a one-thread executor every later job queues behind it. A process can be
terminated, which gives its CPU, memory and slot back. The child is kept between jobs so a loaded
model stays warm, and replaced after a timeout, a crash or any exchange that did not finish.

The child only returns an ``AnalysisResult``, as JSON. The parent checks every suggested
relationship against the run it sent and assembles the machine version itself, so the child
cannot change the manifest, the observed relationships or the coverage limitations.
"""

import asyncio
import itertools
import json
import multiprocessing
import pickle
import threading
import time
from collections.abc import Collection
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess

from civiscope_api.contracts import (
    AnalysisResult,
    InferredRelationship,
    InvestigationRunResult,
    MachineInvestigationVersion,
)
from civiscope_api.investigation.orchestration import RetrievalProvider, assemble_investigation
from civiscope_api.investigation.pipeline import analyze

# spawn, not fork: the parent has an event loop and threads, which fork does not copy safely.
_SPAWN = multiprocessing.get_context("spawn")
STOP_GRACE_SECONDS = 2.0


class AnalysisTimeout(Exception):
    """The child did not answer in time. It has been killed."""


class AnalysisFailed(Exception):
    """The child crashed, raised, or answered with something that does not match the run."""


def _serve(connection: Connection) -> None:
    """Child loop: one request in, one reply out, until the parent goes away."""
    while True:
        try:
            message = connection.recv_bytes()
        except (EOFError, OSError):
            return
        request_id = None
        try:
            request_id, provider, payload = pickle.loads(message)
            if payload is None:
                # Warm-up: load whatever the provider needs (a model) before any job is leased.
                getattr(provider, "prepare", lambda: None)()
                reply = ("ok", None)
            else:
                run = InvestigationRunResult.model_validate_json(payload)
                reply = ("ok", analyze(run, provider).model_dump_json())
        except Exception as error:
            # Type name only: messages can carry source text or paths.
            reply = ("error", type(error).__name__)
        # JSON, not pickle: the parent must never unpickle what the child sends.
        connection.send_bytes(json.dumps([request_id, *reply]).encode())


class _OwnedConnection:
    """Parent pipe end that stays open until an in-flight exchange thread releases it.

    Closing a pipe fd from the event-loop thread while a worker thread is still inside
    ``_exchange`` lets the OS recycle that integer fd for the next child's pipe while the old
    thread still holds it. Deferring ``close()`` to ``release()`` keeps the fd exclusive until
    the aborted thread exits.
    """

    def __init__(self, connection: Connection) -> None:
        self.connection = connection
        self._lock = threading.Lock()
        self._in_use = False
        self._close_requested = False

    def acquire(self) -> bool:
        with self._lock:
            if self._close_requested:
                return False
            self._in_use = True
            return True

    def release(self) -> None:
        with self._lock:
            self._in_use = False
            should_close = self._close_requested
        if should_close:
            self.connection.close()

    def close(self) -> None:
        with self._lock:
            if self._close_requested:
                return
            self._close_requested = True
            should_close = not self._in_use
        if should_close:
            self.connection.close()


def _exchange(connection: Connection, message: bytes, deadline: float) -> object | None:
    """Blocking part, run in a thread. None means no answer before the deadline."""
    connection.send_bytes(message)
    if not connection.poll(max(0.0, deadline - time.monotonic())):
        return None
    return json.loads(connection.recv_bytes())


def _exchange_owned(owner: _OwnedConnection, message: bytes, deadline: float) -> object | None:
    if not owner.acquire():
        return None
    try:
        return _exchange(owner.connection, message, deadline)
    finally:
        owner.release()


def _check_analysis(analysis: AnalysisResult, run: InvestigationRunResult) -> None:
    """Every suggestion must connect two collected versions and quote their exact text."""
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    if not set(analysis.analysed_version_ids) <= set(artifacts):
        raise AnalysisFailed("analysis_of_other_artifacts")
    for relationship in analysis.relationships:
        if not isinstance(relationship, InferredRelationship):
            raise AnalysisFailed("analysis_with_observed_relationship")
        if not {relationship.source_version_id, relationship.target_version_id} <= set(artifacts):
            raise AnalysisFailed("relationship_outside_the_run")
        for span in relationship.supporting_spans:
            artifact = artifacts.get(span.artifact_version_id)
            if artifact is None or not artifact.supports(span):
                raise AnalysisFailed("span_not_in_collected_text")


class AnalysisProcess:
    """One child process running ``analyze``. At most one request is in flight."""

    def __init__(self) -> None:
        self._process: BaseProcess | None = None
        self._connection: _OwnedConnection | None = None
        self._request_ids = itertools.count(1)
        self._starts = 0

    @property
    def process(self) -> BaseProcess | None:
        return self._process

    @property
    def restarts(self) -> int:
        """Number of times the analysis child has been respawned after its initial start."""
        return max(0, self._starts - 1)

    def _ensure_started(self) -> _OwnedConnection:
        if self._process is None or not self._process.is_alive() or self._connection is None:
            self.stop()
            parent, child = _SPAWN.Pipe()
            process = _SPAWN.Process(
                target=_serve, args=(child,), name="civiscope-analysis", daemon=True
            )
            process.start()
            child.close()
            self._process, self._connection = process, _OwnedConnection(parent)
            self._starts += 1
        return self._connection

    def stop(self) -> None:
        """Terminate the child, kill it if it ignores that, then close or retire the pipe."""
        process, connection = self._process, self._connection
        self._process = self._connection = None
        if process is not None:
            if process.is_alive():
                process.terminate()
                process.join(STOP_GRACE_SECONDS)
            if process.is_alive():
                process.kill()
                process.join(STOP_GRACE_SECONDS)
            if not process.is_alive():
                process.close()
        # Retire after the child is gone so an in-flight thread wakes on EOF and closes the fd
        # itself once it has finished accessing the connection.
        if connection is not None:
            connection.close()

    @property
    def ready(self) -> bool:
        return self._process is not None and self._process.is_alive()

    async def prepare(self, provider: RetrievalProvider, *, timeout: float) -> None:
        """Start the child and let the provider load its model, outside any job's lease."""
        await self._request(provider, None, timeout)

    async def investigate(
        self,
        run: InvestigationRunResult,
        provider: RetrievalProvider,
        *,
        timeout: float,
        previous: MachineInvestigationVersion | None = None,
        rejected_relationship_ids: Collection[str] = frozenset(),
    ) -> MachineInvestigationVersion | None:
        """Analyse ``run`` in the child, assemble here. Raises AnalysisTimeout or AnalysisFailed.

        The provider is pickled to the child, so it must be importable there (module level).
        ``previous`` is the investigation's current version, used only to describe what changed;
        it stays in this process, like ``rejected_relationship_ids`` (reviewer rejections, applied
        to the candidates after analysis).
        """
        if not run.artifacts:
            return None
        payload = await self._request(provider, run.model_dump_json(), timeout)
        try:
            analysis = AnalysisResult.model_validate_json(payload or "")
        except ValueError:
            raise AnalysisFailed("invalid_analysis") from None
        _check_analysis(analysis, run)
        return assemble_investigation(
            run, analysis, previous=previous, rejected_relationship_ids=rejected_relationship_ids
        )

    async def _request(
        self, provider: RetrievalProvider, run_json: str | None, timeout: float
    ) -> str | None:
        request_id = next(self._request_ids)
        try:
            message = pickle.dumps((request_id, provider, run_json))
        except Exception as error:
            raise AnalysisFailed(f"provider_not_picklable:{type(error).__name__}") from None
        deadline = time.monotonic() + timeout
        finished = False
        try:
            connection = self._ensure_started()
            # The thread waits at most until the deadline on poll(). The outer timeout only
            # matters if sending itself blocks (a child stuck before reading its pipe).
            async with asyncio.timeout(timeout + STOP_GRACE_SECONDS):
                reply = await asyncio.to_thread(_exchange_owned, connection, message, deadline)
            if reply is None:
                raise AnalysisTimeout
            finished = True
        except TimeoutError:
            raise AnalysisTimeout from None
        except (EOFError, OSError, ValueError) as error:
            raise AnalysisFailed(f"process_lost:{type(error).__name__}") from None
        finally:
            # Cancelled, timed out or broken: the child may still be working on this request,
            # so its next answer could be mistaken for the next job's. Replace it.
            if not finished:
                self.stop()

        if not isinstance(reply, list) or len(reply) != 3:
            self.stop()
            raise AnalysisFailed("malformed_reply")
        reply_id, status, payload = reply
        if reply_id != request_id:
            self.stop()
            raise AnalysisFailed("reply_for_another_request")
        if status != "ok":
            raise AnalysisFailed(str(payload))
        return payload
