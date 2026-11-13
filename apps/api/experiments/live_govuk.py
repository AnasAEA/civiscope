"""Bounded live-source feasibility experiment against GOV.UK. Never run by the test suite.

Runs the same seed twice with identical budgets: once with fixed feed and link discovery, once with
the restricted planner allowed to search the approved index. Prints measurements as JSON. Page text
stays in memory; only URLs, counts, dates and sizes are reported.

    uv run python experiments/live_govuk.py <seed-url> [<seed-url> ...]
"""

import asyncio
import json
import sys
from collections import Counter

from civiscope_api.acquisition import FeedSource, collect, public_boundary
from civiscope_api.acquisition.govuk import GOVUK_INDEX, GOVUK_POLICY
from civiscope_api.acquisition.planner import GapQueryPlanner, PlannedSource
from civiscope_api.acquisition.rank import terms
from civiscope_api.contracts import AcquisitionRequest, FetchStatus, InvestigationRunResult

RELATED_COVERAGE = 0.5


def measure(result: InvestigationRunResult, adapter: object) -> dict[str, object]:
    seed = result.artifacts[0] if result.artifacts else None
    title_terms = set(terms(seed.title or "")) if seed else set()
    documents = []
    for artifact in result.artifacts[1:]:
        present = title_terms & set(terms(artifact.text))
        coverage = round(len(present) / len(title_terms), 2) if title_terms else 0.0
        declared = artifact.declared_published_at
        documents.append(
            {
                "url": artifact.source_url,
                "found_by": artifact.provenance.discovery_method.value,
                "declared_date": declared.raw if declared else None,
                "text_chars": len(artifact.text),
                "seed_title_term_coverage": coverage,
                "lexically_related": coverage >= RELATED_COVERAGE,
            }
        )
    attempts = Counter(a.fetch_status.value for a in result.acquisitions)
    return {
        "status": result.status.value,
        "stop_reason": result.stop_reason.value,
        "budget": result.budget.model_dump(),
        "fetch_attempts_by_status": dict(attempts),
        "fetched": attempts.get(FetchStatus.FETCHED.value, 0),
        "failed_or_blocked": sum(v for k, v in attempts.items() if k != "fetched"),
        "candidate_decisions": dict(
            Counter(f"{e.method.value}:{e.decision.value}" for e in result.discovery_trace)
        ),
        "candidate_urls": len({e.url for e in result.discovery_trace}) - 1,
        "additional_documents": len(documents),
        "lexically_related_documents": sum(d["lexically_related"] for d in documents),
        "observed_relationships": dict(
            Counter(r.relationship_type.value for r in result.relationships)
        ),
        "coverage_limitations": [
            f"{c.code.value}: {c.detail}" for c in result.coverage_limitations
        ],
        "planner_steps": [
            {"gap": s.gap.code.value, "action": s.action.model_dump(), "results": s.results}
            for s in getattr(adapter, "steps", [])
        ],
        "documents": documents,
    }


async def run(seed_url: str, label: str, adapter: object) -> dict[str, object]:
    request = AcquisitionRequest(
        run_id=f"live-{label}", seed_url=seed_url, source_policy=GOVUK_POLICY.ref
    )
    result = await collect(
        request, sources={GOVUK_POLICY.policy_id: adapter}, boundary=public_boundary()
    )
    return measure(result, adapter)


async def main(seeds: list[str]) -> None:
    report = []
    for seed in seeds:
        baseline = await run(seed, "baseline", FeedSource(GOVUK_POLICY))
        planned = await run(
            seed, "planner", PlannedSource(GOVUK_POLICY, GOVUK_INDEX, GapQueryPlanner())
        )
        report.append({"seed": seed, "baseline": baseline, "planner": planned})
    json.dump(report, sys.stdout, indent=2)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
