"""Hosted startup refusals and release gates. No database or provider needed."""

import pytest
from pydantic import ValidationError
from worker_support import as_worker

from civiscope_api import worker
from civiscope_api.hosted.config import check_mode, release_gaps
from civiscope_api.hosted.sources import collection_kind, enabled_profiles
from civiscope_api.main import create_app
from civiscope_api.settings import Settings

PROJECT = "civiscope-test"
AUDIENCE = "https://api.civiscope.test"
# The reader's service account, by its immutable numeric unique ID (#75).
WORKLOAD_SUBJECT = "100000000000000000001"


def hosted_settings(**overrides) -> Settings:
    values = {
        "database_url": "postgresql://civiscope@127.0.0.1:5432/civiscope",
        "checkpoint_environment": "hosted",
        "receipt_signing_key": "synthetic-hosted-key-not-a-secret-000",
        "hosted_api_enabled": True,
        "hosted_access_mode": "read_write",
        "hosted_identity_project_id": PROJECT,
        "hosted_workload_audience": AUDIENCE,
        "hosted_workload_subject": WORKLOAD_SUBJECT,
        "hosted_source_profiles": ("govuk-news",),
    }
    return Settings(_env_file=None, **{**values, **overrides})


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"checkpoint_environment": "development"}, "CHECKPOINT_ENVIRONMENT must be hosted"),
        ({"checkpoint_enabled": True}, "CHECKPOINT_ENABLED must be false"),
        ({"development_identity_enabled": True}, "development identity can never run"),
        ({"live_pilot_enabled": True}, "the live pilot can never run"),
        ({"receipt_signing_key": None}, "RECEIPT_SIGNING_KEY is required"),
        ({"hosted_identity_project_id": None}, "HOSTED_IDENTITY_PROJECT_ID is required"),
        ({"hosted_workload_audience": None}, "HOSTED_WORKLOAD_AUDIENCE and HOSTED_WORKLOAD"),
        ({"hosted_workload_subject": None}, "HOSTED_WORKLOAD_AUDIENCE and HOSTED_WORKLOAD"),
        ({"hosted_source_profiles": ()}, "must enable at least one profile"),
        ({"hosted_source_profiles": ("everything",)}, "unknown source profiles: everything"),
    ],
)
def test_hosted_mode_refuses_unsafe_settings(overrides, problem):
    with pytest.raises(ValueError, match="Hosted mode refused") as error:
        check_mode(hosted_settings(**overrides))
    assert problem in str(error.value)
    # The API refuses to start with the same message, before building any route.
    with pytest.raises(ValueError, match=problem):
        create_app(hosted_settings(**overrides))


def test_rehearsal_starts_without_release_decisions():
    check_mode(hosted_settings())


FIXTURE = {"hosted_source_profiles": ("rehearsal-fixture",), "hosted_fixture_collection": True}


def test_fixture_collection_needs_both_switches():
    assert Settings.model_fields["hosted_fixture_collection"].default is False
    assert hosted_settings().hosted_fixture_collection is False
    check_mode(hosted_settings(**FIXTURE))
    assert list(enabled_profiles(hosted_settings(**FIXTURE))) == ["rehearsal-fixture"]
    assert collection_kind(hosted_settings(**FIXTURE)) == "fixture"
    assert collection_kind(hosted_settings()) == "live"
    # Even where startup would refuse, one switch alone never turns the profile on.
    named_only = hosted_settings(hosted_source_profiles=("rehearsal-fixture",))
    assert enabled_profiles(named_only) == {}
    assert collection_kind(named_only) == "none"


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"hosted_fixture_collection": False}, "also needs HOSTED_FIXTURE_COLLECTION=true"),
        ({"hosted_source_profiles": ("govuk-news",)}, "needs rehearsal-fixture in the profiles"),
        (
            {"hosted_source_profiles": ("rehearsal-fixture", "govuk-news")},
            "fixture and live source profiles never run in the same deployment",
        ),
        ({"hosted_release_stage": "release"}, "fixture collection only runs in the rehearsal"),
        ({"hosted_access_mode": "read_only"}, "fixture collection runs in read_write mode only"),
        ({"hosted_access_mode": "closed"}, "fixture collection runs in read_write mode only"),
    ],
)
def test_fixture_collection_refuses_every_other_combination(overrides, problem):
    settings = hosted_settings(**{**FIXTURE, **overrides})
    with pytest.raises(ValueError, match="Hosted mode refused") as error:
        check_mode(settings)
    assert problem in str(error.value)
    # The API and the worker refuse to start the same way.
    with pytest.raises(ValueError, match=problem):
        create_app(settings)
    with pytest.raises(ValueError, match=problem):
        worker.require_checkpoint(settings)


