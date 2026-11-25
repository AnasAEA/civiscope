"""Unit tests for #40 / #47 passage filtering, headline preservation, and span integrity."""

from collections.abc import Sequence

import numpy as np

from civiscope_api.contracts import RelationshipType
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval import (
    BM25Baseline,
    MultilingualEncoderRetriever,
    VerifiedSemanticRetriever,
    chunk_artifacts,
    classify_passage,
    filter_passages,
)


def _artifact_with_passages(url: str, parts: Sequence[str], *, title: str):
    return example_artifact(url, "\n".join(parts), title=title)


def test_structure_aware_general_drops_chrome_and_keeps_unpunctuated_short_headlines() -> None:
    for mode in ("structure_aware", "structure_aware_pr80", "structure_aware_general"):
        assert not classify_passage("CONTENU SYNTHÉTIQUE", mode=mode).kept
        assert not classify_passage("Publié le 2 décembre 2026 à 08h00", mode=mode).kept
        assert not classify_passage("Published: November 28, 2026 - 10:00 AM UTC", mode=mode).kept
        assert not classify_passage(
            "MODE ARCHIVE WEB - PAGE CAPTURÉE LE 2 DÉCEMBRE 2024", mode=mode
        ).kept
        assert not classify_passage("Sources liées au dossier :", mode=mode).kept
        assert not classify_passage("- Accueil", mode=mode).kept
        assert not classify_passage("Connectez-vous pour consulter les documents.", mode=mode).kept

    # Short claims (< 80 chars) with numbers/symbols stay in both structure_aware modes:
    short_claim = "AlpesToken Collapses in Massive $45M Exit Scam"
    assert len(short_claim) < 80
    assert classify_passage(short_claim, mode="structure_aware_pr80").kept
    assert classify_passage(short_claim, mode="structure_aware_general").kept
    assert not classify_passage(short_claim, mode="min_chars_80").kept

    # Unpunctuated short claim headlines (<= 45 chars, <= 6 words, no digits) were dropped as
    # "short_label" in PR #80, but MUST be preserved by structure_aware_general (#47 fix):
    unpunctuated_headlines = (
        "Le maire dément la fermeture",
        "Pluie d'oiseaux morts à Val-de-Mont",
        "Recall of PulseX watches ordered",
    )
    for headline in unpunctuated_headlines:
        assert len(headline) <= 45
        assert not classify_passage(headline, mode="structure_aware_pr80").kept
        assert classify_passage(headline, mode="structure_aware_general").kept

    # Repeated short mastheads across >= 4 documents in a family are still dropped via
    # repeated_boilerplate in structure_aware_general:
    assert not classify_passage(
        "UK School News Daily", repeated_count=4, mode="structure_aware_general"
    ).kept

    # Train-corpus-specific story sentences are kept by structure_aware_general:
    story_claim = "Le gouvernement a tenté de faire fermer ce dépôt."
    assert not classify_passage(story_claim, mode="structure_aware_pr80").kept
    assert classify_passage(story_claim, mode="structure_aware_general").kept


def test_filter_fallback_keeps_all_passages_if_artifact_would_become_empty() -> None:
    stub = _artifact_with_passages(
        "http://stub.example/a.html",
        ["CONTENU SYNTHÉTIQUE", "Publié le 2 décembre 2026"],
        title="Stub",
    )
    for mode in ("structure_aware_pr80", "structure_aware_general"):
        kept = filter_passages((stub,), mode=mode)
        assert kept[stub.version_id] == frozenset({"p0", "p1"})


def test_filtering_preserves_stored_offsets_and_default_method_ref() -> None:
    seed = _artifact_with_passages(
        "http://a.example/seed.html",
        [
            "CONTENU SYNTHÉTIQUE",
            "Publié le 2 décembre 2026 à 08h00",
            "Le maire dément la fermeture",
            "Chem-Industrie dumps toxic blue sludge into local river.",
        ],
        title="Le maire dément la fermeture",
    )
    para = _artifact_with_passages(
        "http://b.example/para.html",
        [
            "CONTENU SYNTHÉTIQUE",
            "Published: December 2, 2026 - 11:00 AM UTC",
            "Toxic blue sludge discharged by Chem-Industrie.",
        ],
        title="Toxic blue sludge discharged by Chem-Industrie.",
    )

    # Default MethodRef stays 100% unchanged when passage_filter="none":
    assert BM25Baseline().method.version == "1.0-k1.2-b0.75-c1200-o200-tall"
    assert (
        BM25Baseline(passage_filter="structure_aware_general").method.version
        == "1.0-k1.2-b0.75-c1200-o200-tall-fstructure_aware_general"
    )

    chunks_general = chunk_artifacts((seed, para), passage_filter="structure_aware_general")
    assert [c.text for c in chunks_general] == [
        "Le maire dément la fermeture",
        "Chem-Industrie dumps toxic blue sludge into local river.",
        "Toxic blue sludge discharged by Chem-Industrie.",
    ]

    for mode in ("none", "min_chars_80", "structure_aware_pr80", "structure_aware_general"):
        bm25 = BM25Baseline(passage_filter=mode)
        for rel in bm25.related((seed, para)):
            for span in rel.supporting_spans:
                art = seed if span.artifact_version_id == seed.version_id else para
                assert art.supports(span)
                assert art.text[span.start : span.end] == span.quote

    def _dummy_emb(texts: Sequence[str]) -> np.ndarray:
        return np.asarray(
            [[1.0, 0.0] if "sludge" in t.lower() else [0.0, 1.0] for t in texts],
            dtype=np.float32,
        )

    enc = MultilingualEncoderRetriever(
        backend=_dummy_emb,
        passage_filter="structure_aware_general",
        allow_lexical_fallback=False,
    )
    ver = VerifiedSemanticRetriever(encoder=enc, nli_backend=lambda _s, _c: (0.9, 0.05))
    rels = ver.related((seed, para))
    assert len(rels) == 1
    assert rels[0].relationship_type is RelationshipType.SAME_ASSERTION
    assert "CONTENU" not in rels[0].supporting_spans[0].quote
    assert seed.supports(rels[0].supporting_spans[0])
    assert para.supports(rels[0].supporting_spans[1])
