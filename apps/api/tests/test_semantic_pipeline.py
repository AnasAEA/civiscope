import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from civiscope_api.claim_comparison.semantic.models import ModelUnavailable, _record
from civiscope_api.claim_comparison.semantic.pipeline import (
    Policy,
    decide,
    quantity_check,
    shared_wording,
    source_repetition,
)
from civiscope_api.claim_comparison.semantic.text import (
    Unit,
    checkability,
    claim_candidates,
    passages,
    sentences,
)
from civiscope_api.contracts.examples import example_artifact

STRICT = Policy(support=0.9, contradiction=0.9)


def _unit(text):
    artifact = example_artifact("https://example.org/a", text, title="A")
    return Unit(artifact, 0, len(text))


def test_model_inventory_rejects_same_size_config_change(tmp_path):
    files = {"model.onnx": b"weights", "tokenizer.json": b"{}", "config.json": b'{"a": 0}'}
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    (tmp_path / "provenance.json").write_text(
        json.dumps(
            {
                "name": "model",
                "repository": "example/model",
                "revision": "stable",
                "files": {
                    name: {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                    for name, content in files.items()
                },
            }
        )
    )
    assert _record(tmp_path, "model.onnx", True).weights == "model.onnx"
    (tmp_path / "config.json").write_bytes(b'{"a": 1}')
    with pytest.raises(ModelUnavailable, match=r"config\.json digest differs"):
        _record(tmp_path, "model.onnx", True)


@pytest.mark.parametrize("attribution", ["said", "wrote that", "stated", "announced that"])
def test_a_report_from_the_same_speaker_remains_repetition(attribution):
    claim = "The city opened 24 public libraries in 2024."
    premise = f"Mayor Isabel Hernandez {attribution} the city opened 24 public libraries in 2024."
    assert (
        source_repetition(
            claim,
            "Isabel Hernandez said:",
            premise,
            "https://news.example/reports",
            "https://wire.example/story",
        )
        == "same_speaker_report"
    )
    assert (
        source_repetition(
            claim,
            "Isabel Hernandez said:",
            premise.replace("Hernandez", "Nguyen"),
            "https://news.example/reports",
            "https://wire.example/story",
        )
        is None
    )


def test_same_site_near_copy_keeps_different_numbers_and_other_publishers_distinct():
    claim = "The city reopened public libraries after maintenance and served 24 neighborhoods."
    premise = "The city opened public libraries after maintenance and served 24 neighborhoods."
    seed = "https://www.news.example/story"
    assert (
        source_repetition(claim, None, premise, "https://news.example/tag", seed)
        == "same_site_near_copy"
    )
    assert source_repetition(claim, None, premise, "https://council.example/report", seed) is None
    assert (
        source_repetition(
            claim, None, premise.replace("24", "31"), "https://news.example/tag", seed
        )
        is None
    )


def test_speaker_attribution_does_not_match_an_observer():
    claim = "The park board approved the bond on Tuesday."
    independent = (
        "Official minutes confirm the bond was approved by the park board on Tuesday. "
        "Jordan Lee attended as an observer."
    )
    paraphrase = "According to Jordan Lee, the bond was approved by the park board on Tuesday."
    source = "https://records.example/minutes"
    reported = "https://news.example/article"
    assert (
        source_repetition(
            claim, "Jordan Lee said the board had voted.", independent, source, reported
        )
        is None
    )
    assert (
        source_repetition(
            claim, "Jordan Lee announced the vote results.", paraphrase, source, reported
        )
        == "same_speaker_report"
    )
    assert (
        source_repetition(
            claim, "Morgan Lee announced the vote results.", paraphrase, source, reported
        )
        is None
    )


def test_sentences_keep_decimals_and_abbreviations():
    text = (
        "Prices rose 0.4% in October, said the U.S. Bureau of Labor Statistics. "
        "There were 13.1 million people. Dr. Smith agreed."
    )
    parts = [unit.text for unit in sentences(_unit(text))]
    assert parts == [
        "Prices rose 0.4% in October, said the U.S. Bureau of Labor Statistics.",
        "There were 13.1 million people.",
        "Dr. Smith agreed.",
    ]


def _meta(chrome=False, header=False, links=0.0, tag="p"):
    return SimpleNamespace(
        in_chrome_container=False,
        in_header=header,
        link_density=links,
        block_tag=tag,
        css_chrome_match=chrome,
    )


def test_passages_fall_back_when_the_conservative_filter_drops_the_article():
    text = "\n".join(
        [
            "Share on Facebook Share on Twitter",
            "Almost one in five people living in the UK were born abroad, the spokesman said.",
            "He quoted figures from the Office for National Statistics on the record number.",
        ]
    )
    artifact = example_artifact("https://example.org/a", text, title="A")
    # Every block matches a chrome class, as on some news templates.
    run = SimpleNamespace(
        passage_structure_for=lambda _: (
            _meta(chrome=True, links=0.95),
            _meta(chrome=True),
            _meta(chrome=True),
        )
    )
    kept = [unit.text for unit in passages(run, artifact)]
    assert kept == text.split("\n")[1:]


def test_checkability_prefers_figures_and_skips_testimony_and_questions():
    assert checkability("Prices rose 0.4% in October, exceeding expectations of 0.3%.") > 2
    assert checkability("I am a second generation immigrant and I pay my taxes.") == 0
    assert checkability("Do you understand what is happening in the country?") == 0
    assert checkability("Read more about the inflation report and the jobs data") == 0


def test_claims_opening_with_a_reference_carry_the_previous_sentence():
    text = "13.1 million foreign-born people lived here in 2024. That's up 143% in a decade."
    artifact = example_artifact("https://example.org/a", text, title="A")
    run = SimpleNamespace(passage_structure_for=lambda _: None)
    found = {c.unit.text: c for c in claim_candidates(run, artifact, 5)}
    claim = found["That's up 143% in a decade."]
    assert claim.context is not None
    assert claim.context.text == "13.1 million foreign-born people lived here in 2024."


@pytest.mark.parametrize(
    ("claim", "premise", "expected"),
    [
        ("13.1 million people lived here in 2024.", "an estimated 13.12 million people", None),
        ("Prices rose 0.4% in October.", "Prices rose 0.4% in October.", None),
        ("The odds are about 82%.", "FedWatch showed an 85% chance.", None),
        ("The odds are 82%.", "FedWatch showed an 85% chance.", "figure_differs"),
        (
            "That was a 143% increase.",
            "That was a 149% increase compared to 2004.",
            "figure_differs",
        ),
        ("Prices rose 0.4% in October.", "Prices rose in October.", "figure_absent"),
    ],
)
def test_quantity_check_respects_shown_precision_and_approximation(claim, premise, expected):
    assert quantity_check(claim, premise) == expected


def test_support_needs_threshold_margin_and_matching_scope():
    claim = "Delta Energy closed its office in 2024."
    sure = np.array([0.97, 0.02, 0.01])
    premise = "Delta Energy closed its office in 2024 after the merger."
    assert decide(sure, claim, claim, premise, premise, STRICT) == (
        "supports",
        "semantic_entailment",
    )
    other_year = "Delta Energy closed its office in 2022."
    assert decide(sure, claim, claim, other_year, other_year, STRICT)[1] == "time_unaligned"
    other_name = "Gamma Power closed its office in 2024."
    assert decide(sure, claim, claim, other_name, other_name, STRICT)[1] == "entity_unaligned"
    unsure = np.array([0.7, 0.2, 0.1])
    assert decide(unsure, claim, claim, premise, premise, STRICT)[1] == "below_support_threshold"


def test_attribution_names_do_not_block_support():
    claim = "Shelter prices increased 0.3% in October, the BLS said."
    premise = "Shelter costs, which rose 0.3% in October, the Labor Department said."
    result = decide(np.array([0.96, 0.03, 0.01]), claim, claim, premise, premise, STRICT)
    assert result == ("supports", "semantic_entailment")


def test_contradiction_needs_the_same_assertion_not_only_the_topic():
    claim = "The bridge opened to traffic in March with six lanes."
    hypothesis = claim
    same = "The bridge opened to traffic in March with four lanes."
    topic = "Engineers praised the design of several new crossings this year."
    sure = np.array([0.01, 0.02, 0.97])
    assert decide(sure, claim, hypothesis, same, same, STRICT) == (
        "contradicts",
        "semantic_contradiction",
    )
    assert decide(sure, claim, hypothesis, topic, topic, STRICT)[1] == "topic_only"


def test_approximate_figures_are_never_read_as_conflicts():
    claim = "The odds of a hike are pegged at about 82%, according to the FedWatch tool."
    premise = "After the data, the FedWatch tool showed an 85% chance of a hike."
    sure = np.array([0.01, 0.02, 0.97])
    assert decide(sure, claim, claim, premise, premise, STRICT)[1] == "approximate_figure"


def test_shared_wording_is_detected_before_verification():
    claim = "The 7,870 cholera deaths reported to the WHO represent the highest number since 1999."
    copy = (
        "WHO: The 7,870 cholera deaths reported to the WHO represent the highest number since 1999."
    )
    assert shared_wording(claim, copy)
    assert not shared_wording(claim, "Cholera cases fell by 20% from 2024.")


@pytest.mark.parametrize(
    "premise",
    [
        "In a post on X last week, the spokesperson claimed that the foreign-born population was "
        "13.1 million in 2024, and that this was up 143% in a decade.",
        "The councillor alleged the depot closed in 2024 with 80 job losses.",
        "He wrote on social media that the depot closed in 2024 with 80 job losses.",
    ],
)
def test_a_reported_claim_is_not_support(premise):
    claim = "The depot closed in 2024 with 80 job losses. That's up 143% in a decade."
    sure = np.array([0.99, 0.005, 0.005])
    assert decide(sure, claim, claim, premise, premise, STRICT)[1] == "reported_claim"


def test_an_official_statement_with_said_still_supports():
    claim = "Shelter prices increased 0.3% in October."
    premise = "Shelter costs rose 0.3% in October, the Labor Department said."
    result = decide(np.array([0.99, 0.005, 0.005]), claim, claim, premise, premise, STRICT)
    assert result == ("supports", "semantic_entailment")
