import json
import time
from types import SimpleNamespace
from unittest.mock import ANY, Mock
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from test_citizen_update_loop_integration import demo  # noqa: F401

from civiscope_api.checkpoint_store import connection
from civiscope_api.review.store import ReviewError

pytest.importorskip("firebase_admin", exc_type=ImportError)
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: E402
from google.auth import crypt, jwt  # noqa: E402

from civiscope_api import hosted_identity as hosted  # noqa: E402

PROJECT = "civiscope-test"
ISSUER = f"https://securetoken.google.com/{PROJECT}"
TOKEN = "header.claims.signature"
AUTH_TIME = 1_700_000_000
AUDIENCE = "https://stage-api.internal.example"
WORKLOAD = "100000000000000000001"


@pytest.fixture
def verifier(monkeypatch):
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    for name in hosted.METADATA_OVERRIDES:
        monkeypatch.delenv(name, raising=False)
    hosted._firebase_app.cache_clear()
    app = object()
    initialize = Mock(return_value=app)
    verify = Mock(
        return_value={
            "iss": ISSUER,
            "aud": PROJECT,
            "sub": "reviewer-account",
            "firebase": {"sign_in_provider": "google.com"},
            "email_verified": True,
            "auth_time": AUTH_TIME,
        }
    )
    monkeypatch.setattr(hosted, "initialize_app", initialize)
    monkeypatch.setattr(hosted.auth, "verify_id_token", verify)
    identity = hosted.FirebaseIdentity(PROJECT)
    initialize.assert_called_once_with(
        credential=ANY,
        options={"projectId": PROJECT, "httpTimeout": 5},
        name=f"civiscope-hosted-{PROJECT}",
    )
    credential = initialize.call_args.kwargs["credential"]
    assert isinstance(credential, hosted.FirebaseLookupCredentials)
    yield identity, verify, app
    hosted._firebase_app.cache_clear()


def test_verification_uses_revocation_and_ignores_custom_roles(verifier):
    identity, verify, app = verifier
    verify.return_value.update(admin=True, uid="another-account", role="operator")
    assert identity.verify(TOKEN) == hosted.HostedSubject(ISSUER, "reviewer-account", AUTH_TIME)
    verify.assert_called_once_with(TOKEN, app=app, check_revoked=True, clock_skew_seconds=30)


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
        {"auth_time": None},
        {"auth_time": True},
        {"auth_time": 4_000_000_000},
    ],
)
def test_rejects_claims_outside_hosted_policy(verifier, overrides):
    identity, verify, _ = verifier
    verify.return_value.update(overrides)
    with pytest.raises(ReviewError) as error:
        identity.verify(TOKEN)
    assert error.value.status == 401


@pytest.mark.parametrize(
    ("error_class", "status"),
    [
        ("InvalidIdTokenError", 401),
        ("RevokedIdTokenError", 401),
        ("UserDisabledError", 403),
        ("UserNotFoundError", 403),
        ("UnavailableError", 503),
    ],
)
def test_fails_closed_without_provider_details(verifier, error_class, status):
    identity, verify, _ = verifier
    errors = hosted.exceptions if status == 503 else hosted.auth
    verify.side_effect = getattr(errors, error_class)("private provider detail")
    with pytest.raises(ReviewError) as error:
        identity.verify(TOKEN)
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
        identity.verify(TOKEN)
    assert error.value.status == 503
    verify.assert_not_called()


def test_reuses_project_app_and_refuses_key_files(verifier, monkeypatch):
    identity, _, app = verifier
    assert identity._app is app and hosted.FirebaseIdentity(PROJECT)._app is app
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/example/service-account.json")
    with pytest.raises(ValueError, match="projected lookup credential"):
        hosted.FirebaseIdentity(PROJECT)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS")
    monkeypatch.setenv("GCE_METADATA_HOST", "metadata.example")
    with pytest.raises(ValueError, match="platform metadata endpoint"):
        hosted.FirebaseIdentity(PROJECT)


