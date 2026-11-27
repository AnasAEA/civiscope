"""Shared fixtures and helpers for the citizen platform tests (all three packages). The
fixtures are installed by this directory's conftest.py; test modules import the helpers from
here (``from citizen_platform import register``).

``open_platform`` is the demo database turned into an open platform database the way the
operator will do it: the deployment's grants, the hosted marker, the open marker and one listed
issuer, with one login per role. ``invited_platform`` is the same without the open marker, so
the 0011 functions and checks can be tried against a rehearsal-like database.

Nothing here needs Firebase: the policy and the database are driven with a ``Subject`` (what
``HostedIdentity.authenticate`` returns). The app tests that do need it ask for ``firebase``.

Live source profiles never run next to open participation (hosted/config.py), so the open
settings collect with ``CITIZEN_FIXTURE``, a stand-in for package 2's citizen fixture profile.
The ``citizen_fixture_profile`` fixture lists it for every test of this directory.
"""

import dataclasses
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
import pytest
from test_citizen_update_loop_integration import demo  # noqa: F401
from test_hosted_config import AUDIENCE, PROJECT, WORKLOAD_SUBJECT

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen.policy import CitizenCaller
from civiscope_api.hosted.sources import PROFILES, REHEARSAL_FIXTURE

ISSUER = f"https://securetoken.google.com/{PROJECT}"
OTHER_ISSUER = "https://securetoken.google.com/civiscope-other"
TERMS = "2026-11-draft"
GRANTS_SQL = Path(__file__).resolve().parents[4] / "deploy/hosted-api/hosted-runtime-grants.sql"
GROUPS = ("civiscope_runtime", "civiscope_operator", "civiscope_read_only")
# A fixture profile that isn't the rehearsal one, until package 2 adds the real citizen fixture.
CITIZEN_FIXTURE = dataclasses.replace(REHEARSAL_FIXTURE, name="citizen-test-fixture")
OPEN = {
    "checkpoint_enabled": False,
    "development_identity_enabled": False,
    "checkpoint_environment": "hosted",
    "hosted_api_enabled": True,
    "hosted_access_mode": "read_write",
    "hosted_participation": "open",
    "hosted_registration_enabled": True,
    "hosted_terms_version": TERMS,
    "hosted_identity_project_id": PROJECT,
    "hosted_workload_audience": AUDIENCE,
    "hosted_workload_subject": WORKLOAD_SUBJECT,
    "hosted_source_profiles": (CITIZEN_FIXTURE.name,),
    "hosted_fixture_collection": True,
}


def address(local: str) -> str:
    """A test e-mail address. Built here, so no address is written in the repository
    (scripts/check-repo-safety.sh)."""
    return local + "@" + "example.test"


class Subject(SimpleNamespace):
    """Stands for hosted_identity.HostedSubject: issuer, subject and the signed auth_time."""

    def __init__(self, subject: str, *, issuer: str = ISSUER, auth_time: int | None = None):
        super().__init__(
            issuer=issuer,
            subject=subject,
            auth_time=int(time.time()) - 5 if auth_time is None else auth_time,
        )


@contextmanager
def role_logins(owner_url: str):
    """The deployment's grants applied to this test schema, and one login per group. Same as
    test_hosted_api_integration's, without importing Firebase."""
    logins = {}
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute(GRANTS_SQL.read_text())
        for group in GROUPS:
            name, password = f"{group}_{uuid4().hex[:8]}", uuid4().hex
            conn.execute(
                psycopg.sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                    psycopg.sql.Identifier(name),
                    psycopg.sql.Literal(password),
                    psycopg.sql.Identifier(group),
                )
            )
            parts = urlsplit(owner_url)
            host = parts.netloc.rsplit("@", 1)[1]
            logins[group] = (name, urlunsplit(parts._replace(netloc=f"{name}:{password}@{host}")))
    try:
        yield {group: url for group, (_, url) in logins.items()}
    finally:
        with psycopg.connect(owner_url, autocommit=True) as conn:
            for name, _ in logins.values():
                conn.execute(
                    psycopg.sql.SQL("DROP ROLE IF EXISTS {}").format(psycopg.sql.Identifier(name))
                )


