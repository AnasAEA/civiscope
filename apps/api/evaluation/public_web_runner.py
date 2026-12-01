"""Loopback job runner for the public-web demonstration."""

import argparse
import asyncio
import json
import os
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from civiscope_api.acquisition.external import is_public_external_url

DEMO_SCRIPT = Path(__file__).with_name("public_web_demo.sh")
MAX_OUTPUT = 10_000_000
MAX_REQUEST = 4096
MAX_FINISHED_JOBS = 8
COLLECTION_TIMEOUT = 32
ANALYSIS_TIMEOUT = 12
TERMINAL = frozenset({"complete", "partial", "failed", "cancelled"})


class LiveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["live"]
    url: str


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["replay"]
    replay: str


JobRequest = Annotated[LiveRequest | ReplayRequest, Field(discriminator="mode")]
_REQUEST = TypeAdapter(JobRequest)


@dataclass
class Job:
    id: str
    mode: str
    phase: str = "queued"
    state: str = "running"
    started: float = field(default_factory=monotonic)
    elapsed_seconds: float | None = None
    timings: dict[str, float] = field(default_factory=dict)
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    result: bytes | None = None
    error: str | None = None

    def summary(self) -> dict:
        progress = {"queued": 0, "collecting": 25, "analyzing": 75, "finished": 100}
        return {
            "id": self.id,
            "mode": self.mode,
            "state": self.state,
            "phase": self.phase,
            "progress": progress[self.phase],
            "elapsed_seconds": (
                self.elapsed_seconds
                if self.elapsed_seconds is not None
                else round(monotonic() - self.started, 3)
            ),
            "timings": self.timings,
            "has_result": self.result is not None,
            "error": self.error,
        }


class JobFailure(Exception):
    pass


class JobCancelled(Exception):
    pass


