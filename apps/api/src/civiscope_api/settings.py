"""Validated configuration, read from the environment and the repository's .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]

RetrievalMode = Literal["disabled", "bm25", "e5", "verified"]


class Settings(BaseSettings):
    # hide_input_in_errors keeps the database password out of startup errors and logs.
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: PostgresDsn = Field(repr=False)
    db_connect_timeout_seconds: int = Field(default=2, ge=1, le=30)
    checkpoint_enabled: bool = False
    development_identity_enabled: bool = False
    checkpoint_environment: Literal["development", "test", "hosted"] = "hosted"
    receipt_signing_key: SecretStr | None = Field(default=None, min_length=32, repr=False)
    # Server configuration only. No request field can choose or override it.
    retrieval_mode: RetrievalMode = "bm25"
    live_pilot_enabled: bool = False
    # Operator-provisioned disposable schema for the GOV.UK live pilot (max 63 bytes, never public).
    live_pilot_schema: str | None = Field(
        default=None, pattern=r"^govuk_live_pilot_[a-z0-9_]{6,46}$"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
