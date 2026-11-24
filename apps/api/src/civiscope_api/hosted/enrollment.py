"""Database-side enrollment: which principal a verified provider account is.

The shared verifier (``hosted_identity.FirebaseIdentity``, #75) says which Google account signed
in and that the provider has not revoked or disabled it. This module adds what only our database
knows: the operator's binding of that account to a principal, the binding's own revocation and a
session cut-off. Roles and grants are then checked by the existing ``authorize_principal_scope``.
"""

from dataclasses import dataclass

from civiscope_api.review.store import ReviewError

PARTICIPANT_REQUIRED = "Participant access required"
SIGN_IN_REQUIRED = "Valid sign-in required"


@dataclass(frozen=True)
class EnrolledCaller:
    """A verified provider account, resolved to its principal on every database read."""

    issuer: str
    subject: str
    # When the user signed in. The shared verifier does not pass it on yet (requested on #76);
    # until it does, a session cut-off set by the operator blocks the account (fails closed).
    auth_time: int | None = None

    def load(self, conn, lock: bool) -> dict:
        """The bound principal. With ``lock``, the binding and then the principal are share-locked
        in that order, every time, so an operator's unbind, session cut-off or disable waits for
        the write in progress and the next request sees it.

        An unbound or disabled account gets one generic 403; a session cut-off after this sign-in
        is a 401, because signing in again fixes it.
        """
        suffix = " FOR SHARE" if lock else ""
        binding = conn.execute(
            """SELECT principal_id, label, tokens_valid_after FROM principal_identities
               WHERE issuer = %s AND subject = %s AND revoked_at IS NULL"""
            + suffix,
            (self.issuer, self.subject),
        ).fetchone()
        if binding is None:
            raise ReviewError(403, PARTICIPANT_REQUIRED)
        principal = conn.execute(
            "SELECT * FROM principals WHERE id = %s" + suffix, (binding["principal_id"],)
        ).fetchone()
        if principal is None or not principal["enabled"]:
            raise ReviewError(403, PARTICIPANT_REQUIRED)
        cut_off = binding["tokens_valid_after"]
        if cut_off is not None and (self.auth_time is None or self.auth_time < cut_off.timestamp()):
            raise ReviewError(401, SIGN_IN_REQUIRED)
        return {**principal, "label": binding["label"]}
