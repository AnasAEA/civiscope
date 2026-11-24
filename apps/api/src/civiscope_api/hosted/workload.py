"""Workload authentication: only the Civiscope web server may call the hosted API.

The web server sends a Google-signed ID token for its own service account, minted for the API's
fixed audience, in ``Authorization``. The signed-in user's Firebase ID token travels separately
(see hosted/http.py). A valid user token without the workload token is refused, so the API can't
be called directly from a browser even if its address leaks.
"""

from collections.abc import Callable

from civiscope_api.review.store import ReviewError

GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SERVICE_REQUIRED = "Service credential required"
# Same bounds as the user token check in #75.
MAX_TOKEN_LENGTH = 8192
HTTP_TIMEOUT_SECONDS = 5
CLOCK_SKEW_SECONDS = 30


def _google_verify() -> Callable[[str, str], dict]:
    """google-auth's ID token check with cached Google certificates and a bounded timeout."""
    import cachecontrol
    import requests
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    class BoundedRequest(google_requests.Request):
        def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
            return super().__call__(
                url, method, body, headers, timeout=HTTP_TIMEOUT_SECONDS, **kwargs
            )

    # The certificates change rarely; CacheControl follows Google's max-age.
    transport = BoundedRequest(cachecontrol.CacheControl(requests.Session()))

    def verify(token: str, audience: str) -> dict:
        return id_token.verify_oauth2_token(
            token, transport, audience=audience, clock_skew_in_seconds=CLOCK_SKEW_SECONDS
        )

    return verify


class WorkloadVerifier:
    def __init__(
        self,
        audience: str,
        service_account: str,
        *,
        verify: Callable[[str, str], dict] | None = None,
    ):
        if not audience or not service_account:
            raise ValueError("A workload audience and service account are required")
        self.audience = audience
        self.service_account = service_account
        self._verify = verify or _google_verify()

    def check(self, token: str | None) -> None:
        if not token or len(token) > MAX_TOKEN_LENGTH or not token.isascii():
            raise ReviewError(401, SERVICE_REQUIRED)
        from google.auth import exceptions

        try:
            claims = self._verify(token, self.audience)
        except exceptions.TransportError:
            raise ReviewError(503, "Hosted identity is unavailable") from None
        except (ValueError, exceptions.GoogleAuthError):
            raise ReviewError(401, SERVICE_REQUIRED) from None
        # verify_oauth2_token already checks the signature, expiry, audience and issuer. Check
        # them again here so a stubbed or replaced verifier can't loosen the rule.
        if (
            claims.get("iss") not in GOOGLE_ISSUERS
            or claims.get("aud") != self.audience
            or claims.get("email") != self.service_account
            or claims.get("email_verified") is not True
        ):
            raise ReviewError(401, SERVICE_REQUIRED)


def verifier_for(settings) -> WorkloadVerifier:
    return WorkloadVerifier(settings.hosted_api_audience, settings.hosted_workload_service_account)
