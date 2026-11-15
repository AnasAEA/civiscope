"""Tests for the pinned multilingual encoder, query/passage prefixes and offline fallback."""

from collections.abc import Sequence

import numpy as np
import pytest

from civiscope_api.contracts import ScoreSemantics
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval import (
    E5_SMALL_LICENSE,
    E5_SMALL_MODEL_ID,
    E5_SMALL_REVISION,
    FALLBACK_DISCLOSURE,
    BM25Baseline,
    CandidateLabel,
    EncoderSpec,
    EventFamilyCase,
    MultilingualEncoderRetriever,
    evaluate_benchmark,
)


def _bilingual_concept_backend(texts: Sequence[str]) -> np.ndarray:
    """Deterministic bilingual test encoder verifying prefixes and cross-lingual alignment."""
    concept_groups = (
        ("bibliotheques", "lecture", "libraries", "fermera", "cesseront", "close"),
        ("mairie", "municipaux", "municipal", "city council"),
        ("janvier", "debut de l annee", "january"),
        ("2019", "travaux"),
        ("concert", "jardin", "music"),
        ("basketball", "tournament", "sport"),
    )
    rows: list[list[float]] = []
    for raw in texts:
        assert raw.startswith(("query: ", "passage: "))
        lower = raw.casefold()
        vec = [float(sum(1 for term in group if term in lower)) for group in concept_groups]
        rows.append(vec)
    return np.asarray(rows, dtype=np.float32)


def test_encoder_spec_pins_revision_license_and_prefixes() -> None:
    spec = EncoderSpec()
    assert spec.model_id == E5_SMALL_MODEL_ID
    assert spec.revision == E5_SMALL_REVISION
    assert spec.license == E5_SMALL_LICENSE
    assert spec.query_prefix == "query: "
    assert spec.passage_prefix == "passage: "
    assert spec.version_tag == "rev-614241f622f5"


def test_multilingual_encoder_recovers_paraphrase_and_cross_language_over_bm25() -> None:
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
    paraphrase = example_artifact(
        "https://town-a.example/news/paraphrase",
        "Les etablissements municipaux de lecture cesseront leur activite au debut de l annee",
        title="Paraphrase",
    )
    cross_lang = example_artifact(
        "https://town-a.example/news/english",
        "The city council will close all public libraries in January",
        title="Cross-language",
    )
    other_claim = example_artifact(
        "https://town-a.example/news/concert",
        "La mairie annonce un concert au jardin municipal",
        title="Concert",
    )
    old_year = example_artifact(
        "https://town-a.example/news/2019",
        "En janvier 2019 la mairie fermera toutes les bibliotheques pour travaux",
        title="Old year",
    )
    unrelated = example_artifact(
        "https://town-a.example/news/sport",
        "Results of the regional basketball tournament held on Sunday",
        title="Sport",
    )

    case = EventFamilyCase(
        family_id="fam-library",
        seed=seed,
        candidates=(syndication, paraphrase, cross_lang, other_claim, old_year, unrelated),
        labels={
            syndication.version_id: CandidateLabel.SYNDICATION,
            paraphrase.version_id: CandidateLabel.PARAPHRASE,
            cross_lang.version_id: CandidateLabel.CROSS_LANGUAGE,
            other_claim.version_id: CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
            old_year.version_id: CandidateLabel.OLD_YEAR_OR_PLACE,
            unrelated.version_id: CandidateLabel.UNRELATED,
        },
    )

    bm25_report = evaluate_benchmark(BM25Baseline(), (case,), k=3)
    encoder_report = evaluate_benchmark(
        MultilingualEncoderRetriever(backend=_bilingual_concept_backend, min_score=0.5),
        (case,),
        k=3,
    )

    # BM25 misses both paraphrase and cross-language at k=3 (ranks old_year & concert above them):
    assert bm25_report.families[0].hits_at_k == 1
    assert bm25_report.families[0].paraphrase_or_cross_lang_hits == 0
    # Multilingual encoder recovers all 3 positives (syndication, paraphrase, cross-language):
    assert encoder_report.families[0].hits_at_k == 3
    assert encoder_report.families[0].recall_at_k == 1.0
    assert encoder_report.families[0].paraphrase_or_cross_lang_hits == 2


def test_disclosed_lexical_fallback_when_encoder_is_offline_or_disabled() -> None:
    seed = example_artifact(
        "https://town-a.example/news/seed",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Seed",
    )
    candidate = example_artifact(
        "https://town-a.example/news/copy",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Copy",
    )

    offline_retriever = MultilingualEncoderRetriever(backend=None, allow_lexical_fallback=True)
    rels = offline_retriever.related((seed, candidate))

    assert len(rels) == 1
    assert rels[0].score_semantics is ScoreSemantics.LEXICAL_BM25
    assert rels[0].method.name == "bm25s-lucene"
    assert FALLBACK_DISCLOSURE in rels[0].limitations

    strict_retriever = MultilingualEncoderRetriever(backend=None, allow_lexical_fallback=False)
    with pytest.raises(RuntimeError, match="not configured"):
        strict_retriever.related((seed, candidate))
