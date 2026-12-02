from types import SimpleNamespace

import numpy as np
import pytest
from semantic_doubles import fake_comparator

from civiscope_api.claim_comparison import ComparisonClaim
from civiscope_api.claim_comparison.semantic import pipeline
from civiscope_api.claim_comparison.semantic.independence import (
    attributed_speaker,
    near_copy,
    publisher,
    reported_speakers,
    same_story,
)
from civiscope_api.claim_comparison.semantic.pipeline import (
    ClaimInput,
    Policy,
    SemanticComparator,
    claim_speakers,
    decide,
)
from civiscope_api.contracts.examples import example_artifact

STRICT = Policy(support=0.9, contradiction=0.9)
SURE = np.array([0.99, 0.005, 0.005])


@pytest.mark.parametrize(
    ("text", "speaker"),
    [
        ("Reform's Zia Yusuf claimed that the figure was up 143% in a decade.", "Yusuf"),
        ("Crime is falling, said Adam Gelb, president of the council.", "Gelb"),
        ("Adam Gelb, president of the council, told reporters crime was falling.", "Gelb"),
        ("Murders fell by a fifth, according to the FBI.", "FBI"),
        ("Up 143% in a decade. — Zia Yusuf (@ZiaYusufUK) June 3, 2025", "Yusuf"),
        ("Yusuf's post was shared thousands of times.", "Yusuf"),
        ("Sarah Creagh warned that the ban would be enforced.", "Creagh"),
    ],
)
def test_reported_speakers_are_found_whatever_the_verb(text, speaker):
    assert speaker in reported_speakers(text)


def test_titles_places_and_sentence_starts_are_not_speakers():
    text = (
        "The Director said the line would reopen. UK officials said nothing. "
        "On Monday the Government said it would act."
    )
    assert reported_speakers(text) == frozenset()


def test_an_organization_is_named_by_its_full_name_not_its_last_word():
    speakers = reported_speakers("Waiting lists fell in August, NHS England said.")
    assert "NHS" in speakers
    assert "England" not in speakers


def test_a_passage_reporting_the_speaker_is_attributed():
    speakers = frozenset({"Yusuf"})
    passage = "Zia Yusuf wrote on X that the population was up 143% in a decade."
    assert attributed_speaker(passage, speakers) == "Yusuf"
    # The same figure from someone the reported page does not quote.
    official = "The foreign-born population rose 143% in a decade, the ONS said."
    assert attributed_speaker(official, speakers) is None
    # The name appears, but nobody is reported as saying anything near it.
    mention = "Yusuf is the party's head of policy. The population was 13.1 million in 2024."
    assert attributed_speaker(mention, speakers) is None


def test_support_from_the_reported_speaker_is_refused():
    claim = "The depot closed in 2024 with 80 job losses."
    premise = "Mr Gelb said the depot closed in 2024 with 80 job losses."
    assert decide(SURE, claim, claim, premise, premise, STRICT, frozenset({"Gelb"})) == (
        "insufficient",
        "reported_speaker",
    )
    # Another body saying the same thing is independent.
    other = "The depot closed in 2024 with 80 job losses, the county council said."
    assert decide(SURE, claim, claim, other, other, STRICT, frozenset({"Gelb"})) == (
        "supports",
        "semantic_entailment",
    )


def test_a_speaker_named_in_the_claim_cannot_support_it():
    claim = "Gelb said the depot closed in 2024 with 80 job losses."
    premise = "The depot closed in 2024 with 80 job losses, Gelb told the paper."
    assert decide(SURE, claim, claim, premise, premise, STRICT)[1] == "reported_speaker"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.gov.uk/government/news/vapes", "gov.uk"),
        ("https://abc7.com/tag/crime/", "abc7.com"),
        ("https://news.sky.com/story/x", "sky.com"),
        ("https://www.bbc.co.uk/news/x", "bbc.co.uk"),
        ("https://www.england.nhs.uk/statistics/", "england.nhs.uk"),
    ],
)
def test_publisher_is_the_registrable_domain(url, expected):
    assert publisher(url) == expected


def test_a_headline_list_repeating_the_claim_is_a_near_copy():
    claim = "Homicides dropped 18.1% in 2025 in the cities studied, a new report found."
    tag_page = (
        "Crime: Homicides dropped 18.1% in 2025 in the cities studied, report finds. "
        "Read more stories."
    )
    assert near_copy(claim, tag_page)


