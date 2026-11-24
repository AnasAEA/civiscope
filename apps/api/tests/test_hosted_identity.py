from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from test_citizen_update_loop_integration import demo  # noqa: F401

from civiscope_api.checkpoint_store import connection
from civiscope_api.review.store import ReviewError

pytest.importorskip("firebase_admin", exc_type=ImportError)
from civiscope_api import hosted_identity as hosted  # noqa: E402

PROJECT = "civiscope-test"
ISSUER = f"https://securetoken.google.com/{PROJECT}"


@pytest.fixture
def verifier(monkeypatch):
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    app = object()
    initialize = Mock(return_value=app)
    verify = Mock(
        return_value={
            "iss": ISSUER,
            "aud": PROJECT,
            "sub": "reviewer-account",
            "firebase": {"sign_in_provider": "google.com"},
            "email_verified": True,
        }
    )
    monkeypatch.setattr(hosted, "initialize_app", initialize)
    monkeypatch.setattr(hosted.auth, "verify_id_token", verify)
    identity = hosted.FirebaseIdentity(PROJECT)
    initialize.assert_called_once_with(
        options={"projectId": PROJECT, "httpTimeout": 5},
        name=f"civiscope-hosted-{PROJECT}",
    )
    return identity, verify, app


def test_verification_uses_revocation_and_ignores_custom_roles(verifier):
    identity, verify, app = verifier
    verify.return_value.update(admin=True, uid="another-account", role="operator")
    assert identity.verify("signed-token") == hosted.HostedSubject(ISSUER, "reviewer-account")
    verify.assert_called_once_with("signed-token", app=app, check_revoked=True)


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "https://securetoken.google.com/other"},
        {"aud": "other"},
        {"sub": ""},
        {"sub": 123},
        {"firebase": {"sign_in_provider": "password"}},
        {"firebase": {"sign_in_provider": "google.com", "tenant": "other"}},
        {"email_verified": False},
    ],
)
def test_rejects_claims_outside_hosted_policy(verifier, overrides):
    identity, verify, _ = verifier
    verify.return_value.update(overrides)
    with pytest.raises(ReviewError) as error:
        identity.verify("signed-token")
    assert error.value.status == 401


@pytest.mark.parametrize(
    ("error_class", "status"),
    [
        ("InvalidIdTokenError", 401),
        ("RevokedIdTokenError", 401),
        ("UserDisabledError", 401),
        ("UserNotFoundError", 401),
        ("UnavailableError", 503),
    ],
)
def test_fails_closed_without_provider_details(verifier, error_class, status):
    identity, verify, _ = verifier
    errors = hosted.auth if status == 401 else hosted.exceptions
    verify.side_effect = getattr(errors, error_class)("private provider detail")
    with pytest.raises(ReviewError) as error:
        identity.verify("signed-token")
    assert error.value.status == status
    assert "private" not in error.value.detail


def test_no_emulator_or_oversized_credential(verifier, monkeypatch):
    identity, verify, _ = verifier
    with pytest.raises(ReviewError) as error:
        identity.verify("x" * 8193)
    assert error.value.status == 401
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    with pytest.raises(ValueError, match="cannot use"):
        hosted.FirebaseIdentity(PROJECT)
    with pytest.raises(ReviewError) as error:
        identity.verify("signed-token")
    assert error.value.status == 503
    verify.assert_not_called()


@pytest.mark.integration
def test_hosted_authority_uses_enrollment_and_database_permissions(demo, verifier):  # noqa: F811
    settings, _, bundle = demo
    identity, _, _ = verifier
    subject = identity.verify("signed-token")
    investigation_id = UUID(bundle["investigation_id"])
    reviewer = UUID(bundle["principals"]["reviewer"]["id"])
    contributor = UUID(bundle["principals"]["contributor"]["id"])

    with connection(settings) as conn:
        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, {}, investigation_id)
        assert error.value.status == 403

        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, {subject: contributor}, investigation_id)
        assert error.value.status == 404

        bindings = {subject: reviewer}
        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, bindings, uuid4())
        assert error.value.status == 404

        _, principal, permissions = hosted.authorize_hosted_scope(
            conn, subject, bindings, investigation_id, permission="correction:write"
        )
        assert principal["id"] == reviewer
        assert permissions == {"investigation:read", "correction:write"}

        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(
                conn, subject, bindings, investigation_id, permission="invitation:manage"
            )
        assert error.value.status == 403

        conn.execute("UPDATE principals SET enabled = false WHERE id = %s", (reviewer,))
        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, bindings, investigation_id)
        assert error.value.status == 403
