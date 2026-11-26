"""Administration and moderation routes (/admin/...) for the open citizen platform."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Query, Request
from pydantic import BaseModel, field_validator, model_validator

from civiscope_api import checkpoint_store
from civiscope_api.citizen import controls, handles, policy
from civiscope_api.citizen.policy import CitizenCaller
from civiscope_api.hosted import audit
from civiscope_api.review.store import ReviewError

AccountStatus = Literal["active", "suspended", "closed", "disabled"]
AccountType = Literal["citizen", "administrator"]
EnrollmentKind = Literal["operator", "self_service"]
QueueStateFilter = Literal[
    "open", "resolved", "actioned", "dismissed", "upheld", "overturned", "all"
]
RequestKind = Literal["flag", "dispute"]
RequestOutcome = Literal["actioned", "dismissed", "upheld", "overturned"]
ActionTargetKind = Literal["investigation", "correction", "comment"]
ModerationActionKind = Literal["hide", "restore", "lock", "unlock"]

FLAG_OUTCOMES = frozenset({"actioned", "dismissed"})
DISPUTE_OUTCOMES = frozenset({"upheld", "overturned", "dismissed"})
REVERSE_ACTION: dict[str, ModerationActionKind] = {
    "hide": "restore",
    "restore": "hide",
    "lock": "unlock",
    "unlock": "lock",
}
ACTION_AUDIT: dict[str, str] = {
    "hide": "content.hidden",
    "restore": "content.restored",
    "lock": "investigation.locked",
    "unlock": "investigation.unlocked",
}

ACCOUNT_STATUS_SQL = f"""CASE
    WHEN p.closed_at IS NOT NULL THEN 'closed'
    WHEN NOT p.enabled THEN 'disabled'
    WHEN {policy.SUSPENSION_IN_FORCE} THEN 'suspended'
    ELSE 'active'
END"""

ACCOUNT_TYPE_SQL = """CASE
    WHEN EXISTS (SELECT 1 FROM citizen_admin_grants g WHERE g.principal_id = p.id)
    THEN 'administrator'
    ELSE 'citizen'
