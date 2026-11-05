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
