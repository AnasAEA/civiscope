"""Package 2: GET and POST /investigations, comments, follows, GET /me/activity.

Content-field inventory (principal IDs and private notes across read routes, for review):

1. Content read routes carrying internal principal IDs today -> handle projection in open mode:
   - GET /investigations/{id}/corrections (CorrectionEvent.author_id)
     -> replaced by author: {"handle": "citizen-..."}, plus authority and disputed; hidden filtered.
   - GET /investigations/{id}/corrections/{correction_id} (CorrectionEvent.author_id)
     -> replaced by author: {"handle": "citizen-..."}, plus authority and disputed; 404 if hidden.
   - POST /investigations/{id}/corrections (CorrectionAccepted.correction.author_id)
     -> replaced by author: {"handle": "citizen-..."}, plus authority and disputed.
   - GET /investigations/{id} (InvestigationState)
     -> adds title, created_by: {"handle": "citizen-..."}, locked, following; never exposes
        investigation_topics.created_by UUID; active_correction_ids excludes hidden corrections.
   - GET /investigations (new)
     -> exposes created_by: {"handle": "citizen-..."} only; hidden investigations omitted.
   - GET /investigations/{id}/comments and POST /investigations/{id}/comments (new)
     -> exposes author: {"handle": "citizen-..."} only; hidden comments omitted; retracted
        comments keep state="retracted" and empty body.

2. Invited-only routes carrying principal IDs -> not installed in open mode:
   - GET /investigations/{id}/recipients (Recipient.principal_id, label): skipped in hosted/routes.
   - POST /investigations/{id}/invitations, DELETE /investigations/{id}/invitations/{id}: skipped
     in review/api when hosted_participation == "open".
   - GET /me (invited Workspace): skipped in hosted/routes (replaced by citizen/accounts).

3. Content read routes verified free of principal IDs and private notes:
   - GET /investigations/{id}/versions
   - GET /investigations/{id}/versions/{version_record_id}
   - GET /investigations/{id}/versions/{version_record_id}/artifacts/{artifact_version_id}
   - GET /investigations/{id}/evidence-requests
   - GET /investigations/{id}/versions/{version_record_id}/evidence-requests
   - GET /public-requests/{ref}
   All return 404 Resource not found when the investigation is hidden.

4. Private notes and owner-only fields:
   - reports.submission->'contributor'->>'note' (from POST /investigations and
     POST /investigations/{id}/contributions): stored only in reports.submission, never copied
     into machine_versions, artifact_versions, audit_events or any content read response.
   - GET /me/receipts, GET /receipts/{id}, GET /receipts/{id}/artifacts/{version_id},
     GET /me/follows, GET /me/activity: keyed strictly by caller principal_id; never expose
     another account's receipts, notes, follows, activity or principal UUID.
"""

import base64
import hashlib
import json
import re
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Query, Response
from pydantic import BaseModel, StringConstraints, model_validator

from civiscope_api import checkpoint_store
from civiscope_api.citizen import controls, handles, policy
from civiscope_api.contracts import ReportSubmission
from civiscope_api.contracts.common import ContractModel, HttpUrlStr, content_fingerprint
from civiscope_api.gaps.contracts import GapState
from civiscope_api.gaps.store import read_current_requests, read_requests
from civiscope_api.hosted import admission, audit
from civiscope_api.hosted.routes import Work, work_of
from civiscope_api.hosted.sources import profile_for_collection
from civiscope_api.review.contracts import IdempotencyKey
from civiscope_api.review.store import (
    AuthorHandle,
    ReviewError,
    authorize_scope,
    validated_version,
)
from civiscope_api.settings import Settings

MAX_FOLLOWS = 200
MAX_COMMENT_LINKS = 2
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

CONTENT_FIELD_INVENTORY: tuple[tuple[str, str, str], ...] = (
    (
        "GET /investigations/{id}/corrections",
        "author_id",
        "replace with author.handle; add authority and disputed; exclude hidden",
    ),
    (
        "GET /investigations/{id}/corrections/{correction_id}",
        "author_id",
        "replace with author.handle; add authority and disputed; 404 when hidden",
    ),
    (
        "POST /investigations/{id}/corrections",
        "correction.author_id",
        "replace with correction.author.handle; add authority and disputed",
    ),
    (
        "GET /investigations/{id}",
        "investigation_topics.created_by; active_correction_ids",
        "project created_by as handle; exclude hidden corrections from active_correction_ids",
    ),
    (
        "GET /investigations",
        "investigation_topics.created_by",
        "project created_by as handle; exclude hidden investigations",
    ),
    (
        "GET /investigations/{id}/comments",
        "comments.author_id",
        "project author as handle; exclude hidden comments; blank body when retracted",
    ),
    (
        "POST /investigations/{id}/comments",
        "comments.author_id",
        "project author as handle",
    ),
    (
        "reports.submission.contributor.note",
        "private note",
        "never returned on any content view, version, artifact, audit row or other user's receipt",
    ),
)

