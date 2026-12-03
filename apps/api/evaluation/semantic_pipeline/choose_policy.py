"""Apply the registered rule (PROTOCOL.md) to the verifier_bench.py reports.

Among verifiers fast enough for 40 pairs in the 20 s budget (at most 500 ms per calibration
pair), pick the highest calibration coverage at each verifier's own thresholds. A tie goes to the
smaller model, taken here as the smaller fp32 file.

    python evaluation/semantic_pipeline/choose_policy.py vb-*.json > policy.json
"""

import json
import sys
from pathlib import Path

MAX_MS_PER_PAIR = 500
SIZE_ORDER = ("small", "base", "large")  # names carry the size: verifier-deberta-<size>-...


def size_rank(name: str) -> int:
    return next((i for i, size in enumerate(SIZE_ORDER) if f"-{size}" in name), len(SIZE_ORDER))


def main() -> None:
    reports = [json.loads(Path(path).read_text()) for path in sys.argv[1:]]
    candidates = []
    for report in reports:
        name = report["verifier"].split("@")[0]
        calibration = report["calibration"]
        entry = {
            "verifier": name,
            "revision": report["verifier"].split("@")[1],
            "thresholds": report["thresholds"],
            "calibration_coverage": calibration["coverage"],
            "calibration_selective_accuracy": calibration["selective_accuracy"],
            "ms_per_pair": calibration["ms_per_pair"],
            "fast_enough": calibration["ms_per_pair"] <= MAX_MS_PER_PAIR,
        }
        candidates.append(entry)
    eligible = [c for c in candidates if c["fast_enough"] and c["calibration_coverage"] > 0]
    eligible.sort(key=lambda c: (-c["calibration_coverage"], size_rank(c["verifier"])))
    chosen = eligible[0] if eligible else None
    print(
        json.dumps(
            {
                "rule": "PROTOCOL.md, choosing the verifier and thresholds",
                "candidates": candidates,
                "chosen": chosen,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
