"""The live worker's own start checks: no receipt key, and a cutoff it stops at. They run at
startup and before every claim, so they hold after a reboot, whatever the host's timers did."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from approval_support import approved
from test_open_live_profile import settings

from civiscope_api import worker
from civiscope_api.hosted import sources
from civiscope_api.hosted.config import check_mode, live_worker_problems
from civiscope_api.hosted.sources import CITIZEN_FIXTURE, GOVUK_NEWS

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def approved_govuk(monkeypatch):
    monkeypatch.setitem(sources.PROFILES, GOVUK_NEWS.name, approved(GOVUK_NEWS))


def live_worker(**overrides):
    return settings(receipt_signing_key=None, **overrides)


def test_a_live_worker_runs_without_any_receipt_key():
    check_mode(live_worker(), role="worker")


@pytest.mark.parametrize("profile", ["live", "fixture"])
def test_no_worker_starts_with_the_api_receipt_key(profile):
    """The API's key stays with the API: a hosted worker that holds one doesn't start, live or
    on the fixture."""
    fixture = {
        "hosted_source_profiles": (CITIZEN_FIXTURE.name,),
        "hosted_fixture_collection": True,
        "hosted_release_stage": "rehearsal",
        "hosted_live_until": None,
    }
    worker_settings = settings(**(fixture if profile == "fixture" else {}))
    with pytest.raises(ValueError, match="never signs or reads receipts"):
        check_mode(worker_settings, role="worker")
    check_mode(worker_settings.model_copy(update={"receipt_signing_key": None}), role="worker")


def test_the_api_still_needs_its_key():
    with pytest.raises(ValueError, match="RECEIPT_SIGNING_KEY is required"):
        check_mode(live_worker(), role="api")
    check_mode(settings(), role="api")


@pytest.mark.parametrize(
    ("until", "problem"),
    [
        (None, "needs HOSTED_LIVE_UNTIL"),
        (datetime(2026, 12, 4, 12, 0), "needs a time zone"),
        (NOW, "live collection ended at 2026-12-03T12:00:00+00:00"),
        (NOW - timedelta(seconds=1), "live collection ended"),
        (NOW + timedelta(days=7, seconds=1), "more than 7 days away"),
    ],
)
def test_the_live_cutoff_is_required_and_final(until, problem):
    found = live_worker_problems(live_worker(hosted_live_until=until), now=NOW)
    assert any(problem in item for item in found), found


def test_the_cutoff_ends_the_worker_at_its_next_claim(monkeypatch):
    """Past the cutoff, run_once refuses before claiming, so the process exits and systemd's
    restarts refuse too: the worker stays down until worker.env changes."""
    ended = live_worker(hosted_live_until=datetime.now(UTC) - timedelta(seconds=1))

    def no_claim(_settings):
        raise AssertionError("claimed a job after the cutoff")

    monkeypatch.setattr(worker.checkpoint_store, "claim", no_claim)
    with pytest.raises(ValueError, match="live collection ended"):
        asyncio.run(worker.run_once(ended))


def test_fixture_workers_are_not_affected():
    rehearsal = {
        "hosted_source_profiles": (CITIZEN_FIXTURE.name,),
        "hosted_fixture_collection": True,
        "hosted_release_stage": "rehearsal",
        "hosted_live_until": None,
    }
    assert live_worker_problems(settings(**rehearsal), now=NOW) == []
    assert live_worker_problems(live_worker(**rehearsal), now=NOW) == []