CommentTargetKind = Literal["version", "relationship", "evidence_request", "correction"]
CommentStance = Literal["supports", "disputes", "context", "question"]
CommentState = Literal["visible", "retracted"]
ActivityKind = Literal[
    "investigation", "contribution", "correction", "comment", "moderation_request"
]


def _encode_cursor(created_at: datetime, item_id: UUID) -> str:
    raw = json.dumps([created_at.isoformat(), str(item_id)], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padding = "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(cursor + padding))
        if not isinstance(payload, list) or len(payload) != 2:
            raise ValueError("bad cursor shape")
        return datetime.fromisoformat(payload[0]), UUID(payload[1])
    except (ValueError, TypeError, json.JSONDecodeError):
        raise ReviewError(422, "Invalid cursor") from None


def _scoped_key(principal_id: UUID, key: str) -> str:
    return "hosted:" + hashlib.sha256(f"{principal_id}:{key}".encode()).hexdigest()


def _open_request_count(conn, investigation_id: UUID, *, include_claims: bool) -> int:
    current, _, _ = read_current_requests(conn, investigation_id, include_claims=include_claims)
    if current is None or current.state != "available":
        return 0
    return sum(1 for req in current.requests if req.gap.state is GapState.OPEN)


class CurrentVersionSummary(BaseModel):
    version_record_id: UUID
    sequence: int
    created_at: datetime


class InvestigationListItem(BaseModel):
    investigation_id: UUID
    title: str
    collection_id: str
    work: Work
    created_at: datetime
    created_by: AuthorHandle
    current_version: CurrentVersionSummary | None
    open_requests: int
    locked: bool
    following: bool


class InvestigationListPage(BaseModel):
    items: list[InvestigationListItem]
    next_before: str | None


class CreateInvestigationRequest(ContractModel):
    collection_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    submitted_url: HttpUrlStr
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=160)]
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None
    idempotency_key: IdempotencyKey


class CreateInvestigationResponse(BaseModel):
    receipt_id: UUID
    investigation_id: UUID
    created: bool


class CommentTarget(ContractModel):
    kind: CommentTargetKind
    version_record_id: UUID | None = None
    id: Annotated[str, StringConstraints(max_length=200)] | None = None

    @model_validator(mode="after")
    def _validate_target(self) -> Self:
        if self.kind == "version":
            if self.version_record_id is None:
                raise ValueError("version_record_id is required for version comments")
            if self.id == "":
                self.id = None
            elif self.id is not None:
                raise ValueError("id must be empty for version comments")
        else:
            if not self.id:
                raise ValueError(f"id is required for {self.kind} comments")
            if self.kind in ("relationship", "evidence_request") and self.version_record_id is None:
                raise ValueError(f"version_record_id is required for {self.kind} comments")
        return self


class CreateCommentRequest(ContractModel):
    target: CommentTarget
    reply_to: UUID | None = None
    stance: CommentStance
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    idempotency_key: IdempotencyKey

    @model_validator(mode="after")
    def _validate_links(self) -> Self:
        if len(_URL_RE.findall(self.body)) > MAX_COMMENT_LINKS:
            raise ValueError("Comments may contain at most 2 links")
        return self

    def fingerprint(self, investigation_id: UUID) -> str:
        return content_fingerprint(
            "comment",
            {
                "investigation_id": str(investigation_id),
                **self.model_dump(mode="json", exclude={"idempotency_key"}),
            },
        )


class CommentItem(BaseModel):
    comment_id: UUID
    author: AuthorHandle
    target: CommentTarget
    reply_to: UUID | None
    stance: CommentStance
    body: str
    created_at: datetime
    state: CommentState


class CommentPage(BaseModel):
    items: list[CommentItem]
    next_before: str | None


class FollowItem(BaseModel):
    investigation_id: UUID
    title: str | None
    created_at: datetime


class FollowPage(BaseModel):
    items: list[FollowItem]
    next_before: str | None


class ActivityItem(BaseModel):
    kind: ActivityKind
    id: UUID
    investigation_id: UUID | None
    title: str | None
    created_at: datetime
    receipt_id: UUID | None
    state: str | None
    moderation_action_id: UUID | None = None


class ActivityPage(BaseModel):
    items: list[ActivityItem]
    next_before: str | None