@contextmanager
def platform_database(demo, *, open_marker: bool):  # noqa: F811
    local_settings, _, bundle = demo
    participation = "open" if open_marker else "invited"
    owner = local_settings.model_copy(
        update={
            **OPEN,
            "hosted_participation": participation,
            "hosted_registration_enabled": open_marker,
        }
    )
    with connection(owner, environment_check=False) as conn:
        conn.execute("INSERT INTO database_environment (environment) VALUES ('hosted')")
    with role_logins(str(local_settings.database_url)) as urls:
        runtime = owner.model_copy(update={"database_url": urls["civiscope_runtime"]})
        operator = owner.model_copy(update={"database_url": urls["civiscope_operator"]})
        read_only = owner.model_copy(
            update={
                "database_url": urls["civiscope_read_only"],
                "hosted_access_mode": "read_only",
                "hosted_source_profiles": (),
                "hosted_fixture_collection": False,
                "receipt_signing_key": None,
            }
        )
        if open_marker:
            # What the operator's mark-open and add-issuer commands will do (package 1).
            with connection(operator, environment_check=False) as conn:
                conn.execute("INSERT INTO platform_mode (mode) VALUES ('open')")
                conn.execute(
                    "INSERT INTO identity_issuers (issuer, label) VALUES (%s, 'test project')",
                    (ISSUER,),
                )
        yield SimpleNamespace(
            owner=owner,
            settings=runtime,
            operator_settings=operator,
            read_only_settings=read_only,
            bundle=bundle,
            investigation_id=UUID(bundle["investigation_id"]),
        )


@pytest.fixture
def fresh_platform(database):
    """A migrated database with the deployment's grants and the hosted marker, nobody in it
    yet: where the operator starts on provisioning day, before mark-open and add-issuer."""
    owner = database.model_copy(update=OPEN)
    with connection(owner, environment_check=False) as conn:
        conn.execute("INSERT INTO database_environment (environment) VALUES ('hosted')")
    with role_logins(str(database.database_url)) as urls:
        yield SimpleNamespace(
            owner=owner,
            settings=owner.model_copy(update={"database_url": urls["civiscope_runtime"]}),
            operator_settings=owner.model_copy(update={"database_url": urls["civiscope_operator"]}),
        )


def run_operator(platform, *argv: str, participation: str = "open") -> int:
    """``python -m civiscope_api.hosted.operator ...`` in the operator session: the operator's
    own login, the API's identity project."""
    import os

    from civiscope_api.hosted import operator
    from civiscope_api.settings import get_settings

    environment = {
        "DATABASE_URL": str(platform.operator_settings.database_url),
        "CHECKPOINT_ENVIRONMENT": "hosted",
        "CHECKPOINT_ENABLED": "false",
        "HOSTED_API_ENABLED": "true",
        "HOSTED_ACCESS_MODE": "read_write",
        "HOSTED_PARTICIPATION": participation,
        "HOSTED_IDENTITY_PROJECT_ID": PROJECT,
    }
    saved = {name: os.environ.get(name) for name in environment}
    os.environ.update(environment)
    get_settings.cache_clear()
    try:
        return operator.main(list(argv))
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        get_settings.cache_clear()


@pytest.fixture
def open_platform(demo):  # noqa: F811
    with platform_database(demo, open_marker=True) as platform:
        yield platform


@pytest.fixture
def invited_platform(demo):  # noqa: F811
    with platform_database(demo, open_marker=False) as platform:
        yield platform


@pytest.fixture(autouse=True)
def citizen_fixture_profile(monkeypatch):
    monkeypatch.setitem(PROFILES, CITIZEN_FIXTURE.name, CITIZEN_FIXTURE)


