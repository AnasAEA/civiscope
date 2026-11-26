"""Open-mode sign-in (citizen-platform.md, "What we check on every request"), on the real
``FirebaseIdentity`` with Firebase replaced by the ``firebase`` stand-in. One account lookup per
request, all before any database connection. Invited mode keeps Google only and
``check_revoked=True``."""

import time

import pytest
from citizen_platform import ISSUER, OPEN, address
from fastapi.testclient import TestClient

from civiscope_api.review.store import ReviewError
from civiscope_api.settings import Settings


def identity(*, open_participation: bool = True):
    from test_hosted_config import PROJECT

    from civiscope_api.hosted_identity import FirebaseIdentity

    return FirebaseIdentity(PROJECT, open_participation=open_participation)


def refused(subject: str, **kwargs) -> tuple[int, str]:
    with pytest.raises(ReviewError) as error:
        identity(**kwargs).verify(f"user.{subject}.sig")
    return error.value.status, error.value.detail


@pytest.mark.parametrize("provider", ["password", "google.com"])
def test_password_and_google_sign_ins_pass(firebase, provider):
    firebase.account("alice", sign_in_provider=provider)
    subject = identity().verify("user.alice.sig")
    assert (subject.issuer, subject.subject) == (ISSUER, "alice")
    assert subject.auth_time == firebase.accounts["alice"].auth_time
    # One get_user, no check_revoked lookup on top of it.
    assert firebase.lookups == 1


@pytest.mark.parametrize("provider", ["phone", "anonymous", "custom", "github.com"])
def test_other_sign_in_providers_are_refused(firebase, provider):
    firebase.account("alice", sign_in_provider=provider)
    assert refused("alice") == (401, "Valid sign-in required")


def test_an_unverified_address_is_asked_to_verify(firebase):
    firebase.account("alice", sign_in_provider="password", token_email_verified=False)
    assert refused("alice") == (403, "Email verification required")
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
def test_the_account_record_is_checked_on_every_request(firebase, change, answer):
    firebase.account("alice", sign_in_provider="password", **change)
    status, detail = refused("alice")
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
    assert refused("alice") == (403, "Sign-in methods need review")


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
    assert identity().verify("user.alice.sig").subject == "alice"


def test_invited_mode_keeps_google_only_and_check_revoked(firebase):
    firebase.account("alice", sign_in_provider="password")
    assert refused("alice", open_participation=False) == (401, "Valid sign-in required")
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
