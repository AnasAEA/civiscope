"""Firebase sign-in for hosted Civiscope principals.

Invited participation (the rehearsal): Google sign-in only, and ``verify_id_token`` with
``check_revoked=True`` does the account lookup. Open participation (the citizen platform,
citizen-platform.md "What we check on every request"): the sign-in methods the deployment
allows (Google only by default, password too when listed), one ``get_user`` per request and
our own checks on that record, all before any database connection.
"""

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
# Open participation only: the methods an account may have linked (linked_methods_agree).
# Which of them a session may have signed in with is the deployment's choice, see
# HOSTED_SIGN_IN_PROVIDERS. Invited participation keeps Google sign-in only.
OPEN_PROVIDERS = frozenset({"password", "google.com"})
GOOGLE_ONLY = ("google.com",)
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
    def __init__(
        self,
        project_id: str,
        *,
        open_participation: bool = False,
        sign_in_providers: tuple[str, ...] = GOOGLE_ONLY,
    ):
        if not project_id or project_id != project_id.strip():
            raise ValueError("A Firebase project ID is required")
        if "google.com" not in sign_in_providers or not OPEN_PROVIDERS.issuperset(
            sign_in_providers
        ):
            raise ValueError(f"Unsupported sign-in providers: {sorted(sign_in_providers)}")
        if "FIREBASE_AUTH_EMULATOR_HOST" in os.environ:
            raise ValueError("Hosted identity cannot use the Firebase Auth emulator")
        if "GOOGLE_APPLICATION_CREDENTIALS" in os.environ:
            raise ValueError("Hosted identity requires the projected lookup credential")
        if any(name in os.environ for name in METADATA_OVERRIDES):
            raise ValueError("Hosted identity cannot override the platform metadata endpoint")
        self._project_id = project_id
        self._issuer = f"https://securetoken.google.com/{project_id}"
        self._open = open_participation
        self._sign_in_providers = frozenset(sign_in_providers)
        with _firebase_app_lock:
            self._app = _firebase_app(project_id)

    def verify(self, token: str) -> HostedSubject:
        if self._open:
            return self._verify_citizen(token)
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

    def _verify_citizen(self, token: str) -> HostedSubject:
        """Open participation: the token, then the account record, in the contract's order."""
        if "FIREBASE_AUTH_EMULATOR_HOST" in os.environ:
            raise ReviewError(503, "Hosted identity is unavailable")
        if not _signed_token(token):
            raise ReviewError(401, "Valid sign-in required")
        try:
            # No check_revoked: it would look the account up a second time. The one get_user
            # below applies firebase-admin's own rules (disabled, valid-since) and ours.
            claims = auth.verify_id_token(
                token, app=self._app, check_revoked=False, clock_skew_seconds=CLOCK_SKEW_SECONDS
            )
        except auth.InvalidIdTokenError:
            raise ReviewError(401, "Valid sign-in required") from None
        except (exceptions.FirebaseError, GoogleAuthError):
            raise ReviewError(503, "Hosted identity is unavailable") from None
        firebase = claims.get("firebase")
        subject = claims.get("sub")
        auth_time = claims.get("auth_time")
        issued_at = claims.get("iat")
        if (
            claims.get("iss") != self._issuer
            or claims.get("aud") != self._project_id
            or not isinstance(subject, str)
            or not 0 < len(subject) <= 128
            or not isinstance(firebase, dict)
            # How this session signed in, from the verified token. A password session is
            # refused in Google-only mode before any lookup, even on an account that also has
            # Google linked; the account's linked methods are checked below, separately.
            or firebase.get("sign_in_provider") not in self._sign_in_providers
            or "tenant" in firebase
            or type(auth_time) is not int
            or not 0 < auth_time <= time.time() + CLOCK_SKEW_SECONDS
            or type(issued_at) is not int
        ):
            raise ReviewError(401, "Valid sign-in required")
        if claims.get("email_verified") is not True:
            raise ReviewError(403, "Email verification required")
        try:
            user = auth.get_user(subject, app=self._app)
        except auth.UserNotFoundError:
            raise ReviewError(403, "Participant access required") from None
        except (exceptions.FirebaseError, GoogleAuthError, ValueError):
            raise ReviewError(503, "Hosted identity is unavailable") from None
        if user.uid != subject or user.disabled:
            raise ReviewError(403, "Participant access required")
        # firebase-admin's check_revoked rule: a token issued before valid-since is revoked.
        if issued_at * 1000 < user.tokens_valid_after_timestamp:
            raise ReviewError(401, "Valid sign-in required")
        if not linked_methods_agree(claims.get("email"), user):
            raise ReviewError(403, "Sign-in methods need review")
        return HostedSubject(self._issuer, subject, auth_time)


def linked_methods_agree(token_email, user) -> bool:
    """Check 5 of the contract, on every request: only password and Google are linked, and the
    token, the record and every linked provider name the same verified address. Compared
    lowercased: Google can send the address with capitals, and that must not lock anyone out.
    A provider linked later, by anyone, fails here."""
    providers = user.provider_data
    if not providers or not user.email_verified:
        return False
    emails = [token_email, user.email, *(provider.email for provider in providers)]
    if not all(isinstance(email, str) and email.strip() for email in emails):
        return False
    if len({email.lower() for email in emails}) != 1:
        return False
    return all(provider.provider_id in OPEN_PROVIDERS for provider in providers)


class HostedIdentity:
    """Authenticate the reader before checking the participant on a hosted request."""

    def __init__(
        self,
        project_id: str,
        *,
        workload_audience: str,
        workload_subject: str,
        open_participation: bool = False,
        sign_in_providers: tuple[str, ...] = GOOGLE_ONLY,
    ):
        if not workload_audience or workload_audience != workload_audience.strip():
            raise ValueError("A fixed workload audience is required")
        if not re.fullmatch(r"[0-9]{1,32}", workload_subject):
            raise ValueError("The permitted workload must be a service account unique ID")
        self._audience = workload_audience
        self._subject = workload_subject
        self._request = partial(Request(), timeout=PROVIDER_TIMEOUT_SECONDS, allow_redirects=False)
        self._firebase = FirebaseIdentity(
            project_id,
            open_participation=open_participation,
            sign_in_providers=sign_in_providers,
        )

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
