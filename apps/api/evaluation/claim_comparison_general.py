"""Measure the rules on authored development examples and optionally on EQUATE."""

import argparse
import hashlib
import json
from collections.abc import Iterable
from pathlib import Path

from claim_comparison_eval import _counts
from pydantic import ValidationError

from civiscope_api.claim_comparison import ComparisonClaim, EvidenceCandidate, compare_claim
from civiscope_api.contracts.examples import example_artifact

# The labels below are development controls. The optional JSONL inputs keep their original labels.
DEVELOPMENT = (
    (
        "owned-metric",
        "The annual attendance of Elm Museum was at least 90,000 in 2024.",
        "Elm Museum's annual attendance was 95,000 in 2024.",
        "supports",
    ),
    (
        "annual-vs-monthly",
        "The annual attendance of Elm Museum was 95,000 in 2024.",
        "Elm Museum's monthly attendance was 95,000 in 2024.",
        "insufficient",
    ),
    (
        "deadline-inclusive",
        "Cedar Library first opened by March 5, 2022.",
        "Cedar Library first opened on 2022-03-05.",
        "supports",
    ),
    (
        "deadline-exclusive",
        "Cedar Library first opened before March 5, 2022.",
        "Cedar Library first opened on 2022-03-05.",
        "contradicts",
    ),
    (
        "matching-condition",
        "Cedar Park requires a permit if capacity is limited.",
        "If capacity is limited, Cedar Park requires a permit.",
        "supports",
    ),
    (
        "mismatched-condition",
        "Cedar Park requires a permit when the main entrance is open.",
        "Cedar Park requires a permit when the east entrance is open.",
        "insufficient",
    ),
    (
        "length",
        "The west tunnel is 1.2 km long.",
        "The length of the west tunnel is 1,200 metres.",
        "supports",
    ),
    (
        "height",
        "The east tower is 80 ft tall.",
        "The east tower is 24.384 m in height.",
        "supports",
    ),
    (
        "different-entity",
        "The west tunnel is 1.2 km long.",
        "The east tunnel is 1,200 metres long.",
        "insufficient",
    ),
    (
        "different-dimension",
        "The west tunnel is 1.2 km long.",
        "The west tunnel is 1,200 seconds long.",
        "insufficient",
    ),
    (
        "stable-mismatch",
        "The east tower is 80 metres tall.",
        "The east tower is 70 metres tall.",
        "contradicts",
    ),
    (
        "strict-boundary",
        "The vehicle speed limit is above 36 km/h.",
        "The vehicle speed limit is 10 m/s.",
        "contradicts",
    ),
    (
        "inclusive-boundary",
        "The vehicle speed limit is ≥36 km/h.",
        "The vehicle speed limit is 10 m/s.",
        "supports",
    ),
    (
        "measurement-period",
        "Plant output was 120 tonnes in 2024.",
        "Plant output was 120 tonnes in 2023.",
        "insufficient",
    ),
    (
        "at-least",
        "Plant output was at least 100 tonnes in 2024.",
        "In 2024, plant output was 120 tonnes.",
        "supports",
    ),
    (
        "lower-bound",
        "Plant output was 120 tonnes in 2024.",
        "Plant output was at least 120 tonnes in 2024.",
        "insufficient",
    ),
    (
        "as-of",
        "The depot held 120 tonnes as of June 2024.",
        "The depot held 120 tonnes in June 2024.",
        "insufficient",
    ),
    (
        "range-entails",
        "The pipe diameter is below 5 cm.",
        "The pipe diameter is between 20 and 40 mm.",
        "supports",
    ),
    (
        "range-overlap",
        "The pipe diameter is below 3 cm.",
        "The pipe diameter is between 20 and 40 mm.",
        "insufficient",
    ),
    (
        "uncertainty-overlap",
        "The west tunnel is exactly 1200 metres long.",
        "The west tunnel is 1200 ± 20 m long.",
        "insufficient",
    ),
    (
        "uncertainty-entails",
        "The west tunnel is at least 1100 metres long.",
        "The west tunnel is 1200 ± 20 m long.",
        "supports",
    ),
    (
        "negated-threshold",
        "The speed limit is not above 40 km/h.",
        "The speed limit is 40 km/h.",
        "supports",
    ),
    (
        "conversion-currency",
        "The North Link project cost €2 million in 2024.",
        "The North Link project cost €2,000,000 in 2024.",
        "supports",
    ),
    (
        "currency-scope",
        "The North Link project cost US$2 million in 2024.",
        "The North Link project cost CA$2 million in 2024.",
        "insufficient",
    ),
    (
        "date-matches",
        "Elm Hall opened on 2022-03-05.",
        "Elm Hall opened on Mar. 5, 2022.",
        "supports",
    ),
    (
        "date-incomplete",
        "Elm Hall opened on 2022-03-05.",
        "Elm Hall opened on March 5.",
        "insufficient",
    ),
    (
        "date-contradiction",
        "Elm Hall first opened on March 10, 2022.",
        "Elm Hall first opened on 2022-03-05.",
        "contradicts",
    ),
    (
        "date-recurring",
        "Elm Hall closed on July 2, 2022.",
        "Elm Hall closed on July 1, 2022.",
        "insufficient",
    ),
    (
        "recurring-discovery",
        "Elm City inspectors found leaks on May 1, 2024.",
        "Elm City inspectors found leaks on May 2, 2024.",
        "insufficient",
    ),
    (
        "no-exceptions",
        "All depot gates passed inspection.",
        "Not all depot gates passed inspection.",
        "contradicts",
    ),
    (
        "all-implies-some",
        "Some coastal gauges exceeded 2 m in 2024.",
        "Every coastal gauge exceeded 3 m in 2024.",
        "supports",
    ),
    (
        "some-not-all",
        "Every coastal gauge exceeded 2 m in 2024.",
        "Some coastal gauges exceeded 3 m in 2024.",
        "insufficient",
    ),
    (
        "negative-witness",
        "Every coastal gauge exceeded 2 m in 2024.",
        "Some coastal gauges did not exceed 2 m in 2024.",
        "contradicts",
    ),
    (
        "group-count",
        "All 4 depot gates passed inspection.",
        "All 3 depot gates passed inspection.",
        "insufficient",
    ),
    (
        "group-location",
        "All east depot gates passed inspection.",
        "All west depot gates passed inspection.",
        "insufficient",
    ),
    (
        "negated-policy",
        "Elm City requires a parking permit.",
        "Elm City doesn't require a parking permit.",
        "contradicts",
    ),
    (
        "condition",
        "Elm City requires a parking permit.",
        "Elm City requires a parking permit if the street is closed.",
        "insufficient",
    ),
    (
        "projection",
        "Plant output was 120 tonnes in 2024.",
        "Plant output was projected to reach 120 tonnes in 2024.",
        "insufficient",
    ),
    (
        "units",
        "The gauge reading is measured in metres.",
        "The unit of the gauge reading is meters.",
        "supports",
    ),
    (
        "rate-denominator",
        "The new mill produced 120 kg per day.",
        "The new mill produced 120 kg per week.",
        "insufficient",
    ),
    (
        "point-vs-percent",
        "The return rate increased by 10 percent in 2024.",
        "The return rate increased by 10 percentage points in 2024.",
        "insufficient",
    ),
    ("uppercase-units", "The tank capacity is 2 ml.", "The tank capacity is 2 ML.", "insufficient"),
    (
        "unknown-period-negation",
        "The depot did not receive 10 crates.",
        "The depot received 9 crates.",
        "insufficient",
    ),
    (
        "quoted-as-false",
        "Elm City requires a parking permit.",
        "A false claim circulated. Elm City requires a parking permit.",
        "insufficient",
    ),
    (
        "conflict-in-passage",
        "Elm City requires a parking permit.",
        "Elm City requires a parking permit. Elm City doesn't require a parking permit.",
        "insufficient",
    ),
)

