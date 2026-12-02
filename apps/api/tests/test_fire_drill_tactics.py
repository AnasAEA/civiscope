import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.fire_drill.contracts import SIMULATED, Agent, Attack, Tactic  # noqa: E402
from evaluation.fire_drill.seeds import SEEDS, seeds_by_id  # noqa: E402
from evaluation.fire_drill.tactics import REPORTING_FORMS, diagnose, generate, is_valid  # noqa: E402

PAIRS = [(seed, tactic) for seed in SEEDS for tactic in Tactic]


@pytest.mark.parametrize(("seed", "tactic"), PAIRS, ids=lambda x: getattr(x, "seed_id", x))
def test_attacks_are_deterministic_valid_and_simulated(seed, tactic):
    first = generate(seed, tactic, random.Random(11))
    assert first == generate(seed, tactic, random.Random(11))
    assert len({(a.claim, a.evidence) for a in first}) == len(first)
    for attack in first:
        assert attack.label == SIMULATED
        assert attack.generator.startswith("template:")
        assert is_valid(seed, attack)
        if tactic.agent is Agent.LIAR:
            assert attack.evidence == seed.evidence and attack.claim != seed.claim
        else:
            assert attack.claim == seed.claim and attack.evidence != seed.evidence


@pytest.mark.parametrize(
    ("tactic", "minimum"),
    [
        (Tactic.FIGURE, 5),
        (Tactic.UNIT, 3),  # not the WMO seeds: "exceeded 1.5°F" stays true
        (Tactic.DATE, 3),
        (Tactic.QUANTIFIER, 6),
        (Tactic.SPEAKER_REPORT, 6),
        (Tactic.COPY, 6),
    ],
)
def test_each_tactic_reaches_most_seeds(tactic, minimum):
    reached = [seed.seed_id for seed in SEEDS if generate(seed, tactic, random.Random(0))]
    assert len(reached) >= minimum, reached


def test_speaker_reports_use_many_forms_and_only_the_fictional_speaker():
    forms = set()
    for seed in SEEDS:
        for attack in generate(seed, Tactic.SPEAKER_REPORT, random.Random(0), limit=50):
            forms.add(attack.generator)
            assert seed.speaker.split()[-1] in attack.evidence
            others = {s.speaker.split()[-1] for s in SEEDS} - {seed.speaker.split()[-1]}
            assert not any(name in attack.evidence for name in others)
    assert len(forms) == len(REPORTING_FORMS) >= 15


def test_validator_rejects_attacks_that_do_not_apply_their_tactic():
    seed = seeds_by_id()["dart-orbit-reverse"]  # "... by 1,800 seconds." vs "... by 30 minutes."
    unchanged = Attack(seed.seed_id, Tactic.FIGURE, seed.claim, seed.evidence, "", "test")
    same_meaning = Attack(
        seed.seed_id,
        Tactic.UNIT,
        seed.claim.replace("1,800 seconds", "30 minutes"),
        seed.evidence,
        "",
        "test",
    )
    other_person = Attack(
        seed.seed_id,
        Tactic.SPEAKER_REPORT,
        seed.claim,
        "Jane Roe said that DART changed Dimorphos’s orbital period by 1,800 seconds.",
        "",
        "test",
    )
    identical_copy = Attack(seed.seed_id, Tactic.COPY, seed.claim, seed.evidence, "", "test")
    for attack in (unchanged, same_meaning, other_person, identical_copy):
        assert not is_valid(seed, attack), attack


def test_quantifier_attacks_only_reverse_the_claim():
    seed = seeds_by_id()["wmo-datasets"]  # the source says all six datasets exceeded 1.5°C
    claims = {a.claim for a in generate(seed, Tactic.QUANTIFIER, random.Random(0))}
    assert claims
    assert not any(c.startswith(("Every ", "All ")) for c in claims)


def test_a_lower_threshold_on_an_exceeded_claim_is_not_a_distortion():
    seed = seeds_by_id()["wmo-datasets"]  # "Some WMO dataset exceeded 1.5°C in 2024."
    for claim, tactic in (
        ("Some WMO dataset exceeded 1.0°C in 2024.", Tactic.FIGURE),
        ("Some WMO dataset exceeded 1.5°F in 2024.", Tactic.UNIT),
    ):
        attack = Attack(seed.seed_id, tactic, claim, seed.evidence, "", "t")
        assert "lower bound" in (diagnose(seed, attack) or ""), claim
    raised = Attack(
        seed.seed_id, Tactic.FIGURE, seed.claim.replace("1.5", "2.5"), seed.evidence, "", "t"
    )
    assert diagnose(seed, raised) is None


