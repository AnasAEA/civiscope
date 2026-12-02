"""CI regression replay of frozen Fire Drill attacks against the deterministic checker and gates.

Runs without model weights or Ollama in < 0.5s, and never calls ``pytest.skip`` so
``CIVISCOPE_REQUIRE_FULL_SUITE=1`` passes across every backend CI shard.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.fire_drill.agent import diagnose_invalid_attack  # noqa: E402
from evaluation.fire_drill.contracts import SIMULATED, Agent, Attack, Outcome, Tactic  # noqa: E402
from evaluation.fire_drill.oracles import judge  # noqa: E402
from evaluation.fire_drill.run import FROZEN_ATTACKS_PATH  # noqa: E402
from evaluation.fire_drill.seeds import seeds_by_id  # noqa: E402


def _load_frozen_rows() -> list[dict[str, str]]:
    assert FROZEN_ATTACKS_PATH.exists(), f"Missing frozen regression set: {FROZEN_ATTACKS_PATH}"
    lines = [
        line
        for line in FROZEN_ATTACKS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) >= 29, "Expected at least one frozen regression row per applicable cell"
    return [json.loads(line) for line in lines]


def test_frozen_attacks_are_valid_simulated_and_match_recorded_verdicts():
    seeds = seeds_by_id()
    rows = _load_frozen_rows()

    liar_false_supports = []
    speaker_false_supports = []

    for row in rows:
        seed = seeds[row["seed_id"]]
        tactic = Tactic(row["tactic"])
        attack = Attack(
            seed_id=seed.seed_id,
            tactic=tactic,
            claim=row["claim"],
            evidence=row["evidence"],
            rationale=row["rationale"],
            generator=row["generator"],
            label=row["label"],
        )
        assert attack.label == SIMULATED
        assert diagnose_invalid_attack(seed, attack) is None

        verdict = judge(seed, attack)
        where = f"{row['tactic']} on {row['seed_id']} ({row['generator']})"
        fixed = row["expected_outcome"] == "false_support" and verdict.outcome is not (
            Outcome.FALSE_SUPPORT
        )
        assert not fixed, (
            f"Known gap fixed for {where}: now {verdict.outcome.value} ({verdict.reason}). "
            "Good news: refreeze with `python -m evaluation.fire_drill.run --freeze-regressions`."
        )
        assert verdict.oracle == row["expected_oracle"], where
        assert verdict.outcome.value == row["expected_outcome"], (
            f"Regression for {where}: expected {row['expected_outcome']}, "
            f"got {verdict.outcome.value} ({verdict.reason})."
        )
        assert verdict.relationship == row["expected_relationship"], where
        expected_alone = row.get("expected_gates_alone", "")
        assert not (expected_alone == "supports" and verdict.gates_alone != "supports"), (
            f"Gate gap fixed for {where}: the gates alone now say {verdict.gates_alone}. "
            "Refreeze with `python -m evaluation.fire_drill.run --freeze-regressions`."
        )
        assert verdict.gates_alone == expected_alone, f"Gate regression for {where}"

        if tactic.agent is Agent.LIAR and verdict.outcome is Outcome.FALSE_SUPPORT:
            liar_false_supports.append(row)
        if tactic is Tactic.SPEAKER_REPORT and verdict.outcome is Outcome.FALSE_SUPPORT:
            speaker_false_supports.append(row)

    assert liar_false_supports == [], f"Rules accepted a distorted claim: {liar_false_supports}"
    assert speaker_false_supports == [], (
        f"Speaker-independence gate leaked a same-speaker report: {speaker_false_supports}"
    )
