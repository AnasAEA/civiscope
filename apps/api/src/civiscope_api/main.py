"""Application factory. Run with: uvicorn civiscope_api.main:create_app --factory"""

from fastapi import FastAPI, Response, status
from pydantic import BaseModel

from civiscope_api import __version__
from civiscope_api.database import check_database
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
