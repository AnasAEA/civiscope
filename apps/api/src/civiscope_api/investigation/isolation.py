"""Run retrieval in a child process that can be killed when it overruns.

A Python thread cannot be stopped from outside: cancelling the asyncio wait around it leaves the
thread running, and with a one-thread executor every later job queues behind it. A process can be
terminated, which gives its CPU, memory and slot back. The child is kept between jobs so a loaded
model stays warm, and replaced after a timeout, a crash or any exchange that did not finish.

The parent never trusts what comes back: the version is validated again and every quoted span is
checked against the run the parent sent.
"""

import asyncio
import itertools
import multiprocessing
import pickle
import time
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess

from civiscope_api.contracts import InvestigationRunResult, MachineInvestigationVersion
from civiscope_api.investigation.orchestration import RetrievalProvider
from civiscope_api.investigation.pipeline import investigate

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
            run = InvestigationRunResult.model_validate_json(payload)
            version = investigate(run, provider)
            reply = ("ok", None if version is None else version.model_dump_json())
        except Exception as error:
            # Type name only: messages can carry source text or paths.
            reply = ("error", type(error).__name__)
        connection.send((request_id, *reply))


def _exchange(connection: Connection, message: bytes, deadline: float) -> tuple | None:
    """Blocking part, run in a thread. None means no answer before the deadline."""
    connection.send_bytes(message)
    if not connection.poll(max(0.0, deadline - time.monotonic())):
        return None
    return connection.recv()


def _check_matches_run(version: MachineInvestigationVersion, run: InvestigationRunResult) -> None:
    if version.run_id != run.run_id:
        raise AnalysisFailed("version_for_another_run")
    artifacts = {artifact.version_id: artifact for artifact in run.artifacts}
    if {ref.version_id for ref in version.artifacts} != set(artifacts):
        raise AnalysisFailed("version_with_other_artifacts")
    for relationship in version.relationships:
        for span in relationship.supporting_spans:
            artifact = artifacts.get(span.artifact_version_id)
            if artifact is None or not artifact.supports(span):
                raise AnalysisFailed("span_not_in_collected_text")


class AnalysisProcess:
    """One child process running ``investigate``. At most one request is in flight."""

    def __init__(self) -> None:
        self._process: BaseProcess | None = None
        self._connection: Connection | None = None
        self._request_ids = itertools.count(1)

    @property
    def process(self) -> BaseProcess | None:
        return self._process

    def _ensure_started(self) -> Connection:
        if self._process is None or not self._process.is_alive() or self._connection is None:
            self.stop()
            parent, child = _SPAWN.Pipe()
            process = _SPAWN.Process(
                target=_serve, args=(child,), name="civiscope-analysis", daemon=True
            )
            process.start()
            child.close()
            self._process, self._connection = process, parent
        return self._connection

    def stop(self) -> None:
        """Terminate the child, kill it if it ignores that, then close the pipe."""
        process, connection = self._process, self._connection
        self._process = self._connection = None
        if process is not None:
            if process.is_alive():
                process.terminate()
                process.join(STOP_GRACE_SECONDS)
            if process.is_alive():
                process.kill()
                process.join(STOP_GRACE_SECONDS)
        # Close after the child is gone, so a thread blocked on the pipe gets EOF and returns.
        if connection is not None:
            connection.close()

    async def investigate(
        self, run: InvestigationRunResult, provider: RetrievalProvider, *, timeout: float
    ) -> MachineInvestigationVersion | None:
        """Analyse ``run`` in the child. Raises AnalysisTimeout or AnalysisFailed, never hangs.

        The provider is pickled to the child, so it must be importable there (module level).
        """
        request_id = next(self._request_ids)
        try:
            message = pickle.dumps((request_id, provider, run.model_dump_json()))
        except Exception as error:
            raise AnalysisFailed(f"provider_not_picklable:{type(error).__name__}") from None
        deadline = time.monotonic() + timeout
        finished = False
        try:
            connection = self._ensure_started()
            # The thread waits at most until the deadline on poll(). The outer timeout only
            # matters if sending itself blocks (a child stuck before reading its pipe).
            async with asyncio.timeout(timeout + STOP_GRACE_SECONDS):
                reply = await asyncio.to_thread(_exchange, connection, message, deadline)
            if reply is None:
                raise AnalysisTimeout
            finished = True
        except TimeoutError:
            raise AnalysisTimeout from None
        except (EOFError, OSError) as error:
            raise AnalysisFailed(f"process_lost:{type(error).__name__}") from None
        finally:
            # Cancelled, timed out or broken: the child may still be working on this request,
            # so its next answer could be mistaken for the next job's. Replace it.
            if not finished:
                self.stop()

        reply_id, status, payload = reply
        if reply_id != request_id:
            self.stop()
            raise AnalysisFailed("reply_for_another_request")
        if status != "ok":
            raise AnalysisFailed(str(payload))
        if payload is None:
            return None
        try:
            version = MachineInvestigationVersion.model_validate_json(payload)
        except ValueError:
            raise AnalysisFailed("invalid_version") from None
        _check_matches_run(version, run)
        return version