@dataclass
class FirebaseAccount:
    """One Firebase user: what its ID token says and what ``get_user`` returns. By default a
    verified Google account, signed in a minute ago."""

    subject: str
    sign_in_provider: str = "google.com"
    token_email: str | None = None
    token_email_verified: bool = True
    auth_time: int = field(default_factory=lambda: int(time.time()) - 60)
    # When the ID token was minted. None: right now, like a token just refreshed.
    issued_at: int | None = None
    email: str | None = None
    email_verified: bool = True
    # (provider ID, e-mail) of every linked provider. None: the sign-in provider only.
    providers: list[tuple[str, str | None]] | None = None
    disabled: bool = False
    deleted: bool = False
    # Firebase's validSince, in seconds.
    valid_since: int | None = None

    def __post_init__(self):
        self.email = self.email or address(self.subject)
        self.token_email = self.token_email or self.email

    def claims(self) -> dict:
        return {
            "iss": ISSUER,
            "aud": PROJECT,
            "sub": self.subject,
            "firebase": {"sign_in_provider": self.sign_in_provider},
            "email": self.token_email,
            "email_verified": self.token_email_verified,
            "auth_time": self.auth_time,
            "iat": int(time.time()) if self.issued_at is None else self.issued_at,
        }

    def record(self):
        from firebase_admin import auth

        providers = self.providers
        if providers is None:
            providers = [(self.sign_in_provider, self.email)]
        data = {
            "localId": self.subject,
            "email": self.email,
            "emailVerified": self.email_verified,
            "disabled": self.disabled,
            "providerUserInfo": [
                {"providerId": provider, "rawId": self.subject, "email": email}
                for provider, email in providers
            ],
        }
        if self.valid_since is not None:
            data["validSince"] = str(self.valid_since)
        return auth.UserRecord(data)


class Firebase:
    """Stand-in for firebase-admin's ``verify_id_token`` and ``get_user``. The token
    ``user.<subject>.sig`` (``as_user(subject)``) is valid for that subject's account. Invited
    APIs look the account up through ``check_revoked=True``, open ones through ``get_user``:
    ``lookups`` counts both, so a test can see one lookup per request."""

    def __init__(self):
        self.accounts: dict[str, FirebaseAccount] = {}
        self.lookups = 0

    def account(self, subject: str, **fields) -> FirebaseAccount:
        """The account, created with ``fields`` the first time, changed by them after that."""
        if subject not in self.accounts:
            self.accounts[subject] = FirebaseAccount(subject, **fields)
        else:
            for name, value in fields.items():
                setattr(self.accounts[subject], name, value)
        return self.accounts[subject]

    def verify_id_token(self, token, *, app, check_revoked, clock_skew_seconds):
        from civiscope_api.hosted_identity import auth

        kind, subject, _ = token.split(".")
        if kind != "user":
            raise auth.InvalidIdTokenError("not a user token")
        account = self.account(subject)
        if check_revoked:
            self.lookups += 1
            if account.deleted:
                raise auth.UserNotFoundError("no such user")
            if account.disabled:
                raise auth.UserDisabledError("disabled at the provider")
        return account.claims()

    def get_user(self, uid, app=None):
        from civiscope_api.hosted_identity import auth

        self.lookups += 1
        account = self.accounts.get(uid)
        if account is None or account.deleted:
            raise auth.UserNotFoundError("no such user")
        return account.record()


@pytest.fixture
def firebase(monkeypatch):
    """Only for tests that build the app: Google's workload check replaced by the stand-in of
    test_hosted_api_integration and Firebase by ``Firebase`` (``as_user(subject)`` headers then
    pass), everything after them real."""
    pytest.importorskip("firebase_admin", exc_type=ImportError)
    from test_hosted_api_integration import google

    from civiscope_api import hosted_identity

    for name in (
        "FIREBASE_AUTH_EMULATOR_HOST",
        "GOOGLE_APPLICATION_CREDENTIALS",
        *hosted_identity.METADATA_OVERRIDES,
    ):
        monkeypatch.delenv(name, raising=False)
    hosted_identity._firebase_app.cache_clear()
    monkeypatch.setattr(hosted_identity, "initialize_app", Mock(return_value=object()))
    stand_in = Firebase()
    monkeypatch.setattr(hosted_identity.auth, "verify_id_token", stand_in.verify_id_token)
    monkeypatch.setattr(hosted_identity.auth, "get_user", stand_in.get_user)
    monkeypatch.setattr(hosted_identity, "verify_oauth2_token", google)
    yield stand_in
    hosted_identity._firebase_app.cache_clear()


