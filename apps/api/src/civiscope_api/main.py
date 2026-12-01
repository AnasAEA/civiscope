"""Application factory. Run with: uvicorn civiscope_api.main:create_app --factory"""

from typing import Annotated, Literal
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
    is_isolated_live_pilot_schema,
)
from civiscope_api.checkpoint_corpus import COLLECTION_ID, is_seed
from civiscope_api.contracts import ArtifactVersion, ReportSubmission
from civiscope_api.database import check_database
from civiscope_api.hosted import environment as database_environment
from civiscope_api.hosted import modes
from civiscope_api.hosted.config import check_mode
from civiscope_api.hosted.http import gate_for
from civiscope_api.hosted.routes import install_hosted_routes
from civiscope_api.hosted.sources import collection_kind
from civiscope_api.receipts import ReceiptResponse, ReportAccepted
from civiscope_api.review.api import install_review_api
from civiscope_api.review.store import CorrectionIntegration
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
    # Hosted only: closed, read_only or read_write.
    access_mode: str | None = None
    # Hosted only: what the worker collects from. "fixture" never fetches anything outside.
    collection: Literal["none", "fixture", "live"] | None = None


def create_app(
    settings: Settings | None = None,
    *,
    correction_integration: CorrectionIntegration | None = checkpoint_store,
) -> FastAPI:
    config = settings or get_settings()
    check_mode(config, role="api")
    if config.hosted_api_enabled or config.checkpoint_enabled or config.live_pilot_enabled:
        database_environment.check_at_startup(config)
    # Hosted mode always builds #75's HostedIdentity from the settings. Nothing can swap it.
    hosted_gate = gate_for(config) if config.hosted_api_enabled else None
    if config.live_pilot_enabled:
        if (
            not config.checkpoint_enabled
            or config.checkpoint_environment not in ("development", "test")
            or not is_isolated_live_pilot_schema(config.live_pilot_schema)
        ):
            raise ValueError(
                "GOV.UK live pilot requires an enabled development/test checkpoint and an "
                "isolated live_pilot_schema"
            )
        if config.development_identity_enabled:
            raise ValueError("GOV.UK live pilot cannot share a process with development identity")
    # Hosted: no /docs, /redoc or /openapi.json. They would answer without the workload token,
    # and the contract document is the reference for the web app.
    hidden = {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(
        title="Civiscope API", version=__version__, **(hidden if config.hosted_api_enabled else {})
    )
    install_review_api(app, config, correction_integration, hosted_gate)
    if hosted_gate is not None:
        install_hosted_routes(app, config, hosted_gate.caller)
        if config.hosted_participation == "open":
            from civiscope_api.citizen import install_citizen_routes

            install_citizen_routes(app, config, hosted_gate.caller)
        # Outermost, so a refused request never reaches the gate, a route or the database.
        modes.install(app, config.hosted_access_mode, config.hosted_participation)

    @app.exception_handler(psycopg.Error)
    async def database_unavailable(_request, _error) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

    @app.exception_handler(database_environment.DatabaseEnvironmentError)
    async def environment_mismatch(_request, _error) -> JSONResponse:
        return JSONResponse(
            status_code=503, content={"detail": database_environment.MISMATCH_DETAIL}
        )

    @app.exception_handler(checkpoint_store.SchemaIsolationError)
    async def schema_isolation_error(_request, _error) -> JSONResponse:
        return JSONResponse(
            status_code=503, content={"detail": "Live pilot requires an isolated database schema"}
        )

    def checkpoint_available() -> None:
        if not config.checkpoint_enabled:
            raise HTTPException(status_code=404, detail="Checkpoint disabled")
        if config.checkpoint_environment not in ("development", "test"):
            raise HTTPException(status_code=503, detail="Checkpoint requires development/test mode")
        if config.receipt_signing_key is None:
            raise HTTPException(status_code=503, detail="Receipt credentials are not configured")

    def _permitted_submission(report: ReportSubmission) -> bool:
        # Strict profile separation: a live-pilot instance only writes to its isolated pilot
        # schema, and a synthetic instance only accepts registered synthetic seeds.
        if config.live_pilot_enabled:
            return report.collection_id == GOVUK_PILOT_COLLECTION_ID and is_govuk_pilot_seed(
                report.submitted_url
            )
        return report.collection_id == COLLECTION_ID and is_seed(report.submitted_url)

    # The local demo's anonymous reports and token receipts. Never in hosted mode.
    if hosted_gate is None:

        @app.post("/reports", status_code=202, dependencies=[Depends(checkpoint_available)])
        def submit_report(report: ReportSubmission, response: Response) -> ReportAccepted:
            if not _permitted_submission(report):
                detail = (
                    f"Live pilot requires collection {GOVUK_PILOT_COLLECTION_ID} "
                    "and the approved GOV.UK pilot seed URL"
                    if config.live_pilot_enabled
                    else f"Checkpoint requires collection {COLLECTION_ID} and a corpus seed URL"
                )
                raise HTTPException(status_code=422, detail=detail)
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

    def hosted_ready(response: Response) -> ReadinessResponse:
        """The same checks as every hosted connection: reachable, marked hosted, and in
        read-only mode a login that cannot write."""
        checks = {"database": "ok", "environment": "ok"}
        try:
            with checkpoint_store.connection(config):
                pass
        except database_environment.DatabaseEnvironmentError:
            checks["environment"] = "mismatch"
        except psycopg.Error:
            checks = {"database": "unavailable", "environment": "unknown"}
        ok = checks == {"database": "ok", "environment": "ok"}
        if not ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="ready" if ok else "not_ready",
            check="readiness",
            checks=checks,
            access_mode=config.hosted_access_mode,
            collection=collection_kind(config),
        )

    @app.get(
        "/ready",
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
        response_model_exclude_none=True,
    )
    def ready(response: Response) -> ReadinessResponse:
        """Readiness: the dependencies needed to serve requests can be reached."""
        if config.hosted_api_enabled:
            return hosted_ready(response)
        database_ok = check_database(str(config.database_url), config.db_connect_timeout_seconds)
        if not database_ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="ready" if database_ok else "not_ready",
            check="readiness",
            checks={"database": "ok" if database_ok else "unavailable"},
        )

    return app
