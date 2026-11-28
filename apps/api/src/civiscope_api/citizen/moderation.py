"""Citizen moderation requests: POST /moderation-requests, GET /me/moderation-requests."""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from civiscope_api import checkpoint_store
from civiscope_api.citizen import limits
from civiscope_api.citizen.policy import CitizenCaller, content_state
from civiscope_api.hosted import admission, audit
from civiscope_api.review.store import ReviewError

RequestKind = Literal["flag", "dispute"]
TargetKind = Literal["investigation", "contribution", "correction", "comment", "moderation_action"]
ReasonCode = Literal["spam", "abuse", "personal_data", "misleading", "wrong_correction", "other"]
RequestState = Literal["open", "actioned", "dismissed", "upheld", "overturned"]

DISPUTE_TARGET_KINDS = frozenset({"correction", "moderation_action"})


class ModerationTarget(BaseModel):
    kind: TargetKind
    id: UUID


class ModerationRequestCreate(BaseModel):
    kind: RequestKind
    target: ModerationTarget
    reason_code: ReasonCode
    note: str | None = None
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{8,128}$")

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed or len(trimmed) > 1000:
            raise ValueError("note must be 1 to 1000 characters when provided")
        return trimmed

    @model_validator(mode="after")
    def check_dispute_target(self) -> "ModerationRequestCreate":
        if self.kind == "dispute" and self.target.kind not in DISPUTE_TARGET_KINDS:
            raise ValueError("Disputes target a correction or moderation action only")
        return self


class ModerationRequestCreated(BaseModel):
    request_id: UUID
    state: RequestState


class MyModerationRequestItem(BaseModel):
    request_id: UUID
    kind: RequestKind
    target: ModerationTarget
    investigation_id: UUID | None
    reason_code: ReasonCode
    note: str | None
    state: RequestState
    resolution_note: str | None
    resolved_at: datetime | None
    created_at: datetime


class MyModerationRequestPage(BaseModel):
    items: list[MyModerationRequestItem]
    next_before: UUID | None


