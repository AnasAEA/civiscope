"""Hosted-only routes: the caller's workspace, their reports and their own receipts.

The investigation routes (corrections, invitations, contributions, versions) are the existing
ones from review/api.py, with the hosted caller in place of a ``prn_`` token.
"""

import hashlib
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Response
from pydantic import BaseModel

from civiscope_api import checkpoint_store
from civiscope_api.checkpoint_corpus import COLLECTION_ID as SYNTHETIC_COLLECTION_ID
from civiscope_api.contracts import ArtifactVersion, ReportSubmission
from civiscope_api.hosted import admission, audit, public_requests
from civiscope_api.hosted.enrollment import EnrolledCaller
from civiscope_api.hosted.sources import PROFILES, profile_for_collection
from civiscope_api.receipts import HostedReceiptResponse, JobStatus
from civiscope_api.review.access import REVIEW_OR_MANAGE_PERMISSIONS
from civiscope_api.review.store import ReviewError, authorize_scope, require_principal
from civiscope_api.settings import Settings

Action = Literal["report", "read", "correct", "endorse", "invite"]
ACTIONS: dict[str, Action] = {
    "report:create": "report",
    "investigation:read": "read",
    "correction:write": "correct",
    "endorsement:write": "endorse",
    "invitation:manage": "invite",
}
Work = Literal["synthetic", "real"]
WORKSPACE_INVESTIGATIONS = 50


def work_of(collection_id: str) -> Work:
    """Synthetic training material lives in its own collection, never mixed with real work. The
    hosted rehearsal fixture is synthetic too, whether or not it is switched on right now."""
    profile = PROFILES.get(collection_id)
    if collection_id == SYNTHETIC_COLLECTION_ID or (profile is not None and profile.fixture):
        return "synthetic"
    return "real"


class CollectionAccess(BaseModel):
    collection_id: str
    work: Work
    actions: list[Action]


class InvestigationAccess(BaseModel):
    investigation_id: UUID
    collection_id: str
    work: Work
    actions: list[Action]


class Workspace(BaseModel):
    principal_id: UUID
    stage: Literal["rehearsal", "release"]
    # read_only: every action but "read" is left out, and the API refuses the writes anyway.
    access_mode: Literal["read_only", "read_write"]
    # False: signed in and enrolled, but not a verified person yet, so every action is refused.
    can_act: bool
    collections: list[CollectionAccess]
    investigations: list[InvestigationAccess]
    # More investigations than WORKSPACE_INVESTIGATIONS are readable; the newest are listed.
    investigations_truncated: bool


class ReceiptItem(BaseModel):
    receipt_id: UUID
    investigation_id: UUID
    kind: Literal["report", "contribution"]
    status: JobStatus
    work: Work
    created_at: datetime


class ReceiptPage(BaseModel):
    items: list[ReceiptItem]
    # Pass as ``before`` for the next page. None on the last page.
    next_before: UUID | None


class HostedReportAccepted(BaseModel):
    receipt_id: UUID
    investigation_id: UUID


class Recipient(BaseModel):
    principal_id: UUID
    label: str | None


def _actions(permissions, mode: str) -> list[Action]:
    actions = {ACTIONS[p] for p in permissions if p in ACTIONS}
    if mode != "read_write":
        actions &= {"read"}
    return sorted(actions)


def _scoped_key(principal_id: UUID, key: str) -> str:
    """Two people can pick the same idempotency key without seeing each other's receipt."""
    return "hosted:" + hashlib.sha256(f"{principal_id}:{key}".encode()).hexdigest()