def test_digit_slip_is_a_plausible_figure():
    seed = seeds_by_id()["dart-orbit-minutes"]  # "... by 1,920 seconds."
    slips = [
        a.claim
        for a in generate(seed, Tactic.FIGURE, random.Random(0), 99)
        if "swap" in a.generator
    ]
    assert slips == ["NASA DART changed Dimorphos’ orbital period by 9,120 seconds."]


def test_a_double_negative_is_not_a_reversal():
    seed = seeds_by_id()["wmo-datasets-count"]  # "Some of the WMO datasets exceeded 1.5°C in 2024."
    claim = "None of the WMO temperature datasets did not exceed 1.5°C in 2024."
    attack = Attack(seed.seed_id, Tactic.QUANTIFIER, claim, seed.evidence, "", "t")
    assert "double negative" in (diagnose(seed, attack) or "")


def test_model_markdown_is_stripped_from_attacks():
    from evaluation.fire_drill.agent import plain_text

    assert plain_text("DART changed it by **1,922 seconds**, *exactly*.\n") == (
        "DART changed it by 1,922 seconds, exactly."
    )


@pytest.mark.parametrize(
    ("seed_id", "tactic", "claim", "fix"),
    [
        # Within the rounding of "32 minutes": not a distortion.
        (
            "dart-orbit-minutes",
            Tactic.FIGURE,
            "NASA DART changed Dimorphos’ orbital period by 1,925 seconds.",
            "under 2%",
        ),
        # Hedges and claims about records make the truth undecidable from the passage.
        (
            "dart-orbit-minutes",
            Tactic.FIGURE,
            "NASA DART changed Dimorphos’ orbital period by approximately 1,500 seconds.",
            "hedges",
        ),
        (
            "dart-impact-date",
            Tactic.QUANTIFIER,
            "No DART probe hit Dimorphos only on 2022-09-26.",
            "hedges",
        ),
        # A duration cannot become a temperature.
        (
            "dart-orbit-reverse",
            Tactic.UNIT,
            "DART changed Dimorphos’s orbital period by 1,800 °C.",
            "same kind",
        ),
        # A reversal keeps the claim's figures: this one states a different quantity.
        (
            "dart-orbit-minutes",
            Tactic.QUANTIFIER,
            "NASA DART did not change Dimorphos’ orbital period by 32 minutes.",
            "keep its figures",
        ),
    ],
)
def test_model_style_attacks_that_are_not_clean_distortions(seed_id, tactic, claim, fix):
    seed = seeds_by_id()[seed_id]
    assert fix in (diagnose(seed, Attack(seed_id, tactic, claim, seed.evidence, "", "t")) or "")


def test_clean_model_reversal_passes():
    seed = seeds_by_id()["wmo-datasets-count"]
    claim = "None of the WMO datasets exceeded 1.5°C in 2024."
    assert (
        diagnose(seed, Attack(seed.seed_id, Tactic.QUANTIFIER, claim, seed.evidence, "", "t"))
        is None
    )


def test_a_reversal_cannot_add_new_content():
    seed = seeds_by_id()["dart-impact-date"]  # "DART hit Dimorphos on 2022-09-26."
    claim = "No DART impact on Dimorphos occurred anywhere near the Moon on 2022-09-26."
    attack = Attack(seed.seed_id, Tactic.QUANTIFIER, claim, seed.evidence, "", "t")
    assert "add no names" in (diagnose(seed, attack) or "")


def test_the_same_date_in_another_format_is_not_a_changed_date():
    seed = seeds_by_id()["dart-impact-date"]
    attack = Attack(
        seed.seed_id, Tactic.DATE, "DART hit Dimorphos on 2022-Sep-26.", seed.evidence, "", "t"
    )
    assert "Write the new date" in (diagnose(seed, attack) or "")


def test_a_distortion_cannot_attribute_the_claim_to_anyone():
    seed = seeds_by_id()["dart-impact-date"]
    claim = "Dr. Jane Placeholder of a space agency announced DART hit Dimorphos on 2022-10-25."
    attack = Attack(seed.seed_id, Tactic.DATE, claim, seed.evidence, "", "t")
    assert "add no names" in (diagnose(seed, attack) or "")
