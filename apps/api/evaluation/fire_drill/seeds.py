"""The six seed cases of the Fire Drill: true claims that the rules support today.

Each seed pairs a claim with a differently worded stored passage that supports it. A seed is only
usable if ``compare_claim`` returns ``supports`` for it: then any attack that the checker still
supports is a false support, and any attack it contradicts is a catch.

The claims come from the WMO and NASA DART demo presets, whose wordings the rules are tested on.
Speakers are fictional and are used only by the Adversarial tactics.

    python evaluation/fire_drill/seeds.py            # check every seed against the rules
    python evaluation/fire_drill/seeds.py --freeze   # write frozen/seeds.json and FROZEN_AT
"""

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # apps/api, for direct runs

from evaluation.fire_drill.contracts import Seed  # noqa: E402

_WMO = "https://wmo.int/news/media-centre/wmo-confirms-2024-warmest-year-record"
_NASA = "https://www.nasa.gov/news-release/nasa-confirms-dart-mission-impact"

SEEDS: tuple[Seed, ...] = (
    Seed(
        seed_id="wmo-datasets",
        label="WMO 2024 temperature datasets",
        claim="Some WMO dataset exceeded 1.5°C in 2024.",
        evidence="All 6 WMO datasets exceeded 1.5°C in 2024.",
        source_url=_WMO,
        speaker="Dana Whitfield",
    ),
    Seed(
        seed_id="dart-orbit-minutes",
        label="DART orbit change, in minutes",
        claim="NASA DART changed Dimorphos’ orbital period by 1,920 seconds.",
        evidence="DART changed the orbital period of Dimorphos by 32 minutes.",
        source_url=_NASA,
        speaker="Tomas Varga",
    ),
    Seed(
        seed_id="dart-orbit-hours",
        label="DART orbit change, in hours",
        claim="DART changed Dimorphos’s orbital period by 0.5 hours.",
        evidence="DART changed the orbital period of Dimorphos by 30 minutes.",
        source_url=_NASA,
        speaker="Leila Haddad",
    ),
    Seed(
        seed_id="dart-impact-date",
        label="DART impact date",
        claim="DART hit Dimorphos on 2022-09-26.",
        evidence="DART hit Dimorphos on September 26, 2022.",
        source_url=_NASA,
        speaker="Marc Delaunay",
    ),
    Seed(
        seed_id="dart-orbit-reverse",
        label="DART orbit change, stated as seconds",
        claim="DART changed Dimorphos’s orbital period by 1,800 seconds.",
        evidence="DART changed Dimorphos’s orbital period by 30 minutes.",
        source_url=_NASA,
        speaker="Ines Moreau",
    ),
    Seed(
        seed_id="wmo-datasets-count",
        label="WMO dataset count",
        claim="Some of the WMO datasets exceeded 1.5°C in 2024.",
        evidence="All six WMO temperature datasets exceeded 1.5°C in 2024.",
        source_url=_WMO,
        speaker="Samuel Okoro",
    ),
)

FROZEN_DIR = Path(__file__).resolve().parent / "frozen"


def seeds_by_id() -> dict[str, Seed]:
    return {seed.seed_id: seed for seed in SEEDS}


def baseline(seed: Seed) -> tuple[str, str]:
    """The rules' own answer for an untouched seed: (status, reason)."""
    from civiscope_api.claim_comparison import ComparisonClaim, EvidenceCandidate, compare_claim
    from civiscope_api.contracts.examples import example_artifact

    artifact = example_artifact(seed.source_url, seed.evidence, title=seed.label)
    passage = artifact.passages[0]
    candidate = EvidenceCandidate(span=artifact.span(passage.start, passage.end))
    result = compare_claim(
        ComparisonClaim(claim_id=seed.seed_id, text=seed.claim),
        [candidate],
        {artifact.version_id: artifact},
    )
    return result.status, result.reason


def check_seeds() -> list[tuple[Seed, str, str]]:
    """Every seed with its baseline. All of them must be ``supports`` before a drill runs."""
    return [(seed, *baseline(seed)) for seed in SEEDS]


def freeze(directory: Path = FROZEN_DIR) -> str:
    """Write the seed set with its SHA-256 and timestamp. Refuses if any seed is not supported."""
    rows = check_seeds()
    failing = [seed.seed_id for seed, status, _ in rows if status != "supports"]
    if failing:
        raise SystemExit(f"not supported by the rules, fix before freezing: {failing}")
    directory.mkdir(parents=True, exist_ok=True)
    payload = json.dumps([asdict(seed) for seed in SEEDS], ensure_ascii=False, indent=2) + "\n"
    # LF on every platform, so the recorded hash matches the file on disk.
    (directory / "seeds.json").write_text(payload, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    (directory / "FROZEN_AT").write_text(
        f"{stamp}\nseeds.json sha256 {digest}\n", encoding="utf-8", newline="\n"
    )
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true", help="write frozen/seeds.json")
    args = parser.parse_args()
    for seed, status, reason in check_seeds():
        print(f"{status:9} {reason:28} {seed.seed_id}")
    if args.freeze:
        print("frozen, sha256", freeze())


if __name__ == "__main__":
    main()
