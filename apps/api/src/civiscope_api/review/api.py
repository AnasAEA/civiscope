"""Opt-in local reviewer routes. Authentication never comes from request identity fields."""

from ipaddress import ip_address
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from civiscope_api.review import store
from civiscope_api.review.contracts import CorrectionAccepted, CorrectionEvent, CorrectionRequest
from civiscope_api.review.store import CorrectionIntegration, ReviewError
from civiscope_api.settings import Settings

Credential = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


def _correction_path(path: str) -> bool:
    parts = path.split("/")
    return len(parts) >= 4 and parts[1] == "investigations" and parts[3] == "corrections"


def install_review_api(
    app: FastAPI, settings: Settings, integration: CorrectionIntegration | None
) -> None:
    if settings.development_identity_enabled and (
        not settings.checkpoint_enabled
        or settings.checkpoint_environment not in ("development", "test")
    ):
        raise ValueError("Development identity requires an enabled development/test checkpoint")

    @app.middleware("http")
    async def private_investigation_response(request: Request, call_next):
        response = await call_next(request)
        if _correction_path(request.url.path):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def safe_review_validation(request: Request, error: RequestValidationError):
        if _correction_path(request.url.path):
            return JSONResponse(status_code=422, content={"detail": "Invalid correction request"})
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(ReviewError)
    async def safe_review_error(_request: Request, error: ReviewError):
        headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else {}
        return JSONResponse(
            status_code=error.status, content={"detail": error.detail}, headers=headers
        )

    def available(request: Request) -> None:
        if not settings.checkpoint_enabled:
            raise HTTPException(404, "Checkpoint disabled")
        if not settings.development_identity_enabled or settings.checkpoint_environment not in (
            "development",
            "test",
        ):
            raise HTTPException(503, "Development reviewer identity is disabled")
        if any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-real-ip")):
            raise HTTPException(403, "Development reviewer identity requires a direct local client")
        if settings.receipt_signing_key is None:
            raise HTTPException(503, "Receipt credentials are not configured")
        try:
            local = request.client is not None and ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local:
            raise HTTPException(403, "Development reviewer identity requires a loopback client")

    def token(credentials: HTTPAuthorizationCredentials | None) -> str:
        if credentials is None:
            raise ReviewError(401, "Valid bearer credential required")
        return credentials.credentials

    router = APIRouter(
        prefix="/investigations/{investigation_id}", dependencies=[Depends(available)]
    )

    @router.post("/corrections", status_code=202)
    def submit(
        investigation_id: UUID, body: CorrectionRequest, credentials: Credential, response: Response
    ) -> CorrectionAccepted:
        accepted = store.submit_correction(
            settings, integration, token(credentials), investigation_id, body
        )
        response.headers["Location"] = (
            f"/investigations/{investigation_id}/corrections/{accepted.correction.correction_id}"
        )
        return accepted

    @router.get("/corrections")
    def list_events(
        investigation_id: UUID, credentials: Credential, state: Literal["active", "all"] = "active"
    ) -> dict[str, list[CorrectionEvent]]:
        return {
            "items": store.read_corrections(
                settings, token(credentials), investigation_id, state=state
            )
        }

    @router.get("/corrections/{correction_id}")
    def read(
        investigation_id: UUID, correction_id: UUID, credentials: Credential
    ) -> CorrectionEvent:
        return store.read_correction(settings, token(credentials), investigation_id, correction_id)

    app.include_router(router)
