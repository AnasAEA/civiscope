"""Open-mode sign-in (citizen-platform.md, "What we check on every request"), on the real
``FirebaseIdentity`` with Firebase replaced by the ``firebase`` stand-in. One account lookup per
request, all before any database connection. Open mode is Google only unless the deployment
lists password too (HOSTED_SIGN_IN_PROVIDERS). Invited mode keeps Google only and
``check_revoked=True``."""

import time

import pytest
from citizen_platform import ISSUER, OPEN, address
from fastapi.testclient import TestClient

from civiscope_api.review.store import ReviewError
from civiscope_api.settings import Settings

GOOGLE_ONLY = ("google.com",)
FULL = ("google.com", "password")


def identity(*, open_participation: bool = True, sign_in_providers=GOOGLE_ONLY):
    from test_hosted_config import PROJECT

    from civiscope_api.hosted_identity import FirebaseIdentity

    return FirebaseIdentity(
        PROJECT, open_participation=open_participation, sign_in_providers=sign_in_providers
    )


def refused(subject: str, **kwargs) -> tuple[int, str]:
    with pytest.raises(ReviewError) as error:
        identity(**kwargs).verify(f"user.{subject}.sig")
    return error.value.status, error.value.detail


@pytest.mark.parametrize("provider", ["password", "google.com"])
def test_full_provider_mode_passes_password_and_google_sessions(firebase, provider):
    firebase.account("alice", sign_in_provider=provider)
    subject = identity(sign_in_providers=FULL).verify("user.alice.sig")
    assert (subject.issuer, subject.subject) == (ISSUER, "alice")
    assert subject.auth_time == firebase.accounts["alice"].auth_time
    # One get_user, no check_revoked lookup on top of it.
    assert firebase.lookups == 1


@pytest.mark.parametrize("provider", ["phone", "anonymous", "custom", "github.com"])
@pytest.mark.parametrize("allowed", [GOOGLE_ONLY, FULL], ids=["google-only", "full"])
def test_other_sign_in_providers_are_refused(firebase, provider, allowed):
    firebase.account("alice", sign_in_provider=provider)
    assert refused("alice", sign_in_providers=allowed) == (401, "Valid sign-in required")


@pytest.mark.parametrize("providers", [("password",), ("google.com", "phone"), ()])
def test_the_identity_takes_google_or_google_and_password(firebase, providers):
    with pytest.raises(ValueError, match="Unsupported sign-in providers"):
        identity(sign_in_providers=providers)


def test_an_unverified_address_is_asked_to_verify(firebase):
    firebase.account("alice", sign_in_provider="password", token_email_verified=False)
    assert refused("alice", sign_in_providers=FULL) == (403, "Email verification required")
    # Refused from the token alone, nothing looked up.
    assert firebase.lookups == 0


@pytest.mark.parametrize(
    ("change", "answer"),
    [
        ({"disabled": True}, (403, "Participant access required")),
        ({"deleted": True}, (403, "Participant access required")),
        # Sessions revoked at Firebase after this token was minted (firebase-admin's own rule).
        ({"issued_at": int(time.time()) - 30, "valid_since": int(time.time())}, (401, None)),
    ],
)
@pytest.mark.parametrize(
    ("allowed", "session"),
    [(FULL, "password"), (GOOGLE_ONLY, "google.com")],
    ids=["full", "google"],
)
def test_the_account_record_is_checked_on_every_request(firebase, change, answer, allowed, session):
    firebase.account("alice", sign_in_provider=session, **change)
    status, detail = refused("alice", sign_in_providers=allowed)
    assert status == answer[0]
    assert detail == (answer[1] or "Valid sign-in required")


def test_a_token_minted_after_valid_since_passes(firebase):
    now = int(time.time())
    firebase.account("alice", issued_at=now, valid_since=now - 10)
    assert identity().verify("user.alice.sig").subject == "alice"


def linked(*providers) -> list[tuple[str, str | None]]:
    return list(providers)


@pytest.mark.parametrize(
    "fields",
    [
        # A provider other than password or Google linked to the account, by anyone.
        {"providers": linked(("password", address("alice")), ("facebook.com", address("alice")))},
        # A Google account with another address linked to a password account.
        {
            "sign_in_provider": "password",
            "providers": linked(("password", address("alice")), ("google.com", address("eve"))),
        },
        {"token_email": address("eve")},
        {"providers": linked(("google.com", None))},
        {"providers": linked(("google.com", "  "))},
        {"providers": []},
        {"email_verified": False},
    ],
)
def test_sign_in_methods_that_disagree_need_review(firebase, fields):
    firebase.account("alice", **fields)
    assert refused("alice", sign_in_providers=FULL) == (403, "Sign-in methods need review")


def test_google_only_still_checks_the_linked_methods(firebase):
    """A Google session is let in with a password linked, but only with the same address."""
    firebase.account(
        "alice",
        providers=linked(("google.com", address("alice")), ("password", address("eve"))),
    )
    assert refused("alice") == (403, "Sign-in methods need review")


@pytest.mark.parametrize(
    "providers",
    [None, linked(("google.com", address("alice")), ("password", address("alice")))],
    ids=["password-only", "google-linked"],
)
def test_google_only_refuses_a_password_session_before_any_lookup(firebase, providers):
    """The same token passes in full mode, so nothing else is wrong with it. Google-only refuses
    it from the verified token alone, whatever the account has linked."""
    firebase.account("alice", sign_in_provider="password", providers=providers)
    assert identity(sign_in_providers=FULL).verify("user.alice.sig").subject == "alice"
    firebase.lookups = 0
    assert refused("alice") == (401, "Valid sign-in required")
    assert firebase.lookups == 0


