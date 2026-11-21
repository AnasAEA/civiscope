"""Application factory. Run with: uvicorn civiscope_api.main:create_app --factory"""

from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Path, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from civiscope_api import __version__, checkpoint_store
from civiscope_api.acquisition.govuk import (
    GOVUK_PILOT_COLLECTION_ID,
    is_govuk_pilot_seed,
)
from civiscope_api.checkpoint_corpus import COLLECTION_ID, is_seed
from civiscope_api.contracts import ArtifactVersion, ReportSubmission
from civiscope_api.database import check_database
from civiscope_api.receipts import ReceiptResponse, ReportAccepted
from civiscope_api.settings import Settings, get_settings


class HealthResponse(BaseModel):
    status: str
    check: str
    service: str
    version: str
    detail: str


class ReadinessResponse(BaseModel):
    status: str
    check: str
    checks: dict[str, str]


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()
    app = FastAPI(title="Civiscope API", version=__version__)

    @app.exception_handler(psycopg.Error)
    async def database_unavailable(_request, _error) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

    def checkpoint_available() -> None:
        if not config.checkpoint_enabled:
            raise HTTPException(status_code=404, detail="Checkpoint disabled")
        if config.checkpoint_environment not in ("development", "test"):
            raise HTTPException(status_code=503, detail="Checkpoint requires development/test mode")
        if config.receipt_signing_key is None:
            raise HTTPException(status_code=503, detail="Receipt credentials are not configured")

    def _permitted_submission(report: ReportSubmission) -> bool:
        if report.collection_id == COLLECTION_ID:
            return is_seed(report.submitted_url)
        if config.live_pilot_enabled and report.collection_id == GOVUK_PILOT_COLLECTION_ID:
            return is_govuk_pilot_seed(report.submitted_url)
        return False

    @app.post("/reports", status_code=202, dependencies=[Depends(checkpoint_available)])
    def submit_report(report: ReportSubmission, response: Response) -> ReportAccepted:
        if not _permitted_submission(report):
            raise HTTPException(
                status_code=422,
                detail=f"Checkpoint requires collection {COLLECTION_ID} and a corpus seed URL",
            )
        try:
            accepted = checkpoint_store.submit(config, report)
        except checkpoint_store.IdempotencyConflict:
            raise HTTPException(
                status_code=409, detail="Idempotency key payload conflict"
            ) from None
        response.headers["Cache-Control"] = "no-store"
        response.headers["Location"] = f"/receipts/{accepted.receipt_id}"
        return accepted

    @app.get("/receipts/{receipt_id}", dependencies=[Depends(checkpoint_available)])
    def receipt(
        receipt_id: UUID,
        response: Response,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ) -> ReceiptResponse:
        if credentials is None:
            raise HTTPException(
                status_code=401,
                detail="Private bearer token required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        found = checkpoint_store.get_receipt(config, receipt_id, credentials.credentials)
        if found is None:
            raise HTTPException(status_code=404, detail="Receipt not found")
        response.headers["Cache-Control"] = "no-store"
        return found

    @app.get(
        "/receipts/{receipt_id}/artifacts/{version_id}",
        dependencies=[Depends(checkpoint_available)],
    )
    def receipt_artifact(
        receipt_id: UUID,
        version_id: Annotated[str, Path(max_length=128)],
        response: Response,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ) -> ArtifactVersion:
        """Text and passages of one version this receipt's run collected, to show its spans.

        Same private token as the receipt. Unknown receipt, wrong token and a version from any
        other run all give the same 404.
        """
        if credentials is None:
            raise HTTPException(
                status_code=401,
                detail="Private bearer token required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        found = checkpoint_store.get_receipt_artifact(
            config, receipt_id, credentials.credentials, version_id
        )
        if found is None:
            raise HTTPException(status_code=404, detail="Artifact not found")
        response.headers["Cache-Control"] = "no-store"
        return found

    @app.get("/health")
    def health() -> HealthResponse:
        """Liveness: the process is running. This says nothing about its dependencies."""
        return HealthResponse(
            status="ok",
            check="liveness",
            service="civiscope-api",
            version=__version__,
            detail="The API process is running. See /ready for dependency status.",
        )

    @app.get(
        "/ready",
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
    )
    def ready(response: Response) -> ReadinessResponse:
        """Readiness: the dependencies needed to serve requests can be reached."""
        database_ok = check_database(str(config.database_url), config.db_connect_timeout_seconds)
        if not database_ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="ready" if database_ok else "not_ready",
            check="readiness",
            checks={"database": "ok" if database_ok else "unavailable"},
        )

    return app
