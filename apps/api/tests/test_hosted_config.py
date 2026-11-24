"""Hosted startup refusals and release gates. No database or provider needed."""

import pytest
from pydantic import ValidationError

from civiscope_api.hosted.config import check_mode, release_gaps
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
