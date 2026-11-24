"""How a hosted request says who sent it. See docs/architecture/hosted-backend-contract.md.

    Authorization: Bearer <Google ID token of the web server's service account>
    Civiscope-Identity: <Firebase ID token of the signed-in user>
    Civiscope-Invitation: inv_...   (contributions only)

The workload token is checked first, then the user token by the shared verifier from #75
(signature, project, Google sign-in, provider revocation and disabled state), then the database
binding on every read (hosted/enrollment.py).
"""

from typing import Protocol

from fastapi import Request

from civiscope_api.hosted.enrollment import SIGN_IN_REQUIRED, EnrolledCaller
from civiscope_api.hosted.workload import WorkloadVerifier
from civiscope_api.review.store import ReviewError

USER_HEADER = "Civiscope-Identity"
INVITATION_HEADER = "Civiscope-Invitation"


class UserVerifier(Protocol):
    """``hosted_identity.FirebaseIdentity`` from #75, or a stand-in in tests."""

    def verify(self, token: str): ...


class HostedGate:
    def __init__(self, workload: WorkloadVerifier, identity: UserVerifier):
        self.workload = workload
        self.identity = identity

    def caller(self, request: Request) -> EnrolledCaller:
        scheme, _, workload_token = request.headers.get("authorization", "").partition(" ")
        self.workload.check(workload_token if scheme.lower() == "bearer" else None)
        user_token = request.headers.get(USER_HEADER)
        if not user_token:
            raise ReviewError(401, SIGN_IN_REQUIRED)
        subject = self.identity.verify(user_token)
        return EnrolledCaller(subject.issuer, subject.subject)


def gate_for(settings) -> HostedGate:
    """The production gate. Imported lazily: firebase-admin is in the ``hosted`` extra only."""
    from civiscope_api.hosted.workload import verifier_for
    from civiscope_api.hosted_identity import FirebaseIdentity

    return HostedGate(verifier_for(settings), FirebaseIdentity(settings.hosted_identity_project_id))
