"""Who an open-platform caller is and what they may do (citizen-platform.md, "Authorization").

``CitizenCaller`` takes the place of ``EnrolledCaller`` when HOSTED_PARTICIPATION=open. It has the
same two methods, so review/store.py, hosted/routes.py and the receipt code use it unchanged:

- ``load`` resolves the signed-in identity to an active citizen, on every database read;
- ``authorize`` is ``authorize_principal_scope`` for open mode: same lock order (account read
  first, then the investigation, then the account share-locked), a hidden investigation is 404,
  a locked one refuses citizen writes, and the permissions come from this policy. It never reads
  ``identity_verified`` or ``principal_permissions``.

LOCK ORDER, for every path: the transition lock (shared, taken by every checked connection,
hosted/environment.py), the admission lock, the investigation, the caller's identity, the
caller's principal, then (account changes only) the target's identities in (issuer, subject)
order and the target's principal, then a pause switch. ``load(lock=True)`` holds the caller's
identity and principal FOR SHARE. Account changes (suspend, lift, close, cut sessions) lock the
target's identities and principal FOR UPDATE in that same order (``lock_account`` here, or the
0011 functions), so a change waits for the writes in progress and the next request sees it.
Two rules keep that order free of cycles:

- an administrator is never the target of an account change, and that is refused before any
  lock is taken (two administrators acting on each other would otherwise wait on each other);
- a route that calls ``revoke_own_sessions`` or ``close_citizen_account`` loads its caller with
  ``lock=False``: it then locks the same rows FOR UPDATE, and two requests of one person that
  both held them FOR SHARE first would deadlock. Under those locks it loads the caller again
  (citizen/accounts.py), so a session cut committed while it waited stops it.
"""

import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from civiscope_api.review.store import ReviewError

CITIZEN_READ = "investigation:read"
# What every active citizen may write, by policy, in read_write mode.
CITIZEN_WRITES = frozenset(
    {"report:create", "contribution:write", "correction:write", "comment:write"}
)
ADMIN_PERMISSIONS = frozenset(
    {"admin:accounts", "admin:moderation", "admin:investigations", "admin:audit", "admin:config"}
)
NEW_ACCOUNT_PERIOD = timedelta(hours=24)
# How recent the sign-in (auth_time) must be, citizen-platform.md "Sessions and recent sign-in".
CLOSE_SIGN_IN_SECONDS = 5 * 60
ADMIN_WRITE_SIGN_IN_SECONDS = 60 * 60
ADMIN_READ_SIGN_IN_SECONDS = 12 * 60 * 60

# The errors the 0011 functions raise (SQLSTATE class CV) and the API's answer to each.
FUNCTION_ERRORS = {
    "CV001": (403, "Account closed"),
    "CV002": (503, "Citizen accounts are unavailable"),
    "CV003": (401, "Valid sign-in required"),
    "CV004": (503, "Citizen accounts are unavailable"),
    "CV005": (403, "Participant access required"),
    "CV006": (403, "Registration required"),
    "CV007": (404, "Resource not found"),
    "CV010": (403, "Account closure needs the operator"),
    "CV011": (403, "Account suspended"),
    "CV020": (403, "Administrator access required"),
    "CV021": (403, "Administrator accounts are managed by the operator"),
}

SUSPENSION_IN_FORCE = """EXISTS (SELECT 1 FROM account_restrictions r
    WHERE r.principal_id = p.id AND r.kind = 'suspended' AND r.lifted_at IS NULL
      AND (r.ends_at IS NULL OR r.ends_at > now()))"""


def function_error(error: Exception) -> ReviewError | None:
    """The API answer for an error a 0011 function raised, None for any other error."""
    answer = FUNCTION_ERRORS.get(getattr(error, "sqlstate", None) or "")
    return ReviewError(*answer) if answer else None


@dataclass(frozen=True)
class ContentState:
    hidden: bool = False
    locked: bool = False


