"""How a hosted request says who sent it. See docs/architecture/hosted-backend-contract.md.

    Authorization: Bearer <Firebase ID token of the signed-in user>
    X-Civiscope-Workload-Authorization: Bearer <Google ID token of the reader's service account>
    Civiscope-Invitation: inv_...   (contributions only)

Both tokens are checked by #75's ``HostedIdentity.authenticate``, workload first. The database
binding is then read on every request (hosted/enrollment.py).
"""

from typing import Protocol

from fastapi import Request

from civiscope_api.hosted.enrollment import EnrolledCaller

INVITATION_HEADER = "Civiscope-Invitation"


class Authenticator(Protocol):
    """``hosted_identity.HostedIdentity`` from #75. Tests build the real class too, with
    Google's endpoints replaced."""

    def authenticate(self, headers): ...


class HostedGate:
    def __init__(self, identity: Authenticator):
        self.identity = identity

    def caller(self, request: Request) -> EnrolledCaller:
        return EnrolledCaller(self.identity.authenticate(request.headers))


def gate_for(settings) -> HostedGate:
    """The production gate. Imported lazily: firebase-admin is in the ``hosted`` extra only."""
    from civiscope_api.hosted_identity import HostedIdentity

    return HostedGate(
        HostedIdentity(
            settings.hosted_identity_project_id,
            workload_audience=settings.hosted_workload_audience,
            workload_subject=settings.hosted_workload_subject,
        )
    )