END"""


def _trimmed(value: str, *, max_len: int, field_name: str) -> str:
    text = value.strip()
    if not text or len(text) > max_len:
        raise ValueError(f"{field_name} must be 1 to {max_len} characters")
    return text


class HandleRef(BaseModel):
    handle: str


class AdminAccountItem(BaseModel):
    principal_id: UUID
    handle: str
    account_type: AccountType
    enrollment: EnrollmentKind
    status: AccountStatus
    created_at: datetime
    open_requests: int


class AdminAccountPage(BaseModel):
    items: list[AdminAccountItem]
    next_before: UUID | None


class RestrictionItem(BaseModel):
    restriction_id: UUID
    kind: Literal["suspended", "restricted"]
    reason_code: str
    note: str
    ends_at: datetime | None
    actor: HandleRef
    created_at: datetime
    lifted_at: datetime | None
    lifted_by: HandleRef | None


class ActivityCounts(BaseModel):
    investigations: int
    contributions: int
    corrections: int
    comments: int
    moderation_requests: int


class AdminAccountDetail(AdminAccountItem):
    restrictions: list[RestrictionItem]
    activity_counts: ActivityCounts


class RestrictionCreate(BaseModel):
    kind: str
    reason_code: str
    note: str
    ends_at: datetime | None = None

    @field_validator("kind")
    @classmethod
    def check_kind(cls, value: str) -> str:
        if value != "suspended":
            raise ValueError("Only suspended restrictions are supported in P0")
        return value

    @field_validator("reason_code")
    @classmethod
    def check_reason_code(cls, value: str) -> str:
        return _trimmed(value, max_len=40, field_name="reason_code")

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str) -> str:
        return _trimmed(value, max_len=1000, field_name="note")

    @field_validator("ends_at")
    @classmethod
    def check_ends_at(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("ends_at must include a timezone offset")
        if value <= datetime.now(UTC):
            raise ValueError("ends_at must be in the future")
        return value


class RestrictionCreated(BaseModel):
    restriction_id: UUID


class LiftRestrictionBody(BaseModel):
    note: str

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str) -> str:
        return _trimmed(value, max_len=1000, field_name="note")


class TargetRef(BaseModel):
    kind: str
    id: UUID


class TargetSummary(BaseModel):
    title: str | None = None
    excerpt: str | None = None
    author: HandleRef | None = None
    hidden: bool = False
    locked: bool = False


class ResolutionInfo(BaseModel):
    outcome: RequestOutcome
    note: str
    resolved_by: HandleRef
    resolved_at: datetime


class AdminModerationRequestItem(BaseModel):
    request_id: UUID
    kind: RequestKind
    target: TargetRef
    investigation_id: UUID | None
    reason_code: str
    note: str | None
    reporter: HandleRef
    state: Literal["open", "actioned", "dismissed", "upheld", "overturned"]
    resolution: ResolutionInfo | None
    target_summary: TargetSummary
    created_at: datetime


class AdminModerationRequestPage(BaseModel):
    items: list[AdminModerationRequestItem]
    next_before: UUID | None


class ResolveModerationRequestBody(BaseModel):
    outcome: RequestOutcome
    note: str

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str) -> str:
        return _trimmed(value, max_len=1000, field_name="note")


class ActionTarget(BaseModel):
    kind: ActionTargetKind
    id: UUID


class ModerationActionCreate(BaseModel):
    target: ActionTarget
    action: ModerationActionKind
    reason_code: str
    note: str
    request_id: UUID | None = None

    @field_validator("reason_code")
    @classmethod
    def check_reason_code(cls, value: str) -> str:
        return _trimmed(value, max_len=40, field_name="reason_code")

    @field_validator("note")
    @classmethod
    def check_note(cls, value: str) -> str:
        return _trimmed(value, max_len=1000, field_name="note")

    @model_validator(mode="after")
    def check_action_target(self) -> "ModerationActionCreate":
        if self.action in ("lock", "unlock") and self.target.kind != "investigation":
            raise ValueError("Lock and unlock apply to investigations only")
        return self


class ModerationActionCreated(BaseModel):
    action_id: UUID


class AdminModerationActionItem(BaseModel):
    action_id: UUID
    target: ActionTarget
    investigation_id: UUID
    action: ModerationActionKind
    reason_code: str
    note: str
    actor: HandleRef
    request_id: UUID | None
    created_at: datetime
    target_summary: TargetSummary


class AdminModerationActionPage(BaseModel):
    items: list[AdminModerationActionItem]
    next_before: UUID | None


class AuditEventItem(BaseModel):
    event_id: UUID
    occurred_at: datetime
    actor: Literal["operator"] | HandleRef
    action: str
    investigation_id: UUID | None
    object_id: UUID | None
    detail: dict[str, Any]


class AuditEventPage(BaseModel):
    items: list[AuditEventItem]
    next_before: UUID | None


class ControlUpdateBody(BaseModel):
    enabled: bool


def _optional_handles(conn, principal_ids) -> dict[UUID, str]:
    wanted = {pid for pid in principal_ids if pid is not None}
    if not wanted:
        return {}
    rows = conn.execute(
        "SELECT principal_id, handle FROM principal_handles WHERE principal_id = ANY(%s)",
        (list(wanted),),
    ).fetchall()
    return {row["principal_id"]: row["handle"] for row in rows}


def _excerpt(text: str | None) -> str | None:
    if text is None:
        return None
    if len(text) <= 200:
        return text
    return text[:197] + "..."


def _target_summary(conn, target_kind: str, target_id: UUID) -> TargetSummary:
    if target_kind == "investigation":
        row = conn.execute(
            """SELECT i.seed_url, t.title, t.created_by
               FROM investigations i
               LEFT JOIN investigation_topics t ON t.investigation_id = i.id
               WHERE i.id = %s""",
            (target_id,),
        ).fetchone()
        state = policy.content_state(conn, "investigation", target_id)
        if row is None:
            return TargetSummary(hidden=state.hidden, locked=state.locked)
        found = _optional_handles(conn, [row["created_by"]])
        author = HandleRef(handle=found[row["created_by"]]) if row["created_by"] in found else None
        return TargetSummary(
            title=row["title"],
            excerpt=_excerpt(row["seed_url"]),
            author=author,
            hidden=state.hidden,
            locked=state.locked,
        )

    if target_kind == "contribution":
        row = conn.execute(
            """SELECT c.investigation_id, c.contributor_principal_id, r.submitted_url, t.title
               FROM contributions c
               JOIN reports r ON r.id = c.report_id
               LEFT JOIN investigation_topics t ON t.investigation_id = c.investigation_id
               WHERE c.id = %s""",
            (target_id,),
        ).fetchone()
        if row is None:
            return TargetSummary()
        state = policy.content_state(conn, "investigation", row["investigation_id"])
        found = _optional_handles(conn, [row["contributor_principal_id"]])
        pid = row["contributor_principal_id"]
        author = HandleRef(handle=found[pid]) if pid in found else None
        return TargetSummary(
            title=row["title"],
            excerpt=_excerpt(row["submitted_url"]),
            author=author,
            hidden=state.hidden,
            locked=state.locked,
        )

    if target_kind == "correction":
        row = conn.execute(
            """SELECT c.reason, c.author_id, t.title
               FROM corrections c
               LEFT JOIN investigation_topics t ON t.investigation_id = c.investigation_id
               WHERE c.id = %s""",
            (target_id,),
        ).fetchone()
        state = policy.content_state(conn, "correction", target_id)
        if row is None:
            return TargetSummary(hidden=state.hidden, locked=state.locked)
        found = _optional_handles(conn, [row["author_id"]])
        author = HandleRef(handle=found[row["author_id"]]) if row["author_id"] in found else None
        return TargetSummary(
            title=row["title"],
            excerpt=_excerpt(row["reason"]),
            author=author,
            hidden=state.hidden,
            locked=state.locked,
        )

    if target_kind == "comment":
        row = conn.execute(
            """SELECT c.body, c.author_id, t.title
               FROM comments c
               LEFT JOIN investigation_topics t ON t.investigation_id = c.investigation_id
               WHERE c.id = %s""",
            (target_id,),
        ).fetchone()
        state = policy.content_state(conn, "comment", target_id)
        if row is None:
            return TargetSummary(hidden=state.hidden, locked=state.locked)
        found = _optional_handles(conn, [row["author_id"]])
        author = HandleRef(handle=found[row["author_id"]]) if row["author_id"] in found else None
        return TargetSummary(
            title=row["title"],
            excerpt=_excerpt(row["body"]),
            author=author,
            hidden=state.hidden,
            locked=state.locked,
        )

    if target_kind == "moderation_action":
        row = conn.execute(
            """SELECT action, target_kind, target_id, note, actor_id
               FROM moderation_actions WHERE id = %s""",
            (target_id,),
        ).fetchone()
        if row is None:
            return TargetSummary()
        state = policy.content_state(conn, row["target_kind"], row["target_id"])
        found = _optional_handles(conn, [row["actor_id"]])
        author = HandleRef(handle=found[row["actor_id"]]) if row["actor_id"] in found else None
        return TargetSummary(
            title=f"{row['action']} {row['target_kind']}",
            excerpt=_excerpt(row["note"]),
            author=author,
            hidden=state.hidden,
            locked=state.locked,
        )

    return TargetSummary()


def _resolve_action_target(conn, target_kind: ActionTargetKind, target_id: UUID) -> UUID:
    if target_kind == "investigation":
        row = conn.execute("SELECT id FROM investigations WHERE id = %s", (target_id,)).fetchone()
        if row is None:
            raise ReviewError(404, "Resource not found")
        return target_id
    if target_kind == "correction":
        row = conn.execute(
            "SELECT investigation_id FROM corrections WHERE id = %s", (target_id,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT investigation_id FROM comments WHERE id = %s", (target_id,)
        ).fetchone()
    if row is None:
        raise ReviewError(404, "Resource not found")
    return row["investigation_id"]


def _apply_moderation_action(
    conn,
    *,
    actor_id: UUID,
    target_kind: ActionTargetKind,
    target_id: UUID,
    investigation_id: UUID,
    action: ModerationActionKind,
    reason_code: str,
    note: str,
    request_id: UUID | None = None,
) -> UUID:
    """Write a moderation action, update content_states and record the audit row in one txn."""
    # Lock an existing state row so concurrent actions on the same target serialize cleanly.
    conn.execute(
        "SELECT 1 FROM content_states WHERE target_kind = %s AND target_id = %s FOR UPDATE",
        (target_kind, target_id),
    )
    action_id = uuid4()
    conn.execute(
        """INSERT INTO moderation_actions
               (id, target_kind, target_id, investigation_id, action, reason_code, note,
                actor_id, request_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            action_id,
            target_kind,
            target_id,
            investigation_id,
            action,
            reason_code,
            note,
            actor_id,
            request_id,
        ),
    )
    hidden = action == "hide"
    locked = action == "lock"
    conn.execute(
        """INSERT INTO content_states (target_kind, target_id, hidden, locked, last_action_id)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (target_kind, target_id) DO UPDATE SET
               hidden = CASE WHEN %s IN ('hide', 'restore') THEN EXCLUDED.hidden
                             ELSE content_states.hidden END,
               locked = CASE WHEN %s IN ('lock', 'unlock') THEN EXCLUDED.locked
                             ELSE content_states.locked END,
               last_action_id = EXCLUDED.last_action_id""",
        (target_kind, target_id, hidden, locked, action_id, action, action),
    )
    detail: dict[str, Any] = {
        "target_kind": target_kind,
        "target_id": str(target_id),
        "action": action,
        "reason_code": reason_code,
    }
    if request_id is not None:
        detail["request_id"] = str(request_id)
    audit.record(
        conn,
        ACTION_AUDIT[action],
        actor_principal_id=actor_id,
        investigation_id=investigation_id,
        object_id=action_id,
        detail=detail,
    )
    return action_id


