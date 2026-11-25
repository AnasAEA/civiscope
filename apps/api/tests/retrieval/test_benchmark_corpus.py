"""Unit tests for the 20-family synthetic reranking benchmark and Cloud API pre-flight guard."""

from pathlib import Path

import pytest

from civiscope_api.evaluation import (
    BENCHMARK_FAMILY_SPECS,
    freeze_benchmark_pools,
    load_family_case,
    load_frozen_pools,
    materialize_and_check_benchmark_corpus,
)
from civiscope_api.retrieval import classify_passage, filter_passages


def test_benchmark_specs_have_20_families_and_headline_safe_seed_titles() -> None:
    assert len(BENCHMARK_FAMILY_SPECS) == 20
    seen_ids = set()
    for spec in BENCHMARK_FAMILY_SPECS:
        assert spec.family_id not in seen_ids
        seen_ids.add(spec.family_id)
        assert len(spec.seed_headline) <= 45
        assert len(spec.quote_denial_refutation) < 80
        assert classify_passage(spec.seed_headline, mode="structure_aware_general").kept


def test_benchmark_materializes_passes_corpus_check_and_preflight(tmp_path: Path) -> None:
    data_dir = tmp_path / "data" / "synthetic_rerank_eval_2026_v1"
    meta = materialize_and_check_benchmark_corpus(data_dir=data_dir)
    assert meta["family_count"] == 20
    assert meta["total_documents"] == 200
    assert meta["corpus_check_problems"] == 0

    loaded = load_family_case("v2_01_barrage_fissure", data_dir=data_dir, allowed_splits=("test",))
    assert len(loaded.case.candidates) == 9
    assert set(loaded.roles.values()) == {
        "syndication",
        "same_language_paraphrase",
        "multilingual_paraphrase",
        "denial",
        "quote_only_denial",
        "mechanism_or_quantity_dispute",
        "temporal_conflict",
        "multilingual_different_place",
        "broken_login_wall",
    }
    for art in loaded.case.artifacts:
        assert "CONTENU SYNTHÉTIQUE" not in art.text
        for p in art.passages:
            assert len(art.passage_text(p)) <= 1000

    kept = filter_passages(loaded.case.artifacts, mode="structure_aware_general")
    assert len(kept[loaded.case.seed.version_id]) == 4

    out_jsonl = tmp_path / "pools.jsonl"
    out_manifest = tmp_path / "manifest.json"
    summary = freeze_benchmark_pools(
        out_jsonl=out_jsonl,
        out_manifest=out_manifest,
        data_dir=data_dir,
        modes=("none", "structure_aware_general"),
        with_neural=False,
    )
    assert summary["cloud_api_preflight"]["preflight_passed"] is True
    assert summary["cloud_api_preflight"]["total_planned_api_calls_per_provider"] <= 150
    assert out_jsonl.is_file()
    assert out_manifest.is_file()
    assert len(load_frozen_pools(out_jsonl)) == 80

    with pytest.raises(ValueError, match="quarantined"):
        load_family_case("ville_a", data_dir=data_dir, allowed_splits=("test",))
