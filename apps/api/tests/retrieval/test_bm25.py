"""Tests for passage chunking and the bm25s lexical baseline."""

import pytest

from civiscope_api.contracts import RelationshipType, ScoreSemantics
from civiscope_api.contracts.examples import SEED_URL, example_artifact
from civiscope_api.retrieval import BM25Baseline, chunk_artifacts


def test_long_passage_is_chunked_without_truncating_tail_evidence() -> None:
    lead = "Contexte municipal standard de la commune. " * 45
    tail = "PREUVE FINALE : l'arrêté municipal dément la fermeture."
    artifact = example_artifact(SEED_URL, lead + tail, title="Rapport")

    chunks = chunk_artifacts((artifact,), chunk_size=600, chunk_overlap=100)

    assert len(chunks) >= 4
    assert all(artifact.supports(c.span) for c in chunks)
    assert "dément la fermeture" in chunks[-1].text


def test_invalid_chunk_bounds_raise() -> None:
    artifact = example_artifact(SEED_URL, "Texte court.", title="Test")
    with pytest.raises(ValueError, match="chunk_size"):
        chunk_artifacts((artifact,), chunk_size=2500)
    with pytest.raises(ValueError, match="chunk_overlap"):
        chunk_artifacts((artifact,), chunk_size=200, chunk_overlap=200)


def test_bm25_exposes_lexical_blind_spots_on_denial_date_and_paraphrase() -> None:
    seed = example_artifact(
        "https://town-a.example/news/seed",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Seed",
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
    unrelated = example_artifact(
        "https://town-a.example/news/concert",
        "La mairie annonce un concert au jardin municipal",
        title="Unrelated",
    )
    paraphrase = example_artifact(
        "https://town-a.example/news/paraphrase",
        "Les etablissements municipaux de lecture cesseront leur activite au debut de l annee",
        title="Paraphrase",
    )

    artifacts = (seed, denial, old_year, unrelated, paraphrase)
    by_id = {art.version_id: art for art in artifacts}

    rels = BM25Baseline(k1=1.2, b=0.75).related(artifacts)

    assert [r.target_version_id for r in rels] == [
        denial.version_id,
        old_year.version_id,
        unrelated.version_id,
        paraphrase.version_id,
    ]
    assert rels[0].score > rels[1].score > rels[2].score > rels[3].score > 0.0
    for rel in rels:
        assert rel.relationship_type is RelationshipType.TOPICAL_SIMILARITY
        assert rel.score_semantics is ScoreSemantics.LEXICAL_BM25
        assert all(by_id[s.artifact_version_id].supports(s) for s in rel.supporting_spans)
