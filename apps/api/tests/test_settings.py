from pathlib import Path

import pytest
from pydantic import ValidationError

from civiscope_api.settings import Settings

VALID_URL = "postgresql://civiscope:placeholder@127.0.0.1:55432/civiscope"


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_non_postgres_url_is_rejected_without_echoing_it() -> None:
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, database_url="mysql://user:fake-secret@127.0.0.1/db")

    assert "fake-secret" not in str(error.value)


def test_database_url_is_hidden_from_repr() -> None:
    assert "placeholder" not in repr(Settings(_env_file=None, database_url=VALID_URL))


@pytest.mark.parametrize("timeout", [0, 31])
def test_out_of_range_timeout_is_rejected(timeout: int) -> None:
    with pytest.raises(ValidationError, match="db_connect_timeout_seconds"):
        Settings(_env_file=None, database_url=VALID_URL, db_connect_timeout_seconds=timeout)


def test_identity_and_live_pilot_stay_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DEVELOPMENT_IDENTITY_ENABLED", "LIVE_PILOT_ENABLED", "LIVE_PILOT_SCHEMA"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None, database_url=VALID_URL)

    assert settings.development_identity_enabled is False
    assert settings.live_pilot_enabled is False
    example = (Path(__file__).resolve().parents[3] / ".env.example").read_text().splitlines()
    assert "DEVELOPMENT_IDENTITY_ENABLED=false" in example
    assert not any(line.startswith("LIVE_PILOT_ENABLED=") and "true" in line for line in example)


@pytest.mark.parametrize(
    "migration", ["0005_investigation_records", "0006_investigation_reassembly"]
)
def test_lossy_downgrade_warning_is_kept(migration: str) -> None:
    # Operators read this before running alembic downgrade; the runbook repeats it.
    versions = Path(__file__).resolve().parents[1] / "migrations" / "versions"
    assert "DOWNGRADE LOSES DATA" in (versions / f"{migration}.py").read_text()
