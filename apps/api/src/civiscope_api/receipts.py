"""Private receipt credentials and a deliberately small contributor-facing result."""

import hashlib
import hmac
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from civiscope_api.contracts import (
    ConnectorKind,
    InvestigationRunResult,
    MachineInvestigationVersion,
)

JobStatus = Literal["queued", "running", "succeeded", "partial", "blocked", "failed"]


def receipt_token(receipt_id: UUID, signing_key: str) -> str:
    return hmac.new(signing_key.encode(), f"receipt:{receipt_id}".encode(), "sha256").hexdigest()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class ReportAccepted(BaseModel):
    receipt_id: UUID
    private_token: str


class StoredPage(BaseModel):
    """How one stored page entered a run. Observed by the collector, not claimed by the page."""

    version_id: str
    requested_url: str
    source_url: str
    discovered_from_url: str | None
    discovery_method: str
    depth: int
    fetched_at: datetime
    content_digest: str


class MachineSummary(BaseModel):
    version_id: str
    kind: Literal["machine"] = "machine"
    fixture: bool = True
    artifact_version_ids: list[str]
    pages: list[StoredPage]
    titles: list[str | None]
    stop_reason: str
    coverage_limitations: list[str]


class ReceiptResponse(BaseModel):
    receipt_id: UUID
    status: JobStatus
    failure_reason: str | None = None
    machine_version: MachineSummary | None = None
    investigation: MachineInvestigationVersion | None = None


def stored_pages(result: InvestigationRunResult) -> list[StoredPage]:
    """One entry per fetched and extracted page, in collection order."""
    return [
        StoredPage(
            version_id=acquisition.artifact_version_id,
            requested_url=acquisition.requested_url,
            source_url=acquisition.final_url,
            discovered_from_url=acquisition.discovery_parent_url,
            discovery_method=acquisition.discovery_method.value,
            depth=acquisition.depth,
            fetched_at=acquisition.collected_at,
            content_digest=acquisition.content_digest,
        )
        for acquisition in result.acquisitions
        if acquisition.artifact_version_id is not None
    ]


def machine_summary(result: InvestigationRunResult) -> MachineSummary:
    return MachineSummary(
        version_id=result.run_id,
        fixture=not any(
            artifact.provenance.connector == ConnectorKind.PUBLIC for artifact in result.artifacts
        ),
        artifact_version_ids=[artifact.version_id for artifact in result.artifacts],
        pages=stored_pages(result),
        titles=[artifact.title for artifact in result.artifacts],
        stop_reason=result.stop_reason.value,
        coverage_limitations=[limitation.detail for limitation in result.coverage_limitations],
    )
