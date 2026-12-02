"""Optional semantic profile for claim comparison (``claim-comparison-1`` output).

The deterministic comparison in the parent package stays the default. This profile adds claim
decomposition from the reported page, hybrid BM25 and dense retrieval, a cross-encoder reranker
and an NLI verifier, all from bundled ONNX files and without network access.
"""

import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from civiscope_api.claim_comparison import ClaimComparisons, ComparisonClaim
from civiscope_api.claim_comparison.projection import _reference_span
from civiscope_api.claim_comparison.semantic.models import ModelUnavailable, load_models
from civiscope_api.claim_comparison.semantic.pipeline import Policy, SemanticComparator
from civiscope_api.contracts import ArtifactVersion, InvestigationRunResult

PROFILE_ENV = "CLAIM_COMPARISON_PROFILE"
MODEL_DIR_ENV = "SEMANTIC_MODEL_DIR"
DEFAULT_VERIFIER = "verifier-deberta-large-wanli"

__all__ = [
    "ModelUnavailable",
    "Policy",
    "SemanticComparator",
    "comparator_from_env",
    "request_claims",
    "semantic_compare_requests",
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


@lru_cache(maxsize=1)
def comparator_from_env() -> SemanticComparator | None:
    """The semantic comparator when the profile is enabled and its models are present."""
    if os.environ.get(PROFILE_ENV, "deterministic") != "semantic":
        return None
    root = Path(os.environ.get(MODEL_DIR_ENV, "/srv/models"))
    models = load_models(
        root,
        verifier=os.environ.get("SEMANTIC_VERIFIER", DEFAULT_VERIFIER),
        verifier_precision=os.environ.get("SEMANTIC_VERIFIER_PRECISION", "fp32"),
        retrieval_precision=os.environ.get("SEMANTIC_RETRIEVAL_PRECISION", "int8"),
        threads=int(os.environ.get("SEMANTIC_THREADS", "4")),
    )
    # The hosted analyzer has 45 s per request, model loading and collection included.
    budget = float(os.environ.get("SEMANTIC_TIME_BUDGET", "20"))
    return SemanticComparator(models, Policy(time_budget_seconds=budget))


def semantic_compare_requests(
    comparator: SemanticComparator,
    run: InvestigationRunResult,
    response: dict,
    *,
    version_record_id: str,
    machine_version_id: str,
    artifacts: Mapping[str, ArtifactVersion],
) -> ClaimComparisons:
    """Same publication checks as the deterministic join, then the semantic comparison."""
    if (
        response.get("contract") != "evidence-request-1"
        or response.get("version_record_id") != version_record_id
        or response.get("machine_version_id") != machine_version_id
    ):
        raise ValueError("evidence requests must come from the same publication")
    comparisons, _ = comparator.compare(
        run,
        artifacts,
        version_record_id=version_record_id,
        requests=request_claims(response, artifacts),
    )
    return comparisons
