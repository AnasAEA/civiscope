"""Unit tests for Stage-1 passage-pair pooling, Pair-RRF, best_any aggregation, and Sakai sizing."""

from collections.abc import Sequence

import numpy as np
import pytest

from civiscope_api.contracts.examples import example_artifact
from civiscope_api.evaluation import (
    aggregate_document_ranking,
    build_pools_for_scope,
    build_stage1_pair_pool,
    compute_sakai_power_sizing,
    evaluate_multi_axis_arm,
    load_family_case,
    run_training_pilot,
)
from civiscope_api.retrieval import BM25Baseline, CandidateLabel, EventFamilyCase, evaluate_family


def _build_synthetic_case() -> tuple[EventFamilyCase, dict[str, str]]:
    seed = example_artifact(
        "http://seed.example/a.html",
        "\n".join(
            [
                "CONTENU SYNTHÉTIQUE",
                "Publié le 2 décembre 2026 à 08h00",
                "Le maire dément la fermeture",
                "Chem-Industrie dumps toxic blue sludge into local river near Lyon.",
            ]
        ),
        title="Le maire dément la fermeture",
    )
    synd = example_artifact(
        "http://copy.example/b.html",
        "\n".join(
            [
                "CONTENU SYNTHÉTIQUE",
                "Published: December 2, 2026 - 09:00 UTC",
                "Le maire dément la fermeture",
                "Chem-Industrie dumps toxic blue sludge into local river near Lyon.",
                "Correspondance régionale enregistrée au bureau de Lyon.",
            ]
        ),
        title="Le maire dément la fermeture",
    )
    xlang = example_artifact(
        "http://en.example/c.html",
        "\n".join(
            [
                "CONTENU SYNTHÉTIQUE",
                "Hazardous cobalt effluent discharged by Chem-Industrie into the waterway.",
            ]
        ),
        title="Hazardous cobalt effluent discharged by Chem-Industrie",
    )
    denial = example_artifact(
        "http://denial.example/d.html",
        "\n".join(
            [
                "Chem-Industrie officially denies any toxic blue sludge discharge into the river.",
            ]
        ),
        title="Official denial",
    )
    unrel = example_artifact(
        "http://unrel.example/e.html",
        "\n".join(
            [
                "Municipal basketball tournament finals scheduled for Sunday afternoon.",
            ]
        ),
        title="Basketball finals",
    )

    labels = {
        synd.version_id: CandidateLabel.SYNDICATION,
        xlang.version_id: CandidateLabel.CROSS_LANGUAGE,
        denial.version_id: CandidateLabel.DENIAL,
        unrel.version_id: CandidateLabel.UNRELATED,
    }
    roles = {
        synd.version_id: "syndication",
        xlang.version_id: "multilingual_paraphrase",
        denial.version_id: "denial",
        unrel.version_id: "broken_login_wall",
    }
    case = EventFamilyCase(
        family_id="fam_test",
        seed=seed,
        candidates=(synd, xlang, denial, unrel),
        labels=labels,
    )
    return case, roles


def _dummy_e5_backend(texts: Sequence[str]) -> np.ndarray:
    vecs = []
    for t in texts:
        low = t.lower()
        if "sludge" in low or "effluent" in low:
            vecs.append([0.95, 0.20, 0.05])
        elif "maire" in low:
            vecs.append([0.40, 0.90, 0.05])
        else:
            vecs.append([0.05, 0.05, 0.99])
    return np.asarray(vecs, dtype=np.float32)


