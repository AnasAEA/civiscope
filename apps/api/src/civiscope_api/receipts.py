"""Private receipt credentials and a deliberately small contributor-facing result."""

import hashlib
import hmac
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from civiscope_api.contracts import InvestigationRunResult

JobStatus = Literal["queued", "running", "succeeded", "partial", "blocked", "failed"]


def receipt_token(receipt_id: UUID, signing_key: str) -> str:
    return hmac.new(signing_key.encode(), f"receipt:{receipt_id}".encode(), "sha256").hexdigest()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ReportAccepted(BaseModel):
    receipt_id: UUID
    private_token: str


class MachineSummary(BaseModel):
    version_id: str
    kind: Literal["machine"] = "machine"
    fixture: bool = True
    artifact_version_ids: list[str]
    titles: list[str | None]
    stop_reason: str
    coverage_limitations: list[str]


class ReceiptResponse(BaseModel):
    receipt_id: UUID
    status: JobStatus
    failure_reason: str | None = None
    machine_version: MachineSummary | None = None


def machine_summary(result: InvestigationRunResult) -> MachineSummary:
    return MachineSummary(
        version_id=result.run_id,
        artifact_version_ids=[artifact.version_id for artifact in result.artifacts],
        titles=[artifact.title for artifact in result.artifacts],
        stop_reason=result.stop_reason.value,
        coverage_limitations=[limitation.detail for limitation in result.coverage_limitations],
    )
