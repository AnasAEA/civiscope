"""Optional semantic profile for claim comparison (``claim-comparison-1`` output).

The deterministic comparison in the parent package stays the default. This profile adds claim
decomposition from the reported page, hybrid BM25 and dense retrieval, a cross-encoder reranker
and an NLI verifier, all from bundled ONNX files and without network access.
"""

import json
import os
import platform
import time
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from civiscope_api.claim_comparison import ClaimComparisons, ComparisonClaim
from civiscope_api.claim_comparison.projection import _reference_span
from civiscope_api.claim_comparison.semantic.models import ModelUnavailable, load_models
from civiscope_api.claim_comparison.semantic.pipeline import (
    DeadlineExceeded,
    Outcome,
    Policy,
    SemanticComparator,
)
from civiscope_api.contracts import ArtifactVersion, InvestigationRunResult

PROFILE_ENV = "CLAIM_COMPARISON_PROFILE"
PROFILES = ("deterministic", "semantic")
MODEL_DIR_ENV = "SEMANTIC_MODEL_DIR"
DEADLINE_ENV = "SEMANTIC_DEADLINE_SECONDS"
FINGERPRINT_ENV = "SEMANTIC_BUNDLE_FINGERPRINT"
# The evaluated bundle's manifest, copied next to the models by the image build.
BUNDLE_MANIFEST = "model-bundle.json"
DEFAULT_VERIFIER = "verifier-deberta-base-fever"
# The hosted analyzer gives a request 45 s, process start and the reply included. The semantic
# stage must be done by 33 s from the start of the analysis, which leaves time for the
# deterministic fallback, the bundle and the process around it.
DEFAULT_DEADLINE_SECONDS = 33.0
# Loading the models and retrieval take about 8 to 12 s on the analyzer's 4 vCPUs: with less
# time left than this the semantic stage is not started.
MIN_SECONDS_TO_START = 14.0

__all__ = [
    "DeadlineExceeded",
    "ModelUnavailable",
    "Policy",
    "SemanticComparator",
    "comparator_from_env",
    "request_claims",
    "requested_profile",
    "semantic_compare_requests",
    "semantic_profile",
]


def request_claims(
    response: dict, artifacts: Mapping[str, ArtifactVersion]
) -> list[ComparisonClaim]:
    """The claim requests of one publication, with their stable request IDs and exact spans."""
    claims = []
    for request in response.get("requests", ()):
        if request["kind"] != "claim_primary_evidence":
            continue
        refs = [ref for ref in request["references"] if ref["role"] == "claim_passage"]
        if len(refs) != 1 or refs[0].get("quote") is None:
            raise ValueError("a claim request must contain one exact claim quote")
        span = _reference_span(refs[0], artifacts)
        claims.append(
            ComparisonClaim(
                claim_id=request["request_id"],
                request_id=request["request_id"],
                text=span.quote,
                span=span,
            )
        )
    return claims


def requested_profile() -> str:
    return os.environ.get(PROFILE_ENV, "deterministic").strip() or "deterministic"


@lru_cache(maxsize=1)
def comparator_from_env() -> SemanticComparator:
    """Load the bundled models named by the environment. Raises when they cannot be used."""
    root = Path(os.environ.get(MODEL_DIR_ENV, "/srv/models"))
    models = load_models(
        root,
        verifier=os.environ.get("SEMANTIC_VERIFIER", DEFAULT_VERIFIER),
        verifier_precision=os.environ.get("SEMANTIC_VERIFIER_PRECISION", "fp32"),
        retrieval_precision=os.environ.get("SEMANTIC_RETRIEVAL_PRECISION", "int8"),
        threads=int(os.environ.get("SEMANTIC_THREADS", "4")),
        verify_digests=os.environ.get("SEMANTIC_VERIFY_DIGESTS") == "1",
    )
    expected = os.environ.get(FINGERPRINT_ENV)
    if not expected and (root / BUNDLE_MANIFEST).is_file():
        expected = json.loads((root / BUNDLE_MANIFEST).read_text())["fingerprint"]
    if expected and models.fingerprint != expected:
        raise ModelUnavailable(
            f"model bundle {models.fingerprint[:16]} is not the expected {expected[:16]}"
        )
    return SemanticComparator(models)


def semantic_compare_requests(
    comparator: SemanticComparator,
    run: InvestigationRunResult,
    response: dict,
    *,
    version_record_id: str,
    machine_version_id: str,
    artifacts: Mapping[str, ArtifactVersion],
    deadline: float | None = None,
) -> Outcome:
    """Same publication checks as the deterministic join, then the semantic comparison."""
    if (
        response.get("contract") != "evidence-request-1"
        or response.get("version_record_id") != version_record_id
        or response.get("machine_version_id") != machine_version_id
    ):
        raise ValueError("evidence requests must come from the same publication")
    return comparator.compare(
        run,
        artifacts,
        version_record_id=version_record_id,
        requests=request_claims(response, artifacts),
        deadline=deadline,
    )


def _cpu() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def semantic_profile(
    run: InvestigationRunResult,
    response: dict,
    *,
    version_record_id: str,
    machine_version_id: str,
    artifacts: Mapping[str, ArtifactVersion],
    started: float,
) -> tuple[ClaimComparisons | None, dict]:
    """Run the profile the environment asks for. Never raises: on any problem it returns no
    comparisons and says why, and the caller uses the deterministic comparison.

    ``started`` is the ``time.monotonic()`` value at which the analysis began."""
    requested = requested_profile()
    profile: dict = {"requested": requested, "used": None}
    if requested not in PROFILES:
        profile["fallback"] = f"unknown {PROFILE_ENV} {requested[:40]!r}"
        return None, profile
    if requested == "deterministic":
        return None, profile
    try:
        deadline = started + float(os.environ.get(DEADLINE_ENV, DEFAULT_DEADLINE_SECONDS))
        if deadline - time.monotonic() < MIN_SECONDS_TO_START:
            raise DeadlineExceeded("too little time left to load the models")
        comparator = comparator_from_env()
        outcome = semantic_compare_requests(
            comparator,
            run,
            response,
            version_record_id=version_record_id,
            machine_version_id=machine_version_id,
            artifacts=artifacts,
            deadline=deadline,
        )
    except Exception as error:  # missing or damaged models, deadline, runtime failure
        profile["fallback"] = f"{type(error).__name__}: {error}"[:200]
        return None, profile
    profile["used"] = "semantic"
    profile["models"] = [
        {"repository": r.repository, "revision": r.revision, "file": r.weights}
        for r in comparator.models.records
    ]
    profile["bundle_fingerprint"] = comparator.models.fingerprint
    profile["pool"] = outcome.info["pool"]
    profile["windows_unread"] = outcome.info["windows_unread"]
    profile["runtime"] = {"machine": platform.machine(), "cpu": _cpu()}
    profile["seconds"] = round(time.monotonic() - started, 2)
    return outcome.comparisons, profile
