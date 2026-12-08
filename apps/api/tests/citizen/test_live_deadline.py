"""The live cutoff at the job lease, on the database: a live worker only takes a lease that ends
by HOSTED_LIVE_UNTIL, whatever happened since its own checks (a warm-up can take minutes), and it
never collects past the lease it holds. Collection is the offline one of test_live_transition.py:
nothing touches the network."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest
from citizen_platform import register
from fastapi.testclient import TestClient
from test_live_transition import create, jobs_of, offline
from test_open_live_profile import LIVE, approved_govuk  # noqa: F401 (fixture)
from worker_support import as_worker

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition.govuk import GOVUK_PILOT_SEED
from civiscope_api.checkpoint_store import LIVE_LEASE_SECONDS, connection
from civiscope_api.contracts import AcquisitionRequest
from civiscope_api.hosted import sources as hosted_sources
from civiscope_api.hosted.sources import GOVUK_NEWS
from civiscope_api.main import create_app

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("approved_govuk")]


@pytest.fixture
def queued(open_platform, firebase, monkeypatch):
    """One live investigation with its collection job queued, and the offline collector."""
    register(open_platform.settings, "alice")
    live = open_platform.settings.model_copy(update=LIVE)
    reached = offline(monkeypatch)
    started = create(
        TestClient(create_app(live)), "alice", GOVUK_NEWS.name, GOVUK_PILOT_SEED, "deadline"
    )
    assert started.status_code == 202, started.text
    case_id = started.json()["investigation_id"]
    # Its collection, and the reassembly that waits for it.
    assert sorted((job["kind"], job["status"]) for job in jobs_of(live, case_id)) == [
        ("contribution", "queued"),
        ("reassemble", "queued"),
    ]
    return live, case_id, reached


def ending_in(live, seconds: float):
    """The live worker's settings with its cutoff that many seconds from now."""
    until = datetime.now(UTC) + timedelta(seconds=seconds)
    return as_worker(live.model_copy(update={"hosted_live_until": until}))


def untouched(live, case_id, reached) -> bool:
    jobs = jobs_of(live, case_id)
    return (
        all((job["status"], job["attempts"]) == ("queued", 0) for job in jobs)
        and not reached["collect"]
    )


async def instant_warm_up(*_args, **_kwargs):
    return 0.0, "ready"


def test_a_lease_that_would_end_after_the_cutoff_is_never_taken(queued, monkeypatch):
    live, case_id, reached = queued
    monkeypatch.setattr(worker, "_prepare_analysis", instant_warm_up)
    # Still before the cutoff, so the worker's own checks pass, but a 40 s lease wouldn't fit.
    assert asyncio.run(worker.run_once(ending_in(live, LIVE_LEASE_SECONDS - 10))) is False
    assert untouched(live, case_id, reached)


def test_a_warm_up_that_crosses_the_cutoff_claims_nothing(queued, monkeypatch):
    """The worker passes its checks, then warms up past the cutoff. It stops at the check after
    the warm-up, and when that check is skipped the claim still refuses on its own."""
    live, case_id, reached = queued

    async def slow_warm_up(*_args, **_kwargs):
        await asyncio.sleep(2)
        return 2.0, "ready"

    monkeypatch.setattr(worker, "_prepare_analysis", slow_warm_up)
    with pytest.raises(ValueError, match="live collection ended"):
        asyncio.run(worker.run_once(ending_in(live, 1.5)))
    assert untouched(live, case_id, reached)

    real_check, calls = worker.require_checkpoint, []

    def checked_before_the_warm_up_only(worker_settings):
        calls.append(True)
        if len(calls) == 1:
            real_check(worker_settings)

    monkeypatch.setattr(worker, "require_checkpoint", checked_before_the_warm_up_only)
    assert asyncio.run(worker.run_once(ending_in(live, 1.5))) is False
    assert len(calls) == 2
    assert untouched(live, case_id, reached)


def test_a_lease_taken_before_the_cutoff_ends_by_it(queued):
    live, case_id, _reached = queued
    settings = ending_in(live, LIVE_LEASE_SECONDS + 20)
    job = checkpoint_store.claim(settings)
    assert job is not None and str(job["investigation_id"]) == case_id
    assert job["lease_until"] <= settings.hosted_live_until


def test_an_expired_lease_isnt_taken_again_past_the_cutoff(queued):
    live, case_id, _reached = queued
    job = checkpoint_store.claim(ending_in(live, LIVE_LEASE_SECONDS + 20))
    assert job is not None
    with connection(live) as conn:
        conn.execute(
            "UPDATE investigation_jobs SET lease_until = clock_timestamp() - interval '1 second' "
            "WHERE id = %s",
            (job["id"],),
        )
    assert checkpoint_store.claim(ending_in(live, LIVE_LEASE_SECONDS - 10)) is None
    assert sorted(
        (row["kind"], row["status"], row["attempts"]) for row in jobs_of(live, case_id)
    ) == [
        ("contribution", "running", 1),
        ("reassemble", "queued", 0),
    ]
    # The same worker with room for a whole lease takes it again.
    assert checkpoint_store.claim(ending_in(live, LIVE_LEASE_SECONDS + 20)) is not None


def test_collection_never_runs_past_the_lease(queued, monkeypatch):
    """A worker held up between its claim and the collection gets the lease's time left, or
    none: nothing is fetched after the lease, so after the cutoff."""
    live, case_id, reached = queued
    settings = ending_in(live, LIVE_LEASE_SECONDS + 20)
    job = checkpoint_store.claim(settings)
    request = AcquisitionRequest.model_validate(job["request"])
    over = {**job, "lease_until": datetime.now(UTC) + timedelta(seconds=3)}
    with pytest.raises(TimeoutError, match="no lease time left"):
        asyncio.run(worker._collect_job(request, settings, over))
    assert reached["collect"] == []

    slow = []

    async def slow_collect(request, *, sources, boundary):
        slow.append(True)
        await asyncio.sleep(10)
        raise AssertionError("collected past the lease")

    monkeypatch.setattr(hosted_sources, "collect", slow_collect)
    short = {**job, "lease_until": datetime.now(UTC) + timedelta(seconds=6.5)}
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        asyncio.run(worker._collect_job(request, settings, short))
    assert slow == [True]
    assert time.monotonic() - started < 3