class Runner:
    def __init__(self, replays: dict[str, bytes], slots: int, docker_context: str) -> None:
        self.replays = replays
        self.slots = slots
        self.docker_context = docker_context
        self.jobs: dict[str, Job] = {}

    def start(self, requested: JobRequest) -> Job:
        if sum(job.state not in TERMINAL for job in self.jobs.values()) >= self.slots:
            raise HTTPException(429, "capacity")
        if isinstance(requested, LiveRequest):
            if not is_public_external_url(requested.url):
                raise HTTPException(422, "invalid_public_url")
        elif requested.replay not in self.replays:
            raise HTTPException(404, "unknown_replay")
        job = Job(uuid4().hex, requested.mode)
        self.jobs[job.id] = job
        job.task = asyncio.create_task(self.run(job, requested))
        return job

    async def command(
        self, job: Job, stage: str, *args: str, input_data: bytes = b"", timeout: int
    ) -> bytes:
        if job.cancel.is_set():
            raise JobCancelled
        job.phase = stage
        started = monotonic()
        env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(Path.home()),
            "DOCKER_CONTEXT": self.docker_context,
            "CIVISCOPE_DEMO_CONTAINER": f"civiscope-demo-{job.id}-{stage}",
        }
        with TemporaryFile() as child_input, TemporaryFile() as output:
            child_input.write(input_data)
            child_input.seek(0)
            try:
                process = await asyncio.create_subprocess_exec(
                    "sh",
                    str(DEMO_SCRIPT),
                    *args,
                    env=env,
                    stdin=child_input,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as error:
                raise JobFailure(f"{stage}_failed") from error
            wait = asyncio.create_task(process.wait())
            stop = asyncio.create_task(job.cancel.wait())
            try:
                done, _ = await asyncio.wait(
                    (wait, stop), timeout=timeout, return_when=asyncio.FIRST_COMPLETED
                )
                if job.cancel.is_set():
                    raise JobCancelled
                if not done:
                    raise JobFailure(f"{stage}_timeout")
                if process.returncode != 0:
                    raise JobFailure(f"{stage}_failed")
                output.seek(0)
                data = output.read(MAX_OUTPUT + 1)
                if not data or len(data) > MAX_OUTPUT:
                    raise JobFailure(f"{stage}_invalid_output")
                return data
            finally:
                stop.cancel()
                if not wait.done():
                    with suppress(ProcessLookupError):
                        process.terminate()
                    try:
                        await asyncio.wait_for(asyncio.shield(wait), timeout=5)
                    except TimeoutError:
                        with suppress(ProcessLookupError):
                            process.kill()
                        await wait
                        await self.remove_job_resources(env)
                job.timings[stage] = round(monotonic() - started, 3)

    @staticmethod
    async def remove_job_resources(env: dict[str, str]) -> None:
        name = env["CIVISCOPE_DEMO_CONTAINER"]
        for args in (("rm", "-f", name), ("network", "rm", name)):
            cleanup = await asyncio.create_subprocess_exec(
                "docker", *args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            try:
                await asyncio.wait_for(cleanup.wait(), timeout=3)
            except TimeoutError:
                cleanup.kill()
                await cleanup.wait()

    async def run(self, job: Job, requested: JobRequest) -> None:
        try:
            if isinstance(requested, LiveRequest):
                raw = await self.command(
                    job, "collecting", "collect", requested.url, timeout=COLLECTION_TIMEOUT
                )
            else:
                raw = self.replays[requested.replay]
            result = await self.command(
                job, "analyzing", "analyze", input_data=raw, timeout=ANALYSIS_TIMEOUT
            )
            bundle = json.loads(result)
            run = bundle["run_result"]
            if bundle["format"] != 1 or run["status"] not in {
                "complete",
                "partial",
                "failed",
                "blocked",
            }:
                raise JobFailure("analyzing_invalid_output")
            job.result = result
            if bundle["machine_version"] is None:
                job.state, job.error = "failed", "seed_unavailable"
            else:
                job.state = "complete" if run["status"] == "complete" else "partial"
        except JobCancelled:
            job.state = "cancelled"
        except JobFailure as error:
            job.state, job.error = "failed", str(error)
        except (ValueError, KeyError, TypeError, OSError):
            job.state, job.error = "failed", "invalid_bundle"
        finally:
            job.phase = "finished"
            job.elapsed_seconds = round(monotonic() - job.started, 3)
            finished = [key for key, item in self.jobs.items() if item.state in TERMINAL]
            for key in finished[:-MAX_FINISHED_JOBS]:
                self.jobs.pop(key)

    def get(self, job_id: str) -> Job:
        if job_id not in self.jobs:
            raise HTTPException(404, "unknown_job")
        return self.jobs[job_id]


def create_app(runner: Runner, reader_origin: str) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        active = [job for job in runner.jobs.values() if job.state not in TERMINAL]
        for job in active:
            job.cancel.set()
        await asyncio.gather(*(job.task for job in active if job.task is not None))

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[reader_origin],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        if request.headers.get("origin") not in (None, reader_origin):
            return JSONResponse({"detail": "origin_not_allowed"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/v1/demo/replays")
    async def replays():
        return {"replays": sorted(runner.replays)}

    @app.post("/v1/demo/jobs", status_code=202)
    async def start(request: Request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "expected_json")
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > MAX_REQUEST:
                raise HTTPException(413, "request_too_large")
            body.extend(part)
        try:
            requested = _REQUEST.validate_json(body)
        except ValidationError as error:
            raise HTTPException(422, "invalid_request") from error
        return runner.start(requested).summary()

    @app.get("/v1/demo/jobs/{job_id}")
    async def status(job_id: str):
        return runner.get(job_id).summary()

    @app.delete("/v1/demo/jobs/{job_id}", status_code=202)
    async def cancel(job_id: str):
        job = runner.get(job_id)
        if job.state not in TERMINAL:
            job.cancel.set()
            job.state = "cancelling"
        return job.summary()

    @app.get("/v1/demo/jobs/{job_id}/result")
    async def result(job_id: str):
        job = runner.get(job_id)
        if job.result is None:
            raise HTTPException(409, job.error or job.state)
        return Response(job.result, media_type="application/json")

    return app


def load_replays(options: list[str]) -> dict[str, bytes]:
    result = {}
    for option in options:
        name, sep, path = option.partition("=")
        if not sep or not name.isascii() or not name.isalnum() or len(name) > 24 or name in result:
            raise ValueError("use a unique alphanumeric replay name followed by =FILE")
        with open(path, "rb") as file:
            data = file.read(MAX_OUTPUT + 1)
        if len(data) > MAX_OUTPUT:
            raise ValueError("replay exceeds the input limit")
        document = json.loads(data)
        if not isinstance(document, dict):
            raise ValueError("the replay file must contain a format-1 run or analysis bundle")
        raw = json.dumps(document.get("run_result", document)).encode()
        if len(raw) > 8_000_000:
            raise ValueError("the replay run exceeds the analyzer input limit")
        result[name] = raw
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--slots", type=int, choices=(1, 2), default=1)
    parser.add_argument("--reader-origin", default="http://127.0.0.1:3018")
    parser.add_argument("--replay", action="append", default=[], metavar="NAME=FILE")
    args = parser.parse_args()
    origin = urlsplit(args.reader_origin)
    if (
        origin.scheme != "http"
        or origin.hostname not in ("127.0.0.1", "localhost")
        or (args.reader_origin != f"http://{origin.hostname}:{origin.port}" or origin.port is None)
    ):
        parser.error("reader origin must be an exact loopback HTTP origin with a port")
    try:
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(Path.home())}
        context = subprocess.check_output(["docker", "context", "show"], env=env, text=True).strip()
        details = subprocess.check_output(["docker", "context", "inspect", context], env=env)
        if not json.loads(details)[0]["Endpoints"]["docker"]["Host"].startswith("unix://"):
            raise ValueError("the demo runner requires a local Docker socket")
        replays = load_replays(args.replay)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    uvicorn.run(
        create_app(Runner(replays, args.slots, context), args.reader_origin),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
    )


if __name__ == "__main__":
    main()
