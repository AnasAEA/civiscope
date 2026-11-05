"""Validated configuration, read from the environment and the repository's .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    # hide_input_in_errors keeps the database password out of startup errors and logs.
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: PostgresDsn = Field(repr=False)
    db_connect_timeout_seconds: int = Field(default=2, ge=1, le=30)


@lru_cache
def get_settings() -> Settings:
    return Settings()
