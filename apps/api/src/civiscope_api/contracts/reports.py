"""What a contributor submits. A report is an observation, not a truth claim."""

from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from civiscope_api.contracts.common import (
    ContractModel,
    HttpUrlStr,
    Identifier,
    UtcDatetime,
    derive_id,
)


class ContributorContext(ContractModel):
    """Minimal context about the contributor. Never a name, email address or account handle."""

    session_ref: Identifier = Field(
        description="Opaque pseudonymous reference issued by the API's session layer."
    )
    note: Annotated[str, StringConstraints(max_length=2000)] | None = Field(
        default=None, description="Why the contributor thinks this is worth investigating."
    )
    language: (
        Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")] | None
    ) = None


class ReportSubmission(ContractModel):
    """One contributor observation that may start or extend an investigation.

    Several reports about the same URL stay distinct records. They reuse fetch and analysis work and
    never increase evidence strength.
    """

    collection_id: Identifier
    submitted_url: HttpUrlStr | None = Field(
        default=None,
        description="Kept exactly as submitted. Fetched only if a source policy permits it.",
    )
    excerpt: Annotated[str, StringConstraints(min_length=1, max_length=5000)] | None = Field(
        default=None,
        description="Text the contributor may share, e.g. when the URL is out of scope.",
    )
    contributor: ContributorContext
    claimed_observed_at: UtcDatetime | None = Field(
        default=None,
        description="When the contributor says they saw it. Unverified; not a publication date.",
    )
    idempotency_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,128}$")] = Field(
        description="Chosen by the client; a repeat with the same key returns the same receipt."
    )

    @model_validator(mode="after")
    def _has_material(self) -> Self:
        if self.submitted_url is None and self.excerpt is None:
            raise ValueError("a report needs a submitted_url, an excerpt, or both")
        return self

    def payload_fingerprint(self) -> str:
        """Stable digest of everything except the idempotency key.

        The same key with a different fingerprint is a conflicting request and must be rejected.
        """
        return derive_id("rpt", self.model_dump_json(exclude={"idempotency_key"}))
