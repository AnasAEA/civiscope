"""Tests for MethodRef honesty, shared-text separation, type-aware evaluation and scale."""

from collections.abc import Sequence

import numpy as np
import pytest

from civiscope_api.contracts import (
    ArtifactVersion,
    InferredRelationship,
    MethodRef,
    RelationshipType,
    ScoreSemantics,
)
from civiscope_api.contracts.examples import example_artifact
from civiscope_api.retrieval import (
    BM25Baseline,
    CandidateLabel,
    EventFamilyCase,
    MultilingualEncoderRetriever,
    VerifiedSemanticRetriever,
    chunk_artifacts,
    evaluate_family,
    shared_text_relationships,
)


def test_method_ref_tracks_all_settings_and_matches_actual_execution_mode() -> None:
    seed = example_artifact(
        "https://town-a.example/news/seed",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Seed",
    )
    cand = example_artifact(
        "https://town-a.example/news/copy",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Copy",
    )

    # Changing any hyperparameter changes MethodRef.version:
    assert BM25Baseline(chunk_size=800).method != BM25Baseline(chunk_size=1200).method
    assert BM25Baseline(chunk_overlap=50).method != BM25Baseline(chunk_overlap=200).method
    assert BM25Baseline(top_k=5).method != BM25Baseline(top_k=10).method

    dummy_emb = lambda texts: np.ones((len(texts), 4), dtype=np.float32)  # noqa: E731
    dummy_nli = lambda s, c: (0.9, 0.01)  # noqa: E731

    e1 = MultilingualEncoderRetriever(backend=dummy_emb, min_score=0.5)
    e2 = MultilingualEncoderRetriever(backend=dummy_emb, min_score=0.7)
    assert e1.method != e2.method

    v1 = VerifiedSemanticRetriever(encoder=e1, nli_backend=dummy_nli, entailment_threshold=0.5)
    v2 = VerifiedSemanticRetriever(encoder=e1, nli_backend=dummy_nli, entailment_threshold=0.7)
    assert v1.method != v2.method

    # Fallback mode honestly reports bm25s-lucene on both .method and emitted relationships:
    fallback_enc = MultilingualEncoderRetriever(backend=None, allow_lexical_fallback=True)
    fallback_ver = VerifiedSemanticRetriever(encoder=fallback_enc, nli_backend=None)
    rels = fallback_ver.related((seed, cand))
    assert fallback_enc.method.name == "bm25s-lucene"
    assert fallback_ver.method.name == "bm25s-lucene"
    assert rels[0].method == fallback_ver.method


def test_short_claims_are_preserved_and_shared_footers_do_not_corrupt_scores() -> None:
    footer = (
        "Les services d urgence demandent aux habitants de limiter leurs deplacements "
        "et de ne pas saturer les lignes telephoniques."
    )
    seed = example_artifact(
        "https://town-a.example/news/original",
        f"Une panne geante a frappe Ville A.\n{footer}",
        title="Original",
    )
    denial = example_artifact(
        "https://town-a.example/news/denial",
        f"Le maire dement la panne.\n{footer}",
        title="Denial",
    )

    # 1. Short 25-character denial claim is preserved by chunk_artifacts:
    denial_chunks = chunk_artifacts((denial,))
    assert [c.text for c in denial_chunks] == ["Le maire dement la panne.", footer]

    # 2. Identical footer is captured as ObservedRelationship(SHARED_TEXT):
    observed = shared_text_relationships((seed, denial))
    assert len(observed) == 1
    assert observed[0].relationship_type is RelationshipType.SHARED_TEXT
    assert observed[0].supporting_spans[0].quote == footer
    assert observed[0].supporting_spans[1].quote == footer

    # 3. Semantic retriever pairs the non-identical claim paragraphs and reports their true cosine:
    def _claim_vs_footer_backend(texts: Sequence[str]) -> np.ndarray:
        rows: list[list[float]] = []
        for t in texts:
            if footer in t:
                rows.append([0.0, 1.0])
            elif "panne geante" in t:
                rows.append([1.0, 0.0])
            else:
                # cos(theta) = 0.80, sin(theta) = 0.60
                rows.append([0.80, 0.60])
        return np.asarray(rows, dtype=np.float32)

    verified = VerifiedSemanticRetriever(
        encoder=MultilingualEncoderRetriever(backend=_claim_vs_footer_backend),
        nli_backend=lambda _s, c: (0.01, 0.95) if "dement" in c else (0.9, 0.01),
    )
    rels = verified.related((seed, denial))
    assert len(rels) == 1
    assert rels[0].relationship_type is RelationshipType.OPPOSING_STANCE
    assert rels[0].supporting_spans[0].quote == "Une panne geante a frappe Ville A."
    assert rels[0].supporting_spans[1].quote == "Le maire dement la panne."
    assert rels[0].score == pytest.approx(0.80, abs=1e-5)


