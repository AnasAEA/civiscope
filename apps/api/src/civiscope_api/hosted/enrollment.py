"""Database-side enrollment: which principal a verified Google account is.

``hosted_identity.HostedIdentity`` (#75) checks the reader's workload token, then the user's
Firebase token (Google sign-in, provider revocation, disabled accounts) and returns a
``HostedSubject`` with the signed ``auth_time``. This module is the binding loader #75 asks
for: the operator's binding of that account to a principal, the binding's revocation and its
session cut-off, all read from PostgreSQL. #75's ``load_hosted_principal`` applies them, on
every hosted path.

``hosted_identity`` imports firebase-admin, which is in the ``hosted`` extra only, so it is
imported inside the functions. The local demo never reaches them.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID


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

        #75's own principal step, the one ``authorize_hosted_scope`` runs too: unbound, revoked
        or disabled is one generic 403, a sign-in older than the cut-off is a 401.
        """
        from civiscope_api.hosted_identity import load_hosted_principal

        return load_hosted_principal(conn, self.identity, binding_loader(conn), lock)
