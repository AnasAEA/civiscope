"""Opt-in local reviewer routes. Authentication never comes from request identity fields."""

from ipaddress import ip_address
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from civiscope_api.checkpoint_store import ContributionAccepted
from civiscope_api.contracts import ArtifactVersion, ReportSubmission
from civiscope_api.hosted import admission
from civiscope_api.hosted.http import INVITATION_HEADER, HostedGate
from civiscope_api.review import access, requests, store
from civiscope_api.review.contracts import CorrectionAccepted, CorrectionEvent, CorrectionRequest
from civiscope_api.review.store import CorrectionIntegration, ReviewError
from civiscope_api.settings import Settings

Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


def _private_path(path: str) -> bool:
    return path in (
        "/reports",
        "/me",
        "/investigations",
        "/moderation-requests",
    ) or path.startswith(
        ("/investigations/", "/receipts/", "/me/", "/comments/", "/public-requests/", "/admin/")
    )


class HostedContributionAccepted(BaseModel):
    """Hosted contributions have no private token: the receipt belongs to the signed-in user."""

    contribution_id: UUID
    investigation_id: UUID
    receipt_id: UUID
    accepted_revision: int


def _model_fields(model, seen: set[str]) -> set[str]:
    for name, field in model.model_fields.items():
        seen.add(name)
        nested = field.annotation
        if isinstance(nested, type) and issubclass(nested, BaseModel):
            _model_fields(nested, seen)
    return seen


# Names a report location may show. Any other part (an unknown key someone sent, a validator tag)
# is dropped, so the error never repeats what was submitted.
REPORT_FIELDS = frozenset(_model_fields(ReportSubmission, {"body"}))


def _report_validation_detail(error: RequestValidationError) -> list[dict]:
    """FastAPI's list shape with only the error type and the field location. The web form maps
    the last location part to its own label; msg, input and ctx can echo the submitted values."""
    return [
        {
            "type": item["type"],
            "loc": [part for part in item["loc"] if isinstance(part, int) or part in REPORT_FIELDS],
        }
        for item in error.errors()
    ]