def test_hosted_mode_is_closed_unless_set():
    settings = Settings(
        _env_file=None,
        database_url="postgresql://civiscope@127.0.0.1:5432/civiscope",
        checkpoint_environment="hosted",
        hosted_api_enabled=True,
        hosted_identity_project_id=PROJECT,
        hosted_workload_audience=AUDIENCE,
        hosted_workload_subject=WORKLOAD_SUBJECT,
    )
    assert settings.hosted_access_mode == "closed"
    check_mode(settings)


@pytest.mark.parametrize("mode", ["closed", "read_only"])
def test_modes_without_writes_start_with_no_source_or_signing_key(mode):
    """Nothing collects, so no approved profile is needed, and no receipt is ever signed."""
    check_mode(
        hosted_settings(
            hosted_access_mode=mode, hosted_source_profiles=(), receipt_signing_key=None
        )
    )
    with pytest.raises(ValueError, match=f"must be empty in {mode} mode"):
        check_mode(hosted_settings(hosted_access_mode=mode))
    # Everything else is checked the same way as in read_write mode.
    for overrides, problem in (
        ({"checkpoint_enabled": True}, "CHECKPOINT_ENABLED must be false"),
        ({"development_identity_enabled": True}, "development identity can never run"),
        ({"hosted_workload_subject": None}, "HOSTED_WORKLOAD_AUDIENCE and HOSTED_WORKLOAD"),
        ({"hosted_identity_project_id": None}, "HOSTED_IDENTITY_PROJECT_ID is required"),
    ):
        with pytest.raises(ValueError, match=problem):
            check_mode(
                hosted_settings(hosted_access_mode=mode, hosted_source_profiles=(), **overrides)
            )


def test_read_write_still_needs_a_source_profile_and_a_signing_key():
    with pytest.raises(ValueError, match="must enable at least one profile") as error:
        check_mode(hosted_settings(hosted_source_profiles=(), receipt_signing_key=None))
    assert "RECEIPT_SIGNING_KEY is required" in str(error.value)


@pytest.mark.parametrize("mode", ["closed", "read_only"])
def test_release_stage_runs_in_read_write_only(mode):
    """A read-only release would show data whose source approvals the code can't see."""
    with pytest.raises(ValueError, match=f"runs in read_write mode only, not {mode}") as error:
        check_mode(
            hosted_settings(
                hosted_access_mode=mode,
                hosted_source_profiles=(),
                hosted_release_stage="release",
                hosted_retention_policy="retention-review-2026-11",
                hosted_egress_policy="vm-egress-allowlist-govuk",
            )
        )
    # The release gates still apply on top.
    with pytest.raises(ValueError, match="HOSTED_RETENTION_POLICY") as error:
        check_mode(
            hosted_settings(
                hosted_access_mode=mode, hosted_source_profiles=(), hosted_release_stage="release"
            )
        )
    assert "HOSTED_EGRESS_POLICY" in str(error.value)


@pytest.mark.parametrize("mode", ["closed", "read_only"])
def test_hosted_worker_refuses_modes_without_writes(mode):
    settings = hosted_settings(hosted_access_mode=mode, hosted_source_profiles=())
    with pytest.raises(ValueError, match=f"only runs in read_write mode, not {mode}"):
        worker.require_checkpoint(as_worker(settings))


def test_unknown_access_mode_is_refused():
    with pytest.raises(ValidationError, match="hosted_access_mode"):
        hosted_settings(hosted_access_mode="writes_disabled")


def test_release_stage_names_each_missing_gate():
    settings = hosted_settings(hosted_release_stage="release")
    gaps = release_gaps(settings)
    assert gaps == [
        "source profile govuk-news has no recorded approval",
        "HOSTED_RETENTION_POLICY must name the approved retention decision",
        "HOSTED_EGRESS_POLICY must name the network-level egress rule in place",
    ]
    with pytest.raises(ValueError, match="no recorded approval"):
        check_mode(settings)
    # Recording retention and egress is not enough while the profile itself is unapproved.
    with pytest.raises(ValueError, match="no recorded approval"):
        check_mode(
            hosted_settings(
                hosted_release_stage="release",
                hosted_retention_policy="retention-review-2026-11",
                hosted_egress_policy="vm-egress-allowlist-govuk",
            )
        )


@pytest.mark.parametrize(
    "subject",
    [
        # An address can be reassigned to a new account; the numeric ID cannot.
        "civiscope-reader" + "@" + PROJECT + ".iam.gserviceaccount.com",
        "projects/-/serviceAccounts/100000000000000000001",
        "1000 00000",
        "",
    ],
)
def test_workload_subject_must_be_the_numeric_unique_id(subject):
    with pytest.raises(ValidationError, match="hosted_workload_subject"):
        hosted_settings(hosted_workload_subject=subject)