def test_stage1_pair_pool_and_best_any_fix_exact_copy_demotion() -> None:
    case, roles = _build_synthetic_case()
    all_arts = {a.version_id: a for a in case.artifacts}

    pool = build_stage1_pair_pool(
        case,
        case.candidates,
        case.labels,
        roles,
        filter_mode="structure_aware_general",
        scope="in_family",
        e5_backend=_dummy_e5_backend,
        per_doc_cap=3,
        top_n_max=30,
    )

    assert pool.seed_passage_count == 2
    assert pool.gold_semantic_survival_at_n[20] == 1.0
    assert pool.gold_all_survival_at_n[20] == 1.0

    bm25_scores = [p.bm25_score for p in pool.pairs]
    ranked_any = aggregate_document_ranking(
        pool.pairs, bm25_scores, top_n=20, aggregation="best_any"
    )
    ranked_non_id = aggregate_document_ranking(
        pool.pairs, bm25_scores, top_n=20, aggregation="best_non_identical"
    )

    synd_vid = case.candidates[0].version_id
    any_synd_score = {d.version_id: d.score for d in ranked_any}[synd_vid]
    non_id_synd_score = {d.version_id: d.score for d in ranked_non_id}[synd_vid]
    assert any_synd_score > non_id_synd_score
    assert ranked_any[0].version_id == synd_vid

    report_rrf = evaluate_multi_axis_arm(
        "rrf:structure_aware_general",
        (case,),
        (pool,),
        lambda p: [pair.rrf_score for pair in p.pairs],
        all_arts,
        top_n=20,
        aggregation="best_any",
    )
    assert report_rrf.spans_verified
    assert report_rrf.dropped_headline_short_passages == 0
    assert report_rrf.mean_b1_semantic_recall_at_5 == 1.0
    assert report_rrf.mean_b1_all_recall_at_5 == 1.0
    assert report_rrf.mean_b2_contradiction_recall_at_5 == 1.0


def test_pooled_stage1_index_matches_naive_pooling_exactly() -> None:
    loaded_a = load_family_case("alpes_token")
    loaded_b = load_family_case("boue_bleue_toxique")
    cases = (loaded_a.case, loaded_b.case)
    roles_by_fam = {loaded_a.family_id: loaded_a.roles, loaded_b.family_id: loaded_b.roles}
    all_cands = tuple(art for c in cases for art in c.candidates)

    fast_pools = build_pools_for_scope(
        cases,
        roles_by_fam,
        scope="pooled",
        filter_mode="structure_aware_general",
        e5_backend=_dummy_e5_backend,
    )
    naive_pools = tuple(
        build_stage1_pair_pool(
            c,
            all_cands,
            c.labels,
            roles_by_fam[c.family_id],
            filter_mode="structure_aware_general",
            scope="pooled",
            e5_backend=_dummy_e5_backend,
        )
        for c in cases
    )
    assert fast_pools == naive_pools


def test_sakai_power_sizing_computes_mde_and_bounded_m() -> None:
    case, roles = _build_synthetic_case()
    all_arts = {a.version_id: a for a in case.artifacts}
    pool = build_stage1_pair_pool(
        case,
        case.candidates,
        case.labels,
        roles,
        filter_mode="structure_aware_general",
        scope="in_family",
        e5_backend=_dummy_e5_backend,
    )
    rep_a = evaluate_multi_axis_arm(
        "bge", (case,), (pool,), lambda p: [pair.e5_score for pair in p.pairs], all_arts
    )
    rep_b = evaluate_multi_axis_arm(
        "bm25", (case,), (pool,), lambda p: [pair.bm25_score for pair in p.pairs], all_arts
    )
    sizing = compute_sakai_power_sizing(rep_a, rep_b, target_delta=0.05, envelope=(16, 30))
    assert 16 <= sizing["recommended_test_families"] <= 30
    assert "20" in sizing["mde_at_80pct_power_alpha_0_05"]


def test_training_pilot_refuses_ville_a_and_runs_bm25_on_train_family() -> None:
    with pytest.raises(ValueError, match="quarantined"):
        load_family_case("ville_a")

    loaded = load_family_case("alpes_token")
    legacy_eval = evaluate_family(BM25Baseline(passage_filter="none"), loaded.case, k=5)
    legacy_synd_rank = next(
        idx
        for idx, (vid, _sc, _rt) in enumerate(legacy_eval.raw_ranking, start=1)
        if loaded.case.labels.get(vid) is CandidateLabel.SYNDICATION
    )
    res = run_training_pilot(
        families=("alpes_token",),
        modes=("none", "structure_aware_general"),
        with_neural=False,
        with_bge=False,
    )
    rep_any = res["reports"]["bm25:in_family:none:best_any"]
    assert legacy_synd_rank == 4
    assert rep_any["families"][0]["syndication_rank"] <= 2