def test_evaluation_enforces_relationship_type_and_method_consistency() -> None:
    seed = example_artifact(
        "https://town-a.example/news/seed",
        "La mairie fermera toutes les bibliotheques en janvier",
        title="Seed",
    )
    paraphrase = example_artifact(
        "https://town-a.example/news/paraphrase",
        "Les etablissements municipaux de lecture cesseront leur activite",
        title="Paraphrase",
    )
    case = EventFamilyCase(
        family_id="fam-type-check",
        seed=seed,
        candidates=(paraphrase,),
        labels={paraphrase.version_id: CandidateLabel.PARAPHRASE},
    )

    class _MislabeledStanceProvider:
        """Emits OPPOSING_STANCE on a positive PARAPHRASE target."""

        method = MethodRef(name="test-mislabeled", version="1")

        def related(self, artifacts: Sequence[ArtifactVersion]) -> tuple[InferredRelationship, ...]:
            s, c = artifacts[0], artifacts[1]
            return (
                InferredRelationship(
                    source_version_id=s.version_id,
                    target_version_id=c.version_id,
                    relationship_type=RelationshipType.OPPOSING_STANCE,
                    supporting_spans=(s.span(0, len(s.text)), c.span(0, len(c.text))),
                    method=self.method,
                    score=0.9,
                    score_semantics=ScoreSemantics.COSINE_SIMILARITY,
                    limitations=("Test provider.",),
                ),
            )

    eval_res = evaluate_family(_MislabeledStanceProvider(), case, k=5)
    assert eval_res.hits_at_k == 0
    assert eval_res.recall_at_k == 0.0
    assert eval_res.type_matches_at_k == 0
    assert len(eval_res.false_links_at_k) == 1


def test_100_document_multi_passage_corpus_span_and_count_invariants() -> None:
    """Deterministic multi-passage scale test checking span validity and result count."""
    seed = example_artifact(
        "https://town-a.example/news/seed",
        (
            "La mairie de Ville A annonce la fermeture exceptionnelle des bibliotheques.\n"
            "Les travaux de renovation electrique debuteront lundi matin."
        ),
        title="Fermeture des bibliotheques de Ville A",
    )
    candidates = [
        example_artifact(
            f"https://town-a.example/news/item-{idx}",
            (
                f"Article {idx}: La mairie de Ville A confirme les travaux dans les "
                "bibliotheques municipales.\n"
                f"Section secondaire {idx} avec details administratifs et horaires d ouverture.\n"
                f"Troisieme paragraphe {idx} concernant le budget municipal annuel."
            ),
            title=f"Item {idx}",
        )
        for idx in range(99)
    ]
    corpus = (seed, *candidates)
    by_id = {art.version_id: art for art in corpus}

    def _deterministic_scale_backend(texts: Sequence[str]) -> np.ndarray:
        return np.ones((len(texts), 8), dtype=np.float32)

    retriever = MultilingualEncoderRetriever(backend=_deterministic_scale_backend)
    rels = retriever.related(corpus)

    assert len(rels) == 99
    for rel in rels:
        assert rel.method == retriever.method
        for span in rel.supporting_spans:
            assert by_id[span.artifact_version_id].supports(span)
