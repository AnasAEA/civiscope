"""Append-only audit rows, written in the same transaction as the change they describe.

A row says who did what to which object and when. It never holds a token, a note, page text or
anything from the provider's token besides the principal it maps to.
"""

from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

ACTIONS = (
    "report.accepted",
    "contribution.accepted",
    "invitation.issued",
    "invitation.revoked",
    "correction.accepted",
    "identity.bound",
    "identity.unbound",
    "principal.disabled",
    "principal.enabled",
    "sessions.revoked",
    "grant.added",
    "grant.removed",
    "environment.marked",
    "reference.published",
    "reference.withdrawn",
    # Citizen platform (0011). No underscore: audit_events.action is ^[a-z]+\.[a-z]+$.
    # identity.registered, sessions.revoked (self), sessions.cut and account.closed are also
    # written by the database functions themselves.
    "identity.registered",
    "account.closed",
    "sessions.cut",
    "investigation.created",
    "comment.created",
    "comment.retracted",
    "flag.created",
    "dispute.created",
    "request.resolved",
    "content.hidden",
    "content.restored",
    "investigation.locked",
    "investigation.unlocked",
    "account.suspended",
    "account.lifted",
    "controls.changed",
    "issuer.added",
    "issuer.retired",
    "platform.marked",
    "admin.granted",
    "admin.revoked",
)


def record(
    conn,
    action: str,
    *,
    actor_principal_id: UUID | None = None,
    investigation_id: UUID | None = None,
    object_id: UUID | None = None,
    detail: dict | None = None,
) -> None:
    """``actor_principal_id`` None means the operator tool; the database role is stored instead."""
    if action not in ACTIONS:
        raise ValueError(f"unknown audit action {action}")
    conn.execute(
        """INSERT INTO audit_events (id, actor_kind, actor_principal_id, actor_role, action,
               investigation_id, object_id, detail)
           VALUES (%s, %s, %s, CASE WHEN %s THEN NULL ELSE session_user END, %s, %s, %s, %s)""",
        (
            uuid4(),
            "principal" if actor_principal_id else "operator",
            actor_principal_id,
            actor_principal_id is not None,
            action,
            investigation_id,
            object_id,
            Jsonb(detail or {}),
        ),
    )


def recorded(conn, object_id: UUID) -> bool:
    """True once the write that created ``object_id`` was recorded, so a replay adds no row."""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM audit_events WHERE object_id = %s) AS done", (object_id,)
    ).fetchone()["done"]
