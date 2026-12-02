"""Authored controls for the two published-source demo presets."""

from collections.abc import Mapping

from civiscope_api.claim_comparison import (
    ClaimComparison,
    ComparisonClaim,
    EvidenceCandidate,
    compare_claim,
)
from civiscope_api.claim_comparison.rules import read_evidence
from civiscope_api.contracts import ArtifactVersion
from civiscope_api.contracts.artifacts import MAX_QUOTE_LENGTH

_WMO_URL = (
    "https://public.wmo.int/media/news/"
    "wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level"
)
_WMO_REPRINT_URL = (
    "https://public.wmo.int/news/media-centre/"
    "wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level"
)
_NASA_URL = (
    "https://www.nasa.gov/news-release/"
    "nasa-confirms-dart-mission-impact-changed-asteroids-motion-in-space/"
)


def _measurement_passage(artifact: ArtifactVersion, metric: str) -> EvidenceCandidate | None:
    for passage in artifact.passages:
        if passage.end - passage.start > MAX_QUOTE_LENGTH:
            continue
        if read_evidence(artifact.passage_text(passage), metric):
            return EvidenceCandidate(span=artifact.span(passage.start, passage.end))
    return None


def compare_demo_controls(
    seed_url: str,
    artifacts: Mapping[str, ArtifactVersion],
) -> tuple[ClaimComparison, ...]:
    """Compare authored claims to the current capture when it has a known demo seed."""
    if seed_url == _WMO_URL:
        metric = "dataset_threshold"
        urls = (_WMO_URL, _WMO_REPRINT_URL)
        controls = (("demo-wmo-every", "Every WMO dataset exceeded 1.5°C in 2024."),)
    elif seed_url == _NASA_URL:
        metric = "orbit_change"
        urls = (_NASA_URL,)
        controls = (
            ("demo-dart-seconds", "DART changed Dimorphos’s orbital period by 32 seconds."),
            ("demo-dart-minutes", "DART changed Dimorphos’s orbital period by 32 minutes."),
        )
    else:
        return ()
    by_url = {artifact.source_url: artifact for artifact in artifacts.values()}
    candidates = [
        passage
        for url in urls
        if url in by_url and (passage := _measurement_passage(by_url[url], metric)) is not None
    ]
    return tuple(
        compare_claim(ComparisonClaim(claim_id=claim_id, text=text), candidates, artifacts)
        for claim_id, text in controls
    )
