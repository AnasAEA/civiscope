"""Tests for #40 passage filtering, span integrity, and held-out isolation."""

from collections.abc import Sequence

import numpy as np
import pytest

from civiscope_api.contracts import RelationshipType
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.evaluation.passage_filtering import (
    load_train_family_case,
    run_passage_filtering_eval,
)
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


def test_structure_aware_filter_drops_chrome_and_keeps_short_claims() -> None:
    assert not classify_passage("CONTENU SYNTHÉTIQUE", mode="structure_aware").kept
    assert not classify_passage("Publié le 2 décembre 2026 à 08h00", mode="structure_aware").kept
    assert not classify_passage(
        "Published: November 28, 2026 - 10:00 AM UTC", mode="structure_aware"
    ).kept
    assert not classify_passage(
        "MODE ARCHIVE WEB - PAGE CAPTURÉE LE 2 DÉCEMBRE 2024", mode="structure_aware"
    ).kept
    assert not classify_passage("Sources liées au dossier :", mode="structure_aware").kept
    assert not classify_passage("- Accueil", mode="structure_aware").kept
    assert not classify_passage(
        "Connectez-vous pour consulter les documents.", mode="structure_aware"
    ).kept

    # Short claims (< 80 chars) MUST stay when structure_aware runs, unlike min_chars_80:
    short_claim = "AlpesToken Collapses in Massive $45M Exit Scam"
    assert len(short_claim) < 80
    assert classify_passage(short_claim, mode="structure_aware").kept
    assert not classify_passage(short_claim, mode="min_chars_80").kept

    short_denial = "Le maire dément formellement la fermeture."
    assert len(short_denial) < 80
    assert classify_passage(short_denial, mode="structure_aware").kept


def test_filter_fallback_keeps_all_passages_if_artifact_would_become_empty() -> None:
    stub = _artifact_with_passages(
        "http://stub.example/a.html",
        ["CONTENU SYNTHÉTIQUE", "Publié le 2 décembre 2026"],
        title="Stub",
    )
    kept = filter_passages((stub,), mode="structure_aware")
    assert kept[stub.version_id] == frozenset({"p0", "p1"})


def test_filtering_preserves_stored_offsets_and_updates_method_ref() -> None:
    seed = _artifact_with_passages(
        "http://a.example/seed.html",
        [
            "CONTENU SYNTHÉTIQUE",
            "Publié le 2 décembre 2026 à 08h00",
            "Chem-Industrie dumps toxic blue sludge into local river.",
        ],
        title="Chem-Industrie dumps toxic blue sludge into local river.",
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

    assert BM25Baseline().method.version == "1.0-k1.2-b0.75-c1200-o200-tall"
    assert (
        BM25Baseline(passage_filter="structure_aware").method.version
        == "1.0-k1.2-b0.75-c1200-o200-tall-fstructure_aware"
    )

    chunks_filtered = chunk_artifacts((seed, para), passage_filter="structure_aware")
    assert [c.text for c in chunks_filtered] == [
        "Chem-Industrie dumps toxic blue sludge into local river.",
        "Toxic blue sludge discharged by Chem-Industrie.",
    ]

    for mode in ("none", "min_chars_80", "structure_aware"):
        bm25 = BM25Baseline(passage_filter=mode)
        for rel in bm25.related((seed, para)):
            for span in rel.supporting_spans:
                art = seed if span.artifact_version_id == seed.version_id else para
                assert art.supports(span)
                assert art.text[span.start : span.end] == span.quote

    # Verify encoder + verifier respect passage_filter and keep spans valid
    def _dummy_emb(texts: Sequence[str]) -> np.ndarray:
        return np.asarray(
            [[1.0, 0.0] if "sludge" in t.lower() else [0.0, 1.0] for t in texts],
            dtype=np.float32,
        )

    enc = MultilingualEncoderRetriever(
        backend=_dummy_emb,
        passage_filter="structure_aware",
        allow_lexical_fallback=False,
    )
    ver = VerifiedSemanticRetriever(encoder=enc, nli_backend=lambda _s, _c: (0.9, 0.05))
    rels = ver.related((seed, para))
    assert len(rels) == 1
    assert rels[0].relationship_type is RelationshipType.SAME_ASSERTION
    assert "CONTENU" not in rels[0].supporting_spans[0].quote
    assert seed.supports(rels[0].supporting_spans[0])
    assert para.supports(rels[0].supporting_spans[1])


def test_evaluation_refuses_held_out_ville_a() -> None:
    with pytest.raises(ValueError, match="held-out"):
        load_train_family_case("ville_a")


def test_bm25_passage_filtering_eval_runs_cleanly_on_train_family() -> None:
    result = run_passage_filtering_eval(families=("boue_bleue_toxique",), with_neural=False)
    assert len(result["runs"]) == 3
    by_arm = {r["arm"]: r for r in result["runs"]}
    assert by_arm["bm25:min_chars_80"]["dropped_headline_short_passages"] > 0
    assert by_arm["bm25:structure_aware"]["dropped_headline_short_passages"] == 0
