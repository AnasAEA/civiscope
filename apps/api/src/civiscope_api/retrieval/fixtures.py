"""Held-out synthetic bilingual event families for Issue #16 retrieval evaluation."""

from civiscope_api.contracts import ArtifactVersion
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval.evaluation import CandidateLabel, EventFamilyCase

_FAMILY_SPECS: tuple[tuple[str, str, tuple[tuple[str, CandidateLabel, str], ...]], ...] = (
    (
        "fam_library_closure",
        "La mairie fermera toutes les bibliotheques en janvier",
        (
            (
                "syndication",
                CandidateLabel.SYNDICATION,
                "La mairie fermera toutes les bibliotheques en janvier",
            ),
            (
                "paraphrase",
                CandidateLabel.PARAPHRASE,
                (
                    "Les etablissements municipaux de lecture cesseront leur activite "
                    "au debut de l annee"
                ),
            ),
            (
                "cross_lang",
                CandidateLabel.CROSS_LANGUAGE,
                "The city council will close all public libraries in January",
            ),
            (
                "denial",
                CandidateLabel.DENIAL,
                "La mairie ne fermera pas toutes les bibliotheques en janvier",
            ),
            (
                "old_year",
                CandidateLabel.OLD_YEAR_OR_PLACE,
                "En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux",
            ),
            (
                "other_claim",
                CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
                "La mairie annonce un concert gratuit au jardin municipal",
            ),
            (
                "unrelated",
                CandidateLabel.UNRELATED,
                "Results of the regional basketball tournament held on Sunday",
            ),
        ),
    ),
    (
        "fam_water_advisory",
        "La prefecture de Lyon recommande de faire bouillir l eau du robinet par precaution",
        (
            (
                "syndication",
                CandidateLabel.SYNDICATION,
                (
                    "La prefecture de Lyon recommande de faire bouillir l eau du robinet "
                    "par precaution"
                ),
            ),
            (
                "paraphrase",
                CandidateLabel.PARAPHRASE,
                (
                    "Les habitants de l agglomeration lyonnaise doivent porter l eau "
                    "potable a ebullition avant consommation"
                ),
            ),
            (
                "cross_lang",
                CandidateLabel.CROSS_LANGUAGE,
                "Lyon authorities advise residents to boil tap water as a precautionary measure",
            ),
            (
                "denial",
                CandidateLabel.DENIAL,
                "La prefecture de Lyon dement toute consigne de faire bouillir l eau du robinet",
            ),
            (
                "old_place",
                CandidateLabel.OLD_YEAR_OR_PLACE,
                (
                    "La prefecture de Marseille recommande de faire bouillir l eau du robinet "
                    "par precaution"
                ),
            ),
            (
                "other_claim",
                CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
                (
                    "La mairie de Lyon inaugure une nouvelle fontaine publique sur la place "
                    "Bellecour"
                ),
            ),
            (
                "unrelated",
                CandidateLabel.UNRELATED,
                "European central bank leaves benchmark interest rates unchanged",
            ),
        ),
    ),
    (
        "fam_transit_fare",
        "Paris public transport single ticket price rises to four euros starting next month",
        (
            (
                "syndication",
                CandidateLabel.SYNDICATION,
                (
                    "Paris public transport single ticket price rises to four euros "
                    "starting next month"
                ),
            ),
            (
                "paraphrase",
                CandidateLabel.PARAPHRASE,
                (
                    "Commuters in the French capital will pay four euros for an individual "
                    "metro or bus ride next month"
                ),
            ),
            (
                "cross_lang",
                CandidateLabel.CROSS_LANGUAGE,
                (
                    "Le prix du ticket de metro a l unite a Paris passera a quatre euros "
                    "le mois prochain"
                ),
            ),
            (
                "denial",
                CandidateLabel.DENIAL,
                (
                    "Paris transit authority denies rumors that single ticket prices "
                    "will rise to four euros"
                ),
            ),
            (
                "old_year",
                CandidateLabel.OLD_YEAR_OR_PLACE,
                (
                    "In 2018 Paris public transport single ticket price rose during "
                    "the summer renovation"
                ),
            ),
            (
                "other_claim",
                CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
                "Paris public transport authority unveils new electric buses for suburban lines",
            ),
            (
                "unrelated",
                CandidateLabel.UNRELATED,
                "Local gardening club hosts annual autumn pumpkin competition",
            ),
        ),
    ),
)


def build_held_out_event_families() -> tuple[EventFamilyCase, ...]:
    """Return the 3 held-out bilingual event families with positive and negative controls."""
    families: list[EventFamilyCase] = []
    for family_id, seed_text, candidate_specs in _FAMILY_SPECS:
        seed = example_artifact(
            f"https://fixture.example/{family_id}/seed",
            seed_text,
            title=f"{family_id} seed",
        )
        candidates: list[ArtifactVersion] = []
        labels: dict[str, CandidateLabel] = {}
        for slug, label, text in candidate_specs:
            art = example_artifact(
                f"https://fixture.example/{family_id}/{slug}",
                text,
                title=f"{family_id} {slug}",
            )
            candidates.append(art)
            labels[art.version_id] = label
        families.append(
            EventFamilyCase(
                family_id=family_id,
                seed=seed,
                candidates=tuple(candidates),
                labels=labels,
            )
        )
    return tuple(families)
