"""How a hosted request says who sent it. See docs/architecture/hosted-backend-contract.md.

    Authorization: Bearer <Firebase ID token of the signed-in user>
    X-Civiscope-Workload-Authorization: Bearer <Google ID token of the reader's service account>
    Civiscope-Invitation: inv_...   (contributions only)

Both tokens are checked by #75's ``HostedIdentity.authenticate``, workload first. The database
binding is then read on every request: hosted/enrollment.py for invited participants,
citizen/policy.py with ``HOSTED_PARTICIPATION=open``.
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
    def __init__(self, identity: Authenticator, settings=None):
        self.identity = identity
        # None, or invited participation: today's enrolled callers, unchanged.
        self.open = settings is not None and settings.hosted_participation == "open"
        self.settings = settings

    def caller(self, request: Request):
        identity = self.identity.authenticate(request.headers)
        if self.open:
            from civiscope_api.citizen.policy import CitizenCaller

            return CitizenCaller(identity, self.settings)
        return EnrolledCaller(identity)


def gate_for(settings) -> HostedGate:
    """The production gate. Imported lazily: firebase-admin is in the ``hosted`` extra only."""
    from civiscope_api.hosted_identity import HostedIdentity

    return HostedGate(
        HostedIdentity(
            settings.hosted_identity_project_id,
            workload_audience=settings.hosted_workload_audience,
            workload_subject=settings.hosted_workload_subject,
            open_participation=settings.hosted_participation == "open",
            sign_in_providers=settings.hosted_sign_in_providers,
        ),
        settings,
    )