def register(settings, subject: str, *, locale: str = "fr", issuer: str = ISSUER) -> dict:
    """``register_citizen`` as the API's runtime login calls it."""
    with connection(settings) as conn:
        return conn.execute(
            "SELECT * FROM register_citizen(%s, %s, %s, %s)", (issuer, subject, TERMS, locale)
        ).fetchone()


def caller(settings, subject: str, **identity) -> CitizenCaller:
    return CitizenCaller(Subject(subject, **identity), settings)


def add_issuer(platform, issuer: str = OTHER_ISSUER, *, retired: bool = False) -> None:
    """A second trusted Firebase project, as the operator's add-issuer will list it."""
    with connection(platform.operator_settings) as conn:
        conn.execute("INSERT INTO identity_issuers (issuer, label) VALUES (%s, 'other')", (issuer,))
    if retired:
        retire_issuer(platform, issuer)


def retire_issuer(platform, issuer: str = OTHER_ISSUER) -> None:
    with connection(platform.operator_settings) as conn:
        conn.execute("UPDATE identity_issuers SET retired_at = now() WHERE issuer = %s", (issuer,))


def make_admin(platform, subject: str, *permissions: str, issuer: str = ISSUER) -> UUID:
    """A registered citizen the operator verified and granted admin permissions to."""
    principal_id = register(platform.settings, subject, issuer=issuer)["registered_principal_id"]
    with connection(platform.operator_settings) as conn:
        conn.execute(
            "UPDATE principals SET identity_verified = true WHERE id = %s", (principal_id,)
        )
        for permission in permissions:
            conn.execute(
                "INSERT INTO admin_grants (principal_id, permission) VALUES (%s, %s)",
                (principal_id, permission),
            )
    return principal_id


def suspend(platform, admin_id: UUID, target_id: UUID, *, ends_at=None) -> UUID:
    restriction_id = uuid4()
    with connection(platform.settings) as conn:
        conn.execute(
            """INSERT INTO account_restrictions
                   (id, principal_id, kind, reason_code, note, ends_at, actor_id)
               VALUES (%s, %s, 'suspended', 'abuse', 'test suspension', %s, %s)""",
            (restriction_id, target_id, ends_at, admin_id),
        )
    return restriction_id


def moderate(platform, admin_id: UUID, target_kind: str, target_id: UUID, action: str) -> UUID:
    """One moderation action and the content state that follows it, as package 3 will write
    them."""
    action_id = uuid4()
    with connection(platform.settings) as conn:
        conn.execute(
            """INSERT INTO moderation_actions
                   (id, target_kind, target_id, investigation_id, action, reason_code, note,
                    actor_id)
               VALUES (%s, %s, %s, %s, %s, 'abuse', 'test action', %s)""",
            (action_id, target_kind, target_id, platform.investigation_id, action, admin_id),
        )
        hidden = action == "hide"
        locked = action == "lock"
        conn.execute(
            """INSERT INTO content_states (target_kind, target_id, hidden, locked, last_action_id)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (target_kind, target_id) DO UPDATE SET
                   hidden = CASE WHEN %s IN ('hide', 'restore') THEN EXCLUDED.hidden
                                 ELSE content_states.hidden END,
                   locked = CASE WHEN %s IN ('lock', 'unlock') THEN EXCLUDED.locked
                                 ELSE content_states.locked END,
                   last_action_id = EXCLUDED.last_action_id""",
            (target_kind, target_id, hidden, locked, action_id, action, action),
        )
    return action_id
