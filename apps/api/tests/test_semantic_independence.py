from itertools import product
from string import ascii_uppercase
from types import SimpleNamespace

import numpy as np
import pytest
from semantic_doubles import fake_comparator

from civiscope_api.claim_comparison import ComparisonClaim
from civiscope_api.claim_comparison.semantic import pipeline
from civiscope_api.claim_comparison.semantic.independence import (
    Speakers,
    attributed_speaker,
    names_speaker,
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


def test_two_letter_speakers_respect_openers_country_codes_and_boundaries():
    excluded = {
        "AN",
        "AS",
        "AT",
        "BY",
        "DE",
        "DR",
        "DU",
        "HE",
        "IF",
        "IN",
        "IT",
        "LA",
        "LE",
        "MR",
        "MS",
        "OF",
        "ON",
        "OR",
        "SO",
        "TO",
        "WE",
    } | {"EU", "GB", "NI", "UK", "UN", "US"}
    for pair in product(ascii_uppercase, repeat=2):
        token = "".join(pair)
        keys = frozenset() if token in excluded else frozenset({token})
        for claim in (f"{token} said it.", f"The figure fell, according to the {token}."):
            assert reported_speakers(claim, whole_names=True) == keys, claim
            assert not reported_speakers(claim, people_only=True), claim
        if not keys:
            continue
        assert names_speaker(f"({token})", keys) == token
        assert names_speaker(f"{token}'s forecast", keys) == token
        assert names_speaker(f"{token}-led report", keys) == token
        for other in (token.title(), token.lower(), f"A{token}", f"{token}1", f"{token}_name"):
            assert names_speaker(other, keys) is None, (token, other)


@pytest.mark.parametrize("token", ["A1", "A_", "FÜ", "Bp", "Is", "USA"])
def test_two_letter_acronym_rule_keeps_nonletters_and_ordinary_words_out(token):
    assert not reported_speakers(f"{token} said it.")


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
    gelb = Speakers(quoted=frozenset({"Gelb"}))
    assert decide(SURE, claim, claim, premise, premise, STRICT, gelb) == (
        "insufficient",
        "reported_speaker",
    )
    # Another body saying the same thing is independent.
    other = "The depot closed in 2024 with 80 job losses, the county council said."
    assert decide(SURE, claim, claim, other, other, STRICT, gelb) == (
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
    murders = speakers_for("Murders fell by a fifth last year, according to the FBI.")
    assert murders.attributed == frozenset({"FBI"})
    crime = speakers_for("Crime fell in 30 of the 35 cities studied.")
    assert crime.attributed == frozenset()
    assert crime.quoted == frozenset({"Gelb"})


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


def _decide(claim, context, premise, speakers=None):
    hypothesis = f"{context} {claim}" if context else claim
    return pipeline.decide(_CERTAIN, claim, hypothesis, premise, premise, _POLICY, speakers)


_REST = "the council had cut 240 social care jobs since 2021, a third of its care workforce."
# K's #153 review at 4da55ca: same-speaker reports that the verb rule let through. The first 13
# read 0.984 to 0.994 on both claims; "pointed to figures" only on the context claim.
LEAKS = {
    "shared figures showing": f"Dana Whitfield shared figures on Facebook showing {_REST}",
    "highlighted how": f"Whitfield highlighted on Facebook how {_REST}",
    "pointed out that": f"Whitfield pointed out that {_REST}",
    "cited": f"Whitfield cited council data showing {_REST}",
    "reiterated": f"Whitfield reiterated that {_REST}",
    "boasted": f"Whitfield boasted that {_REST}",
    "complained": f"Whitfield complained that {_REST}",
    "flagged": f"Whitfield flagged that {_REST}",
    "described": f"Whitfield described how {_REST}",
    "colon headline": "Whitfield: council cut 240 social care jobs since 2021, a third of its care "
    "workforce",
    "per": f"Per Whitfield, {_REST}",
    "long appositive": "Dana Whitfield, the opposition leader on the council and a former care "
    f"worker herself, said {_REST}",
    "verb far after name": "Dana Whitfield, a councillor for the Riverside ward since 2019 and "
    f"leader of the opposition group, wrote {_REST}",
    "pointed to figures": f"Whitfield pointed to figures showing {_REST}",
}
# The four forms from K's #155 verdict.
BLOCKERS = {
    "told": f"Dana Whitfield told her Facebook followers {_REST}",
    "posted that": "Whitfield posted on Facebook that 240 social care jobs, a third of the "
    "council's care workforce, had been cut since 2021.",
    "possessive": f"Whitfield's Facebook post said {_REST}",
    "pronoun": f"Councillor Dana Whitfield spoke on Tuesday. She said {_REST}",
}


@pytest.mark.parametrize("premise", [*LEAKS.values(), *BLOCKERS.values()], ids=[*LEAKS, *BLOCKERS])
@pytest.mark.parametrize(("claim", "context"), [(_WHITFIELD, None), (_THIRD, _WHITFIELD)])
def test_a_window_naming_the_claims_speaker_never_supports(claim, context, premise):
    assert _decide(claim, context, premise) == ("insufficient", "reported_speaker")


def test_independent_figures_are_left_to_the_verifier():
    budget = "Budget papers show 240 social care jobs have gone since 2021, about a third of staff."
    other = "Council budget papers record 240 fewer social care posts than in 2021."
    for premise in (budget, other):
        assert _decide(_THIRD, _WHITFIELD, premise) == ("supports", "semantic_entailment")


def test_mentioning_the_claims_speaker_is_enough_to_leave_a_window_out():
    # The conservative side of the rule: these windows may be independent, but they name the
    # speaker, so they are left out. The verifier read the observer at 0.086 anyway.
    observer = (
        "Dana Whitfield attended the meeting. Budget papers show 240 social care jobs have gone "
        "since 2021, about a third of staff."
    )
    confirms = f"Budget papers confirm {_REST[4:-1]}, the figure Whitfield gave."
    for premise in (observer, confirms):
        assert _decide(_THIRD, _WHITFIELD, premise)[1] == "reported_speaker"


def test_a_person_quoted_about_something_else_needs_a_reporting_verb():
    # Gelb is quoted on the page, but the claim is not attributed to him.
    claim = "Murders fell by a fifth last year."
    gelb = Speakers(quoted=frozenset({"Gelb"}))
    mentioned = "Murders fell by a fifth last year, in a study Adam Gelb's council published."
    reported = "Murders fell by a fifth last year, Adam Gelb told reporters."
    assert _decide(claim, None, mentioned, gelb) == ("supports", "semantic_entailment")
    assert _decide(claim, None, reported, gelb) == ("insufficient", "reported_speaker")


@pytest.mark.parametrize(
    ("premise", "gated"),
    [
        # Token boundaries: other words that contain the surname are not the speaker.
        ("The Whitfields estate lost 240 care jobs since 2021, a third of the workforce.", False),
        ("Whitfieldshire council cut 240 care jobs since 2021, a third of its staff.", False),
        ("Whitfield's figures show 240 social care jobs cut since 2021, a third of staff.", True),
        ("A Whitfield-led audit found 240 care jobs cut since 2021, a third of staff.", True),
        # Case matters: a common word is not the name.
        ("The council may have cut 240 social care jobs since 2021, a third of staff.", False),
        # Deliberately blunt: another Whitfield is left out too, the rule cannot tell them apart.
        ("Health minister Tom Whitfield's budget shows 240 care jobs cut since 2021.", True),
    ],
)
def test_the_claims_speaker_is_matched_as_a_whole_token(premise, gated):
    assert (_decide(_THIRD, _WHITFIELD, premise)[1] == "reported_speaker") == gated


def test_a_common_surname_gates_only_as_a_name():
    claim = "Inflation fell to 2% in the spring, Ed Young said."
    young = "Inflation fell to 2% in the spring, hitting young families less."
    assert _decide(claim, None, young) == ("supports", "semantic_entailment")
    # The known cost: the same word with a capital is read as the name, in capitals too.
    for capital in (
        "Young families gained as inflation fell to 2% in the spring.",
        "YOUNG FAMILIES GAINED AS INFLATION FELL TO 2% IN THE SPRING.",
    ):
        assert _decide(claim, None, capital)[1] == "reported_speaker"


# K's review of 4126cff: the name was matched case-sensitively, so capitals got through.
@pytest.mark.parametrize(
    "premise",
    [
        f"On Facebook, Dana WHITFIELD said {_REST}",
        "On Facebook, WHITFIELD: council cut 240 social care jobs since 2021, a third of its care "
        "workforce",
        f"On Facebook, WHITFIELD'S post said {_REST}",
        f"On Facebook, Dana WhitField pointed out that {_REST}",
    ],
    ids=["caps-said", "caps-headline", "caps-possessive", "mixed-case"],
)
@pytest.mark.parametrize(("claim", "context"), [(_WHITFIELD, None), (_THIRD, _WHITFIELD)])
def test_the_speakers_name_in_any_capitalisation_never_supports(claim, context, premise):
    assert _decide(claim, context, premise) == ("insufficient", "reported_speaker")


@pytest.mark.parametrize(
    ("premise", "gated"),
    [
        ("DESANTIS said Florida added 12,000 teaching jobs in 2023.", True),
        ("Desantis said Florida added 12,000 teaching jobs in 2023.", True),
        ("Florida added 12,000 teaching jobs in 2023, DeSantis's office said.", True),
        # Lowercase is read as words, never as the name.
        ("Florida added 12,000 teaching jobs in 2023, per desantis-era budget lines.", False),
        ("STATE BUDGET PAPERS SHOW FLORIDA ADDED 12,000 TEACHING JOBS IN 2023.", False),
    ],
)
def test_a_mixed_case_name_is_matched_whatever_its_capitals(premise, gated):
    claim = "Florida added 12,000 teaching jobs in 2023, Ron DeSantis said."
    assert (_decide(claim, None, premise)[1] == "reported_speaker") == gated


def test_a_person_quoted_elsewhere_is_found_in_capitals_too():
    claim = "Murders fell by a fifth last year."
    gelb = Speakers(quoted=frozenset({"Gelb"}))
    reported = "Murders fell by a fifth last year, Adam GELB told reporters."
    mentioned = "Murders fell by a fifth last year, in a study ADAM GELB's council published."
    assert _decide(claim, None, reported, gelb) == ("insufficient", "reported_speaker")
    assert _decide(claim, None, mentioned, gelb) == ("supports", "semantic_entailment")


def test_an_acronym_is_only_matched_in_capitals():
    claim = "Cholera cases rose by a third in 2024, the WHO said."
    assert _decide(claim, None, "WHO figures show cholera cases rose by a third in 2024.")[1] == (
        "reported_speaker"
    )
    who = "Who was hit? Cholera cases rose by a third in 2024 across the region."
    assert _decide(claim, None, who) == ("supports", "semantic_entailment")


_OFFICE = "Prices for food rose 0.5% in November, the Central Statistics Office said."


@pytest.mark.parametrize(
    ("premise", "gated"),
    [
        ("Food prices rose 0.5% in November, the Central Statistics Office said.", True),
        ("Food prices rose 0.5% in November, the CENTRAL STATISTICS OFFICE said.", True),
        ("Food prices rose 0.5% in November, the Central statistics office said.", True),
        # Lowercase is read as words: "home office" is not the Home Office.
        ("Food prices rose 0.5% in November, the central statistics office said.", False),
        ("The Central Statistics Office's November release put food inflation at 0.5%.", True),
        ("Food prices rose 0.5% in November, according to the Central Statistics Office.", True),
        ("The food index increased 0.5 percent in November.", False),
        ("CSO figures show food prices were up 0.5% in November.", False),
        ("Food prices rose 0.5% in November, according to the national statistics agency.", False),
        ("Food prices rose 0.5% in November, the statistics office of the region said.", False),
    ],
)
def test_a_body_is_named_by_its_full_name(premise, gated):
    assert (_decide(_OFFICE, None, premise)[1] == "reported_speaker") == gated


def test_an_organization_is_matched_as_a_whole_name():
    speakers = Speakers(attributed=frozenset({"NHS England"}))
    assert names_speaker("NHS England said waiting lists fell.", speakers.attributed)
    assert names_speaker("NHS England's figures show it.", speakers.attributed)
    assert not names_speaker("NHS staff numbers rose in England.", speakers.attributed)
    assert not names_speaker("The NHS Englandwide plan.", speakers.attributed)
    assert reported_speakers("NHS England said it.", whole_names=True) == frozenset({"NHS England"})
    assert reported_speakers("NHS England said it.") == frozenset({"NHS", "NHS England"})


def test_a_body_named_without_an_acronym_is_the_speaker_of_its_claim():
    assert reported_speakers("The Home Office said it.", people_only=True) == frozenset()
    assert reported_speakers("The Home Office said it.") == frozenset({"Home Office"})
