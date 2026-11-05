import pytest
from fastapi.testclient import TestClient

from civiscope_api.main import create_app
from civiscope_api.settings import Settings

# Port 1 refuses connections, so this exercises the real failure path without Docker.
FAKE_PASSWORD = "not-a-real-password"
UNREACHABLE_DATABASE = f"postgresql://civiscope:{FAKE_PASSWORD}@127.0.0.1:1/civiscope"


@pytest.fixture
def client() -> TestClient:
    settings = Settings(
        _env_file=None,
        database_url=UNREACHABLE_DATABASE,
        db_connect_timeout_seconds=1,
    )
    return TestClient(create_app(settings))


def test_health_reports_liveness_even_when_the_database_is_down(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["check"] == "liveness"
    assert "/ready" in body["detail"]


def test_ready_fails_when_the_database_is_unreachable(client: TestClient) -> None:
    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "check": "readiness",
        "checks": {"database": "unavailable"},
    }


def test_ready_does_not_expose_database_credentials(client: TestClient) -> None:
    assert FAKE_PASSWORD not in client.get("/ready").text


def test_ready_succeeds_when_the_database_check_passes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("civiscope_api.main.check_database", lambda *_: True)

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json()["checks"] == {"database": "ok"}
