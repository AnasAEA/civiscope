"""Database-side enrollment: which principal a verified Google account is.

``hosted_identity.HostedIdentity`` (#75) checks the reader's workload token, then the user's
Firebase token (Google sign-in, provider revocation, disabled accounts) and returns a
``HostedSubject`` with the signed ``auth_time``. This module is the binding loader #75 asks
for: the operator's binding of that account to a principal, the binding's revocation and its
session cut-off, all read from PostgreSQL.

``hosted_identity`` imports firebase-admin, which is in the ``hosted`` extra only, so it is
imported inside the functions. The local demo never reaches them.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from civiscope_api.review.store import ReviewError

PARTICIPANT_REQUIRED = "Participant access required"
SIGN_IN_REQUIRED = "Valid sign-in required"


def binding_loader(conn):
    """``load_binding`` for #75's ``authorize_hosted_scope``. With ``lock`` the binding row is
    share-locked first and the principal second, so an operator's unbind, cut-off or disable
    waits for the write in progress and the next request sees it."""
    from civiscope_api.hosted_identity import HostedBinding

    def load(identity, lock: bool):
        row = conn.execute(
            """SELECT principal_id, revoked_at IS NOT NULL AS revoked,
                      ceil(extract(epoch FROM tokens_valid_after))::bigint AS tokens_valid_after
               FROM principal_identities WHERE issuer = %s AND subject = %s"""
            + (" FOR SHARE" if lock else ""),
            (identity.issuer, identity.subject),
        ).fetchone()
        if row is None:
            return None
        # Rounded up: auth_time is whole seconds, and a sign-in in the same second as the
        # cut-off may have come before it, so it is refused too.
        return HostedBinding(row["principal_id"], row["tokens_valid_after"], row["revoked"])

    return load


@dataclass(frozen=True)
class EnrolledCaller:
    """The ``HostedSubject`` from ``HostedIdentity.authenticate``, resolved to its principal on
    every database read."""

    identity: Any  # hosted_identity.HostedSubject

    def authorize(self, conn, investigation_id: UUID, permission: str | None):
        """Investigation routes go through #75's own path, with our binding loader."""
        from civiscope_api.hosted_identity import authorize_hosted_scope

        return authorize_hosted_scope(
            conn, self.identity, binding_loader(conn), investigation_id, permission=permission
        )

    def load(self, conn, lock: bool) -> dict:
        """The principal for routes outside one investigation (/me, reports, receipts).

        Same order, rules and columns as the principal step inside ``authorize_hosted_scope``,
        which #75 does not export yet (asked on #75). A test checks both give the same answer
        for every binding state. Unbound, revoked or disabled is one generic 403; a sign-in
        older than the cut-off is a 401, because signing in again fixes it.
        """
        binding = binding_loader(conn)(self.identity, lock)
        if binding is None or binding.revoked:
            raise ReviewError(403, PARTICIPANT_REQUIRED)
        if (
            binding.tokens_valid_after is not None
            and self.identity.auth_time < binding.tokens_valid_after
        ):
            raise ReviewError(401, SIGN_IN_REQUIRED)
        principal = conn.execute(
            "SELECT id, kind, enabled, identity_verified FROM principals WHERE id = %s"
            + (" FOR SHARE" if lock else ""),
            (binding.principal_id,),
        ).fetchone()
        if not principal or not principal["enabled"]:
            raise ReviewError(403, PARTICIPANT_REQUIRED)
        return principal