@dataclass(frozen=True)
class CitizenCaller:
    """The ``HostedSubject`` from ``HostedIdentity.authenticate`` (issuer, subject, auth_time),
    resolved to its principal on every database read."""

    identity: Any  # hosted_identity.HostedSubject, imported lazily like in hosted/enrollment.py
    settings: Any

    def load(self, conn, lock: bool, *, allow_suspended: bool = False) -> dict:
        """The caller's principal, or the reason they can't act. ``allow_suspended`` only for
        GET /me and POST /me/sessions/revoke."""
        age = time.time() - self.identity.auth_time
        if age > self.settings.hosted_max_session_age_seconds:
            raise ReviewError(401, "Valid sign-in required")
        binding = conn.execute(
            """SELECT i.principal_id, i.revoked_at IS NOT NULL AS retired,
                      ceil(extract(epoch FROM i.tokens_valid_after))::bigint AS tokens_valid_after,
                      s.issuer IS NOT NULL AND s.retired_at IS NULL AS issuer_current
               FROM principal_identities i LEFT JOIN identity_issuers s ON s.issuer = i.issuer
               WHERE i.issuer = %s AND i.subject = %s"""
            + (" FOR SHARE OF i" if lock else ""),
            (self.identity.issuer, self.identity.subject),
        ).fetchone()
        if binding is None:
            raise ReviewError(403, "Registration required")
        if not binding["issuer_current"]:
            raise ReviewError(401, "Valid sign-in required")
        principal = conn.execute(
            f"""SELECT p.id, p.kind, p.enabled, p.identity_verified, p.enrollment, p.created_at,
                       p.closed_at, {SUSPENSION_IN_FORCE} AS suspended
                FROM principals p WHERE p.id = %s"""
            + (" FOR SHARE OF p" if lock else ""),
            (binding["principal_id"],),
        ).fetchone()
        # Closing retires the identity too, so "closed" has to be checked first.
        if principal["closed_at"] is not None:
            raise ReviewError(403, "Account closed")
        if binding["retired"] or not principal["enabled"] or principal["kind"] != "human":
            raise ReviewError(403, "Participant access required")
        # Rounded up: auth_time is whole seconds, a sign-in in the cut-off's second is refused.
        cut_off = binding["tokens_valid_after"]
        if cut_off is not None and self.identity.auth_time < cut_off:
            raise ReviewError(401, "Valid sign-in required")
        if principal["suspended"] and not allow_suspended:
            raise ReviewError(403, "Account suspended")
        return principal

    def permissions(self, conn, principal: dict) -> set[str]:
        granted = {CITIZEN_READ}
        if self.settings.hosted_access_mode == "read_write":
            granted |= CITIZEN_WRITES
        return granted | admin_permissions(conn, principal["id"])

    def authorize(
        self, conn, investigation_id: UUID, permission: str | None
    ) -> tuple[dict, dict, set[str]]:
        """Same contract and lock order as review/store.py's ``authorize_principal_scope``."""
        self.load(conn, False)
        investigation = conn.execute(
            "SELECT * FROM investigations WHERE id = %s"
            + (" FOR UPDATE" if permission else " FOR SHARE"),
            (investigation_id,),
        ).fetchone()
        if investigation is None:
            raise ReviewError(404, "Resource not found")
        state = content_state(conn, "investigation", investigation_id)
        if state.hidden:
            raise ReviewError(404, "Resource not found")
        principal = self.load(conn, True)
        permissions = self.permissions(conn, principal)
        if permission is not None:
            if permission not in permissions:
                raise ReviewError(403, "Operation permission required")
            # Admin paths that may act on a locked case pass permission=None and check
            # require_admin themselves.
            if state.locked and permission in CITIZEN_WRITES:
                raise ReviewError(409, "Investigation is locked")
        return investigation, principal, permissions


def trust(principal: dict) -> str:
    """``new`` for an account's first 24 hours (lower limits), then ``standard``."""
    if datetime.now(UTC) - principal["created_at"] < NEW_ACCOUNT_PERIOD:
        return "new"
    return "standard"


def admin_permissions(conn, principal_id: UUID) -> set[str]:
    """Grants that count right now: the citizen_admin_grants view, the same definition the
    database triggers check."""
    rows = conn.execute(
        "SELECT permission FROM citizen_admin_grants WHERE principal_id = %s", (principal_id,)
    ).fetchall()
    return {row["permission"] for row in rows}


def require_recent_sign_in(identity, seconds: int) -> None:
    if time.time() - identity.auth_time > seconds:
        raise ReviewError(403, "Recent sign-in required")


def require_admin(conn, caller: CitizenCaller, permission: str, *, write: bool) -> dict:
    """The administrator's principal, share-locked for a write. Permission first, so a citizen
    without it never learns anything about sign-in times."""
    if permission not in ADMIN_PERMISSIONS:
        raise ValueError(f"not an admin permission: {permission}")
    principal = caller.load(conn, write)
    if permission not in admin_permissions(conn, principal["id"]):
        raise ReviewError(403, "Administrator access required")
    require_recent_sign_in(
        caller.identity, ADMIN_WRITE_SIGN_IN_SECONDS if write else ADMIN_READ_SIGN_IN_SECONDS
    )
    return principal


def holds_admin_grant(conn, principal_id: UUID) -> bool:
    """Any current grant, active or not right now: administrator accounts are the operator's."""
    return conn.execute(
        """SELECT EXISTS (SELECT 1 FROM admin_grants
                          WHERE principal_id = %s AND revoked_at IS NULL) AS held""",
        (principal_id,),
    ).fetchone()["held"]


def lock_account(conn, principal_id: UUID) -> None:
    """Before an administrator changes an account: waits for that account's writes in progress,
    in the module's lock order. Never for an administrator's account, refused before any lock
    and checked again once locked, for a grant added meanwhile."""
    if conn.execute("SELECT 1 FROM principals WHERE id = %s", (principal_id,)).fetchone() is None:
        raise ReviewError(404, "Resource not found")
    if holds_admin_grant(conn, principal_id):
        raise ReviewError(403, "Administrator accounts are managed by the operator")
    conn.execute(
        """SELECT 1 FROM principal_identities WHERE principal_id = %s
           ORDER BY issuer, subject FOR UPDATE""",
        (principal_id,),
    )
    conn.execute("SELECT 1 FROM principals WHERE id = %s FOR UPDATE", (principal_id,))
    if holds_admin_grant(conn, principal_id):
        raise ReviewError(403, "Administrator accounts are managed by the operator")


def content_state(conn, target_kind: str, target_id: UUID) -> ContentState:
    row = conn.execute(
        "SELECT hidden, locked FROM content_states WHERE target_kind = %s AND target_id = %s",
        (target_kind, target_id),
    ).fetchone()
    return ContentState(row["hidden"], row["locked"]) if row else ContentState()


def hidden_ids(conn, target_kind: str, target_ids) -> set[UUID]:
    ids = list(target_ids)
    if not ids:
        return set()
    rows = conn.execute(
        """SELECT target_id FROM content_states
           WHERE target_kind = %s AND target_id = ANY(%s) AND hidden""",
        (target_kind, ids),
    ).fetchall()
    return {row["target_id"] for row in rows}
