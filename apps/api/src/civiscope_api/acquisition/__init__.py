"""Safe bounded acquisition: one permitted seed in, a structured run result out."""

from civiscope_api.acquisition.collector import AcquisitionOptions, collect
from civiscope_api.acquisition.fetch import FetchLimits
from civiscope_api.acquisition.network import (
    BlockedDestinationError,
    FixtureUnavailableError,
    NetworkBoundary,
    fixture_boundary,
    public_boundary,
)
from civiscope_api.acquisition.settings import AcquisitionSettings, boundary_from_settings
from civiscope_api.acquisition.sources import (
    Candidate,
    DiscoveryContext,
    FeedSource,
    SourceAdapter,
)

__all__ = [
    "AcquisitionOptions",
    "AcquisitionSettings",
    "BlockedDestinationError",
    "Candidate",
    "DiscoveryContext",
    "FeedSource",
    "FetchLimits",
    "FixtureUnavailableError",
    "NetworkBoundary",
    "SourceAdapter",
    "boundary_from_settings",
    "collect",
    "fixture_boundary",
    "public_boundary",
]