def _comment_item(row: dict, handle: str) -> CommentItem:
    retracted = bool(row["retracted"])
    return CommentItem(
        comment_id=row["id"],
        author=AuthorHandle(handle=handle),
        target=CommentTarget(
            kind=row["target_kind"],
            version_record_id=row["version_record_id"],
            id=row["target_id"],
        ),
        reply_to=row["reply_to"],
        stance=row["stance"],
        body="" if retracted else row["body"],
        created_at=row["created_at"],
        state="retracted" if retracted else "visible",
    )


def _validate_comment_target(
    conn, investigation_id: UUID, body: CreateCommentRequest, *, include_claims: bool
) -> None:
    target = body.target
    version_row = None
    if target.version_record_id is not None:
        version_row = conn.execute(
            """SELECT * FROM machine_versions
               WHERE investigation_id = %s AND version_record_id = %s""",
            (investigation_id, target.version_record_id),
        ).fetchone()
        if version_row is None:
            raise ReviewError(404, "Resource not found")

    if target.kind == "relationship":
        assert version_row is not None
        version = validated_version(version_row, investigation_id)
        if not any(r.relationship_id == target.id for r in version.relationships):
            raise ReviewError(404, "Resource not found")
    elif target.kind == "evidence_request":
        assert target.version_record_id is not None
        req_set = read_requests(
            conn, investigation_id, target.version_record_id, include_claims=include_claims
        )
        if req_set is None or req_set.state != "available" or req_set.get(target.id or "") is None:
            raise ReviewError(404, "Resource not found")
    elif target.kind == "correction":
        try:
            correction_id = UUID(target.id or "")
        except ValueError:
            raise ReviewError(422, "Invalid correction target") from None
        exists = conn.execute(
            "SELECT 1 FROM corrections WHERE investigation_id = %s AND id = %s",
            (investigation_id, correction_id),
        ).fetchone()
        if exists is None or policy.content_state(conn, "correction", correction_id).hidden:
            raise ReviewError(404, "Resource not found")

    if body.reply_to is not None:
        parent = conn.execute(
            "SELECT 1 FROM comments WHERE investigation_id = %s AND id = %s",
            (investigation_id, body.reply_to),
        ).fetchone()
        if parent is None or policy.content_state(conn, "comment", body.reply_to).hidden:
            raise ReviewError(404, "Resource not found")


