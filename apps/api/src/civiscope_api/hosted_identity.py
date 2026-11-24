"""Firebase sign-in for explicitly enrolled Civiscope principals."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from firebase_admin import auth, exceptions, initialize_app
from google.auth.exceptions import GoogleAuthError

from civiscope_api.review.store import ReviewError, authorize_principal_scope


@dataclass(frozen=True)
class HostedSubject:
    issuer: str
    subject: str


class FirebaseIdentity:
    def __init__(self, project_id: str):
        if not project_id or project_id != project_id.strip():
            raise ValueError("A Firebase project ID is required")
        if "FIREBASE_AUTH_EMULATOR_HOST" in os.environ:
            raise ValueError("Hosted identity cannot use the Firebase Auth emulator")
        self._project_id = project_id
        self._issuer = f"https://securetoken.google.com/{project_id}"
        self._app = initialize_app(
            options={"projectId": project_id, "httpTimeout": 5},
            name=f"civiscope-hosted-{project_id}",
        )

    def verify(self, token: str) -> HostedSubject:
        if "FIREBASE_AUTH_EMULATOR_HOST" in os.environ:
            raise ReviewError(503, "Hosted identity is unavailable")
        if not 0 < len(token) <= 8192 or not token.isascii():
            raise ReviewError(401, "Valid sign-in required")
        try:
            claims = auth.verify_id_token(token, app=self._app, check_revoked=True)
        except (auth.InvalidIdTokenError, auth.UserDisabledError, auth.UserNotFoundError):
            raise ReviewError(401, "Valid sign-in required") from None
        except (exceptions.FirebaseError, GoogleAuthError):
            raise ReviewError(503, "Hosted identity is unavailable") from None
        firebase = claims.get("firebase")
        subject = claims.get("sub")
        if (
            claims.get("iss") != self._issuer
            or claims.get("aud") != self._project_id
            or not isinstance(subject, str)
            or not 0 < len(subject) <= 128
            or not isinstance(firebase, dict)
            or firebase.get("sign_in_provider") != "google.com"
            or "tenant" in firebase
            or claims.get("email_verified") is not True
        ):
            raise ReviewError(401, "Valid sign-in required")
        return HostedSubject(self._issuer, subject)


def authorize_hosted_scope(
    conn,
    identity: HostedSubject,
    bindings: Mapping[HostedSubject, UUID],
    investigation_id: UUID,
    *,
    permission: str | None = None,
) -> tuple[dict, dict, set[str]]:
    """Resolve a verified subject through server-owned enrollment, then check SQL grants."""
    principal_id = bindings.get(identity)
    if principal_id is None:
        raise ReviewError(403, "Participant access required")

    def load_principal(lock: bool) -> dict:
        principal = conn.execute(
            "SELECT id, kind, enabled, identity_verified FROM principals WHERE id = %s"
            + (" FOR SHARE" if lock else ""),
            (principal_id,),
        ).fetchone()
        if not principal or not principal["enabled"]:
            raise ReviewError(403, "Participant access required")
        return principal

    return authorize_principal_scope(conn, load_principal, investigation_id, permission=permission)