def install_review_api(
    app: FastAPI,
    settings: Settings,
    integration: CorrectionIntegration | None,
    hosted_gate: HostedGate | None = None,
) -> None:
    """Hosted mode passes ``hosted_gate``; the local demo keeps its loopback-only routes."""
    hosted = settings.hosted_api_enabled
    if hosted != (hosted_gate is not None):
        raise ValueError("Hosted mode and its gate go together")
    if settings.development_identity_enabled and (
        not settings.checkpoint_enabled
        or settings.checkpoint_environment not in ("development", "test")
    ):
        raise ValueError("Development identity requires an enabled development/test checkpoint")

    @app.middleware("http")
    async def private_investigation_response(request: Request, call_next):
        response = await call_next(request)
        if _private_path(request.url.path):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def safe_review_validation(request: Request, error: RequestValidationError):
        if request.url.path == "/reports":
            return JSONResponse(
                status_code=422, content={"detail": _report_validation_detail(error)}
            )
        if _private_path(request.url.path):
            return JSONResponse(status_code=422, content={"detail": "Invalid checkpoint request"})
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(ReviewError)
    async def safe_review_error(_request: Request, error: ReviewError):
        headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else {}
        if error.status == 429:
            headers = {"Retry-After": str(admission.RETRY_AFTER_SECONDS)}
        return JSONResponse(
            status_code=error.status, content={"detail": error.detail}, headers=headers
        )

    def available(request: Request) -> None:
        if hosted:
            return  # checked once at startup (hosted/config.py), callers by the gate
        if not settings.checkpoint_enabled:
            raise HTTPException(404, "Checkpoint disabled")
        if not settings.development_identity_enabled or settings.checkpoint_environment not in (
            "development",
            "test",
        ):
            raise HTTPException(503, "Development identity is disabled")
        if any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-real-ip")):
            raise HTTPException(403, "Development identity requires a direct local client")
        if settings.receipt_signing_key is None:
            raise HTTPException(503, "Receipt credentials are not configured")
        try:
            local = request.client is not None and ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local:
            raise HTTPException(403, "Development identity requires a loopback client")

    def bearer(credentials: Bearer) -> str:
        if credentials is None:
            raise ReviewError(401, "Valid bearer credential required")
        return credentials.credentials

    Caller = Annotated[store.Credential, Depends(hosted_gate.caller if hosted else bearer)]

    router = APIRouter(
        prefix="/investigations/{investigation_id}", dependencies=[Depends(available)]
    )

    open_mode = hosted and settings.hosted_participation == "open"

    @router.post("/corrections", status_code=202)
    def submit(
        investigation_id: UUID, body: CorrectionRequest, caller: Caller, response: Response
    ) -> CorrectionAccepted | store.CitizenCorrectionAccepted:
        accepted = store.submit_correction(settings, integration, caller, investigation_id, body)
        response.headers["Location"] = (
            f"/investigations/{investigation_id}/corrections/{accepted.correction.correction_id}"
        )
        return accepted

    @router.get("/corrections")
    def list_events(
        investigation_id: UUID, caller: Caller, state: Literal["active", "all"] = "active"
    ) -> dict[str, list[CorrectionEvent] | list[store.CitizenCorrectionEvent]]:
        return {"items": store.read_corrections(settings, caller, investigation_id, state=state)}

    @router.get("/corrections/{correction_id}")
    def read(
        investigation_id: UUID, correction_id: UUID, caller: Caller
    ) -> CorrectionEvent | store.CitizenCorrectionEvent:
        return store.read_correction(settings, caller, investigation_id, correction_id)

    if not open_mode:

        @router.post("/invitations", status_code=201)
        def issue_invitation(
            investigation_id: UUID,
            body: access.InvitationRequest,
            caller: Caller,
            response: Response,
        ) -> access.InvitationIssued:
            issued = access.issue_invitation(settings, caller, investigation_id, body)
            response.headers["Location"] = (
                f"/investigations/{investigation_id}/invitations/{issued.invitation_id}"
            )
            return issued

        @router.delete("/invitations/{invitation_id}", status_code=204)
        def revoke_invitation(investigation_id: UUID, invitation_id: UUID, caller: Caller) -> None:
            access.revoke_invitation(settings, caller, investigation_id, invitation_id)

    @router.post("/contributions", status_code=202)
    def submit_contribution(
        investigation_id: UUID,
        body: access.ContributionRequest,
        caller: Caller,
        response: Response,
        invitation: Annotated[str | None, Header(alias=INVITATION_HEADER, max_length=64)] = None,
    ) -> ContributionAccepted | HostedContributionAccepted:
        if open_mode:
            accepted = access.submit_open_contribution(settings, caller, investigation_id, body)
            response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
            return HostedContributionAccepted(**accepted.model_dump(exclude={"private_token"}))
        if hosted:
            # The invitation secret travels in its own header, never in the path or query.
            accepted = access.submit_contribution(
                settings, invitation, investigation_id, body, caller=caller
            )
            response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
            return HostedContributionAccepted(**accepted.model_dump(exclude={"private_token"}))
        accepted = access.submit_contribution(settings, caller, investigation_id, body)
        response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
        return accepted

    @router.get("")
    def investigation(
        investigation_id: UUID, caller: Caller
    ) -> access.InvestigationState | access.CitizenInvestigationState:
        return access.read_state(settings, caller, investigation_id)

    @router.get("/evidence-requests")
    def current_evidence_requests(
        investigation_id: UUID, caller: Caller
    ) -> requests.EvidenceRequestsResponse:
        return requests.read_current_evidence_requests(settings, caller, investigation_id)

    @router.get("/versions")
    def versions(
        investigation_id: UUID,
        caller: Caller,
        after_sequence: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> access.VersionHistory:
        return access.read_history(settings, caller, investigation_id, after_sequence, limit)

    @router.get("/versions/{version_record_id}")
    def version(
        investigation_id: UUID, version_record_id: UUID, caller: Caller
    ) -> access.VersionRecord:
        return access.read_version(settings, caller, investigation_id, version_record_id)

    @router.get("/versions/{version_record_id}/evidence-requests")
    def evidence_requests(
        investigation_id: UUID, version_record_id: UUID, caller: Caller
    ) -> requests.EvidenceRequestsResponse:
        return requests.read_evidence_requests(
            settings, caller, investigation_id, version_record_id
        )

    @router.get("/versions/{version_record_id}/artifacts/{artifact_version_id}")
    def artifact(
        investigation_id: UUID,
        version_record_id: UUID,
        artifact_version_id: str,
        caller: Caller,
    ) -> ArtifactVersion:
        return access.read_artifact(
            settings, caller, investigation_id, version_record_id, artifact_version_id
        )

    app.include_router(router)
