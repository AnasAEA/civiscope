"""Retrieval modes come from server configuration, and each one either runs or says why not."""

import asyncio
import importlib.util
import sys
import types
from uuid import uuid4

import pytest
from retrieval_doubles import PrepareNeverReturns, PrepareRaises

from civiscope_api import worker
from civiscope_api.checkpoint_corpus import acquisition_request, collect_corpus
from civiscope_api.contracts import RelationshipType, ScoreSemantics
from civiscope_api.investigation.isolation import AnalysisFailed, AnalysisProcess, AnalysisTimeout
from civiscope_api.investigation.retrieval import (
    BM25_SCORE_LIMITATION,
    NO_RETRIEVAL_LIMITATION,
    NeuralRetrieval,
    NoRetrieval,
    SeedAnchoredBM25,
    check_mode_available,
    provider_for_mode,
)
from civiscope_api.retrieval import E5_SMALL_REVISION
from civiscope_api.settings import Settings

SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
DATABASE_URL = "postgresql://civiscope:placeholder@127.0.0.1:1/unused"


def family_run():
    request = acquisition_request(str(uuid4()), str(uuid4()), SEED)
    return asyncio.run(collect_corpus(request, "test"))


def test_bm25_is_the_default_mode():
    assert Settings.model_fields["retrieval_mode"].default == "bm25"
    assert isinstance(provider_for_mode("bm25"), SeedAnchoredBM25)
    assert isinstance(provider_for_mode("disabled"), NoRetrieval)
    assert provider_for_mode("e5") == NeuralRetrieval("e5")
    with pytest.raises(ValueError, match="unknown retrieval mode"):
        provider_for_mode("bm26")
    with pytest.raises(ValueError):
        Settings(_env_file=None, database_url=DATABASE_URL, retrieval_mode="anything")


def test_bm25_runs_in_the_analysis_process_on_the_training_family():
    run = family_run()
    analysis = AnalysisProcess()
    try:
        version = asyncio.run(analysis.investigate(run, SeedAnchoredBM25(), timeout=30))
    finally:
        analysis.stop()
    inferred = [r for r in version.relationships if r.basis == "machine_inferred"]
    assert inferred, "BM25 suggested nothing"
    assert {m.name for m in version.methods} >= {"bm25s-lucene"}
    assert BM25_SCORE_LIMITATION in version.analysis_limitations
    assert NO_RETRIEVAL_LIMITATION not in version.analysis_limitations
    seed = next(a for a in run.artifacts if a.provenance.discovery_method.value == "seed")
    artifacts = {a.version_id: a for a in run.artifacts}
    for relationship in inferred:
        assert relationship.relationship_type is RelationshipType.TOPICAL_SIMILARITY
        assert relationship.score_semantics is ScoreSemantics.LEXICAL_BM25
        assert relationship.source_version_id == seed.version_id
        for span in relationship.supporting_spans:
            assert artifacts[span.artifact_version_id].supports(span)


def test_bm25_anchors_on_the_seed_whatever_the_order():
    run = family_run()
    shuffled = run.model_copy(update={"artifacts": tuple(reversed(run.artifacts))})
    first = SeedAnchoredBM25().related(run.artifacts)
    second = SeedAnchoredBM25().related(shuffled.artifacts)
    assert {r.content_fingerprint for r in first} == {r.content_fingerprint for r in second}


def test_neural_modes_fail_explicitly_without_their_packages(monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    with pytest.raises(RuntimeError, match="RETRIEVAL_MODE=e5 needs the Python packages"):
        check_mode_available("e5")
    with pytest.raises(RuntimeError, match="huggingface_hub, transformers, torch"):
        check_mode_available("verified")
    check_mode_available("bm25")
    check_mode_available("disabled")


def test_neural_modes_fail_explicitly_without_cached_weights(monkeypatch):
    cache = {"modules.json", "config.json"}  # weights missing

    def try_to_load_from_cache(model_id, filename, revision):
        if model_id == "intfloat/multilingual-e5-small":
            assert revision == E5_SMALL_REVISION  # only the pinned revision counts
        return f"/cache/{filename}" if filename in cache else None

    # The project environment does not install huggingface_hub; stand in for its one function.
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        types.SimpleNamespace(try_to_load_from_cache=try_to_load_from_cache),
    )
    with pytest.raises(
        RuntimeError, match="multilingual-e5-small@614241f622f5 .* missing: weights"
    ):
        check_mode_available("e5")
    cache.add("model.safetensors")
    check_mode_available("e5")
    check_mode_available("verified")


def test_the_worker_refuses_to_start_in_a_mode_it_cannot_run(monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    settings = Settings(
        _env_file=None,
        database_url=DATABASE_URL,
        checkpoint_enabled=True,
        checkpoint_environment="test",
        receipt_signing_key="synthetic-test-key-not-a-secret-000000",
        retrieval_mode="e5",
    )
    with pytest.raises(SystemExit, match="Checkpoint worker not started: RETRIEVAL_MODE=e5"):
        asyncio.run(worker.serve(settings, once=True))


def test_a_model_load_that_hangs_is_stopped_before_any_job_is_claimed():
    analysis = AnalysisProcess()
    try:
        with pytest.raises(AnalysisTimeout):
            asyncio.run(analysis.prepare(PrepareNeverReturns(), timeout=1))
        assert not analysis.ready
    finally:
        analysis.stop()


def test_a_missing_model_is_reported_by_type_and_jobs_still_get_a_version():
    analysis = AnalysisProcess()
    try:
        with pytest.raises(AnalysisFailed, match="FileNotFoundError"):
            asyncio.run(analysis.prepare(PrepareRaises(), timeout=10))
        version = asyncio.run(analysis.investigate(family_run(), PrepareRaises(), timeout=10))
    finally:
        analysis.stop()
    assert version.relationships  # observed ones are kept
    assert all(r.basis == "observed" for r in version.relationships)
    assert any("retrieval" in limitation.lower() for limitation in version.analysis_limitations)
