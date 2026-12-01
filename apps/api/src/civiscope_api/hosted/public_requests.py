"""Public request references (``prq_``), as agreed on #76 with Security, the web app and the
portal: the operator publishes one per (case, request), the public catalog carries it, and a
signed-in participant resolves it here to what they may do.

A reference grants nothing. Resolving it needs the usual workload, sign-in and enrollment, then
``investigation:read`` on the case, or being the named recipient of a live invitation bound to
that request. Every other case is the same 404 as an unknown reference.
"""

import base64
import re
import secrets
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from civiscope_api.gaps.store import read_current_requests
from civiscope_api.review.access import (
    MAX_CONTRIBUTIONS_PER_INVITATION,
    _contributor_only,
    _issuer_still_authorized,
)

REF = re.compile(r"prq_[a-z2-7]{26}")
REQUEST_ID = re.compile(r"erq_[0-9a-f]{32}")

Gap = Literal["open", "resolved", "withdrawn", "unknown"]
Action = Literal["read", "invite", "contribute"]


class PublicRequest(BaseModel):
    ref: str
    investigation_id: UUID
    evidence_request_id: str
    gap: Gap
    actions: list[Action]


def new_ref() -> str:
    """128 random bits, 26 lowercase base32 characters. Nothing in it comes from the case."""
    return "prq_" + base64.b32encode(secrets.token_bytes(16)).decode().rstrip("=").lower()


def live(conn, ref: str) -> dict | None:
    """The case and request a published reference names. None when malformed, unknown or
    withdrawn, so a caller can't tell those apart."""
    if not REF.fullmatch(ref):
        return None
    return conn.execute(
        """SELECT investigation_id, evidence_request_id FROM public_request_refs
           WHERE ref = %s AND withdrawn_at IS NULL""",
        (ref,),
    ).fetchone()


def ref_for(conn, investigation_id: UUID, evidence_request_id: str | None) -> str | None:
    """The published reference of a request, for a receipt. None if there is none (yet)."""
    if evidence_request_id is None:
        return None
    row = conn.execute(
        """SELECT ref FROM public_request_refs WHERE investigation_id = %s
           AND evidence_request_id = %s AND withdrawn_at IS NULL""",
        (investigation_id, evidence_request_id),
    ).fetchone()
    return row["ref"] if row else None


def gap_now(conn, investigation_id: UUID, evidence_request_id: str, *, include_claims: bool) -> Gap:
    """The request's gap in the case's current requests. A request that is no longer derived
    from the current version is ``withdrawn``; no readable request set is ``unknown``."""
    requests, _, _ = read_current_requests(conn, investigation_id, include_claims=include_claims)
    if requests is None or requests.state != "available":
        return "unknown"
    for request in requests.requests:
        if request.request_id == evidence_request_id:
            return request.gap.state
    return "withdrawn"


def invited(conn, principal_id: UUID, investigation: dict, evidence_request_id: str) -> bool:
    """The caller is the named recipient of an invitation bound to this request that a
    contribution could use right now: the same checks ``submit_contribution`` makes, without
    using it. Read-write mode only (the read-only login can't read invitations)."""
    rows = conn.execute(
        """SELECT i.issued_by_principal_id,
                  (SELECT count(*) FROM contributions c
                   WHERE c.investigation_id = i.investigation_id
                     AND c.invitation_id = i.id) AS used
           FROM invitation_capabilities i
           WHERE i.investigation_id = %s AND i.evidence_request_id = %s
             AND i.recipient_principal_id = %s
             AND i.revoked_at IS NULL AND i.expires_at > clock_timestamp()""",
        (investigation["id"], evidence_request_id, principal_id),
    ).fetchall()
    usable = [row for row in rows if row["used"] < MAX_CONTRIBUTIONS_PER_INVITATION]
    if not usable or not _contributor_only(conn, principal_id, investigation):
        return False
    return any(
        _issuer_still_authorized(conn, row["issued_by_principal_id"], investigation)
        for row in usable
    )