def test_google_only_passes_a_google_session_with_a_password_linked(firebase):
    firebase.account(
        "alice",
        providers=linked(("password", address("alice")), ("google.com", address("alice"))),
    )
    assert identity().verify("user.alice.sig").subject == "alice"
    assert firebase.lookups == 1


def test_addresses_are_compared_lowercased(firebase):
    """Google can send the address with capitals. That must not lock anyone out."""
    firebase.account(
        "alice",
        token_email=address("Alice.Martin"),
        email=address("alice.martin"),
        providers=linked(
            ("password", address("ALICE.martin")), ("google.com", address("Alice.Martin"))
        ),
    )
    assert identity(sign_in_providers=FULL).verify("user.alice.sig").subject == "alice"
    assert identity().verify("user.alice.sig").subject == "alice"


def test_invited_mode_keeps_google_only_and_check_revoked(firebase):
    firebase.account("alice", sign_in_provider="password")
    assert refused("alice", open_participation=False) == (401, "Valid sign-in required")
    # Whatever the open-mode list says.
    assert refused("alice", open_participation=False, sign_in_providers=FULL) == (
        401,
        "Valid sign-in required",
    )
    firebase.account("bob")
    assert identity(open_participation=False).verify("user.bob.sig").subject == "bob"
    # The invited path looked the account up through verify_id_token, never get_user.
    firebase.account("bob", disabled=True)
    assert refused("bob", open_participation=False) == (403, "Participant access required")


def test_the_lookup_comes_before_any_database_connection(firebase, monkeypatch):
    """The gate refuses a disabled account with no database at all behind the app."""
    from test_hosted_api_integration import as_user

    from civiscope_api import checkpoint_store
    from civiscope_api.hosted import environment
    from civiscope_api.main import create_app

    settings = Settings(
        _env_file=None,
        database_url="postgresql://civiscope@127.0.0.1:9/unreachable",
        receipt_signing_key="synthetic-hosted-key-not-a-secret-000",
        **OPEN,
    )
    monkeypatch.setattr(environment, "check_at_startup", lambda _settings: None)

    def no_database(*_args, **_kwargs):
        raise AssertionError("a database connection was opened")

    monkeypatch.setattr(checkpoint_store, "connection", no_database)
    client = TestClient(create_app(settings))
    firebase.account("alice", disabled=True)
    response = client.get("/me", headers=as_user("alice"))
    assert (response.status_code, response.json()) == (
        403,
        {"detail": "Participant access required"},
    )
    firebase.account("bob", token_email_verified=False)
    response = client.post(
        "/me/registration", headers=as_user("bob"), json={"terms_version": "x", "locale": "fr"}
    )
    assert response.json() == {"detail": "Email verification required"}


def no_database_app(firebase, monkeypatch, **overrides) -> TestClient:
    from civiscope_api import checkpoint_store
    from civiscope_api.hosted import environment
    from civiscope_api.main import create_app

    settings = Settings(
        _env_file=None,
        database_url="postgresql://civiscope@127.0.0.1:9/unreachable",
        receipt_signing_key="synthetic-hosted-key-not-a-secret-000",
        **{**OPEN, **overrides},
    )
    monkeypatch.setattr(environment, "check_at_startup", lambda _settings: None)

    def no_database(*_args, **_kwargs):
        raise AssertionError("a database connection was opened")

    monkeypatch.setattr(checkpoint_store, "connection", no_database)
    return TestClient(create_app(settings))


SIGNED_IN_REQUESTS = [
    ("GET", "/me", None),
    ("GET", "/me/receipts", None),
    ("POST", "/me/registration", {"terms_version": "x", "locale": "fr"}),
    ("POST", "/me/sessions/revoke", None),
    ("POST", "/me/close", {"confirm": "close"}),
    ("GET", "/admin/accounts", None),
]


@pytest.mark.parametrize(("method", "path", "json"), SIGNED_IN_REQUESTS)
def test_the_api_refuses_password_tokens_in_google_only_mode(
    firebase, monkeypatch, method, path, json
):
    """The API's own rule, whatever the browser does: an otherwise valid password session (Google
    linked, same address, just signed in) is refused on every signed-in route, from the token,
    with no account lookup and no database behind the app."""
    from test_hosted_api_integration import as_user

    client = no_database_app(firebase, monkeypatch)
    firebase.account(
        "alice",
        sign_in_provider="password",
        providers=[("google.com", address("alice")), ("password", address("alice"))],
    )
    response = client.request(method, path, headers=as_user("alice"), json=json)
    assert (response.status_code, response.json()) == (401, {"detail": "Valid sign-in required"})
    assert firebase.lookups == 0


def test_full_provider_mode_is_the_explicit_setting(firebase, monkeypatch):
    """Same password session with HOSTED_SIGN_IN_PROVIDERS listing password: it gets past the
    token and the account lookup (and only then needs the database, which isn't there)."""
    from test_hosted_api_integration import as_user

    client = no_database_app(firebase, monkeypatch, hosted_sign_in_providers=FULL)
    firebase.account("alice", sign_in_provider="password")
    with pytest.raises(AssertionError, match="a database connection was opened"):
        client.get("/me", headers=as_user("alice"))
    assert firebase.lookups == 1
