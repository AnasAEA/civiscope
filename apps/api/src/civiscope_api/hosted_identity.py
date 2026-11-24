"""Firebase sign-in for explicitly enrolled Civiscope principals."""

import json
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache, partial
from pathlib import Path
from threading import Lock
from uuid import UUID

from firebase_admin import auth, exceptions, initialize_app
from google.auth.credentials import Credentials
from google.auth.exceptions import GoogleAuthError, RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.id_token import verify_oauth2_token

from civiscope_api.review.store import ReviewError, authorize_principal_scope

WORKLOAD_HEADER = "x-civiscope-workload-authorization"
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
CLOCK_SKEW_SECONDS = 30
PROVIDER_TIMEOUT_SECONDS = 5
METADATA_OVERRIDES = ("GCE_METADATA_HOST", "GCE_METADATA_IP", "GCE_METADATA_ROOT")
FIREBASE_TOKEN_FILE = Path("/run/civiscope-credentials/firebase.json")
_firebase_app_lock = Lock()


@dataclass(frozen=True)
class HostedSubject:
    issuer: str
    subject: str
    auth_time: int


@dataclass(frozen=True)
class HostedBinding:
    principal_id: UUID
    tokens_valid_after: int | None = None
    revoked: bool = False


class FirebaseLookupCredentials(Credentials):
    """Read the short-lived lookup token projected by the host."""

    def refresh(self, request):
        try:
            credentials = json.loads(FIREBASE_TOKEN_FILE.read_text())
            token = credentials["accessToken"]
            expiry = datetime.fromisoformat(credentials["expireTime"])
            if (
                not isinstance(token, str)
                or not re.fullmatch(r"[A-Za-z0-9._~-]{1,8192}", token)
                or expiry.tzinfo is None
                or expiry <= datetime.now(UTC)
            ):
                raise ValueError
        except (OSError, TypeError, ValueError, KeyError):
            raise RefreshError("Firebase lookup credential is unavailable") from None
        self.token = token
        self.expiry = expiry.astimezone(UTC).replace(tzinfo=None)


@cache
def _firebase_app(project_id: str):
    return initialize_app(
        credential=FirebaseLookupCredentials(),
        options={"projectId": project_id, "httpTimeout": PROVIDER_TIMEOUT_SECONDS},
        name=f"civiscope-hosted-{project_id}",
    )


def _signed_token(value: str) -> bool:
    return len(value) <= 8192 and TOKEN_RE.fullmatch(value) is not None


def _bearer(header: str) -> str:
    scheme, _, token = header.partition(" ")
    return token if scheme.lower() == "bearer" else ""


class FirebaseIdentity:
    def __init__(self, project_id: str):
        if not project_id or project_id != project_id.strip():
            raise ValueError("A Firebase project ID is required")
        if "FIREBASE_AUTH_EMULATOR_HOST" in os.environ:
            raise ValueError("Hosted identity cannot use the Firebase Auth emulator")
        if "GOOGLE_APPLICATION_CREDENTIALS" in os.environ:
            raise ValueError("Hosted identity requires the projected lookup credential")
        if any(name in os.environ for name in METADATA_OVERRIDES):
            raise ValueError("Hosted identity cannot override the platform metadata endpoint")
        self._project_id = project_id
        self._issuer = f"https://securetoken.google.com/{project_id}"
        with _firebase_app_lock:
            self._app = _firebase_app(project_id)

    def verify(self, token: str) -> HostedSubject:
        if "FIREBASE_AUTH_EMULATOR_HOST" in os.environ:
            raise ReviewError(503, "Hosted identity is unavailable")
        if not _signed_token(token):
            raise ReviewError(401, "Valid sign-in required")
        try:
            claims = auth.verify_id_token(
                token, app=self._app, check_revoked=True, clock_skew_seconds=CLOCK_SKEW_SECONDS
            )
        except auth.InvalidIdTokenError:
            raise ReviewError(401, "Valid sign-in required") from None
        except (auth.UserDisabledError, auth.UserNotFoundError):
            raise ReviewError(403, "Participant access required") from None
        except (exceptions.FirebaseError, GoogleAuthError):
            raise ReviewError(503, "Hosted identity is unavailable") from None
        firebase = claims.get("firebase")
        subject = claims.get("sub")
        auth_time = claims.get("auth_time")
        if (
            claims.get("iss") != self._issuer
            or claims.get("aud") != self._project_id
            or not isinstance(subject, str)
            or not 0 < len(subject) <= 128
            or not isinstance(firebase, dict)
            or firebase.get("sign_in_provider") != "google.com"
            or "tenant" in firebase
            or claims.get("email_verified") is not True
            or type(auth_time) is not int
            or not 0 < auth_time <= time.time() + CLOCK_SKEW_SECONDS
        ):
            raise ReviewError(401, "Valid sign-in required")
        return HostedSubject(self._issuer, subject, auth_time)


class HostedIdentity:
    """Authenticate the reader before checking the participant on a hosted request."""

    def __init__(self, project_id: str, *, workload_audience: str, workload_subject: str):
        if not workload_audience or workload_audience != workload_audience.strip():
            raise ValueError("A fixed workload audience is required")
        if not re.fullmatch(r"[0-9]{1,32}", workload_subject):
            raise ValueError("The permitted workload must be a service account unique ID")
        self._audience = workload_audience
        self._subject = workload_subject
        self._request = partial(Request(), timeout=PROVIDER_TIMEOUT_SECONDS, allow_redirects=False)
        self._firebase = FirebaseIdentity(project_id)

    def authenticate(self, headers: Mapping[str, str]) -> HostedSubject:
        token = _bearer(headers.get(WORKLOAD_HEADER, ""))
        if not _signed_token(token):
            raise ReviewError(403, "Workload access required")
        try:
            claims = verify_oauth2_token(token, self._request, audience=self._audience)
        except TransportError:
            raise ReviewError(503, "Hosted identity is unavailable") from None
        except (ValueError, GoogleAuthError):
            raise ReviewError(403, "Workload access required") from None
        if claims.get("aud") != self._audience or claims.get("sub") != self._subject:
            raise ReviewError(403, "Workload access required")
        return self._firebase.verify(_bearer(headers.get("authorization", "")))


def load_hosted_principal(
    conn,
    identity: HostedSubject,
    load_binding: Callable[[HostedSubject, bool], HostedBinding | None],
    lock: bool,
) -> dict:
    """Apply database-side revocation and resolve the enrolled principal."""
    binding = load_binding(identity, lock)
    if binding is None or binding.revoked:
        raise ReviewError(403, "Participant access required")
    if binding.tokens_valid_after is not None and identity.auth_time < binding.tokens_valid_after:
        raise ReviewError(401, "Valid sign-in required")
    principal = conn.execute(
        "SELECT id, kind, enabled, identity_verified FROM principals WHERE id = %s"
        + (" FOR SHARE" if lock else ""),
        (binding.principal_id,),
    ).fetchone()
    if not principal or not principal["enabled"]:
        raise ReviewError(403, "Participant access required")
    return principal


def authorize_hosted_scope(
    conn,
    identity: HostedSubject,
    load_binding: Callable[[HostedSubject, bool], HostedBinding | None],
    investigation_id: UUID,
    *,
    permission: str | None = None,
) -> tuple[dict, dict, set[str]]:
    """Resolve a verified subject through server-owned enrollment, then check SQL grants."""
    return authorize_principal_scope(
        conn,
        partial(load_hosted_principal, conn, identity, load_binding),
        investigation_id,
        permission=permission,
    )