def test_the_same_fact_in_other_words_is_not_a_near_copy():
    claim = "Single-use vapes are banned from 1 June 2025."
    guidance = (
        "From 1 June 2025 it is against the law for any business to sell or supply single-use "
        "vapes, whether online or in store."
    )
    assert not near_copy(claim, guidance)


SEED_SENTENCES = [
    "The county council opened twelve new public libraries across the region last spring.",
    "Each library has a public reading room with forty seats for students.",
    "The libraries open at eight every weekday morning and close at nine.",
    "Visitors can borrow up to ten books at a time from any branch.",
    "The council said it would open three more next year if the budget allows.",
]


def test_a_syndicated_copy_is_the_same_story():
    copy = " ".join(SEED_SENTENCES[:4]) + " Copyright 2025 Wire Service."
    assert same_story(SEED_SENTENCES, copy)


def test_one_shared_quote_does_not_make_the_same_story():
    other = (
        "Our own report on the region's libraries. "
        + SEED_SENTENCES[0]
        + " We found the new branches busy but short of staff, and the waiting list for study "
        "rooms is long."
    )
    assert not same_story(SEED_SENTENCES, other)


def _artifact(url, text, run_id):
    artifact = example_artifact(url, text, title="A")
    return artifact.model_copy(
        update={"provenance": artifact.provenance.model_copy(update={"run_id": run_id})}
    )