def _correction_is_active(conn, correction_id: UUID) -> bool:
    """Walk the linear successor chain to its head and return whether the rejection still holds."""
    row = conn.execute(
        """WITH RECURSIVE chain AS (
               SELECT id, investigation_id, action
               FROM corrections
               WHERE id = %s
               UNION ALL
               SELECT c.id, c.investigation_id, c.action
               FROM corrections c
               JOIN chain ch ON c.prior_correction_id = ch.id
                            AND c.investigation_id = ch.investigation_id
           )
           SELECT ch.action IN ('reject', 'supersede') AS active
           FROM chain ch
           WHERE NOT EXISTS (
               SELECT 1 FROM corrections s
               WHERE s.prior_correction_id = ch.id
                 AND s.investigation_id = ch.investigation_id
           )
           LIMIT 1""",
        (correction_id,),
    ).fetchone()
    return bool(row and row["active"])


def install(app: FastAPI, settings, caller_dependency) -> None:
    """Install /admin/... routes. Called only with HOSTED_PARTICIPATION=open."""
    Caller = Annotated[CitizenCaller, Depends(caller_dependency)]
    router = APIRouter(prefix="/admin")

    @app.middleware("http")
    async def admin_no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/admin" or request.url.path.startswith("/admin/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/accounts")
    def list_accounts(
        caller: Caller,
        status: AccountStatus | None = None,
        handle: str | None = None,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> AdminAccountPage:
        trimmed_handle = handle.strip() if handle is not None else None
        if trimmed_handle == "":
            trimmed_handle = None
        with checkpoint_store.connection(settings) as conn:
            policy.require_admin(conn, caller, "admin:accounts", write=False)
            rows = conn.execute(
                f"""WITH accounts AS (
                        SELECT p.id AS principal_id, h.handle, p.enrollment, p.created_at,
                               {ACCOUNT_TYPE_SQL} AS account_type,
                               {ACCOUNT_STATUS_SQL} AS status,
                               (SELECT count(*) FROM moderation_requests r
                                LEFT JOIN moderation_resolutions res ON res.request_id = r.id
                                WHERE r.requester_id = p.id AND res.request_id IS NULL)
                                   AS open_requests
                        FROM principals p
                        JOIN principal_handles h ON h.principal_id = p.id
                        WHERE p.kind = 'human'
                    )
                    SELECT * FROM accounts a
                    WHERE (%(status)s::text IS NULL OR a.status = %(status)s)
                      AND (%(handle)s::text IS NULL OR a.handle = %(handle)s)
                      AND (%(before)s::uuid IS NULL OR (a.created_at, a.principal_id) < (
                           SELECT created_at, id FROM principals WHERE id = %(before)s))
                    ORDER BY a.created_at DESC, a.principal_id DESC
                    LIMIT %(limit)s""",
                {
                    "status": status,
                    "handle": trimmed_handle,
                    "before": before,
                    "limit": limit + 1,
                },
            ).fetchall()
        items = [AdminAccountItem(**row) for row in rows[:limit]]
        return AdminAccountPage(
            items=items, next_before=items[-1].principal_id if len(rows) > limit else None
        )

    @router.get("/accounts/{principal_id}")
    def get_account(principal_id: UUID, caller: Caller) -> AdminAccountDetail:
        with checkpoint_store.connection(settings) as conn:
            policy.require_admin(conn, caller, "admin:accounts", write=False)
            row = conn.execute(
                f"""SELECT p.id AS principal_id, h.handle, p.enrollment, p.created_at,
                           {ACCOUNT_TYPE_SQL} AS account_type,
                           {ACCOUNT_STATUS_SQL} AS status,
                           (SELECT count(*) FROM moderation_requests r
                            LEFT JOIN moderation_resolutions res ON res.request_id = r.id
                            WHERE r.requester_id = p.id AND res.request_id IS NULL)
                               AS open_requests
                    FROM principals p
                    JOIN principal_handles h ON h.principal_id = p.id
                    WHERE p.id = %s AND p.kind = 'human'""",
                (principal_id,),
            ).fetchone()
            if row is None:
                raise ReviewError(404, "Resource not found")

            restriction_rows = conn.execute(
                """SELECT id, kind, reason_code, note, ends_at, actor_id, created_at,
                          lifted_at, lifted_by
                   FROM account_restrictions
                   WHERE principal_id = %s
                   ORDER BY created_at DESC, id DESC""",
                (principal_id,),
            ).fetchall()
            actor_ids = {r["actor_id"] for r in restriction_rows} | {
                r["lifted_by"] for r in restriction_rows if r["lifted_by"] is not None
            }
            handle_map = handles.handles(conn, actor_ids)

            counts = conn.execute(
                """SELECT
                       (SELECT count(*) FROM investigation_topics WHERE created_by = %(p)s)
                           AS investigations,
                       (SELECT count(*) FROM contributions c
                        WHERE c.contributor_principal_id = %(p)s
                          AND NOT EXISTS (SELECT 1 FROM investigation_topics t
                                          WHERE t.founding_contribution_id = c.id))
                           AS contributions,
                       (SELECT count(*) FROM corrections WHERE author_id = %(p)s)
                           AS corrections,
                       (SELECT count(*) FROM comments WHERE author_id = %(p)s)
                           AS comments,
                       (SELECT count(*) FROM moderation_requests WHERE requester_id = %(p)s)
                           AS moderation_requests""",
                {"p": principal_id},
            ).fetchone()

        restrictions = [
            RestrictionItem(
                restriction_id=r["id"],
                kind=r["kind"],
                reason_code=r["reason_code"],
                note=r["note"],
                ends_at=r["ends_at"],
                actor=HandleRef(handle=handle_map[r["actor_id"]]),
                created_at=r["created_at"],
                lifted_at=r["lifted_at"],
                lifted_by=HandleRef(handle=handle_map[r["lifted_by"]])
                if r["lifted_by"] is not None
                else None,
            )
            for r in restriction_rows
        ]
        return AdminAccountDetail(
            **row,
            restrictions=restrictions,
            activity_counts=ActivityCounts(**counts),
        )

    @router.post("/accounts/{principal_id}/restrictions", status_code=201)
    def create_restriction(
        principal_id: UUID, body: RestrictionCreate, caller: Caller
    ) -> RestrictionCreated:
        with checkpoint_store.connection(settings) as conn:
            admin = policy.require_admin(conn, caller, "admin:accounts", write=True)
            policy.lock_account(conn, principal_id)
            restriction_id = uuid4()
            conn.execute(
                """INSERT INTO account_restrictions
                       (id, principal_id, kind, reason_code, note, ends_at, actor_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (
                    restriction_id,
                    principal_id,
                    body.kind,
                    body.reason_code,
                    body.note,
                    body.ends_at,
                    admin["id"],
                ),
            )
            audit.record(
                conn,
                "account.suspended",
                actor_principal_id=admin["id"],
                object_id=principal_id,
                detail={
                    "restriction_id": str(restriction_id),
                    "kind": body.kind,
                    "reason_code": body.reason_code,
                    "ends_at": body.ends_at.isoformat() if body.ends_at is not None else None,
                },
            )
        return RestrictionCreated(restriction_id=restriction_id)

    @router.post("/restrictions/{restriction_id}/lift", status_code=204)
    def lift_restriction(restriction_id: UUID, body: LiftRestrictionBody, caller: Caller) -> None:
        with checkpoint_store.connection(settings) as conn:
            admin = policy.require_admin(conn, caller, "admin:accounts", write=True)
            row = conn.execute(
                "SELECT principal_id FROM account_restrictions WHERE id = %s", (restriction_id,)
            ).fetchone()
            if row is None:
                raise ReviewError(404, "Resource not found")
            target_id = row["principal_id"]
            # Lock target account in the accepted order before updating its restriction.
            policy.lock_account(conn, target_id)
            locked = conn.execute(
                "SELECT lifted_at FROM account_restrictions WHERE id = %s FOR UPDATE",
                (restriction_id,),
            ).fetchone()
            if locked["lifted_at"] is not None:
                raise ReviewError(409, "Restriction is already lifted")
            conn.execute(
                "UPDATE account_restrictions SET lifted_at = now(), lifted_by = %s WHERE id = %s",
                (admin["id"], restriction_id),
            )
            audit.record(
                conn,
                "account.lifted",
                actor_principal_id=admin["id"],
                object_id=target_id,
                detail={"restriction_id": str(restriction_id)},
            )

    @router.post("/accounts/{principal_id}/sessions/revoke", status_code=204)
    def revoke_account_sessions(principal_id: UUID, caller: Caller) -> None:
        with checkpoint_store.connection(settings) as conn:
            admin = policy.require_admin(conn, caller, "admin:accounts", write=True)
            try:
                conn.execute("SELECT admin_cut_sessions(%s, %s)", (admin["id"], principal_id))
            except psycopg.Error as exc:
                mapped = policy.function_error(exc)
                if mapped is not None:
                    raise mapped from None
                raise

    @router.get("/moderation-requests")
    def list_moderation_requests(
        caller: Caller,
        state: QueueStateFilter = "open",
        kind: RequestKind | None = None,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> AdminModerationRequestPage:
        with checkpoint_store.connection(settings) as conn:
            policy.require_admin(conn, caller, "admin:moderation", write=False)
            rows = conn.execute(
                """SELECT r.id, r.kind, r.requester_id, r.target_kind, r.target_id,
                          r.investigation_id, r.reason_code, r.note, r.created_at,
                          res.outcome, res.note AS resolution_note, res.resolved_by,
                          res.resolved_at
                   FROM moderation_requests r
                   LEFT JOIN moderation_resolutions res ON res.request_id = r.id
                   WHERE (%(kind)s::text IS NULL OR r.kind = %(kind)s)
                     AND (
                         %(state)s = 'all'
                         OR (%(state)s = 'open' AND res.request_id IS NULL)
                         OR (%(state)s = 'resolved' AND res.request_id IS NOT NULL)
                         OR res.outcome = %(state)s
                     )
                     AND (%(before)s::uuid IS NULL OR (r.created_at, r.id) < (
                          SELECT created_at, id FROM moderation_requests WHERE id = %(before)s))
                   ORDER BY r.created_at DESC, r.id DESC
                   LIMIT %(limit)s""",
                {"state": state, "kind": kind, "before": before, "limit": limit + 1},
            ).fetchall()

            page_rows = rows[:limit]
            principal_ids = {r["requester_id"] for r in page_rows} | {
                r["resolved_by"] for r in page_rows if r["resolved_by"] is not None
            }
            handle_map = handles.handles(conn, principal_ids)
            items = [
                AdminModerationRequestItem(
                    request_id=r["id"],
                    kind=r["kind"],
                    target=TargetRef(kind=r["target_kind"], id=r["target_id"]),
                    investigation_id=r["investigation_id"],
                    reason_code=r["reason_code"],
                    note=r["note"],
                    reporter=HandleRef(handle=handle_map[r["requester_id"]]),
                    state=r["outcome"] or "open",
                    resolution=ResolutionInfo(
                        outcome=r["outcome"],
                        note=r["resolution_note"],
                        resolved_by=HandleRef(handle=handle_map[r["resolved_by"]]),
                        resolved_at=r["resolved_at"],
                    )
                    if r["outcome"] is not None
                    else None,
                    target_summary=_target_summary(conn, r["target_kind"], r["target_id"]),
                    created_at=r["created_at"],
                )
                for r in page_rows
            ]
        return AdminModerationRequestPage(
            items=items, next_before=items[-1].request_id if len(rows) > limit else None
        )

    @router.post("/moderation-requests/{request_id}/resolve", status_code=204)
    def resolve_moderation_request(
        request_id: UUID, body: ResolveModerationRequestBody, caller: Caller
    ) -> None:
        with checkpoint_store.connection(settings) as conn:
            admin = policy.require_admin(conn, caller, "admin:moderation", write=True)
            req = conn.execute(
                """SELECT id, kind, target_kind, target_id, investigation_id
                   FROM moderation_requests WHERE id = %s""",
                (request_id,),
            ).fetchone()
            if req is None:
                raise ReviewError(404, "Resource not found")

            valid = FLAG_OUTCOMES if req["kind"] == "flag" else DISPUTE_OUTCOMES
            if body.outcome not in valid:
                raise ReviewError(422, f"Outcome {body.outcome} does not apply to a {req['kind']}")

            existing = conn.execute(
                "SELECT 1 FROM moderation_resolutions WHERE request_id = %s", (request_id,)
            ).fetchone()
            if existing is not None:
                raise ReviewError(409, "Moderation request is already resolved")

            reversed_action_id: UUID | None = None
            if req["kind"] == "dispute" and body.outcome == "overturned":
                if req["target_kind"] == "correction":
                    # Never write to corrections here: the admin withdraws through P2 first.
                    if _correction_is_active(conn, req["target_id"]):
                        raise ReviewError(409, "Correction is still active")
                elif req["target_kind"] == "moderation_action":
                    orig = conn.execute(
                        """SELECT id, target_kind, target_id, investigation_id, action
                           FROM moderation_actions WHERE id = %s""",
                        (req["target_id"],),
                    ).fetchone()
                    if orig is None:
                        raise ReviewError(404, "Resource not found")
                    # Lock content_states BEFORE checking the newest action in this dimension,
                    # so a concurrent moderation action or parallel resolution cannot slip in.
                    conn.execute(
                        """SELECT 1 FROM content_states
                           WHERE target_kind = %s AND target_id = %s FOR UPDATE""",
                        (orig["target_kind"], orig["target_id"]),
                    )
                    if (
                        conn.execute(
                            "SELECT 1 FROM moderation_resolutions WHERE request_id = %s",
                            (request_id,),
                        ).fetchone()
                        is not None
                    ):
                        raise ReviewError(409, "Moderation request is already resolved")
                    dimension = (
                        ["hide", "restore"]
                        if orig["action"] in ("hide", "restore")
                        else ["lock", "unlock"]
                    )
                    latest = conn.execute(
                        """SELECT id, action FROM moderation_actions
                           WHERE target_kind = %s AND target_id = %s AND action = ANY(%s)
                           ORDER BY created_at DESC, id DESC
                           LIMIT 1""",
                        (orig["target_kind"], orig["target_id"], dimension),
                    ).fetchone()
                    reversing = REVERSE_ACTION[orig["action"]]
                    if latest is not None and latest["id"] == orig["id"]:
                        if reversing in ("lock", "unlock") and (
                            "admin:investigations"
                            not in policy.admin_permissions(conn, admin["id"])
                        ):
                            raise ReviewError(403, "Administrator access required")
                        reversed_action_id = _apply_moderation_action(
                            conn,
                            actor_id=admin["id"],
                            target_kind=orig["target_kind"],
                            target_id=orig["target_id"],
                            investigation_id=orig["investigation_id"],
                            action=reversing,
                            reason_code="dispute_overturned",
                            note=body.note,
                            request_id=request_id,
                        )
                    elif latest is not None and latest["action"] == orig["action"]:
                        # A later independent action re-applied the same effect; never undo it.
                        raise ReviewError(409, "Moderation action was superseded")
                    # Otherwise a later action already reversed orig: record overturned without
                    # writing a redundant or conflicting action.

            try:
                conn.execute(
                    """INSERT INTO moderation_resolutions (request_id, outcome, note, resolved_by)
                       VALUES (%s, %s, %s, %s)""",
                    (request_id, body.outcome, body.note, admin["id"]),
                )
            except psycopg.errors.UniqueViolation:
                raise ReviewError(409, "Moderation request is already resolved") from None

            detail: dict[str, Any] = {
                "kind": req["kind"],
                "outcome": body.outcome,
                "target_kind": req["target_kind"],
                "target_id": str(req["target_id"]),
            }
            if reversed_action_id is not None:
                detail["reversed_action_id"] = str(reversed_action_id)
            audit.record(
                conn,
                "request.resolved",
                actor_principal_id=admin["id"],
                investigation_id=req["investigation_id"],
                object_id=request_id,
                detail=detail,
            )

    @router.post("/moderation-actions", status_code=201)
    def create_moderation_action(
        body: ModerationActionCreate, caller: Caller
    ) -> ModerationActionCreated:
        needed = "admin:investigations" if body.action in ("lock", "unlock") else "admin:moderation"
        with checkpoint_store.connection(settings) as conn:
            admin = policy.require_admin(conn, caller, needed, write=True)
            investigation_id = _resolve_action_target(conn, body.target.kind, body.target.id)
            if body.request_id is not None:
                req = conn.execute(
                    """SELECT target_kind, target_id, investigation_id
                       FROM moderation_requests WHERE id = %s""",
                    (body.request_id,),
                ).fetchone()
                if req is None:
                    raise ReviewError(404, "Resource not found")
                exact_match = (req["target_kind"], req["target_id"]) == (
                    body.target.kind,
                    body.target.id,
                )
                contribution_case_match = (
                    req["target_kind"] == "contribution"
                    and body.target.kind == "investigation"
                    and req["investigation_id"] == investigation_id
                )
                if not (exact_match or contribution_case_match):
                    raise ReviewError(422, "Moderation request does not match target")
            action_id = _apply_moderation_action(
                conn,
                actor_id=admin["id"],
                target_kind=body.target.kind,
                target_id=body.target.id,
                investigation_id=investigation_id,
                action=body.action,
                reason_code=body.reason_code,
                note=body.note,
                request_id=body.request_id,
            )
        return ModerationActionCreated(action_id=action_id)

    @router.get("/moderation-actions")
    def list_moderation_actions(
        caller: Caller,
        target_kind: ActionTargetKind | None = None,
        target_id: UUID | None = None,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> AdminModerationActionPage:
        with checkpoint_store.connection(settings) as conn:
            policy.require_admin(conn, caller, "admin:moderation", write=False)
            rows = conn.execute(
                """SELECT id, target_kind, target_id, investigation_id, action, reason_code,
                          note, actor_id, request_id, created_at
                   FROM moderation_actions
                   WHERE (%(target_kind)s::text IS NULL OR target_kind = %(target_kind)s)
                     AND (%(target_id)s::uuid IS NULL OR target_id = %(target_id)s)
                     AND (%(before)s::uuid IS NULL OR (created_at, id) < (
                          SELECT created_at, id FROM moderation_actions WHERE id = %(before)s))
                   ORDER BY created_at DESC, id DESC
                   LIMIT %(limit)s""",
                {
                    "target_kind": target_kind,
                    "target_id": target_id,
                    "before": before,
                    "limit": limit + 1,
                },
            ).fetchall()

            page_rows = rows[:limit]
            handle_map = handles.handles(conn, {r["actor_id"] for r in page_rows})
            items = [
                AdminModerationActionItem(
                    action_id=r["id"],
                    target=ActionTarget(kind=r["target_kind"], id=r["target_id"]),
                    investigation_id=r["investigation_id"],
                    action=r["action"],
                    reason_code=r["reason_code"],
                    note=r["note"],
                    actor=HandleRef(handle=handle_map[r["actor_id"]]),
                    request_id=r["request_id"],
                    created_at=r["created_at"],
                    target_summary=_target_summary(conn, r["target_kind"], r["target_id"]),
                )
                for r in page_rows
            ]
        return AdminModerationActionPage(
            items=items, next_before=items[-1].action_id if len(rows) > limit else None
        )

    @router.get("/audit")
    def list_audit_events(
        caller: Caller,
        actor: str | None = None,
        action: str | None = None,
        investigation_id: UUID | None = None,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> AuditEventPage:
        trimmed_actor = actor.strip() if actor is not None else None
        if trimmed_actor == "":
            trimmed_actor = None
        trimmed_action = action.strip() if action is not None else None
        if trimmed_action == "":
            trimmed_action = None

        with checkpoint_store.connection(settings) as conn:
            policy.require_admin(conn, caller, "admin:audit", write=False)

            actor_kind_filter: str | None = None
            actor_principal_filter: UUID | None = None
            if trimmed_actor == "operator":
                actor_kind_filter = "operator"
            elif trimmed_actor is not None:
                actor_kind_filter = "principal"
                if trimmed_actor.startswith("citizen-"):
                    found = conn.execute(
                        "SELECT principal_id FROM principal_handles WHERE handle = %s",
                        (trimmed_actor,),
                    ).fetchone()
                    if found is None:
                        return AuditEventPage(items=[], next_before=None)
                    actor_principal_filter = found["principal_id"]
                else:
                    try:
                        actor_principal_filter = UUID(trimmed_actor)
                    except ValueError:
                        return AuditEventPage(items=[], next_before=None)

            rows = conn.execute(
                """SELECT id, occurred_at, actor_kind, actor_principal_id, action,
                          investigation_id, object_id, detail
                   FROM audit_events
                   WHERE (%(actor_kind)s::text IS NULL OR actor_kind = %(actor_kind)s)
                     AND (%(actor_principal)s::uuid IS NULL
                          OR actor_principal_id = %(actor_principal)s)
                     AND (%(action)s::text IS NULL OR action = %(action)s)
                     AND (%(investigation_id)s::uuid IS NULL
                          OR investigation_id = %(investigation_id)s)
                     AND (%(before)s::uuid IS NULL OR (occurred_at, id) < (
                          SELECT occurred_at, id FROM audit_events WHERE id = %(before)s))
                   ORDER BY occurred_at DESC, id DESC
                   LIMIT %(limit)s""",
                {
                    "actor_kind": actor_kind_filter,
                    "actor_principal": actor_principal_filter,
                    "action": trimmed_action,
                    "investigation_id": investigation_id,
                    "before": before,
                    "limit": limit + 1,
                },
            ).fetchall()

            page_rows = rows[:limit]
            principal_ids = {
                r["actor_principal_id"]
                for r in page_rows
                if r["actor_kind"] == "principal" and r["actor_principal_id"] is not None
            }
            # Contract rule: every principal in an open DB has a handle; missing handle is 503,
            # never misattributed as "operator".
            handle_map = handles.handles(conn, principal_ids)
            items = [
                AuditEventItem(
                    event_id=r["id"],
                    occurred_at=r["occurred_at"],
                    actor="operator"
                    if r["actor_kind"] == "operator"
                    else HandleRef(handle=handle_map[r["actor_principal_id"]]),
                    action=r["action"],
                    investigation_id=r["investigation_id"],
                    object_id=r["object_id"],
                    detail=r["detail"],
                )
                for r in page_rows
            ]
        return AuditEventPage(
            items=items, next_before=items[-1].event_id if len(rows) > limit else None
        )

    @router.get("/controls")
    def get_controls(caller: Caller) -> dict[str, bool]:
        with checkpoint_store.connection(settings) as conn:
            policy.require_admin(conn, caller, "admin:config", write=False)
            return controls.controls(conn)

    @router.put("/controls/{key}", status_code=204)
    def update_control(key: str, body: ControlUpdateBody, caller: Caller) -> None:
        with checkpoint_store.connection(settings) as conn:
            admin = policy.require_admin(conn, caller, "admin:config", write=True)
            if key not in controls.KEYS:
                raise ReviewError(404, "Resource not found")
            conn.execute(
                """UPDATE platform_controls
                   SET enabled = %s, updated_by = %s, updated_at = now()
                   WHERE key = %s""",
                (body.enabled, admin["id"], key),
            )
            audit.record(
                conn,
                "controls.changed",
                actor_principal_id=admin["id"],
                detail={"key": key, "enabled": body.enabled},
            )

    app.include_router(router)
