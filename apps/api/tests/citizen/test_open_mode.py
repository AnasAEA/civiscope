"""HOSTED_PARTICIPATION=open: settings, route installation and the database interlocks. The
invited behaviour itself is covered by the existing hosted suites, unchanged."""

from types import SimpleNamespace

import pytest
from citizen_platform import CITIZEN_FIXTURE, OPEN, register
from fastapi.testclient import TestClient
from pydantic import ValidationError

from civiscope_api.checkpoint_store import connection
from civiscope_api.citizen.policy import CitizenCaller
from civiscope_api.hosted import modes
from civiscope_api.hosted.config import check_mode
from civiscope_api.hosted.enrollment import EnrolledCaller
from civiscope_api.hosted.environment import DatabaseEnvironmentError
from civiscope_api.main import create_app
from civiscope_api.settings import DEFAULT_OPEN_LIMITS, Settings


def settings(**overrides) -> Settings:
    values = {
        **OPEN,
        "database_url": "postgresql://civiscope@127.0.0.1:5432/civiscope",
        "receipt_signing_key": "synthetic-hosted-key-not-a-secret-000",
        **overrides,
    }
    return Settings(_env_file=None, **values)


def headers(subject: str) -> dict:
    from test_hosted_api_integration import as_user

    return as_user(subject)


def invited_only_requests(client, subject: str, investigation_id) -> list[int]:
    return [
        client.post("/reports", headers=headers(subject), json={}).status_code,
        client.get(
            f"/investigations/{investigation_id}/recipients", headers=headers(subject)
        ).status_code,
    ]


def test_invited_read_only_routes_are_unchanged():
    assert modes.allowed_routes("read_only") == modes.PUBLIC_ROUTES | modes.READ_ONLY_ROUTES
    assert modes.allowed_routes("read_only", "invited") == modes.allowed_routes("read_only")
    assert modes.allowed_routes("read_write", "open") is None
    assert modes.allowed_routes("closed", "open") == modes.PUBLIC_ROUTES
    assert modes.allowed_routes("read_only", "open") - modes.allowed_routes("read_only") == (
        modes.OPEN_READ_ONLY_ROUTES
    )
    assert not any(path.startswith("/admin") for path in modes.OPEN_READ_ONLY_ROUTES)


@pytest.mark.parametrize(
    ("overrides", "problem"),
    [
        ({"hosted_terms_version": None}, "needs HOSTED_TERMS_VERSION"),
        ({"hosted_participation": "invited"}, "needs HOSTED_PARTICIPATION=open"),
        # A live source profile only in the release stage (test_open_live_profile.py has the
        # rest), and never next to a fixture.
        (
            {"hosted_source_profiles": ("govuk-news",), "hosted_fixture_collection": False},
            "open participation runs the live source profile govuk-news in the release stage only",
        ),
        (
            {"hosted_source_profiles": (CITIZEN_FIXTURE.name, "govuk-news")},
            "fixture and live source profiles never run in the same deployment",
        ),
        (
            {
                "hosted_source_profiles": ("external-public-web",),
                "hosted_fixture_collection": False,
            },
            "open participation never runs the live source profile external-public-web",
        ),
        # The rehearsal fixture belongs to invited rehearsals.
        (
            {"hosted_source_profiles": ("rehearsal-fixture",)},
            "rehearsal-fixture runs with invited participation only",
        ),
        # Invited sign-in is Google only, so a password entry there would be misleading.
        (
            {
                "hosted_participation": "invited",
                "hosted_registration_enabled": False,
                "hosted_sign_in_providers": ("google.com", "password"),
            },
            "password sign-in in HOSTED_SIGN_IN_PROVIDERS needs open participation",
        ),
    ],
)
def test_check_mode_refuses_incomplete_open_settings(overrides, problem):
    with pytest.raises(ValueError, match=problem):
        check_mode(settings(**overrides))


def test_open_settings_with_a_citizen_fixture_pass():
    check_mode(settings())
    check_mode(
        settings(
            hosted_access_mode="read_only",
            hosted_source_profiles=(),
            hosted_fixture_collection=False,
        )
    )


def test_invited_rehearsals_keep_their_profiles():
    for profiles, fixture in ((("govuk-news",), False), (("rehearsal-fixture",), True)):
        check_mode(
            settings(
                hosted_participation="invited",
                hosted_registration_enabled=False,
                hosted_source_profiles=profiles,
                hosted_fixture_collection=fixture,
            )
        )


def test_open_participation_needs_the_hosted_configuration():
    local = Settings(
        _env_file=None,
        database_url="postgresql://civiscope@127.0.0.1:5432/civiscope",
        hosted_participation="open",
    )
    with pytest.raises(ValueError, match="needs the hosted configuration"):
        check_mode(local)


