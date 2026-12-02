import pytest

from civiscope_api.claim_comparison.semantic_article import Reading, decide, repeats_claim
from civiscope_api.claim_comparison.semantic_scope import Calibration


@pytest.mark.parametrize(
    ("claim", "evidence", "expected"),
    [
        (
            "The department closed the main road west of the station to all vehicles on June 4.",
            "Statement: the department closed the main road west of the station "
            "to all vehicles on June 4.",
            True,
        ),
        (
            "The department closed the main road west of the station to all vehicles on June 4.",
            "The department closed the main road west of the station to all vehicles on June 5.",
            False,
        ),
    ],
)
def test_repeated_claim_keeps_material_numbers(claim, evidence, expected):
    assert repeats_claim(claim, evidence) is expected


def test_verifier_applies_scope_and_calibration_before_support():
    claim = "The Delta Energy office shut down in 2024."
    score = Reading("supports", 0.99, 0.94)
    policy = Calibration(support=0.93, contradiction=0.95)
    assert decide(score, claim, "Delta Energy closed its office in 2024.", policy) == "supports"
    assert (
        decide(score, claim, "Delta Energy closed its office in 2022.", policy) == "time_unaligned"
    )
    assert decide(score, claim, "Delta Energy closed its office in 2024.", Calibration()) == (
        "below_calibrated_threshold"
    )


def test_verifier_abstains_when_logits_are_ambiguous():
    score = Reading("contradicts", 0.53, 0.07)
    assert decide(score, "The road is closed.", "The road is open.", Calibration(0.5, 0.5)) == (
        "model_uncertainty"
    )