def install(app: FastAPI, settings: Settings, caller_dependency) -> None:
    """Install this package's routes. Called only with HOSTED_PARTICIPATION=open."""
    Caller = Annotated[policy.CitizenCaller, Depends(caller_dependency)]
    router = APIRouter()

    @router.get("/investigations")
    def list_investigations(
        caller: Caller,
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
        following: bool = False,
        open_requests: bool = False,
    ) -> InvestigationListPage:
        cursor = _decode_cursor(before) if before is not None else None
        with checkpoint_store.connection(settings) as conn:
            principal = caller.load(conn, False)
            matched: list[tuple[dict, int]] = []
            batch_cursor = cursor
            batch_size = limit + 1 if not open_requests else max(limit * 2, 20)
            while len(matched) < limit + 1:
                rows = conn.execute(
                    """SELECT i.id AS investigation_id, t.title, i.collection_id,
                              t.created_at, t.created_by,
                              mv.version_record_id, mv.sequence, mv.created_at AS mv_created_at,
                              COALESCE(cs.locked, false) AS locked,
                              (f.principal_id IS NOT NULL) AS following
                       FROM investigations i
                       JOIN investigation_topics t ON t.investigation_id = i.id
                       LEFT JOIN machine_versions mv
                         ON mv.investigation_id = i.id
                        AND mv.version_record_id = i.current_version_record_id
                       LEFT JOIN content_states cs
                         ON cs.target_kind = 'investigation' AND cs.target_id = i.id
                       LEFT JOIN investigation_follows f
                         ON f.principal_id = %(me)s AND f.investigation_id = i.id
                       WHERE NOT COALESCE(cs.hidden, false)
                         AND (NOT %(following)s OR f.principal_id IS NOT NULL)
                         AND (%(cursor_ts)s::timestamptz IS NULL
                              OR (t.created_at, i.id) < (%(cursor_ts)s, %(cursor_id)s))
                       ORDER BY t.created_at DESC, i.id DESC
                       LIMIT %(limit)s""",
                    {
                        "me": principal["id"],
                        "following": following,
                        "cursor_ts": batch_cursor[0] if batch_cursor else None,
                        "cursor_id": batch_cursor[1] if batch_cursor else None,
                        "limit": batch_size,
                    },
                ).fetchall()
                if not rows:
                    break
                for row in rows:
                    open_count = _open_request_count(
                        conn,
                        row["investigation_id"],
                        include_claims=settings.claim_evidence_requests,
                    )
                    if not open_requests or open_count > 0:
                        matched.append((row, open_count))
                        if len(matched) >= limit + 1:
                            break
                if len(rows) < batch_size:
                    break
                batch_cursor = (rows[-1]["created_at"], rows[-1]["investigation_id"])

            page_rows = matched[:limit]
            handle_map = handles.handles(conn, [row["created_by"] for row, _ in page_rows])
        items = [
            InvestigationListItem(
                investigation_id=row["investigation_id"],
                title=row["title"],
                collection_id=row["collection_id"],
                work=work_of(row["collection_id"]),
                created_at=row["created_at"],
                created_by=AuthorHandle(handle=handle_map[row["created_by"]]),
                current_version=(
                    CurrentVersionSummary(
                        version_record_id=row["version_record_id"],
                        sequence=row["sequence"],
                        created_at=row["mv_created_at"],
                    )
                    if row["version_record_id"] is not None
                    else None
                ),
                open_requests=open_count,
                locked=row["locked"],
                following=row["following"],
            )
            for row, open_count in page_rows
        ]
        next_before = (
            _encode_cursor(page_rows[-1][0]["created_at"], page_rows[-1][0]["investigation_id"])
            if len(matched) > limit
            else None
        )
        return InvestigationListPage(items=items, next_before=next_before)

    @router.post("/investigations", status_code=202)
    def create_investigation(
        body: CreateInvestigationRequest, caller: Caller, response: Response
    ) -> CreateInvestigationResponse:
        profile = profile_for_collection(settings, body.collection_id)
        if profile is None or not profile.accepts_seed(body.submitted_url):
            raise ReviewError(422, "URL is outside the collection's source profile")
        assert settings.receipt_signing_key is not None
        report = ReportSubmission(
            collection_id=body.collection_id,
            submitted_url=body.submitted_url,
            contributor={"session_ref": "citizen", "note": body.note},
            idempotency_key=body.idempotency_key,
        )
        with checkpoint_store.connection(settings) as conn:
            # Lock order: admission -> existing investigation (if any) -> caller -> controls.
            admission.lock(conn)
            caller.load(conn, False)
            existing = conn.execute(
                """SELECT i.id, COALESCE(cs.locked, false) AS locked
                   FROM investigations i
                   LEFT JOIN content_states cs
                     ON cs.target_kind = 'investigation' AND cs.target_id = i.id
                   WHERE i.collection_id = %s AND i.seed_url = %s
                     AND NOT COALESCE(cs.hidden, false)
                   ORDER BY i.created_at ASC, i.id ASC
                   LIMIT 1
                   FOR UPDATE OF i""",
                (body.collection_id, body.submitted_url),
            ).fetchone()
            principal = caller.load(conn, True)
            if "report:create" not in caller.permissions(conn, principal):
                raise ReviewError(403, "Operation permission required")

            scoped = _scoped_key(principal["id"], body.idempotency_key)
            # Check replay of a previous created=True investigation first.
            replay_created = conn.execute(
                """SELECT r.payload_fingerprint, c.id AS receipt_id,
                          n.investigation_id, t.title
                   FROM reports r
                   JOIN receipts c ON c.report_id = r.id
                   JOIN contributions n ON n.report_id = r.id
                   JOIN investigation_topics t ON t.investigation_id = n.investigation_id
                   WHERE r.collection_id = %s AND r.idempotency_key = %s
                     AND n.contributor_principal_id = %s""",
                (body.collection_id, scoped, principal["id"]),
            ).fetchone()
            if replay_created is not None:
                if (
                    replay_created["payload_fingerprint"] != report.payload_fingerprint()
                    or replay_created["title"] != body.title
                ):
                    raise ReviewError(409, "Idempotency key payload conflict")
                response.headers["Location"] = f"/receipts/{replay_created['receipt_id']}"
                return CreateInvestigationResponse(
                    receipt_id=replay_created["receipt_id"],
                    investigation_id=replay_created["investigation_id"],
                    created=True,
                )

            # Check replay of a previous created=False join across any investigation first so
            # reusing the same idempotency_key with a different URL conflicts with 409.
            replay_joined = conn.execute(
                """SELECT c.investigation_id, c.payload_fingerprint, r.id AS receipt_id
                   FROM contributions c JOIN receipts r ON r.report_id = c.report_id
                   WHERE c.contributor_principal_id = %s
                     AND c.idempotency_key = %s AND c.attribution_kind = 'citizen'
                   ORDER BY c.created_at ASC, c.id ASC
                   LIMIT 1""",
                (principal["id"], body.idempotency_key),
            ).fetchone()
            if replay_joined is not None:
                if (
                    existing is None
                    or replay_joined["investigation_id"] != existing["id"]
                    or replay_joined["payload_fingerprint"] != report.payload_fingerprint()
                ):
                    raise ReviewError(409, "Idempotency key payload conflict")
                response.headers["Location"] = f"/receipts/{replay_joined['receipt_id']}"
                return CreateInvestigationResponse(
                    receipt_id=replay_joined["receipt_id"],
                    investigation_id=replay_joined["investigation_id"],
                    created=False,
                )

            if existing is not None:
                if existing["locked"]:
                    raise ReviewError(409, "Investigation is locked")
                controls.require_enabled(conn, settings, "investigations")
                controls.require_enabled(conn, settings, "contributions")
                try:
                    accepted = checkpoint_store.contribute(
                        conn,
                        existing["id"],
                        report,
                        settings.receipt_signing_key.get_secret_value(),
                        citizen_principal_id=principal["id"],
                        hosted_profile=profile,
                        admit=lambda: admission.admit_open_contribution(
                            conn, settings, principal, existing["id"]
                        ),
                    )
                except checkpoint_store.IdempotencyConflict:
                    raise ReviewError(409, "Idempotency key payload conflict") from None
                except admission.AdmissionRefused:
                    raise ReviewError(429, admission.REFUSED_DETAIL) from None
                except ValueError:
                    raise ReviewError(
                        422, "URL is outside the collection's source profile"
                    ) from None
                assert isinstance(accepted, checkpoint_store.ContributionAccepted)
                if not audit.recorded(conn, accepted.contribution_id):
                    audit.record(
                        conn,
                        "contribution.accepted",
                        actor_principal_id=principal["id"],
                        investigation_id=existing["id"],
                        object_id=accepted.contribution_id,
                        detail={"attribution_kind": "citizen", "joined_via_create": True},
                    )
                response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
                return CreateInvestigationResponse(
                    receipt_id=accepted.receipt_id,
                    investigation_id=existing["id"],
                    created=False,
                )

            controls.require_enabled(conn, settings, "investigations")
            try:
                accepted = checkpoint_store.intake(
                    conn,
                    report,
                    settings.receipt_signing_key.get_secret_value(),
                    attribution=checkpoint_store.BootstrapAttribution(
                        principal["id"], principal["id"], kind="hosted_identity"
                    ),
                    hosted_profile=profile,
                    scoped_key=scoped,
                    admit=lambda: admission.admit_open_investigation(conn, settings, principal),
                )
            except checkpoint_store.IdempotencyConflict:
                raise ReviewError(409, "Idempotency key payload conflict") from None
            except admission.AdmissionRefused:
                raise ReviewError(429, admission.REFUSED_DETAIL) from None
            except ValueError:
                raise ReviewError(422, "URL is outside the collection's source profile") from None

            founding = conn.execute(
                """SELECT n.id AS contribution_id, n.investigation_id
                   FROM receipts c JOIN contributions n ON n.report_id = c.report_id
                   WHERE c.id = %s""",
                (accepted.receipt_id,),
            ).fetchone()
            investigation_id = founding["investigation_id"]
            conn.execute(
                """INSERT INTO investigation_topics
                       (investigation_id, title, created_by, founding_contribution_id)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (investigation_id) DO NOTHING""",
                (investigation_id, body.title, principal["id"], founding["contribution_id"]),
            )
            if not audit.recorded(conn, investigation_id):
                audit.record(
                    conn,
                    "investigation.created",
                    actor_principal_id=principal["id"],
                    investigation_id=investigation_id,
                    object_id=investigation_id,
                    detail={"collection_id": body.collection_id},
                )
        response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
        return CreateInvestigationResponse(
            receipt_id=accepted.receipt_id,
            investigation_id=investigation_id,
            created=True,
        )

    @router.get("/investigations/{investigation_id}/comments")
    def list_comments(
        investigation_id: UUID,
        caller: Caller,
        target_kind: CommentTargetKind | None = None,
        target_id: str | None = None,
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> CommentPage:
        cursor = _decode_cursor(before) if before is not None else None
        with checkpoint_store.connection(settings) as conn:
            authorize_scope(conn, caller, investigation_id)
            rows = conn.execute(
                """SELECT c.id, c.author_id, c.target_kind, c.version_record_id, c.target_id,
                          c.reply_to, c.stance, c.body, c.created_at,
                          (r.comment_id IS NOT NULL) AS retracted
                   FROM comments c
                   LEFT JOIN comment_retractions r ON r.comment_id = c.id
                   LEFT JOIN content_states cs
                     ON cs.target_kind = 'comment' AND cs.target_id = c.id
                   WHERE c.investigation_id = %(inv)s
                     AND NOT COALESCE(cs.hidden, false)
                     AND (%(kind)s::text IS NULL OR c.target_kind = %(kind)s)
                     AND (%(target_id)s::text IS NULL OR c.target_id = %(target_id)s)
                     AND (%(cursor_ts)s::timestamptz IS NULL
                          OR (c.created_at, c.id) < (%(cursor_ts)s, %(cursor_id)s))
                   ORDER BY c.created_at DESC, c.id DESC
                   LIMIT %(limit)s""",
                {
                    "inv": investigation_id,
                    "kind": target_kind,
                    "target_id": target_id,
                    "cursor_ts": cursor[0] if cursor else None,
                    "cursor_id": cursor[1] if cursor else None,
                    "limit": limit + 1,
                },
            ).fetchall()
            page_rows = rows[:limit]
            handle_map = handles.handles(conn, [row["author_id"] for row in page_rows])
        items = [_comment_item(row, handle_map[row["author_id"]]) for row in page_rows]
        next_before = (
            _encode_cursor(page_rows[-1]["created_at"], page_rows[-1]["id"])
            if len(rows) > limit
            else None
        )
        return CommentPage(items=items, next_before=next_before)

    @router.post("/investigations/{investigation_id}/comments", status_code=201)
    def create_comment(
        investigation_id: UUID, body: CreateCommentRequest, caller: Caller
    ) -> CommentItem:
        fingerprint = body.fingerprint(investigation_id)
        with checkpoint_store.connection(settings) as conn:
            # Lock order: admission -> investigation -> caller -> controls.
            admission.lock(conn)
            _, principal, _ = authorize_scope(
                conn, caller, investigation_id, permission="comment:write"
            )
            replay = conn.execute(
                """SELECT c.id, c.author_id, c.target_kind, c.version_record_id, c.target_id,
                          c.reply_to, c.stance, c.body, c.created_at, c.payload_fingerprint,
                          (r.comment_id IS NOT NULL) AS retracted
                   FROM comments c
                   LEFT JOIN comment_retractions r ON r.comment_id = c.id
                   WHERE c.author_id = %s AND c.idempotency_key = %s""",
                (principal["id"], body.idempotency_key),
            ).fetchone()
            if replay is not None:
                if replay["payload_fingerprint"] != fingerprint:
                    raise ReviewError(409, "Idempotency key payload conflict")
                handle = handles.handles(conn, [principal["id"]])[principal["id"]]
                return _comment_item(replay, handle)

            controls.require_enabled(conn, settings, "comments")
            try:
                admission.admit_open_comment(conn, settings, principal)
            except admission.AdmissionRefused:
                raise ReviewError(429, admission.REFUSED_DETAIL) from None

            _validate_comment_target(
                conn, investigation_id, body, include_claims=settings.claim_evidence_requests
            )
            comment_id = uuid4()
            inserted = conn.execute(
                """INSERT INTO comments
                       (id, investigation_id, author_id, target_kind, version_record_id,
                        target_id, reply_to, stance, body, idempotency_key, payload_fingerprint)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING id, author_id, target_kind, version_record_id, target_id,
                             reply_to, stance, body, created_at, false AS retracted""",
                (
                    comment_id,
                    investigation_id,
                    principal["id"],
                    body.target.kind,
                    body.target.version_record_id,
                    body.target.id,
                    body.reply_to,
                    body.stance,
                    body.body,
                    body.idempotency_key,
                    fingerprint,
                ),
            ).fetchone()
            audit.record(
                conn,
                "comment.created",
                actor_principal_id=principal["id"],
                investigation_id=investigation_id,
                object_id=comment_id,
                detail={"target_kind": body.target.kind, "stance": body.stance},
            )
            handle = handles.handles(conn, [principal["id"]])[principal["id"]]
        return _comment_item(inserted, handle)

    @router.post("/comments/{comment_id}/retract", status_code=204)
    def retract_comment(comment_id: UUID, caller: Caller) -> None:
        with checkpoint_store.connection(settings) as conn:
            caller.load(conn, False)
            comment = conn.execute(
                "SELECT id, investigation_id, author_id FROM comments WHERE id = %s",
                (comment_id,),
            ).fetchone()
            if comment is None:
                raise ReviewError(404, "Resource not found")
            _, principal, _ = authorize_scope(
                conn, caller, comment["investigation_id"], permission="comment:write"
            )
            if policy.content_state(conn, "comment", comment_id).hidden:
                raise ReviewError(404, "Resource not found")
            if comment["author_id"] != principal["id"]:
                raise ReviewError(403, "Only the comment author can retract a comment")
            inserted = conn.execute(
                """INSERT INTO comment_retractions (comment_id, retracted_by)
                   VALUES (%s, %s)
                   ON CONFLICT (comment_id) DO NOTHING RETURNING comment_id""",
                (comment_id, principal["id"]),
            ).fetchone()
            if inserted is not None:
                audit.record(
                    conn,
                    "comment.retracted",
                    actor_principal_id=principal["id"],
                    investigation_id=comment["investigation_id"],
                    object_id=comment_id,
                )

    @router.get("/me/follows")
    def list_follows(
        caller: Caller,
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> FollowPage:
        cursor = _decode_cursor(before) if before is not None else None
        with checkpoint_store.connection(settings) as conn:
            principal = caller.load(conn, False)
            rows = conn.execute(
                """SELECT f.investigation_id, t.title, f.created_at
                   FROM investigation_follows f
                   JOIN investigations i ON i.id = f.investigation_id
                   LEFT JOIN investigation_topics t ON t.investigation_id = i.id
                   LEFT JOIN content_states cs
                     ON cs.target_kind = 'investigation' AND cs.target_id = i.id
                   WHERE f.principal_id = %(me)s
                     AND NOT COALESCE(cs.hidden, false)
                     AND (%(cursor_ts)s::timestamptz IS NULL
                          OR (f.created_at, f.investigation_id) < (%(cursor_ts)s, %(cursor_id)s))
                   ORDER BY f.created_at DESC, f.investigation_id DESC
                   LIMIT %(limit)s""",
                {
                    "me": principal["id"],
                    "cursor_ts": cursor[0] if cursor else None,
                    "cursor_id": cursor[1] if cursor else None,
                    "limit": limit + 1,
                },
            ).fetchall()
        page_rows = rows[:limit]
        items = [FollowItem(**row) for row in page_rows]
        next_before = (
            _encode_cursor(page_rows[-1]["created_at"], page_rows[-1]["investigation_id"])
            if len(rows) > limit
            else None
        )
        return FollowPage(items=items, next_before=next_before)

    @router.put("/me/follows/{investigation_id}", status_code=204)
    def follow_investigation(investigation_id: UUID, caller: Caller) -> None:
        with checkpoint_store.connection(settings) as conn:
            admission.lock(conn)
            _, principal, _ = authorize_scope(conn, caller, investigation_id, permission=None)
            already = conn.execute(
                """SELECT 1 FROM investigation_follows
                   WHERE principal_id = %s AND investigation_id = %s""",
                (principal["id"], investigation_id),
            ).fetchone()
            if already is not None:
                return
            count = conn.execute(
                "SELECT count(*) AS n FROM investigation_follows WHERE principal_id = %s",
                (principal["id"],),
            ).fetchone()["n"]
            if count >= MAX_FOLLOWS:
                raise ReviewError(422, "Follow limit reached")
            conn.execute(
                """INSERT INTO investigation_follows (principal_id, investigation_id)
                   VALUES (%s, %s) ON CONFLICT DO NOTHING""",
                (principal["id"], investigation_id),
            )

    @router.delete("/me/follows/{investigation_id}", status_code=204)
    def unfollow_investigation(investigation_id: UUID, caller: Caller) -> None:
        with checkpoint_store.connection(settings) as conn:
            principal = caller.load(conn, True)
            conn.execute(
                """DELETE FROM investigation_follows
                   WHERE principal_id = %s AND investigation_id = %s""",
                (principal["id"], investigation_id),
            )

    @router.get("/me/activity")
    def my_activity(
        caller: Caller,
        before: str | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> ActivityPage:
        cursor = _decode_cursor(before) if before is not None else None
        with checkpoint_store.connection(settings) as conn:
            principal = caller.load(conn, False)
            rows = conn.execute(
                """WITH activity AS (
                       SELECT 'investigation'::text AS kind,
                              t.investigation_id AS id,
                              t.investigation_id AS investigation_id,
                              t.created_at AS created_at,
                              r.id AS receipt_id,
                              j.status::text AS state
                       FROM investigation_topics t
                       JOIN contributions c ON c.id = t.founding_contribution_id
                       JOIN receipts r ON r.report_id = c.report_id
                       JOIN investigation_jobs j ON j.id = r.job_id
                       WHERE t.created_by = %(me)s

                       UNION ALL

                       SELECT 'contribution'::text AS kind,
                              c.id AS id,
                              c.investigation_id AS investigation_id,
                              c.created_at AS created_at,
                              r.id AS receipt_id,
                              j.status::text AS state
                       FROM contributions c
                       JOIN receipts r ON r.report_id = c.report_id
                       JOIN investigation_jobs j ON j.id = r.job_id
                       WHERE c.contributor_principal_id = %(me)s
                         AND NOT EXISTS (
                             SELECT 1 FROM investigation_topics t
                             WHERE t.founding_contribution_id = c.id
                         )

                       UNION ALL

                       SELECT 'correction'::text AS kind,
                              c.id AS id,
                              c.investigation_id AS investigation_id,
                              c.created_at AS created_at,
                              NULL::uuid AS receipt_id,
                              CASE WHEN c.action IN ('reject', 'supersede')
                                        AND NOT EXISTS (
                                            SELECT 1 FROM corrections s
                                            WHERE s.prior_correction_id = c.id
                                        )
                                   THEN 'active'
                                   ELSE 'withdrawn'
                              END AS state
                       FROM corrections c
                       WHERE c.author_id = %(me)s

                       UNION ALL

                       SELECT 'comment'::text AS kind,
                              c.id AS id,
                              c.investigation_id AS investigation_id,
                              c.created_at AS created_at,
                              NULL::uuid AS receipt_id,
                              CASE WHEN COALESCE(cs.hidden, false) THEN 'hidden'
                                   WHEN cr.comment_id IS NOT NULL THEN 'retracted'
                                   ELSE 'visible'
                              END AS state
                       FROM comments c
                       LEFT JOIN comment_retractions cr ON cr.comment_id = c.id
                       LEFT JOIN content_states cs
                         ON cs.target_kind = 'comment' AND cs.target_id = c.id
                       WHERE c.author_id = %(me)s

                       UNION ALL

                       SELECT 'moderation_request'::text AS kind,
                              m.id AS id,
                              m.investigation_id AS investigation_id,
                              m.created_at AS created_at,
                              NULL::uuid AS receipt_id,
                              COALESCE(res.outcome, 'open') AS state
                       FROM moderation_requests m
                       LEFT JOIN moderation_resolutions res ON res.request_id = m.id
                       WHERE m.requester_id = %(me)s
                   )
                   SELECT a.kind, a.id, a.investigation_id,
                          CASE WHEN COALESCE(inv_cs.hidden, false) THEN NULL
                               ELSE t.title
                          END AS title,
                          a.created_at, a.receipt_id, a.state,
                          CASE
                              WHEN a.kind = 'investigation' AND COALESCE(inv_cs.hidden, false) THEN
                                  (SELECT ma.id FROM moderation_actions ma
                                   WHERE ma.target_kind = 'investigation' AND ma.target_id = a.id
                                     AND ma.action IN ('hide', 'restore')
                                   ORDER BY ma.created_at DESC, ma.id DESC
                                   LIMIT 1)
                              WHEN a.kind = 'investigation' AND COALESCE(inv_cs.locked, false) THEN
                                  (SELECT ma.id FROM moderation_actions ma
                                   WHERE ma.target_kind = 'investigation' AND ma.target_id = a.id
                                     AND ma.action IN ('lock', 'unlock')
                                   ORDER BY ma.created_at DESC, ma.id DESC
                                   LIMIT 1)
                              WHEN a.kind IN ('correction', 'comment')
                                   AND COALESCE(item_cs.hidden, false) THEN
                                  (SELECT ma.id FROM moderation_actions ma
                                   WHERE ma.target_kind = a.kind AND ma.target_id = a.id
                                     AND ma.action IN ('hide', 'restore')
                                   ORDER BY ma.created_at DESC, ma.id DESC
                                   LIMIT 1)
                              ELSE NULL
                          END AS moderation_action_id
                   FROM activity a
                   LEFT JOIN investigation_topics t ON t.investigation_id = a.investigation_id
                   LEFT JOIN content_states inv_cs
                     ON inv_cs.target_kind = 'investigation'
                    AND inv_cs.target_id = a.investigation_id
                   LEFT JOIN content_states item_cs
                     ON item_cs.target_kind = a.kind
                    AND item_cs.target_id = a.id
                   WHERE %(cursor_ts)s::timestamptz IS NULL
                      OR (a.created_at, a.id) < (%(cursor_ts)s, %(cursor_id)s)
                   ORDER BY a.created_at DESC, a.id DESC
                   LIMIT %(limit)s""",
                {
                    "me": principal["id"],
                    "cursor_ts": cursor[0] if cursor else None,
                    "cursor_id": cursor[1] if cursor else None,
                    "limit": limit + 1,
                },
            ).fetchall()
        page_rows = rows[:limit]
        items = [ActivityItem(**row) for row in page_rows]
        next_before = (
            _encode_cursor(page_rows[-1]["created_at"], page_rows[-1]["id"])
            if len(rows) > limit
            else None
        )
        return ActivityPage(items=items, next_before=next_before)

    app.include_router(router)
