"""Correction requests and safe audit records, separate from machine output."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.common import (
    ContractModel,
    Identifier,
    UtcDatetime,
    content_fingerprint,
)

Action = Literal["reject", "withdraw", "supersede"]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
IdempotencyKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,128}$")]
Revision = Annotated[int, Field(ge=0, strict=True)]


class CorrectionRequest(ContractModel):
    action: Action
    target_version_record_id: UUID
    relationship_id: Identifier
    prior_correction_id: UUID | None = None
    reason: Reason
    expected_machine_version_id: Identifier
    expected_revision: Revision
    idempotency_key: IdempotencyKey

    @model_validator(mode="after")
    def valid_predecessor(self) -> Self:
        if (self.action == "reject") != (self.prior_correction_id is None):
            raise ValueError("Only withdrawal or supersession requires a prior correction")
        return self

    def fingerprint(self) -> str:
        return content_fingerprint(
            "correction", self.model_dump(mode="json", exclude={"idempotency_key"})
        )


class CorrectionEvent(ContractModel):
    correction_id: UUID
    investigation_id: UUID
    action: Action
    target_version_record_id: UUID
    relationship_id: Identifier
    prior_correction_id: UUID | None
    reason: Reason
    author_id: UUID
    created_at: UtcDatetime
    accepted_revision: Revision
    active: bool
    successor_id: UUID | None


class CorrectionAccepted(ContractModel):
    correction: CorrectionEvent
    update_pending: Literal[True] = True
