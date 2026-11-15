"""Tests for Stage-2 NLI stance typing and temporal/location negative-control guards."""

from collections.abc import Sequence

import numpy as np
import pytest

from civiscope_api.contracts import RelationshipType
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval import (
    CONTEXT_MISMATCH_LIMITATION,
    BM25Baseline,
    CandidateLabel,
    EventFamilyCase,
    MultilingualEncoderRetriever,
    VerifiedSemanticRetriever,
    build_retriever,
    evaluate_benchmark,
    has_context_mismatch,
)


def _deterministic_e5_backend(texts: Sequence[str]) -> np.ndarray:
    """Deterministic unit-test embedding backend mapping each role to a 2D angle."""
    angles = {
        "la mairie fermera toutes les bibliotheques en janvier": 0.0,
        "la mairie ne fermera pas toutes les bibliotheques en janvier": 0.15,
        "en janvier 2019 la mairie fermera toutes les bibliotheques pour travaux": 0.20,
        "the city council will close all public libraries in january": 0.30,
        "les etablissements municipaux de lecture cesseront leur activite au debut de l annee": (
            0.35
        ),
        "la mairie annonce un concert au jardin municipal": 0.55,
        "results of the regional basketball tournament held on sunday": 1.40,
    }
    rows: list[list[float]] = []
    for raw in texts:
        if raw.startswith("query: "):
            rows.append([1.0, 0.0])
            continue
        clean = raw.removeprefix("passage: ").lower()
        theta = angles[clean]
        rows.append([float(np.cos(theta)), float(np.sin(theta))])
    return np.asarray(rows, dtype=np.float32)


def _deterministic_nli_backend(seed_text: str, candidate_text: str) -> tuple[float, float]:
    """Deterministic unit-test NLI backend returning (entailment, contradiction)."""
    assert seed_text == "La mairie fermera toutes les bibliotheques en janvier"
    cand = candidate_text.lower()
    if "ne fermera pas" in cand:
        return (0.01, 0.98)
    if any(
        k in cand
        for k in (
            "fermera toutes les bibliotheques",
            "libraries in january",
            "etablissements municipaux",
        )
    ):
        return (0.85, 0.02)
    return (0.10, 0.15)


def test_context_mismatch_detects_conflicting_years_and_civic_places() -> None:
    seed = "Blackout total sur Ville A en novembre 2026"
    assert has_context_mismatch(seed, "Blackout total sur Ville A en novembre 2024")
    assert has_context_mismatch(seed, "Massive power outage in City B in 2026")
    assert not has_context_mismatch(seed, "Massive power outage in City A in 2026")

    pref_lyon = "La Prefecture de Lyon recommande de faire bouillir l eau"
    pref_mars = "La Prefecture de Marseille recommande de faire bouillir l eau"
    assert has_context_mismatch(pref_lyon, pref_mars)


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
        family_id="fam-library-plumbing",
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

    raw_e5 = MultilingualEncoderRetriever(backend=_deterministic_e5_backend, min_score=0.5)
    verified = VerifiedSemanticRetriever(
        encoder=raw_e5,
        nli_backend=_deterministic_nli_backend,
    )

    rels = verified.related(case.artifacts)
    by_target = {r.target_version_id: r for r in rels}

    assert unrelated.version_id not in by_target
    assert len(rels) == 6

    assert by_target[syndication.version_id].relationship_type is RelationshipType.SAME_ASSERTION
    assert by_target[cross_lang.version_id].relationship_type is RelationshipType.SAME_ASSERTION
    assert by_target[paraphrase.version_id].relationship_type is RelationshipType.SAME_ASSERTION
    assert by_target[denial.version_id].relationship_type is RelationshipType.OPPOSING_STANCE
    assert by_target[old_year.version_id].relationship_type is RelationshipType.TOPICAL_SIMILARITY
    assert CONTEXT_MISMATCH_LIMITATION in by_target[old_year.version_id].limitations
    assert (
        by_target[other_claim.version_id].relationship_type is RelationshipType.TOPICAL_SIMILARITY
    )

    raw_report = evaluate_benchmark(raw_e5, (case,), k=3)
    verified_report = evaluate_benchmark(verified, (case,), k=3)

    assert raw_report.families[0].hits_at_k == 1
    assert len(raw_report.families[0].false_links_at_k) == 2

    assert verified_report.families[0].hits_at_k == 3
    assert verified_report.families[0].precision_at_k == 1.0
    assert verified_report.families[0].recall_at_k == 1.0
    assert verified_report.families[0].ndcg_at_k == 1.0
    assert verified_report.families[0].type_matches_at_k == 3
    assert verified_report.families[0].false_links_at_k == ()


def test_build_retriever_is_honest_about_mode_and_missing_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import civiscope_api.retrieval.verifier as verifier_mod

    bm25_provider = build_retriever("bm25")
    assert isinstance(bm25_provider, BM25Baseline)
    assert bm25_provider.method.name == "bm25s-lucene"

    def _missing_model(*_args: object, **_kwargs: object) -> None:
        raise OSError("weights not cached locally")

    monkeypatch.setattr(verifier_mod, "load_sentence_transformer_backend", _missing_model)
    with pytest.raises(RuntimeError, match="requires sentence-transformers"):
        build_retriever("e5", local_files_only=True)
    with pytest.raises(RuntimeError, match="requires sentence-transformers"):
        build_retriever("verified", local_files_only=True)
