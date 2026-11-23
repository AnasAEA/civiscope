"""Evidence requests (#41): what a publication still needs, derived by deterministic rules."""

from civiscope_api.gaps.compare import compare_request_status
from civiscope_api.gaps.contracts import (
    CONTRACT,
    RULES,
    EvidenceRequest,
    EvidenceRequestSet,
    GapState,
    RequestChange,
    RequestComparison,
    RequestKind,
    Unavailable,
)
from civiscope_api.gaps.rules import (
    AddressedContribution,
    Publication,
    derive_requests,
    unavailable,
)

__all__ = [
    "CONTRACT",
    "RULES",
    "AddressedContribution",
    "EvidenceRequest",
    "EvidenceRequestSet",
    "GapState",
    "Publication",
    "RequestChange",
    "RequestComparison",
    "RequestKind",
    "Unavailable",
    "compare_request_status",
    "derive_requests",
    "unavailable",
]