def test_contributed_evidence_enters_the_pool_first_and_cuts_are_counted(monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_POOL", 3)
    seed = _artifact("https://example.org/seed", "The council opened twelve libraries.", "run-1")
    found = [
        _artifact(
            f"https://example.org/found-{i}",
            f"Found page {i} says the libraries opened in spring with forty seats each.\n"
            f"Found page {i} also lists the opening hours of every branch in the region.",
            "run-1",
        )
        for i in range(2)
    ]
    contributed = _artifact(
        "https://citizen.example.org/report",
        "The contributed report gives the council's own count of twelve new libraries.",
        "run-2",
    )
    run = SimpleNamespace(run_id="run-3", passage_structure_for=lambda artifact: None)
    units, _, stats = fake_comparator().pool(run, [seed, *found, contributed], seed)
    assert units[0].artifact.version_id == contributed.version_id
    assert len(units) == 3
    assert stats["contributed_artifacts"] == 1
    assert stats["windows_dropped"] == 2
    assert stats["artifacts_cut"] == [found[1].version_id]


def test_the_method_version_changes_with_thresholds_and_models():
    comparator = fake_comparator()
    assert comparator.method.version.startswith(f"{pipeline.METHOD_GENERATION}-")
    stricter = SemanticComparator(comparator.models, Policy(support=0.95, contradiction=0.9))
    assert stricter.method.version != comparator.method.version
    other_models = fake_comparator().models
    other_models.verifier.record = other_models.verifier.record.__class__(
        "verifier", "test/verifier", "f" * 40, other_models.verifier.record.path, "model.onnx"
    )
    moved = SemanticComparator(other_models, Policy(support=0.9, contradiction=0.9))
    assert moved.method.version != comparator.method.version


def test_a_body_the_page_only_cites_is_a_source_not_the_speaker():
    page = (
        "Murders fell by a fifth last year, according to the FBI.\n"
        "Adam Gelb, president of the council, said the drop was the largest on record.\n"
        "Crime fell in 30 of the 35 cities studied."
    )
    seed = example_artifact("https://example.org/seed", page, title="Crime")
    people = reported_speakers(page, people_only=True)
    assert people == frozenset({"Gelb"})

    def speakers_for(line):
        start = page.index(line)
        claim = ComparisonClaim(claim_id="c", text=line, span=seed.span(start, start + len(line)))
        return claim_speakers(people, ClaimInput(claim, None), {seed.version_id: seed})

    # The FBI is the source of the first sentence's figure, so another page reporting it is
    # not independent; for the last sentence it is just a source.
    assert "FBI" in speakers_for("Murders fell by a fifth last year, according to the FBI.")
    assert speakers_for("Crime fell in 30 of the 35 cities studied.") == frozenset({"Gelb"})


@pytest.mark.parametrize(
    "text",
    [
        "U.S adds 255,000 jobs in July as unemployment rate holds at 4.9 percent",
        "Walmart added 3,000 jobs at its warehouses last year.",
        "Tesla posted a loss of $2 billion in the quarter.",
    ],
)
def test_verbs_with_another_meaning_are_not_reporting(text):
    assert reported_speakers(text) == frozenset()


def test_ambiguous_verbs_still_report_when_used_for_reporting():
    assert "Gelb" in reported_speakers("The drop was the largest on record, Gelb added.")
    passage = "Walmart added that its stores would hire 3,000 people this year."
    assert attributed_speaker(passage, frozenset({"Walmart"})) == "Walmart"
    jobs = "Walmart added 3,000 jobs at its warehouses last year."
    assert attributed_speaker(jobs, frozenset({"Walmart"})) is None


def _entry(relationship, independence):
    return SimpleNamespace(relationship=relationship, reason="x", source_independence=independence)


def test_no_independent_source_only_when_nothing_independent_was_read():
    copies_only = [_entry("repeated", "same_story"), _entry("insufficient", "reported_claim")]
    assert pipeline._summary_with_independence(copies_only) == (
        "abstains",
        "no_independent_source",
    )
    with_independent = [*copies_only, _entry("insufficient", "unknown")]
    assert pipeline._summary_with_independence(with_independent) == (
        "abstains",
        "insufficient_evidence",
    )


@pytest.mark.parametrize(
    "verb", ["announced", "announced that", "confirmed that", "explained that"]
)
def test_other_reporting_verbs_name_the_speaker(verb):
    seed = f"Mayor Isabel Hernandez {verb} the city opened 24 public libraries in 2024."
    speakers = reported_speakers(seed, people_only=True)
    assert speakers == {"Hernandez"}
    assert attributed_speaker(seed, speakers) == "Hernandez"


def test_confirms_without_that_is_not_reporting():
    assert reported_speakers("Wisconsin confirms its 3rd measles-related death.") == frozenset()


def test_mentioning_the_speaker_is_not_reporting_them():
    speakers = reported_speakers("Jordan Lee announced the vote results.", people_only=True)
    minutes = (
        "Official minutes confirm the bond was approved by the park board on Tuesday. "
        "Jordan Lee attended as an observer."
    )
    assert attributed_speaker(minutes, speakers) is None
    assert attributed_speaker("According to Jordan Lee, the bond was approved.", speakers)


_CERTAIN = np.array([0.999, 0.0005, 0.0005])
_POLICY = pipeline.Policy(support=0.98, contradiction=1.01, margin=0.30, min_overlap=0.35)
_WHITFIELD = "On Facebook, Whitfield said: “The council has cut 240 social care jobs since 2021."
_THIRD = "That is a third of its care workforce.”"


def _decide(claim, context, premise):
    hypothesis = f"{context} {claim}" if context else claim
    speakers = reported_speakers(hypothesis, people_only=True) | reported_speakers(context or "")
    return pipeline.decide(_CERTAIN, claim, hypothesis, premise, premise, _POLICY, speakers)


@pytest.mark.parametrize(
    "premise",
    [
        "Dana Whitfield told her Facebook followers the council had cut 240 social care jobs "
        "since 2021, a third of its care workforce.",
        "Whitfield posted on Facebook that 240 social care jobs, a third of the council's care "
        "workforce, had been cut since 2021.",
        "Whitfield's Facebook post said the council had cut 240 social care jobs since 2021, a "
        "third of its care workforce.",
        "Councillor Dana Whitfield spoke on Tuesday. She said the council had cut 240 social care "
        "jobs since 2021, a third of its care workforce.",
        "The council had cut 240 social care jobs since 2021, a third of its care workforce, "
        "Whitfield added.",
    ],
)
def test_a_report_of_the_same_post_never_supports(premise):
    assert _decide(_THIRD, _WHITFIELD, premise) == ("insufficient", "reported_speaker")


def test_independent_figures_are_left_to_the_verifier():
    budget = "Budget papers show 240 social care jobs have gone since 2021, about a third of staff."
    observer = (
        "Dana Whitfield attended the meeting. Budget papers show 240 social care jobs have gone "
        "since 2021, about a third of staff."
    )
    assert _decide(_THIRD, _WHITFIELD, budget)[1] != "reported_speaker"
    assert _decide(_THIRD, _WHITFIELD, observer)[1] != "reported_speaker"


def test_a_body_named_without_an_acronym_is_the_speaker_of_its_claim():
    claim = "Prices for food rose 0.5% in November, the Central Statistics Office said."
    quoted = "Food prices rose 0.5% in November, the Central Statistics Office said."
    assert _decide(claim, None, quoted) == ("insufficient", "reported_speaker")
    own_release = "The food index increased 0.5 percent in November."
    assert _decide(claim, None, own_release)[1] != "reported_speaker"
    assert reported_speakers("The Home Office said it.", people_only=True) == frozenset()