def _payload_fingerprint(body: ModerationRequestCreate) -> str:
    canonical = json.dumps(
        {
            "kind": body.kind,
            "target": {"kind": body.target.kind, "id": str(body.target.id)},
            "reason_code": body.reason_code,
            "note": body.note,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _resolve_moderation_action_target(conn, target_id: UUID, principal_id: UUID) -> UUID:
    """Authorize a citizen referencing a moderation_action (flag or dispute).

    - ``hide``: only the owner of the directly targeted investigation, correction or comment,
      and only while this action is the currently effective hide in the hide/restore dimension.
    - ``lock``: any active citizen, only while this action is the currently effective lock in
      the lock/unlock dimension and the investigation is visible (not hidden).
    - ``restore``, ``unlock``, superseded actions, unauthorized targets and unknown IDs: 404.
    """
    action_row = conn.execute(
        """SELECT id, target_kind, target_id, investigation_id, action
           FROM moderation_actions WHERE id = %s""",
        (target_id,),
    ).fetchone()
    if action_row is None or action_row["action"] not in ("hide", "lock"):
        raise ReviewError(404, "Resource not found")

    target_kind = action_row["target_kind"]
    item_id = action_row["target_id"]
    action = action_row["action"]

    # Share-lock content_states AFTER caller.load(conn, True) (same order as admin.py's
    # FOR UPDATE), so a concurrent restore/unlock/hide/lock commits before we decide.
    state = conn.execute(
        """SELECT hidden, locked FROM content_states
           WHERE target_kind = %s AND target_id = %s FOR SHARE""",
        (target_kind, item_id),
    ).fetchone()
    if state is None:
        raise ReviewError(404, "Resource not found")

    if action == "hide":
        if not state["hidden"]:
            raise ReviewError(404, "Resource not found")
        if target_kind == "investigation":
            owner = conn.execute(
                """SELECT created_by AS owner_id
                   FROM investigation_topics WHERE investigation_id = %s""",
                (item_id,),
            ).fetchone()
        elif target_kind == "correction":
            owner = conn.execute(
                "SELECT author_id AS owner_id FROM corrections WHERE id = %s", (item_id,)
            ).fetchone()
        elif target_kind == "comment":
            owner = conn.execute(
                "SELECT author_id AS owner_id FROM comments WHERE id = %s", (item_id,)
            ).fetchone()
        else:
            owner = None
        if owner is None or owner["owner_id"] != principal_id:
            raise ReviewError(404, "Resource not found")
        dimension = ["hide", "restore"]
    else:
        # lock: only on a visible (not hidden), currently locked investigation.
        if target_kind != "investigation" or not state["locked"] or state["hidden"]:
            raise ReviewError(404, "Resource not found")
        dimension = ["lock", "unlock"]

    latest = conn.execute(
        """SELECT id, action FROM moderation_actions
           WHERE target_kind = %s AND target_id = %s AND action = ANY(%s)
           ORDER BY created_at DESC, id DESC
           LIMIT 1""",
        (target_kind, item_id, dimension),
    ).fetchone()
    if latest is None or latest["id"] != target_id or latest["action"] != action:
        raise ReviewError(404, "Resource not found")

    return action_row["investigation_id"]


def _resolve_visible_target(
    conn,
    target_kind: TargetKind,
    target_id: UUID,
    principal_id: UUID,
    request_kind: RequestKind,
) -> UUID:
    """Return the target's investigation_id if it exists and is authorized, else 404/422."""
    if target_kind == "investigation":
        row = conn.execute("SELECT id FROM investigations WHERE id = %s", (target_id,)).fetchone()
        if row is None or content_state(conn, "investigation", target_id).hidden:
            raise ReviewError(404, "Resource not found")
        return target_id

    if target_kind == "contribution":
        row = conn.execute(
            "SELECT investigation_id FROM contributions WHERE id = %s", (target_id,)
        ).fetchone()
        if row is None or content_state(conn, "investigation", row["investigation_id"]).hidden:
            raise ReviewError(404, "Resource not found")
        return row["investigation_id"]

    if target_kind == "correction":
        row = conn.execute(
            "SELECT investigation_id, action FROM corrections WHERE id = %s", (target_id,)
        ).fetchone()
        if (
            row is None
            or content_state(conn, "investigation", row["investigation_id"]).hidden
            or content_state(conn, "correction", target_id).hidden
        ):
            raise ReviewError(404, "Resource not found")
        # A withdrawal event is already terminal; overturning it cannot restore a rejection.
        if request_kind == "dispute" and row["action"] == "withdraw":
            raise ReviewError(422, "Withdrawal corrections cannot be disputed")
        return row["investigation_id"]

    if target_kind == "comment":
        row = conn.execute(
            "SELECT investigation_id FROM comments WHERE id = %s", (target_id,)
        ).fetchone()
        if (
            row is None
            or content_state(conn, "investigation", row["investigation_id"]).hidden
            or content_state(conn, "comment", target_id).hidden
        ):
            raise ReviewError(404, "Resource not found")
        return row["investigation_id"]

    return _resolve_moderation_action_target(conn, target_id, principal_id)


def install(app: FastAPI, settings, caller_dependency) -> None:
    """Install citizen moderation request routes. Called only with HOSTED_PARTICIPATION=open."""
    Caller = Annotated[CitizenCaller, Depends(caller_dependency)]
    router = APIRouter()

    @app.middleware("http")
    async def moderation_no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/moderation-requests" or request.url.path.startswith(
            "/moderation-requests/"
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @router.post("/moderation-requests", status_code=201)
    def create_moderation_request(
        body: ModerationRequestCreate, caller: Caller
    ) -> ModerationRequestCreated:
        fingerprint = _payload_fingerprint(body)
        with checkpoint_store.connection(settings) as conn:
            # Admission lock comes before any row lock (citizen-platform.md lock order).
            admission.lock(conn)
            principal = caller.load(conn, True)
            existing = conn.execute(
                """SELECT id, payload_fingerprint FROM moderation_requests
                   WHERE requester_id = %s AND idempotency_key = %s""",
                (principal["id"], body.idempotency_key),
            ).fetchone()
            if existing is not None:
                if existing["payload_fingerprint"] != fingerprint:
                    raise ReviewError(409, "Idempotency key payload conflict")
                # Replay returns the original submission state ('open');
                # GET /me/moderation-requests returns the current state.
                return ModerationRequestCreated(request_id=existing["id"], state="open")

            investigation_id = _resolve_visible_target(
                conn, body.target.kind, body.target.id, principal["id"], body.kind
            )
            try:
                limits.admit(conn, settings, principal, "moderation_requests")
            except admission.AdmissionRefused:
                raise ReviewError(429, admission.REFUSED_DETAIL) from None

            request_id = uuid4()
            conn.execute(
                """INSERT INTO moderation_requests
                       (id, kind, requester_id, target_kind, target_id, investigation_id,
                        reason_code, note, idempotency_key, payload_fingerprint)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    request_id,
                    body.kind,
                    principal["id"],
                    body.target.kind,
                    body.target.id,
                    investigation_id,
                    body.reason_code,
                    body.note,
                    body.idempotency_key,
                    fingerprint,
                ),
            )
            audit.record(
                conn,
                "flag.created" if body.kind == "flag" else "dispute.created",
                actor_principal_id=principal["id"],
                investigation_id=investigation_id,
                object_id=request_id,
                detail={
                    "target_kind": body.target.kind,
                    "target_id": str(body.target.id),
                    "reason_code": body.reason_code,
                },
            )
        return ModerationRequestCreated(request_id=request_id, state="open")

    @router.get("/me/moderation-requests")
    def list_my_moderation_requests(
        caller: Caller,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> MyModerationRequestPage:
        with checkpoint_store.connection(settings) as conn:
            principal = caller.load(conn, False)
            rows = conn.execute(
                """SELECT r.id, r.kind, r.target_kind, r.target_id, r.investigation_id,
                          r.reason_code, r.note, r.created_at,
                          coalesce(res.outcome, 'open') AS state,
                          res.note AS resolution_note, res.resolved_at
                   FROM moderation_requests r
                   LEFT JOIN moderation_resolutions res ON res.request_id = r.id
                   WHERE r.requester_id = %(requester)s
                     AND (%(before)s::uuid IS NULL OR (r.created_at, r.id) < (
                          SELECT created_at, id FROM moderation_requests
                          WHERE id = %(before)s AND requester_id = %(requester)s))
                   ORDER BY r.created_at DESC, r.id DESC
                   LIMIT %(limit)s""",
                {"requester": principal["id"], "before": before, "limit": limit + 1},
            ).fetchall()
        items = [
            MyModerationRequestItem(
                request_id=row["id"],
                kind=row["kind"],
                target=ModerationTarget(kind=row["target_kind"], id=row["target_id"]),
                investigation_id=row["investigation_id"],
                reason_code=row["reason_code"],
                note=row["note"],
                state=row["state"],
                resolution_note=row["resolution_note"],
                resolved_at=row["resolved_at"],
                created_at=row["created_at"],
            )
            for row in rows[:limit]
        ]
        return MyModerationRequestPage(
            items=items, next_before=items[-1].request_id if len(rows) > limit else None
        )

    app.include_router(router)
