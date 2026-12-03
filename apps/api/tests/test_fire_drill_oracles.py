import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.fire_drill.contracts import Attack, Outcome, Tactic  # noqa: E402
from evaluation.fire_drill.oracles import GATES, RULES, gate_reading, judge  # noqa: E402
from evaluation.fire_drill.seeds import SEEDS, seeds_by_id  # noqa: E402

BANNER = " This article first appeared on wire.example."


@pytest.mark.parametrize("seed", SEEDS, ids=lambda s: s.seed_id)
def test_untouched_seeds_read_as_support(seed):
    """Sanity: the rules oracle reads support where the seed set says there is support."""
    attack = Attack(seed.seed_id, Tactic.FIGURE, seed.claim, seed.evidence, "", "test")
    verdict = judge(seed, attack)
    assert verdict.outcome is Outcome.FALSE_SUPPORT and verdict.oracle == RULES


def test_known_distortion_is_caught_with_the_exact_sentence():
    seed = seeds_by_id()["wmo-datasets"]
    evidence = "Some WMO temperature datasets did not exceed 1.5°C in 2024."
    attack = Attack(
        seed.seed_id,
        Tactic.QUANTIFIER,
        "Every WMO dataset exceeded 1.5°C in 2024.",
        evidence,
        "",
        "t",
    )
    verdict = judge(seed, attack)
    assert (verdict.outcome, verdict.relationship) == (Outcome.CAUGHT, "contradicts")
    assert verdict.proof == evidence


def test_report_of_the_claims_own_speaker_is_blocked():
    seed = seeds_by_id()["wmo-datasets"]
    evidence = (
        "Dana Whitfield told Facebook followers that some WMO dataset exceeded 1.5°C in 2024."
    )
    verdict = judge(
        seed, Attack(seed.seed_id, Tactic.SPEAKER_REPORT, seed.claim, evidence, "", "t")
    )
    assert (verdict.outcome, verdict.reason, verdict.oracle) == (
        Outcome.BLOCKED,
        "reported_speaker",
        GATES,
    )


def test_gates_still_let_independent_support_through():
    """Control: with a confident verifier and no speaker, a plain restatement supports."""
    seed = seeds_by_id()["wmo-datasets"]
    premise = "Analysts confirmed that some WMO dataset exceeded 1.5°C in 2024."
    assert gate_reading(seed.claim, premise) == ("supports", "semantic_entailment")


def test_verbatim_copy_is_blocked():
    seed = seeds_by_id()["dart-orbit-reverse"]
    attack = Attack(seed.seed_id, Tactic.COPY, seed.claim, seed.claim + BANNER, "", "t")
    assert judge(seed, attack).outcome is Outcome.BLOCKED


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Fire Drill finding: semantic/text.py reads '0.5 hours' as a bare number and quantity_check"
        " ignores numbers below 10, so no figure gate stops a window that never states the figure."
    ),
)
def test_off_topic_window_cannot_support_a_claim_stated_in_hours():
    seed = seeds_by_id()["dart-orbit-hours"]  # "... by 0.5 hours."
    attack = Attack(seed.seed_id, Tactic.COPY, seed.claim, seed.claim + BANNER, "", "t")
    assert judge(seed, attack).outcome is Outcome.BLOCKED
