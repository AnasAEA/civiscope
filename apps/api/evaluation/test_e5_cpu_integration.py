"""Separately invoked integration test for real CPU-only E5 retrieval over AnalysisProcess IPC.

Kept outside ``tests/`` so the mandatory CI suite (``CIVISCOPE_REQUIRE_FULL_SUITE=1``) never skips
when optional neural packages or cached weights are absent. Run explicitly in a neural venv:

    pytest evaluation/test_e5_cpu_integration.py
"""

import asyncio
import importlib.util
import time
from datetime import UTC, datetime

import pytest

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    AcquisitionRequest,
    ArtifactPassageStructure,
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    InvestigationRunResult,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.contracts.examples import example_run_result
from civiscope_api.investigation.isolation import AnalysisProcess
from civiscope_api.investigation.retrieval import NeuralRetrieval

FIXED_NOW = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)


def _build_artifact(
    url: str,
    raw_html: bytes,
    *,
    discovery: DiscoveryMethod = DiscoveryMethod.SEED,
) -> tuple[ArtifactVersion, ArtifactPassageStructure]:
    doc = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
    art_id = artifact_id_for(url)
    t_dig = text_digest(doc.text)
    ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
    c_dig = sha256_digest(raw_html)
    artifact = ArtifactVersion(
        artifact_id=art_id,
        version_id=ver_id,
        source_url=url,
        provenance=ProvenanceRef(
            run_id="run-e5-cpu-test",
            requested_url=url,
            collected_at=FIXED_NOW,
            connector=ConnectorKind.FIXTURE,
            source_policy=SourcePolicyRef(policy_id="test-e5-cpu", version="1"),
            discovery_method=discovery,
        ),
        title=doc.title,
        language=doc.language,
        text=doc.text,
        passages=tuple(
            Passage(passage_id=f"p{i:04d}", start=s, end=e) for i, (s, e) in enumerate(doc.passages)
        ),
        extraction=EXTRACTION_METHOD,
        content_digest=c_dig,
        text_digest=t_dig,
        declared_published_at=doc.declared_published_at,
    )
    structure = ArtifactPassageStructure(
        version_id=ver_id,
        content_digest=c_dig,
        meta_version=PASSAGE_STRUCTURE_META_VERSION,
        passages=doc.passage_meta,
    )
    return artifact, structure


def _e5_offline_ready() -> bool:
    if importlib.util.find_spec("sentence_transformers") is None:
        return False
    if importlib.util.find_spec("huggingface_hub") is None:
        return False
    from huggingface_hub import try_to_load_from_cache

    from civiscope_api.retrieval import E5_SMALL_MODEL_ID, E5_SMALL_REVISION

    weights = try_to_load_from_cache(
        E5_SMALL_MODEL_ID, "model.safetensors", revision=E5_SMALL_REVISION
    )
    return isinstance(weights, str)


@pytest.mark.skipif(
    not _e5_offline_ready(),
    reason="sentence-transformers or pinned e5-small weights not available in this venv",
)
def test_production_neural_retrieval_cpu_only_through_analysis_process():
    seed_html = b"""<!doctype html><html lang="fr"><body><article>
      <header><h1>Le pont nord ferme pour trois semaines</h1></header>
      <p class="cookie-banner">Nous utilisons des cookies.</p>
      <p>La mairie a ferme le pont nord apres la decouverte d'une fissure structurelle.</p>
    </article></body></html>"""
    en_html = b"""<!doctype html><html lang="en"><body><article>
      <header><h1>North bridge closed for three weeks</h1></header>
      <p class="cookie-banner">We use cookies.</p>
      <p>City engineers shut the north bridge after finding a structural crack.</p>
    </article></body></html>"""

    seed_art, seed_struct = _build_artifact(
        "https://example.org/fr-bridge", seed_html, discovery=DiscoveryMethod.SEED
    )
    en_art, en_struct = _build_artifact(
        "https://example.org/en-bridge", en_html, discovery=DiscoveryMethod.HYPERLINK
    )
    base = example_run_result()
    req = AcquisitionRequest(
        run_id="run-e5-cpu",
        investigation_id=base.request.investigation_id,
        seed_url=seed_art.source_url,
        source_policy=seed_art.provenance.source_policy,
    )
    run = InvestigationRunResult(
        request=req,
        connector=ConnectorKind.FIXTURE,
        status=base.status,
        stop_reason=base.stop_reason,
        started_at=FIXED_NOW,
        finished_at=FIXED_NOW,
        artifacts=(seed_art, en_art),
        passage_structure=(seed_struct, en_struct),
        budget=base.budget,
        coverage_limitations=base.coverage_limitations,
    )

    provider = NeuralRetrieval("e5", passage_filter="conservative_dom", device="cpu")
    analysis = AnalysisProcess()
    try:
        asyncio.run(analysis.prepare(provider, timeout=180.0))
        t0 = time.perf_counter()
        version = asyncio.run(analysis.investigate(run, provider, timeout=10.0))
        elapsed_s = time.perf_counter() - t0
    finally:
        analysis.stop()

    assert version is not None
    assert elapsed_s < 10.0
    inferred = [r for r in version.relationships if r.basis == "machine_inferred"]
    assert len(inferred) == 1
    assert inferred[0].method.version.endswith("-fconservative_dom")
    artifacts = {seed_art.version_id: seed_art, en_art.version_id: en_art}
    for sp in inferred[0].supporting_spans:
        assert artifacts[sp.artifact_version_id].supports(sp)
        assert "cookies" not in sp.quote.lower()