def test_hosted_request_requires_verified_workload_and_participant(verifier, monkeypatch):
    _, firebase, _ = verifier
    verify_workload = Mock(return_value={"aud": AUDIENCE, "sub": WORKLOAD})
    monkeypatch.setattr(hosted, "verify_oauth2_token", verify_workload)
    identity = hosted.HostedIdentity(PROJECT, workload_audience=AUDIENCE, workload_subject=WORKLOAD)
    headers = {"authorization": f"Bearer {TOKEN}"}
    with pytest.raises(ReviewError) as error:
        identity.authenticate(headers)
    assert error.value.status == 403
    verify_workload.assert_not_called()
    firebase.assert_not_called()

    headers[hosted.WORKLOAD_HEADER] = f"Bearer {TOKEN}"
    assert identity.authenticate(headers).auth_time == AUTH_TIME
    verify_workload.assert_called_once_with(TOKEN, ANY, audience=AUDIENCE)
    assert verify_workload.call_args.args[1].keywords["timeout"] == hosted.PROVIDER_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("claims", "failure", "status"),
    [
        ({"sub": "100000000000000000002", "aud": AUDIENCE}, None, 403),
        ({"sub": WORKLOAD, "aud": "https://other.internal.example"}, None, 403),
        (None, hosted.GoogleAuthError("private issuer detail"), 403),
        (None, hosted.TransportError("private connectivity detail"), 503),
    ],
)
def test_workload_failures_do_not_check_firebase(verifier, claims, failure, status, monkeypatch):
    _, firebase, _ = verifier
    monkeypatch.setattr(
        hosted, "verify_oauth2_token", Mock(return_value=claims, side_effect=failure)
    )
    identity = hosted.HostedIdentity(PROJECT, workload_audience=AUDIENCE, workload_subject=WORKLOAD)
    with pytest.raises(ReviewError) as error:
        identity.authenticate({hosted.WORKLOAD_HEADER: f"Bearer {TOKEN}"})
    assert error.value.status == status
    assert "private" not in error.value.detail
    firebase.assert_not_called()


def test_workload_verifies_the_signed_google_claims(verifier, monkeypatch):
    _, firebase, _ = verifier
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signer = crypt.RSASigner(key, key_id="test-key")
    public_key = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    response = SimpleNamespace(
        status=200, data=json.dumps({"test-key": public_key.decode()}).encode()
    )
    monkeypatch.setattr(hosted, "Request", Mock(return_value=Mock(return_value=response)))
    identity = hosted.HostedIdentity(PROJECT, workload_audience=AUDIENCE, workload_subject=WORKLOAD)
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "sub": WORKLOAD,
        "aud": AUDIENCE,
        "iat": now - 1,
        "exp": now + 60,
    }

    def authenticate(signed_token):
        return identity.authenticate(
            {hosted.WORKLOAD_HEADER: f"Bearer {signed_token}", "authorization": f"Bearer {TOKEN}"}
        )

    signed = jwt.encode(signer, claims).decode()
    assert authenticate(signed).auth_time == AUTH_TIME
    firebase.reset_mock()

    header, payload, signature = signed.split(".")
    tampered = f"{header}.{payload}.{('b' if signature[0] == 'a' else 'a') + signature[1:]}"
    wrong_issuer = jwt.encode(signer, {**claims, "iss": "https://other.example"}).decode()
    for invalid in (tampered, wrong_issuer):
        with pytest.raises(ReviewError) as error:
            authenticate(invalid)
        assert error.value.status == 403
    firebase.assert_not_called()


def test_lookup_credentials_use_only_the_current_projection(tmp_path, monkeypatch):
    path = tmp_path / "firebase.json"
    monkeypatch.setattr(hosted, "FIREBASE_TOKEN_FILE", path)
    credentials = hosted.FirebaseLookupCredentials()

    with pytest.raises(hosted.RefreshError, match="credential is unavailable"):
        credentials.refresh(None)
    path.write_text('{"accessToken":"temporary-token","expireTime":"2000-01-01T00:00:00Z"}')
    with pytest.raises(hosted.RefreshError, match="credential is unavailable"):
        credentials.refresh(None)
    path.write_text('{"accessToken":"fresh-token","expireTime":"2099-12-04T22:00:00Z"}')
    credentials.refresh(None)
    assert credentials.token == "fresh-token"
    assert credentials.expiry.year == 2099


