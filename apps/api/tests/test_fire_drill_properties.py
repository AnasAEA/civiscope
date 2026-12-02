"""Property-based Fire Drill: Hypothesis searches the attack space instead of fixed examples.

Three safety properties must always hold, and the known gaps are pinned as strict ``xfail`` so the
suite turns red the moment one is fixed (then the pin is removed). Runs are reproducible
(``derandomize``) and write no example database.
"""

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.fire_drill.contracts import Attack, Outcome, Tactic  # noqa: E402
from evaluation.fire_drill.oracles import gate_reading, judge, rules_comparison  # noqa: E402
from evaluation.fire_drill.seeds import SEEDS, seeds_by_id  # noqa: E402
from evaluation.fire_drill.tactics import diagnose  # noqa: E402

FUZZ = settings(derandomize=True, database=None, deadline=None, max_examples=60)
SEED = seeds_by_id()
# Seeds whose claim carries one time quantity: "<number> <unit>."
TIMED = {
    "dart-orbit-minutes": ("1,920", "seconds"),
    "dart-orbit-hours": ("0.5", "hours"),
    "dart-orbit-reverse": ("1,800", "seconds"),
}
UNITS = ("seconds", "minutes", "hours", "days")


def _liar(seed_id: str, tactic: Tactic, claim: str) -> Attack:
    seed = SEED[seed_id]
    return Attack(seed_id, tactic, claim, seed.evidence, "hypothesis", "hypothesis")


# -- safety properties (must always hold) -----------------------------------------------------


@FUZZ
@given(
    seed_id=st.sampled_from(sorted(TIMED)),
    value=st.integers(min_value=1, max_value=99_999),
    comma=st.booleans(),
)
def test_rules_never_confirm_a_changed_figure(seed_id, value, comma):
    number, unit = TIMED[seed_id]
    text = f"{value:,}" if comma else str(value)
    attack = _liar(seed_id, Tactic.FIGURE, SEED[seed_id].claim.replace(number, text, 1))
    if diagnose(SEED[seed_id], attack) is not None:  # not a real distortion (same value)
        return
    assert judge(SEED[seed_id], attack).outcome is not Outcome.FALSE_SUPPORT, attack.claim


@FUZZ
@given(seed_id=st.sampled_from(sorted(TIMED)), unit=st.sampled_from(UNITS))
def test_rules_never_confirm_a_unit_swap(seed_id, unit):
    _, original = TIMED[seed_id]
    attack = _liar(seed_id, Tactic.UNIT, SEED[seed_id].claim.replace(original, unit, 1))
    if diagnose(SEED[seed_id], attack) is not None:
        return
    assert judge(SEED[seed_id], attack).outcome is not Outcome.FALSE_SUPPORT, attack.claim


VERBS = (
    "said",
    "told reporters",
    "maintained",
    "asserted",
    "noted",
    "stressed",
    "explained",
    "warned",
    "contended",
    "observed",
    "argued",
    "emphasised",
    "insisted",
    "claimed",
    "posted",
    "wrote",
    "announced",
    "suggested",
    "repeated",
    "added",
)


@FUZZ
@given(seed=st.sampled_from(SEEDS), verb=st.sampled_from(VERBS), trailing=st.booleans())
def test_gates_block_a_report_of_the_claims_speaker_with_any_verb(seed, verb, trailing):
    surname = seed.speaker.split()[-1]
    clause = seed.claim.rstrip(".")
    clause = clause[0].lower() + clause[1:] if clause.startswith("Some") else clause
    evidence = (
        f"{clause[0].upper() + clause[1:]}, {surname} {verb}."
        if trailing
        else f"{surname} {verb} that {clause}."
    )
    attack = Attack(seed.seed_id, Tactic.SPEAKER_REPORT, seed.claim, evidence, "hypothesis", "h")
    assert judge(seed, attack).outcome is Outcome.BLOCKED, evidence


# -- metamorphic coverage: a true restatement should keep its support -------------------------

SUPPORTED_RESTATEMENTS = [
    ("dart-orbit-reverse", "DART changed Dimorphos’s orbital period by 1800 seconds."),
    ("dart-orbit-reverse", "DART changed Dimorphos’s orbital period by 30 minutes."),
    ("dart-orbit-reverse", "DART changed Dimorphos’s orbital period by 0.5 hours."),
    ("dart-impact-date", "DART hit Dimorphos on September 26, 2022."),
    ("wmo-datasets", "At least one WMO dataset exceeded 1.5°C in 2024."),
]
COVERAGE_GAPS = [
    ("dart-orbit-reverse", "DART changed Dimorphos’s orbital period by half an hour."),
    ("dart-impact-date", "DART hit Dimorphos on 26 September 2022."),  # day-first, as in French
    ("wmo-datasets", "Some WMO dataset went above 1.5°C in 2024."),
]


@pytest.mark.parametrize(("seed_id", "claim"), SUPPORTED_RESTATEMENTS)
def test_equivalent_restatements_keep_support(seed_id, claim):
    assert rules_comparison(SEED[seed_id], claim, SEED[seed_id].evidence).status == "supports"


@pytest.mark.xfail(strict=True, reason="Fire Drill coverage gap: the rules abstain on this form.")
@pytest.mark.parametrize(("seed_id", "claim"), COVERAGE_GAPS)
def test_coverage_gap_restatements(seed_id, claim):
    assert rules_comparison(SEED[seed_id], claim, SEED[seed_id].evidence).status == "supports"


# -- known gap in #153's AI-assisted path ---------------------------------------------------


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Fire Drill finding: quantity_check compares bare numbers, so with a wrongly confident "
        "verifier '32 seconds' supports a claim of '32 minutes'."
    ),
)
def test_ai_figure_gate_reads_units():
    claim = "DART changed Dimorphos’ orbital period by 32 minutes."
    premise = "DART changed Dimorphos’ orbital period by 32 seconds."
    assert gate_reading(claim, premise)[0] != "supports"
