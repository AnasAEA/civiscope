"""Validated configuration, read from the environment and the repository's .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]

RetrievalMode = Literal["disabled", "bm25", "e5", "verified"]
PassageFilterMode = Literal["none", "conservative_dom"]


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
    retrieval_passage_filter: PassageFilterMode = "none"
    live_pilot_enabled: bool = False
    # Operator-provisioned disposable schema for the GOV.UK live pilot (max 63 bytes, never public).
    live_pilot_schema: str | None = Field(
        default=None, pattern=r"^govuk_live_pilot_[a-z0-9_]{6,46}$"
    )
    # Hosted mode, see docs/architecture/hosted-backend-contract.md. Off unless set explicitly,
    # and never in the same process as development identity, the checkpoint or the live pilot.
    hosted_api_enabled: bool = False
    # What a hosted API serves (hosted/modes.py). Closed unless set: only /health and /ready.
    # read_only: sign-in, /me, investigation reads and the caller's own receipts, no writes and
    # no collection. read_write: everything, with a worker and at least one source profile.
    hosted_access_mode: Literal["closed", "read_only", "read_write"] = "closed"
    # The Firebase (Google Cloud) project whose ID tokens identify hosted users.
    hosted_identity_project_id: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$"
    )
    # Workload authentication (#75): the reader's Google-signed token must carry exactly this
    # audience and come from the service account with exactly this numeric unique ID.
    hosted_workload_audience: str | None = Field(
        default=None, pattern=r"^https://[a-z0-9.-]+(/[\w./-]*)?$"
    )
    hosted_workload_subject: str | None = Field(default=None, pattern=r"^[0-9]{1,32}$")
    # Reviewed source profiles the operator switches on, by name (hosted/sources.py).
    hosted_source_profiles: tuple[str, ...] = ()
    # Second switch for the rehearsal-fixture profile: the worker collects the packaged synthetic
    # corpus over loopback and fetches nothing outside. Rehearsal stage only (hosted/config.py).
    hosted_fixture_collection: bool = False
    # 'release' refuses to start until every release gate has a recorded decision.
    hosted_release_stage: Literal["rehearsal", "release"] = "rehearsal"
    hosted_retention_policy: str | None = Field(default=None, pattern=r"^[A-Za-z0-9#._/-]{3,120}$")
    hosted_egress_policy: str | None = Field(default=None, pattern=r"^[A-Za-z0-9#._/-]{3,120}$")
    # Event defaults, deliberately small. Raise them only after the quota race tests on staging.
    hosted_reports_per_principal_per_day: int = Field(default=2, ge=1, le=1000)
    hosted_active_reports_per_principal: int = Field(default=1, ge=1, le=100)
    hosted_contributions_per_principal_per_day: int = Field(default=8, ge=1, le=1000)
    hosted_corrections_per_principal_per_day: int = Field(default=10, ge=1, le=1000)
    hosted_max_pending_jobs_per_investigation: int = Field(default=2, ge=1, le=100)
    hosted_max_pending_jobs: int = Field(default=8, ge=1, le=10_000)


@lru_cache
def get_settings() -> Settings:
    return Settings()
