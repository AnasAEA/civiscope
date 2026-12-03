"""Bundled ONNX models for the semantic comparison profile.

The analyzer has no network access, so every model is read from a local directory produced by
``evaluation/semantic_pipeline/export_onnx.py``. Each model directory holds ``provenance.json``
with the source repository, pinned revision and SHA-256 of every file. The analyzer verifies the
whole inventory before loading the models.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MAX_TOKENS = 384


class ModelUnavailable(RuntimeError):
    """The profile cannot run with the files that are present."""


def _sha256(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


@dataclass(frozen=True, slots=True)
class ModelRecord:
    name: str
    repository: str
    revision: str
    path: Path
    weights: str

    @property
    def short(self) -> str:
        return f"{self.name}@{self.revision[:10]}"


def _record(directory: Path, weights: str, verify: bool) -> ModelRecord:
    provenance_path = directory / "provenance.json"
    if not provenance_path.is_file():
        raise ModelUnavailable(f"{directory.name}: provenance.json is missing")
    provenance = json.loads(provenance_path.read_text())
    files = provenance.get("files", {})
    if not {weights, "tokenizer.json", "config.json"} <= files.keys():
        raise ModelUnavailable(f"{directory.name}: provenance is missing required model files")
    for name, expected in files.items():
        if Path(name).name != name or name in (".", ".."):
            raise ModelUnavailable(f"{directory.name}: invalid provenance file name")
        path = directory / name
        if not path.is_file() or path.stat().st_size != expected["bytes"]:
            raise ModelUnavailable(f"{directory.name}: {name} does not match its provenance")
        if verify and _sha256(path) != expected["sha256"]:
            raise ModelUnavailable(f"{directory.name}: {name} digest differs from provenance")
    return ModelRecord(
        provenance["name"], provenance["repository"], provenance["revision"], directory, weights
    )


class _Session:
    def __init__(self, record: ModelRecord, threads: int) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        # The analyzer has no egress anyway; do not let the runtime try to report usage.
        if disable := getattr(ort, "disable_telemetry_events", None):
            disable()
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.record = record
        self.session = ort.InferenceSession(
            str(record.path / record.weights), options, providers=["CPUExecutionProvider"]
        )
        self.inputs = [item.name for item in self.session.get_inputs()]
        self.tokenizer = Tokenizer.from_file(str(record.path / "tokenizer.json"))
        self.tokenizer.no_padding()
        config = json.loads((record.path / "config.json").read_text())
        self.pad_id = int(config.get("pad_token_id") or 0)
        self.labels = {int(k): v.casefold() for k, v in (config.get("id2label") or {}).items()}

    def _encode(self, first: Sequence[str], second: Sequence[str] | None, max_tokens: int):
        if second is None:
            self.tokenizer.enable_truncation(max_tokens)
            return self.tokenizer.encode_batch(list(first))
        pairs = list(zip(first, second, strict=True))
        # Trim the premise (or passage) only, so the claim is always read whole. A claim longer
        # than the budget on its own makes only_first fail; then both sides are cut.
        try:
            self.tokenizer.enable_truncation(max_tokens, strategy="only_first")
            return self.tokenizer.encode_batch(pairs)
        except Exception:
            self.tokenizer.enable_truncation(max_tokens, strategy="longest_first")
            return self.tokenizer.encode_batch(pairs)

    def _run(self, rows, batch: int) -> list[np.ndarray]:
        order = sorted(range(len(rows)), key=lambda i: len(rows[i].ids))
        outputs: list[np.ndarray | None] = [None] * len(rows)
        for begin in range(0, len(order), batch):
            chunk = order[begin : begin + batch]
            width = max(len(rows[i].ids) for i in chunk)
            ids = np.full((len(chunk), width), self.pad_id, dtype=np.int64)
            mask = np.zeros((len(chunk), width), dtype=np.int64)
            types = np.zeros((len(chunk), width), dtype=np.int64)
            for row, i in enumerate(chunk):
                n = len(rows[i].ids)
                ids[row, :n] = rows[i].ids
                mask[row, :n] = 1
                types[row, :n] = rows[i].type_ids
            feeds = {"input_ids": ids, "attention_mask": mask, "token_type_ids": types}
            result = self.session.run(None, {name: feeds[name] for name in self.inputs})[0]
            for row, i in enumerate(chunk):
                outputs[i] = result[row] if result.ndim == 2 else result[row, : mask[row].sum()]
        return outputs  # type: ignore[return-value]


class PairClassifier(_Session):
    """Cross-encoder over (premise, hypothesis) or (query, passage) pairs."""

    def logits(
        self,
        first: Sequence[str],
        second: Sequence[str],
        *,
        max_tokens: int = MAX_TOKENS,
        batch: int = 8,
    ) -> np.ndarray:
        if not first:
            return np.zeros((0, max(len(self.labels), 1)), dtype=np.float32)
        rows = self._encode(first, second, max_tokens)
        return np.stack(self._run(rows, batch)).astype(np.float32)

    def nli(self, premises: Sequence[str], hypotheses: Sequence[str]) -> np.ndarray:
        """Rows of (entailment, neutral, contradiction) probabilities."""
        logits = self.logits(premises, hypotheses)
        if not len(logits):
            return np.zeros((0, 3), dtype=np.float32)
        exp = np.exp(logits - logits.max(axis=1, keepdims=True))
        probs = exp / exp.sum(axis=1, keepdims=True)
        index = {}
        for i, label in self.labels.items():
            for name in ("entailment", "neutral", "contradiction"):
                if label.startswith(name[:7]):
                    index[name] = i
        if len(index) == 3:
            return probs[:, [index["entailment"], index["neutral"], index["contradiction"]]]
        if len(index) == 2 and "entailment" in index:  # two-way "entailment / not_entailment"
            other = next(i for i in range(probs.shape[1]) if i != index["entailment"])
            zeros = np.zeros(len(probs), dtype=np.float32)
            return np.stack([probs[:, index["entailment"]], probs[:, other], zeros], axis=1)
        raise ModelUnavailable(f"{self.record.name}: unknown label set {self.labels}")

    def relevance(self, queries: Sequence[str], passages: Sequence[str]) -> np.ndarray:
        logits = self.logits(queries, passages, max_tokens=256, batch=16)
        return logits[:, 0] if logits.ndim == 2 else logits


class Encoder(_Session):
    """Mean-pooled, L2-normalized sentence embeddings (E5 prefixes are the caller's)."""

    def embed(self, texts: Sequence[str], *, batch: int = 16) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        rows = self._encode(texts, None, 256)
        states = self._run(rows, batch)
        pooled = np.stack([state.mean(axis=0) for state in states]).astype(np.float32)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        return pooled / np.where(norms > 1e-12, norms, 1.0)


@dataclass(frozen=True, slots=True)
class SemanticModels:
    verifier: PairClassifier
    reranker: PairClassifier | None
    encoder: Encoder | None

    @property
    def records(self) -> tuple[ModelRecord, ...]:
        return tuple(
            m.record for m in (self.encoder, self.reranker, self.verifier) if m is not None
        )

    @property
    def version_tag(self) -> str:
        return "+".join(record.short for record in self.records)


def load_models(
    root: Path,
    *,
    verifier: str,
    reranker: str | None = "reranker-minilm-l6",
    encoder: str | None = "encoder-e5-small",
    verifier_precision: str = "fp32",
    retrieval_precision: str = "int8",
    threads: int = 4,
    verify_digests: bool = True,
) -> SemanticModels:
    """DeBERTa verifiers lose too much under dynamic INT8 (see the evaluation write-up), so the
    verifier defaults to fp32 while the retrieval models use INT8."""
    if not 1 <= threads <= 8:
        raise ValueError("choose between one and eight inference threads")

    def record(name: str, precision: str) -> ModelRecord:
        if precision not in ("int8", "fp32"):
            raise ValueError(f"precision must be int8 or fp32, got {precision!r}")
        weights = "model.int8.onnx" if precision == "int8" else "model.onnx"
        return _record(root / name, weights, verify_digests)

    return SemanticModels(
        verifier=PairClassifier(record(verifier, verifier_precision), threads),
        reranker=PairClassifier(record(reranker, retrieval_precision), threads)
        if reranker
        else None,
        encoder=Encoder(record(encoder, retrieval_precision), threads) if encoder else None,
    )