def test_sign_in_is_google_only_unless_password_is_listed(monkeypatch):
    assert settings().hosted_sign_in_providers == ("google.com",)
    monkeypatch.setenv("HOSTED_SIGN_IN_PROVIDERS", '["google.com", "password"]')
    full = Settings(_env_file=None, database_url="postgresql://civiscope@127.0.0.1:5432/civiscope")
    assert full.hosted_sign_in_providers == ("google.com", "password")
    check_mode(settings(hosted_sign_in_providers=full.hosted_sign_in_providers))


@pytest.mark.parametrize(
    "providers",
    [(), ("password",), ("google.com", "google.com"), ("google.com", "phone"), ("google.com", "*")],
)
def test_sign_in_providers_are_validated(providers):
    with pytest.raises(ValidationError):
        settings(hosted_sign_in_providers=providers)


@pytest.mark.parametrize(
    "limits",
    [
        {k: v for k, v in DEFAULT_OPEN_LIMITS.items() if k != "comments"},
        {**DEFAULT_OPEN_LIMITS, "comments": (5, 10)},
        {**DEFAULT_OPEN_LIMITS, "comments": (0, 0)},
    ],
)
def test_open_limits_are_validated(limits):
    with pytest.raises(ValidationError):
        settings(hosted_open_limits=limits)


@pytest.mark.integration
def test_an_invited_api_refuses_an_open_database(open_platform, firebase):
    invited_api = open_platform.settings.model_copy(
        update={"hosted_participation": "invited", "hosted_registration_enabled": False}
    )
    with pytest.raises(DatabaseEnvironmentError, match="marked open"), connection(invited_api):
        pass
    # Before it serves anything.
    with pytest.raises(DatabaseEnvironmentError, match="marked open"):
        create_app(invited_api)
    other_project = open_platform.settings.model_copy(
        update={"hosted_identity_project_id": "civiscope-other"}
    )
    with pytest.raises(DatabaseEnvironmentError, match="listed, current issuer"):
        create_app(other_project)


@pytest.mark.integration
def test_an_open_api_refuses_an_invited_database(invited_platform):
    open_api = invited_platform.settings.model_copy(update={"hosted_participation": "open"})
    with (
        pytest.raises(DatabaseEnvironmentError, match="needs a database marked open"),
        connection(open_api),
    ):
        pass


@pytest.mark.integration
def test_open_app_routes(open_platform, firebase):
    client = TestClient(create_app(open_platform.settings))
    # Not installed in open mode. GET /me is citizen/accounts.py's there.
    assert invited_only_requests(client, "alice", open_platform.investigation_id) == [404] * 2
    assert client.get("/me", headers=headers("alice")).json() == {"detail": "Registration required"}
    # The shared routes resolve callers through the open policy.
    assert client.get("/me/receipts", headers=headers("alice")).json() == {
        "detail": "Registration required"
    }
    register(open_platform.settings, "alice")
    response = client.get("/me/receipts", headers=headers("alice"))
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


@pytest.mark.integration
def test_invited_app_keeps_its_routes(invited_platform, firebase):
    client = TestClient(create_app(invited_platform.settings))
    statuses = invited_only_requests(client, "nobody", invited_platform.investigation_id)
    assert 404 not in statuses
    # The invited workspace, not the citizen account.
    assert client.get("/me", headers=headers("nobody")).json() == {
        "detail": "Participant access required"
    }


@pytest.mark.integration
def test_the_gate_picks_the_caller_for_the_participation(open_platform, firebase):
    from civiscope_api.hosted.http import gate_for

    # Starlette's headers are case-insensitive, the hosted code reads them in lowercase.
    request = SimpleNamespace(headers={k.lower(): v for k, v in headers("alice").items()})
    assert isinstance(gate_for(open_platform.settings).caller(request), CitizenCaller)
    invited = open_platform.settings.model_copy(update={"hosted_participation": "invited"})
    assert isinstance(gate_for(invited).caller(request), EnrolledCaller)


@pytest.mark.integration
def test_local_tools_refuse_a_database_marked_open(database):
    """An open marker without the hosted one isn't something the operator's commands make,
    but the local demo, bootstrap and worker still must not take it for a local database."""
    with connection(database) as conn:
        conn.execute("INSERT INTO platform_mode (mode) VALUES ('open')")
    with pytest.raises(DatabaseEnvironmentError, match="marked open"), connection(database):
        pass
    with pytest.raises(DatabaseEnvironmentError, match="marked open"):
        create_app(database)
