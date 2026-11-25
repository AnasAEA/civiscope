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


# What a reader of the case may see: the state of the shared update too.
ReaderState = Literal[
    # This receipt's own collection is still waiting or running.
    "collecting",
    # The collection stored no page, so there is nothing to add to the investigation.
    "nothing_to_add",
    # Collected. The investigation update that will include it is waiting, or is retrying.
    # With the worker down it stays here: nothing stored says that the worker is gone.
    "update_queued",
    # An update that includes it is running now.
    "update_running",
    # A finished update included it, and left a version that has its pages.
    "included",
    # The update that included it failed after its attempts, and none is scheduled. NOT final:
    # the next change to the investigation (a contribution, a correction) schedules an update
    # that includes it again.
    "update_failed",
    # No stored state says which. Never shown as included.
    "unknown",
]
# What every owner sees. The update is shared by everyone who adds to the case, so queued,
# running and failed are one "pending": they would show other people's activity and the
# shared queue (Security, #83).
OwnerState = Literal["collecting", "nothing_to_add", "pending", "included", "unknown"]
SHARED_UPDATE_STATES = ("update_queued", "update_running", "update_failed")


class IncludedVersion(BaseModel):
    version_record_id: UUID
    sequence: int


class ReaderDetail(BaseModel):
    """Only for an owner who passes the investigation read check at the time of the read, so it
    repeats what they can already read. Kept apart so a UI can't show it to anyone else."""

    state: ReaderState
    # The version the update left current: the one it published, or the one it started from.
    version: IncludedVersion | None = None
    evidence_request_id: str | None = None


class Incorporation(BaseModel):
    """What happened to this receipt's input after collection, read from stored jobs and
    versions only. The owner's own job, nothing about other contributions or version content."""

    investigation_id: UUID
    state: OwnerState
    # The contribution named an evidence request when it was submitted.
    addresses_request: bool
    # The public reference of the request it named, once the operator has published one. Public
    # by definition, so shown to every owner (Security allowed it once the table exists, #83).
    ref: str | None = None
    reader: ReaderDetail | None = None


class HostedReceiptResponse(ReceiptResponse):
    incorporation: Incorporation | None = None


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