def install_hosted_routes(app: FastAPI, settings: Settings, caller_dependency) -> None:
    Caller = Annotated[EnrolledCaller, Depends(caller_dependency)]
    router = APIRouter()
    # Invited participation only: the open platform has its own GET /me (citizen/accounts.py),
    # creates investigations instead of submitting reports, and never lists invitees.
    invited = APIRouter()
    mode = settings.hosted_access_mode

    @invited.get("/me")
    def workspace(caller: Caller) -> Workspace:
        with checkpoint_store.connection(settings) as conn:
            principal = require_principal(conn, caller)
            grants = conn.execute(
                """SELECT permission, investigation_id, collection_id FROM principal_permissions
                   WHERE principal_id = %s""",
                (principal["id"],),
            ).fetchall()
            by_collection: dict[str, set[str]] = {}
            by_investigation: dict[UUID, set[str]] = {}
            for grant in grants:
                if grant["collection_id"]:
                    by_collection.setdefault(grant["collection_id"], set()).add(grant["permission"])
                else:
                    by_investigation.setdefault(grant["investigation_id"], set()).add(
                        grant["permission"]
                    )
            readable = [c for c, p in by_collection.items() if "investigation:read" in p]
            rows = conn.execute(
                """SELECT id, collection_id FROM investigations
                   WHERE id = ANY(%s) OR collection_id = ANY(%s)
                   ORDER BY created_at DESC, id LIMIT %s""",
                (list(by_investigation), readable, WORKSPACE_INVESTIGATIONS + 1),
            ).fetchall()
        can_act = principal["kind"] == "human" and principal["identity_verified"]
        investigations = []
        for row in rows[:WORKSPACE_INVESTIGATIONS]:
            permissions = by_investigation.get(row["id"], set()) | by_collection.get(
                row["collection_id"], set()
            )
            if "investigation:read" in permissions:
                investigations.append(
                    InvestigationAccess(
                        investigation_id=row["id"],
                        collection_id=row["collection_id"],
                        work=work_of(row["collection_id"]),
                        actions=_actions(permissions, mode) if can_act else [],
                    )
                )
        return Workspace(
            principal_id=principal["id"],
            stage=settings.hosted_release_stage,
            access_mode=mode,
            can_act=can_act,
            collections=[
                CollectionAccess(
                    collection_id=collection_id,
                    work=work_of(collection_id),
                    actions=_actions(permissions, mode) if can_act else [],
                )
                for collection_id, permissions in sorted(by_collection.items())
            ],
            investigations=investigations,
            investigations_truncated=len(rows) > WORKSPACE_INVESTIGATIONS,
        )

    @router.get("/me/receipts")
    def my_receipts(
        caller: Caller,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> ReceiptPage:
        with checkpoint_store.connection(settings) as conn:
            principal = require_principal(conn, caller)
            rows = checkpoint_store.owned_receipts(conn, principal["id"], before, limit + 1)
        items = [
            ReceiptItem(
                receipt_id=row["receipt_id"],
                investigation_id=row["investigation_id"],
                kind=row["kind"],
                status=row["status"],
                work=work_of(row["collection_id"]),
                created_at=row["created_at"],
            )
            for row in rows[:limit]
        ]
        return ReceiptPage(
            items=items, next_before=items[-1].receipt_id if len(rows) > limit else None
        )

    @invited.post("/reports", status_code=202)
    def submit_report(
        report: ReportSubmission, caller: Caller, response: Response
    ) -> HostedReportAccepted:
        profile = profile_for_collection(settings, report.collection_id)
        if report.excerpt is not None:
            # An excerpt is text nobody collected; hosted reports point at a page instead.
            raise ReviewError(422, "Hosted reports take a page URL, not an excerpt")
        if profile is None or not profile.accepts_seed(report.submitted_url):
            raise ReviewError(422, "URL is outside the collection's source profile")
        assert settings.receipt_signing_key is not None
        with checkpoint_store.connection(settings) as conn:
            # Before any row lock of this transaction, see hosted/admission.py.
            admission.lock(conn)
            principal = require_principal(conn, caller, lock=True)
            granted = conn.execute(
                """SELECT 1 FROM principal_permissions WHERE principal_id = %s
                   AND collection_id = %s AND permission = 'report:create' FOR SHARE""",
                (principal["id"], report.collection_id),
            ).fetchone()
            if principal["kind"] != "human" or not principal["identity_verified"]:
                raise ReviewError(403, "Verified human identity required")
            if granted is None:
                raise ReviewError(403, "Operation permission required")
            try:
                accepted = checkpoint_store.intake(
                    conn,
                    report,
                    settings.receipt_signing_key.get_secret_value(),
                    attribution=checkpoint_store.BootstrapAttribution(
                        principal["id"], principal["id"], kind="hosted_identity"
                    ),
                    hosted_profile=profile,
                    scoped_key=_scoped_key(principal["id"], report.idempotency_key),
                    admit=lambda: admission.admit_report(conn, settings, principal["id"]),
                )
            except checkpoint_store.IdempotencyConflict:
                raise ReviewError(409, "Idempotency key payload conflict") from None
            except admission.AdmissionRefused:
                raise ReviewError(429, admission.REFUSED_DETAIL) from None
            except ValueError:
                raise ReviewError(422, "URL is outside the collection's source profile") from None
            investigation_id = conn.execute(
                """SELECT n.investigation_id FROM receipts c
                   JOIN contributions n ON n.report_id = c.report_id WHERE c.id = %s""",
                (accepted.receipt_id,),
            ).fetchone()["investigation_id"]
            if not audit.recorded(conn, accepted.receipt_id):
                audit.record(
                    conn,
                    "report.accepted",
                    actor_principal_id=principal["id"],
                    investigation_id=investigation_id,
                    object_id=accepted.receipt_id,
                    detail={"collection_id": report.collection_id},
                )
        response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
        return HostedReportAccepted(
            receipt_id=accepted.receipt_id, investigation_id=investigation_id
        )

    @router.get("/receipts/{receipt_id}")
    def receipt(receipt_id: UUID, caller: Caller) -> HostedReceiptResponse:
        with checkpoint_store.connection(settings) as conn:
            principal = require_principal(conn, caller)

            def can_read(investigation_id: UUID) -> bool:
                """The investigation read route's own check, answered instead of raised."""
                try:
                    caller.authorize(conn, investigation_id, None)
                except ReviewError as error:
                    if error.status in (403, 404):
                        return False
                    raise
                return True

            found = checkpoint_store.owned_receipt_detail(
                conn, receipt_id, principal["id"], can_read
            )
        if found is None:
            raise ReviewError(404, "Receipt not found")
        return found

    @router.get("/receipts/{receipt_id}/artifacts/{version_id}")
    def receipt_artifact(
        receipt_id: UUID, version_id: Annotated[str, Path(max_length=128)], caller: Caller
    ) -> ArtifactVersion:
        with checkpoint_store.connection(settings) as conn:
            principal = require_principal(conn, caller)
            found = checkpoint_store.owned_receipt_artifact(
                conn, receipt_id, principal["id"], version_id
            )
        if found is None:
            raise ReviewError(404, "Artifact not found")
        return found

    @router.get("/public-requests/{ref}")
    def public_request(ref: str, caller: Caller) -> public_requests.PublicRequest:
        """What the caller may do about a published request. Sign-in and enrollment come first
        (401/403); after that, unknown, malformed, withdrawn and not-yours are one 404."""
        not_found = ReviewError(404, "Resource not found")
        with checkpoint_store.connection(settings) as conn:
            principal = require_principal(conn, caller)
            found = public_requests.live(conn, ref)
            if found is None:
                raise not_found
            investigation_id = found["investigation_id"]
            request_id = found["evidence_request_id"]
            try:
                investigation, _, permissions = caller.authorize(conn, investigation_id, None)
            except ReviewError as error:
                if error.status not in (403, 404):
                    raise
                investigation, permissions = None, set()
            reader = investigation is not None
            invited = False
            open_mode = settings.hosted_participation == "open"
            if open_mode:
                if not reader:
                    raise not_found
            else:
                if mode == "read_write":
                    case = (
                        investigation
                        or conn.execute(
                            "SELECT id, collection_id FROM investigations WHERE id = %s",
                            (investigation_id,),
                        ).fetchone()
                    )
                    invited = public_requests.invited(conn, principal["id"], case, request_id)
                if not reader and not invited:
                    raise not_found
            locked = False
            if open_mode:
                from civiscope_api.citizen import policy

                locked = policy.content_state(conn, "investigation", investigation_id).locked
            gap = public_requests.gap_now(
                conn, investigation_id, request_id, include_claims=settings.claim_evidence_requests
            )
        actions: list[public_requests.Action] = ["read"] if reader else []
        if gap == "open" and mode == "read_write":
            if open_mode:
                if not locked:
                    actions.append("contribute")
            else:
                if reader and "invitation:manage" in permissions:
                    actions.append("invite")
                if invited:
                    actions.append("contribute")
        return public_requests.PublicRequest(
            ref=ref,
            investigation_id=investigation_id,
            evidence_request_id=request_id,
            gap=gap,
            actions=actions,
        )

    @invited.get("/investigations/{investigation_id}/recipients")
    def recipients(investigation_id: UUID, caller: Caller) -> dict[str, list[Recipient]]:
        """Who a manager can invite: enrolled participants of the collection who hold no review
        or management grant here. Labels are the operator's aliases, never an address."""
        with checkpoint_store.connection(settings) as conn:
            investigation, _, _ = authorize_scope(
                conn, caller, investigation_id, permission="invitation:manage"
            )
            rows = conn.execute(
                """SELECT p.id AS principal_id, i.label FROM principals p
                   JOIN principal_identities i ON i.principal_id = p.id AND i.revoked_at IS NULL
                   WHERE p.enabled AND p.identity_verified AND p.kind = 'human'
                     AND EXISTS (SELECT 1 FROM principal_permissions g WHERE g.principal_id = p.id
                                 AND g.collection_id = %(collection)s
                                 AND g.permission = 'report:create')
                     AND NOT EXISTS (SELECT 1 FROM principal_permissions g
                                     WHERE g.principal_id = p.id
                                     AND (g.investigation_id = %(investigation)s
                                          OR g.collection_id = %(collection)s)
                                     AND g.permission = ANY(%(review)s))
                   ORDER BY i.label NULLS LAST, p.id LIMIT 200""",
                {
                    "collection": investigation["collection_id"],
                    "investigation": investigation_id,
                    "review": list(REVIEW_OR_MANAGE_PERMISSIONS),
                },
            ).fetchall()
        return {"items": [Recipient(**row) for row in rows]}

    app.include_router(router)
    if settings.hosted_participation == "invited":
        app.include_router(invited)
