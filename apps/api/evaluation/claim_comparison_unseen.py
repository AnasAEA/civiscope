"""Measure the frozen demo rules on claim families outside their development set."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from claim_comparison_demo import DemoBundle
from claim_comparison_eval import _counts, _lexical_ranks, _terms

from civiscope_api.claim_comparison import ComparisonClaim, EvidenceCandidate, compare_claim
from civiscope_api.contracts import ArtifactVersion
from civiscope_api.contracts.examples import example_artifact

MDN = "av_77042f9d6a10b065b594032c4a35c40c"


@dataclass(frozen=True, slots=True)
class Example:
    id: str
    topic: str
    claim: str
    gold: str
    rationale: str
    evidence: str


EXAMPLES = (
    Example(
        "hsts-unit",
        "hsts",
        "The HSTS max-age directive is measured in seconds.",
        "supports",
        "The passage states the unit.",
        "p0014",
    ),
    Example(
        "hsts-negation",
        "hsts",
        "HSTS preload does not require the includeSubDomains directive.",
        "contradicts",
        "The directive is explicitly required for preload.",
        "p0018",
    ),
    Example(
        "hsts-preload-scope",
        "hsts",
        "Every HSTS response must use a max-age of at least 31,536,000 seconds.",
        "insufficient",
        "The minimum applies to preload eligibility only.",
        "p0018",
    ),
    Example(
        "ferry-number-coincidence",
        "ferry",
        "The ferry carries 24 vehicles per trip.",
        "insufficient",
        "24 is a sailing duration, and the vehicle capacity is unknown.",
        "The ferry route crosses the bay in 24 minutes during the summer timetable.",
    ),
    Example(
        "ferry-operation",
        "ferry",
        "Bicycles may board the harbour ferry after 18:00.",
        "contradicts",
        "The notice explicitly prohibits boarding after 18:00.",
        "Bicycles may not board the harbour ferry after 18:00.",
    ),
    Example(
        "ferry-related",
        "ferry",
        "The harbour ferry runs every 20 minutes on Sundays.",
        "insufficient",
        "Sunday ticket validity gives no timetable.",
        "On Sundays, harbour ferry tickets can also be used on local buses.",
    ),
    Example(
        "reservoir-scope",
        "water",
        "All town reservoirs were below 40% capacity in June.",
        "insufficient",
        "The record gives a value for one reservoir.",
        "The town's North Reservoir was at 39% capacity in June.",
    ),
    Example(
        "reservoir-positive",
        "water",
        "North Reservoir was at 39% capacity in June.",
        "supports",
        "The date, reservoir and capacity coincide.",
        "In June, North Reservoir reported a storage level equal to 39% of its capacity.",
    ),
    Example(
        "reservoir-wrong-period",
        "water",
        "North Reservoir was at 39% capacity in June.",
        "insufficient",
        "The cited figure is from March.",
        "In March, North Reservoir reported a storage level equal to 39% of its capacity.",
    ),
)


def evaluate(capture: Path) -> dict:
    hsts = DemoBundle.load(capture)
    rows = []
    for topic in ("hsts", "ferry", "water"):
        examples = [example for example in EXAMPLES if example.topic == topic]
        spans = []
        artifacts: dict[str, ArtifactVersion] = {}
        for example in examples:
            if topic == "hsts":
                spans.append(hsts.passage(f"{MDN}:{example.evidence}"))
                artifacts[MDN] = hsts.artifacts[MDN]
            else:
                artifact = example_artifact(
                    f"https://records.example/{example.id}", example.evidence, title=example.id
                )
                spans.append(EvidenceCandidate(span=artifact.span(0, len(artifact.text))))
                artifacts[artifact.version_id] = artifact
        indices, scores = _lexical_ranks(
            [item.span.quote for item in spans], [example.claim for example in examples]
        )
        for i, (example, evidence) in enumerate(zip(examples, spans, strict=True)):
            result = compare_claim(
                ComparisonClaim(claim_id=example.id, text=example.claim), [evidence], artifacts
            )
            assessment = result.evidence[0]
            lexical = (
                scores[i, list(indices[i]).index(i)] > 0
                and len(_terms(example.claim) & _terms(evidence.span.quote)) >= 2
            )
            rows.append(
                {
                    "id": example.id,
                    "topic": topic,
                    "gold": example.gold,
                    "rationale": example.rationale,
                    "rules": assessment.relationship,
                    "rule_reason": assessment.reason,
                    "bm25_proxy": "supports" if lexical else "insufficient",
                }
            )
    return {
        "metrics": {method: _counts(rows, method) for method in ("rules", "bm25_proxy")},
        "rules_abstentions": sum(row["rules"] == "insufficient" for row in rows),
        "cases": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hsts_capture", type=Path)
    print(json.dumps(evaluate(parser.parse_args().hsts_capture), indent=2))


if __name__ == "__main__":
    main()
