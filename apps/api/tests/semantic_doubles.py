"""Stand-in models for the semantic comparison profile, so tests need no weights."""

from pathlib import Path

import numpy as np

from civiscope_api.claim_comparison.semantic.models import ModelRecord, SemanticModels
from civiscope_api.claim_comparison.semantic.pipeline import Policy, SemanticComparator


class FakePair:
    def __init__(self, name):
        self.record = ModelRecord(name, f"test/{name}", "0" * 40, Path("."), "model.onnx")

    def nli(self, premises, hypotheses):
        rows = []
        for premise, hypothesis in zip(premises, hypotheses, strict=True):
            if "29 micrograms" in premise and "48 micrograms" in hypothesis:
                rows.append([0.01, 0.01, 0.98])
            elif "public" in premise and "public" in hypothesis:
                rows.append([0.98, 0.01, 0.01])
            else:
                rows.append([0.05, 0.9, 0.05])
        return np.array(rows, dtype=np.float32)

    def relevance(self, queries, passages):
        return np.array(
            [len(set(q.split()) & set(p.split())) for q, p in zip(queries, passages, strict=True)],
            dtype=np.float32,
        )


class FakeEncoder:
    record = ModelRecord("encoder", "test/encoder", "1" * 40, Path("."), "model.onnx")

    def embed(self, texts):
        vectors = np.array([[len(t), t.count("nitrate") + 1.0] for t in texts], dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def fake_comparator():
    return SemanticComparator(
        SemanticModels(FakePair("verifier"), FakePair("reranker"), FakeEncoder()),
        Policy(support=0.9, contradiction=0.9),
    )
