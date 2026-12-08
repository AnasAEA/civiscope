"""Validated configuration, read from the environment and the repository's .env file."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]

RetrievalMode = Literal["disabled", "bm25", "e5", "verified"]
PassageFilterMode = Literal["none", "conservative_dom"]
# Per-account limits of the open citizen platform, rolling 24 hours (citizen/limits.py).
OPEN_LIMIT_KINDS = (
    "investigations",
    "contributions",
    "corrections",
    "comments",
    "moderation_requests",
)
# (standard, new) per kind: the `new` trust tier covers an account's first 24 hours.
DEFAULT_OPEN_LIMITS = {
    "investigations": (3, 1),
    "contributions": (10, 3),
    "corrections": (10, 2),
    "comments": (40, 10),
    "moderation_requests": (20, 5),
}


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
    claim_evidence_requests: bool = False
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
    # Run results written by the worker. 1 stays readable by e2427b8; set 2 only once every API,
    # worker and export job runs a version that reads it (acquisition-reliability-contract.md).
    run_result_format: int = Field(default=1, ge=1, le=2)
    hosted_retention_policy: str | None = Field(default=None, pattern=r"^[A-Za-z0-9#._/-]{3,120}$")
    hosted_egress_policy: str | None = Field(default=None, pattern=r"^[A-Za-z0-9#._/-]{3,120}$")
    # When live collection ends (UTC, ISO 8601). A worker running a live profile in the release
    # stage needs it and stops at it (hosted/config.py), so the cutoff lives in worker.env on the
    # VM's stateful disk and in the image, whatever happens to the host's timers.
    hosted_live_until: datetime | None = None
    # Event defaults, deliberately small. Raise them only after the quota race tests on staging.
    hosted_reports_per_principal_per_day: int = Field(default=2, ge=1, le=1000)
    hosted_active_reports_per_principal: int = Field(default=1, ge=1, le=100)
    hosted_contributions_per_principal_per_day: int = Field(default=8, ge=1, le=1000)
    hosted_corrections_per_principal_per_day: int = Field(default=10, ge=1, le=1000)
    hosted_max_pending_jobs_per_investigation: int = Field(default=2, ge=1, le=100)
    hosted_max_pending_jobs: int = Field(default=8, ge=1, le=10_000)
    # Who may participate (docs/architecture/citizen-platform.md). invited: today's enrolled
    # participants with grants. open: self-registered citizens by policy, only against a
    # database the operator marked open (hosted/environment.py).
    hosted_participation: Literal["invited", "open"] = "invited"
    # Open mode only. Off unless the deployment turns it on; administrators can pause it too.
    hosted_registration_enabled: bool = False
    # Open mode only: the sign-in methods a session may have used, read from the verified ID
    # token's firebase.sign_in_provider. Google only unless the deployment also lists password.
    # It is about this session, not the account: a Google session of an account that also has a
    # password linked passes. Invited participation is Google only whatever this says.
    hosted_sign_in_providers: tuple[Literal["google.com", "password"], ...] = ("google.com",)
    hosted_registrations_per_hour: int = Field(default=60, ge=1, le=10_000)
    hosted_terms_version: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,40}$")
    # A token whose sign-in (auth_time) is older than this is refused, whatever the browser keeps.
    hosted_max_session_age_seconds: int = Field(default=2_592_000, ge=300, le=31_536_000)
    hosted_open_limits: dict[str, tuple[int, int]] = Field(
        default_factory=lambda: dict(DEFAULT_OPEN_LIMITS)
    )
    hosted_open_investigations_per_hour: int = Field(default=20, ge=1, le=10_000)
    hosted_open_comments_per_hour: int = Field(default=300, ge=1, le=100_000)

    @field_validator("hosted_sign_in_providers")
    @classmethod
    def _google_and_each_once(cls, providers: tuple[str, ...]) -> tuple[str, ...]:
        if "google.com" not in providers or len(set(providers)) != len(providers):
            raise ValueError(
                'HOSTED_SIGN_IN_PROVIDERS is ["google.com"] or ["google.com", "password"]'
            )
        return providers

    @field_validator("hosted_open_limits")
    @classmethod
    def _every_kind_once(cls, limits: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        if set(limits) != set(OPEN_LIMIT_KINDS):
            raise ValueError(f"HOSTED_OPEN_LIMITS needs exactly {', '.join(OPEN_LIMIT_KINDS)}")
        for kind, (standard, new) in limits.items():
            if not 1 <= new <= standard <= 1000:
                raise ValueError(
                    f"{kind}: need 1 <= new <= standard <= 1000, got {standard}, {new}"
                )
        return limits


@lru_cache
def get_settings() -> Settings:
    return Settings()