_GOLD = {"entailment": "supports", "neutral": "insufficient", "contradiction": "contradicts"}


def evaluate(
    pairs: Iterable[tuple[str, str, str, str]], *, skip_outside_contract: bool = False
) -> dict:
    rows = []
    excluded = 0
    for case_id, claim, premise, gold in pairs:
        try:
            artifact = example_artifact(
                "https://evaluation.example/record", premise, title="Record"
            )
            statement = ComparisonClaim(claim_id="claim", text=claim)
            candidate = EvidenceCandidate(span=artifact.span(0, len(artifact.text)))
        except (ValidationError, ValueError):
            if not skip_outside_contract:
                raise
            excluded += 1
            continue
        result = compare_claim(statement, [candidate], {artifact.version_id: artifact})
        (evidence,) = result.evidence
        assert evidence.span == candidate.span and artifact.supports(evidence.span)
        rows.append(
            {"id": case_id, "gold": gold, "rules": evidence.relationship, "reason": evidence.reason}
        )
    return {"metrics": _counts(rows, "rules"), "excluded": excluded, "cases": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--equate", nargs="+", type=Path, default=[])
    args = parser.parse_args()
    output = {"authored_development": evaluate(DEVELOPMENT)}
    for path in args.equate:
        data = path.read_bytes()
        rows = (json.loads(row) for row in data.splitlines() if row.strip())
        pairs = (
            (
                row.get("PairID", str(index)),
                row["sentence2"],
                row["sentence1"],
                _GOLD[row["gold_label"]],
            )
            for index, row in enumerate(rows, start=1)
        )
        output[path.stem] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            **evaluate(pairs, skip_outside_contract=True),
        }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
