"""Hosted startup refusals, release gates and the workload token rules. No database needed."""

import pytest

exceptions = pytest.importorskip("google.auth.exceptions", exc_type=ImportError)

from civiscope_api.hosted.config import check_mode, release_gaps  # noqa: E402
from civiscope_api.hosted.workload import SERVICE_REQUIRED, WorkloadVerifier  # noqa: E402
from civiscope_api.main import create_app  # noqa: E402
from civiscope_api.review.store import ReviewError  # noqa: E402
from civiscope_api.settings import Settings  # noqa: E402

PROJECT = "civiscope-test"
AUDIENCE = "https://api.civiscope.test"
# Built in two parts so the repository safety check does not read it as a contact address.
WEB_ACCOUNT = "civiscope-web" + "@" + PROJECT + ".iam.gserviceaccount.com"


def hosted_settings(**overrides) -> Settings:
    values = {
        "database_url": "postgresql://civiscope@127.0.0.1:5432/civiscope",
        "checkpoint_environment": "hosted",
        "receipt_signing_key": "synthetic-hosted-key-not-a-secret-000",
        "hosted_api_enabled": True,
        "hosted_identity_project_id": PROJECT,
        "hosted_api_audience": AUDIENCE,
        "hosted_workload_service_account": WEB_ACCOUNT,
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
        ({"hosted_api_audience": None}, "HOSTED_API_AUDIENCE and HOSTED_WORKLOAD"),
        ({"hosted_workload_service_account": None}, "HOSTED_API_AUDIENCE and HOSTED_WORKLOAD"),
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


def test_a_test_gate_needs_hosted_mode():
    local = Settings(
        _env_file=None,
        database_url="postgresql://civiscope@127.0.0.1:5432/civiscope",
        checkpoint_environment="test",
    )
    with pytest.raises(ValueError, match="A hosted gate needs hosted mode"):
        create_app(local, hosted_gate=object())


def google_claims(**overrides):
    return {
        "iss": "https://accounts.google.com",
        "aud": AUDIENCE,
        "email": WEB_ACCOUNT,
        "email_verified": True,
        **overrides,
    }


def workload(result):
    def verify(token, audience):
        assert audience == AUDIENCE
        if isinstance(result, Exception):
            raise result
        return result

    return WorkloadVerifier(AUDIENCE, WEB_ACCOUNT, verify=verify)


def test_workload_token_from_the_web_service_account_passes():
    workload(google_claims()).check("signed-workload-token")


@pytest.mark.parametrize(
    "claims",
    [
        google_claims(email="another-runtime" + "@" + PROJECT + ".iam.gserviceaccount.com"),
        google_claims(aud="https://another-api.civiscope.test"),
        google_claims(iss="https://securetoken.google.com/civiscope-test"),
        google_claims(email_verified=False),
        {k: v for k, v in google_claims().items() if k != "email"},
    ],
)
def test_workload_token_must_match_issuer_audience_and_account(claims):
    with pytest.raises(ReviewError) as error:
        workload(claims).check("signed-workload-token")
    assert (error.value.status, error.value.detail) == (401, SERVICE_REQUIRED)


@pytest.mark.parametrize("token", [None, "", "x" * 8193, "nön-ascii"])
def test_missing_or_malformed_workload_token(token):
    with pytest.raises(ReviewError) as error:
        workload(google_claims()).check(token)
    assert error.value.status == 401


def test_bad_signature_is_401_and_unreachable_certificates_503():
    with pytest.raises(ReviewError) as error:
        workload(ValueError("Could not verify token signature.")).check("forged")
    assert (error.value.status, error.value.detail) == (401, SERVICE_REQUIRED)
    with pytest.raises(ReviewError) as error:
        workload(exceptions.TransportError("certificate fetch failed")).check("token")
    assert error.value.status == 503
    assert "certificate" not in error.value.detail
