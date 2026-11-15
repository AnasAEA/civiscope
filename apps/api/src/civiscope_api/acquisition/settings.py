"""Trusted configuration that selects the network boundary.

Read from the process environment only. No request, report, page or model output reaches this.
"""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from civiscope_api.acquisition.network import NetworkBoundary, fixture_boundary, public_boundary
from civiscope_api.contracts import ConnectorKind


class AcquisitionSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CIVISCOPE_", extra="ignore")

    environment: Literal["development", "test", "hosted"] = "hosted"
    """Defaults to the most restrictive value, so forgetting to set it cannot enable fixtures."""
    acquisition_connector: ConnectorKind = ConnectorKind.PUBLIC
    fixture_hosts: dict[str, str] = {}
    """Reserved host name -> ``127.0.0.1:port``. Used only by the fixture connector."""


def boundary_from_settings(settings: AcquisitionSettings) -> NetworkBoundary:
    if settings.acquisition_connector is ConnectorKind.FIXTURE:
        return fixture_boundary(settings.fixture_hosts, environment=settings.environment)
    return public_boundary()
