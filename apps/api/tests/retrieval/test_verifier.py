"""Tests for Stage-2 NLI stance typing and temporal/location negative-control guards."""

from collections.abc import Sequence

import numpy as np

from civiscope_api.contracts import RelationshipType
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval import (
    CONTEXT_MISMATCH_LIMITATION,
    CandidateLabel,
    EventFamilyCase,
    MultilingualEncoderRetriever,
    VerifiedSemanticRetriever,
    evaluate_benchmark,
    has_context_mismatch,
)

# Exact cosine similarities measured on Google Colab with intfloat/multilingual-e5-small
# (revision 614241f622f53c4eeff9890bdc4f31cfecc418b3):
_COLAB_E5_COSINES: dict[str, float] = {
    "La mairie fermera toutes les bibliotheques en janvier": 0.9751,
    "La mairie ne fermera pas toutes les bibliotheques en janvier": 0.9618,
    "En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux": 0.9512,
    "The city council will close all public libraries in January": 0.8834,
    "Les etablissements municipaux de lecture cesseront leur activite au debut de l annee": 0.8817,
    "La mairie annonce un concert au jardin municipal": 0.8595,
    "Results of the regional basketball tournament held on Sunday": 0.7838,
}

# Exact bidirectional (entailment, contradiction) probabilities measured on Google Colab
# with MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7:
_COLAB_XNLI_SCORES: dict[str, tuple[float, float]] = {
    "La mairie fermera toutes les bibliotheques en janvier": (0.90, 0.02),
    "La mairie ne fermera pas toutes les bibliotheques en janvier": (0.01, 0.99),
    "En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux": (0.47, 0.00),
    "The city council will close all public libraries in January": (0.57, 0.00),
    "Les etablissements municipaux de lecture cesseront leur activite au debut de l annee": (
        0.50,
        0.00,
    ),
    "La mairie annonce un concert au jardin municipal": (0.00, 0.83),
    "Results of the regional basketball tournament held on Sunday": (0.00, 0.17),
}


def _colab_recorded_e5_backend(texts: Sequence[str]) -> np.ndarray:
    """Replays exact 2D vectors whose dot products equal the Colab e5-small cosines."""
    rows: list[list[float]] = []
    for raw in texts:
        if raw.startswith("query: "):
            rows.append([1.0, 0.0])
            continue
        clean = raw.removeprefix("passage: ")
        cos = _COLAB_E5_COSINES[clean]
        sin = float(np.sqrt(max(0.0, 1.0 - cos * cos)))
        rows.append([cos, sin])
    return np.asarray(rows, dtype=np.float32)


def _colab_recorded_xnli_backend(seed_text: str, candidate_text: str) -> tuple[float, float]:
    assert seed_text == "La mairie fermera toutes les bibliotheques en janvier"
    return _COLAB_XNLI_SCORES[candidate_text]


def test_context_mismatch_detects_conflicting_years_and_locations() -> None:
    seed = "Blackout total sur Ville A en novembre 2026"
    assert has_context_mismatch(seed, "Blackout total sur Ville A en novembre 2024")
    assert has_context_mismatch(seed, "Massive power outage in City B in 2026")
    assert not has_context_mismatch(seed, "Massive power outage in City A in 2026")


def test_verified_retriever_separates_assertions_denials_and_controls_at_top_k() -> None:
    seed = example_artifact(
        "https://town-a.example/news/seed",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Seed",
    )
    syndication = example_artifact(
        "https://town-a.example/news/syndication",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Syndication",
    )
    denial = example_artifact(
        "https://town-a.example/news/denial",
        "La mairie ne fermera pas toutes les bibliotheques en janvier",
        title="Denial",
    )
    old_year = example_artifact(
        "https://town-a.example/news/2019",
        "En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux",
        title="Old year",
    )
    cross_lang = example_artifact(
        "https://town-a.example/news/english",
        "The city council will close all public libraries in January",
        title="Cross-language",
    )
    paraphrase = example_artifact(
        "https://town-a.example/news/paraphrase",
        "Les etablissements municipaux de lecture cesseront leur activite au debut de l annee",
        title="Paraphrase",
    )
    other_claim = example_artifact(
        "https://town-a.example/news/concert",
        "La mairie annonce un concert au jardin municipal",
        title="Concert",
    )
    unrelated = example_artifact(
        "https://town-a.example/news/sport",
        "Results of the regional basketball tournament held on Sunday",
        title="Sport",
    )

    case = EventFamilyCase(
        family_id="fam-library-colab",
        seed=seed,
        candidates=(
            syndication,
            denial,
            old_year,
            cross_lang,
            paraphrase,
            other_claim,
            unrelated,
        ),
        labels={
            syndication.version_id: CandidateLabel.SYNDICATION,
            denial.version_id: CandidateLabel.DENIAL,
            old_year.version_id: CandidateLabel.OLD_YEAR_OR_PLACE,
            cross_lang.version_id: CandidateLabel.CROSS_LANGUAGE,
            paraphrase.version_id: CandidateLabel.PARAPHRASE,
            other_claim.version_id: CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
            unrelated.version_id: CandidateLabel.UNRELATED,
        },
    )

    raw_e5 = MultilingualEncoderRetriever(backend=_colab_recorded_e5_backend, min_score=0.82)
    verified = VerifiedSemanticRetriever(
        encoder=raw_e5,
        nli_backend=_colab_recorded_xnli_backend,
    )

    rels = verified.related(case.artifacts)
    by_target = {r.target_version_id: r for r in rels}

    # Unrelated control (0.7838 < 0.82) is filtered out:
    assert unrelated.version_id not in by_target
    assert len(rels) == 6

    # Exact relationship types assigned across all 6 surviving candidates:
    assert by_target[syndication.version_id].relationship_type is RelationshipType.SAME_ASSERTION
    assert by_target[cross_lang.version_id].relationship_type is RelationshipType.SAME_ASSERTION
    assert by_target[paraphrase.version_id].relationship_type is RelationshipType.SAME_ASSERTION
    assert by_target[denial.version_id].relationship_type is RelationshipType.OPPOSING_STANCE
    assert by_target[old_year.version_id].relationship_type is RelationshipType.TOPICAL_SIMILARITY
    assert CONTEXT_MISMATCH_LIMITATION in by_target[old_year.version_id].limitations
    assert (
        by_target[other_claim.version_id].relationship_type is RelationshipType.TOPICAL_SIMILARITY
    )

    # Comparing top-3 precision/recall/nDCG before vs. after Stage-2 verification:
    raw_report = evaluate_benchmark(raw_e5, (case,), k=3)
    verified_report = evaluate_benchmark(verified, (case,), k=3)

    # Raw e5-small at k=3 ranks denial (0.9618) and old_year (0.9512) in top 3 -> Recall@3 = 1/3:
    assert raw_report.families[0].hits_at_k == 1
    assert len(raw_report.families[0].false_links_at_k) == 2

    # Verified retriever ranks the 3 SAME_ASSERTION matches at #1-#3 (Recall@3 = 1.0, nDCG@3 = 1.0):
    assert verified_report.families[0].hits_at_k == 3
    assert verified_report.families[0].precision_at_k == 1.0
    assert verified_report.families[0].recall_at_k == 1.0
    assert verified_report.families[0].ndcg_at_k == 1.0
    assert verified_report.families[0].false_links_at_k == ()
