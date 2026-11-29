"""The provider with stand-in models: what it may assert about copies, and with no stance."""

import hashlib

import numpy as np
import pytest
from test_assessment_rules import ARTICLE, CLAIM, page

from civiscope_api.assessment import assessor as mod
from civiscope_api.contracts import RelationshipType


def fake_e5(texts):
    # Same text after the prefix -> same vector, so copies are the most similar pages.
    def vec(text):
        body = text.split(": ", 1)[-1]
        seed = int(hashlib.sha256(body[:60].encode()).hexdigest()[:8], 16)
        return np.random.default_rng(seed).normal(size=16)

    out = np.stack([vec(t) for t in texts])
    return out / np.linalg.norm(out, axis=1, keepdims=True)


def fake_bge(pairs):
    return np.full(len(pairs), 0.9, dtype=np.float32)


def fake_nli(pairs):
    # Entails everything: any same_assertion below comes from this, never from copying.
    return np.tile(np.array([0.95, 0.03, 0.02], dtype=np.float32), (len(pairs), 1))


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(
        mod, "_models", lambda quantization, device, with_nli: (fake_e5, fake_bge, fake_nli)
    )
    seed, s_seed = page(
        "http://a.example/seed.html",
        f"<main><h1>Fissures graves au barrage Solignac</h1><p>{CLAIM} {ARTICLE}</p></main>",
        seed=True,
    )
    # A near copy: one sentence changed, so no identical 80-character passage is shared.
    copy, s_copy = page(
        "http://b.example/copy.html",
        f"<main><h1>Fissures graves au barrage Solignac</h1><p>{CLAIM} {ARTICLE} "
        "Mise à jour à midi.</p></main>",
    )
    other, s_other = page(
        "http://c.example/other.html",
        "<main><p>Le conseil municipal de Solignac a voté le budget des écoles pour l'année "
        "prochaine, avec une hausse des crédits de cantine.</p></main>",
    )
    return [seed, copy, other], [s_seed, s_copy, s_other]


def test_a_copy_is_never_same_assertion(pages):
    artifacts, structure = pages
    provider = mod.ClaimEvidenceAssessor(stance="research")
    rels = provider.related(artifacts, passage_structure=structure)
    by_target = {r.target_version_id: r for r in rels}
    copy = by_target[artifacts[1].version_id]
    assert copy.relationship_type is RelationshipType.TOPICAL_SIMILARITY
    assert mod.COPY_LIMITATION in copy.limitations
    assert by_target[artifacts[2].version_id].relationship_type is RelationshipType.SAME_ASSERTION
    texts = {a.version_id: a for a in artifacts}
    for rel in rels:
        for span in rel.supporting_spans:
            assert texts[span.artifact_version_id].supports(span)


def test_ranking_only_asserts_no_stance(pages):
    artifacts, structure = pages
    provider = mod.ClaimEvidenceAssessor()
    rels = provider.related(artifacts, passage_structure=structure)
    assert len(rels) == 2
    assert {r.relationship_type for r in rels} == {RelationshipType.TOPICAL_SIMILARITY}
    assert provider.method.version.endswith("-rankonly-n20-k10-c4")
