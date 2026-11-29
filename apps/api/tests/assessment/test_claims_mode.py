"""RETRIEVAL_MODE=claims is opt-in, explicit about its filter and about its models."""

import importlib.util
import sys
import types

import pytest

from civiscope_api.assessment.assessor import ClaimEvidenceAssessor
from civiscope_api.assessment.reranker import BGE_RERANKER_ID, BGE_RERANKER_REVISION
from civiscope_api.investigation.retrieval import (
    check_mode_available,
    provider_for_mode,
    refuse_research_stance,
    with_anchor,
)
from civiscope_api.settings import Settings


def test_bm25_stays_the_default():
    assert Settings.model_fields["retrieval_mode"].default == "bm25"
    assert Settings.model_fields["retrieval_passage_filter"].default == "none"


def test_claims_mode_needs_conservative_dom():
    with pytest.raises(ValueError, match="RETRIEVAL_PASSAGE_FILTER=conservative_dom"):
        provider_for_mode("claims")
    provider = provider_for_mode("claims", passage_filter="conservative_dom")
    assert isinstance(provider, ClaimEvidenceAssessor)
    assert provider.method.name == "civiscope-claim-ranker"
    assert with_anchor(provider, "av_x").anchor_version_id == "av_x"


def test_claims_mode_fails_explicitly_without_its_packages(monkeypatch):
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    with pytest.raises(RuntimeError, match="RETRIEVAL_MODE=claims needs the Python packages"):
        check_mode_available("claims")


def test_claims_mode_needs_the_pinned_reranker(monkeypatch):
    asked = []

    def try_to_load_from_cache(model_id, filename, revision):
        asked.append((model_id, revision))
        if model_id == BGE_RERANKER_ID:
            return None  # reranker absent, the others present
        return f"/cache/{filename}"

    fake_hub = types.SimpleNamespace(try_to_load_from_cache=try_to_load_from_cache)
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    with pytest.raises(RuntimeError, match="BAAI/bge-reranker-v2-m3@953dc6f6f85a"):
        check_mode_available("claims")
    assert (BGE_RERANKER_ID, BGE_RERANKER_REVISION) in asked


def test_claims_mode_is_ranking_only():
    provider = provider_for_mode("claims", passage_filter="conservative_dom")
    assert provider.stance == "off"
    assert "-rankonly-" in provider.method.version


def test_no_setting_turns_stance_on():
    from typing import get_args

    from civiscope_api.settings import PassageFilterMode, RetrievalMode

    for mode in get_args(RetrievalMode):
        for passage_filter in get_args(PassageFilterMode):
            try:
                provider = provider_for_mode(mode, passage_filter=passage_filter)
            except ValueError:
                continue  # claims without conservative_dom is refused
            assert getattr(provider, "stance", "off") == "off", (mode, passage_filter)
            refuse_research_stance(provider)
    assert not any("stance" in name for name in Settings.model_fields)


def test_the_worker_refuses_research_stance():
    import asyncio

    from civiscope_api import worker

    settings = Settings(
        _env_file=None,
        database_url="postgresql://civiscope:placeholder@127.0.0.1:1/unused",
        checkpoint_enabled=True,
        checkpoint_environment="test",
        receipt_signing_key="synthetic-test-key-not-a-secret-000000",
    )
    research = ClaimEvidenceAssessor(stance="research")
    with pytest.raises(ValueError, match="claim stance is research-only"):
        asyncio.run(worker.run_once(settings, research))


def test_research_stance_says_so_in_every_relationship():
    from civiscope_api.assessment.assessor import RESEARCH_STANCE_LIMITATION

    research = ClaimEvidenceAssessor(stance="research")
    assert research.method.name == "civiscope-claim-assessor-research"
    assert RESEARCH_STANCE_LIMITATION in research.limitations
    with pytest.raises(ValueError, match="stance must be"):
        ClaimEvidenceAssessor(stance="on")