@pytest.mark.integration
def test_hosted_authority_uses_enrollment_and_database_permissions(demo, verifier):  # noqa: F811
    settings, _, bundle = demo
    identity, _, _ = verifier
    subject = identity.verify(TOKEN)
    investigation_id = UUID(bundle["investigation_id"])
    reviewer = UUID(bundle["principals"]["reviewer"]["id"])
    contributor = UUID(bundle["principals"]["contributor"]["id"])

    with connection(settings) as conn:
        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, lambda *_: None, investigation_id)
        assert error.value.status == 403

        for revoked, status in (
            (hosted.HostedBinding(reviewer, revoked=True), 403),
            (hosted.HostedBinding(reviewer, tokens_valid_after=AUTH_TIME + 1), 401),
        ):
            with pytest.raises(ReviewError) as error:
                hosted.authorize_hosted_scope(
                    conn, subject, lambda *_, binding=revoked: binding, investigation_id
                )
            assert error.value.status == status

        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(
                conn, subject, lambda *_: hosted.HostedBinding(contributor), investigation_id
            )
        assert error.value.status == 404

        def binding(identity, lock):
            assert identity == subject
            return hosted.HostedBinding(reviewer, tokens_valid_after=AUTH_TIME)

        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, binding, uuid4())
        assert error.value.status == 404

        _, principal, permissions = hosted.authorize_hosted_scope(
            conn, subject, binding, investigation_id, permission="correction:write"
        )
        assert principal["id"] == reviewer
        assert permissions == {"investigation:read", "correction:write"}

        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(
                conn, subject, binding, investigation_id, permission="invitation:manage"
            )
        assert error.value.status == 403

        conn.execute("UPDATE principals SET enabled = false WHERE id = %s", (reviewer,))
        with pytest.raises(ReviewError) as error:
            hosted.authorize_hosted_scope(conn, subject, binding, investigation_id)
        assert error.value.status == 403


@pytest.mark.integration
def test_hosted_runtime_locks_authority_without_updating_grants(demo, verifier):  # noqa: F811
    settings, _, bundle = demo
    identity, _, _ = verifier
    subject = identity.verify(TOKEN)
    investigation_id = UUID(bundle["investigation_id"])
    reviewer = UUID(bundle["principals"]["reviewer"]["id"])
    role = sql.Identifier(f"hosted_runtime_{uuid4().hex}")

    with connection(settings) as conn:
        current = conn.execute("SELECT current_schema()").fetchone()
        schema = sql.Identifier(current["current_schema"])
        conn.execute(sql.SQL("CREATE ROLE {}").format(role))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, role))
        conn.execute(
            sql.SQL(
                "GRANT SELECT ON investigations, principals, principal_permissions TO {}"
            ).format(role)
        )
        conn.execute(sql.SQL("GRANT UPDATE (id) ON investigations TO {}").format(role))
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            hosted.authorize_hosted_scope(
                conn, subject, lambda *_: hosted.HostedBinding(reviewer), investigation_id
            )
        conn.execute("RESET ROLE")
        conn.execute(
            sql.SQL("GRANT UPDATE (id) ON principals, principal_permissions TO {}").format(role)
        )
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        _, principal, permissions = hosted.authorize_hosted_scope(
            conn,
            subject,
            lambda *_: hosted.HostedBinding(reviewer),
            investigation_id,
            permission="correction:write",
        )
        assert principal["id"] == reviewer and "correction:write" in permissions
        for statement in (
            "UPDATE principals SET enabled = false",
            "UPDATE principal_permissions SET permission = 'invitation:manage'",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(statement)
        conn.execute("RESET ROLE")
        conn.execute(sql.SQL("DROP OWNED BY {}").format(role))
        conn.execute(sql.SQL("DROP ROLE {}").format(role))
