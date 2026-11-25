"""Scalable, Colab-ready cross-encoder reranker interface and numerical parity checks."""

from __future__ import annotations

import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

BGE_RERANKER_MODEL_ID = "BAAI/bge-reranker-v2-m3"
BGE_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
BGE_RERANKER_LICENSE = "Apache-2.0"

_PARITY_SAMPLE_PAIRS: tuple[tuple[str, str], ...] = (
    ("Urgence boue bleue toxique rivière", "Déversement de boue bleue contenant du plomb."),
    (
        "Urgence boue bleue",
        "The company officially denies any toxic discharge into the river over 48 hours.",
    ),
    (
        "AlpesToken exit scam 45M",
        "AlpesToken collapses in massive 45 million euro exit scam in the French Alps.",
    ),
    (
        "AlpesToken exit scam",
        "Tournoi municipal de basketball dimanche après-midi au gymnase central.",
    ),
)


class PairReranker(Protocol):
    """Uniform protocol implemented by open-weights GPU rerankers and Cloud API adapters."""

    model_id: str
    revision: str
    license_name: str

    def score_pairs(self, text_pairs: Sequence[tuple[str, str]]) -> list[float]: ...

    def telemetry(self) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class HardwareProfile:
    """Detected accelerator environment and optimal inference precision (Colab GPU or CPU)."""

    runtime: str
    device: str
    gpu_name: str
    total_vram_mib: int
    compute_capability: str
    dtype_name: str
    attn_implementation: str


def detect_hardware_profile(*, preferred_device: str | None = None) -> HardwareProfile:
    """Inspect PyTorch runtime and pick the best supported precision (bf16 -> fp16 -> fp32)."""
    import torch

    in_colab = ("google.colab" in sys.modules) or Path("/content").exists()
    use_cuda = torch.cuda.is_available() if preferred_device is None else preferred_device == "cuda"
    if use_cuda and torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        bf16_ok = bool(torch.cuda.is_bf16_supported())
        dtype_name = "bfloat16" if bf16_ok else "float16"
        return HardwareProfile(
            runtime="google_colab" if in_colab else "local_cuda",
            device="cuda",
            gpu_name=torch.cuda.get_device_name(0),
            total_vram_mib=int(round(props.total_memory / (1024 * 1024))),
            compute_capability=f"sm_{props.major}{props.minor}",
            dtype_name=dtype_name,
            attn_implementation="sdpa",
        )
    return HardwareProfile(
        runtime="google_colab_cpu" if in_colab else "cpu",
        device="cpu",
        gpu_name="cpu",
        total_vram_mib=0,
        compute_capability="none",
        dtype_name="float32",
        attn_implementation="sdpa",
    )


def _resolve_torch_dtype(dtype_name: str) -> Any:
    import torch

    return getattr(torch, dtype_name)


class SequenceClassificationReranker:
    """Cross-encoder reranker backed by Hugging Face ``AutoModelForSequenceClassification``."""

    def __init__(
        self,
        *,
        model_id: str = BGE_RERANKER_MODEL_ID,
        revision: str = BGE_RERANKER_REVISION,
        license_name: str = BGE_RERANKER_LICENSE,
        local_files_only: bool = True,
        batch_size: int = 16,
        max_length: int = 512,
        preferred_device: str | None = None,
        verify_parity: bool = True,
    ) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.model_id = model_id
        self.revision = revision
        self.license_name = license_name
        self.batch_size = batch_size
        self.max_length = max_length
        self.hardware = detect_hardware_profile(preferred_device=preferred_device)
        dtype = _resolve_torch_dtype(self.hardware.dtype_name)

        t0 = time.perf_counter()
        self._tokenizer = AutoTokenizer.from_pretrained(
            model_id,
            revision=revision,
            local_files_only=local_files_only,
            trust_remote_code=False,
        )
        self._model = AutoModelForSequenceClassification.from_pretrained(
            model_id,
            revision=revision,
            local_files_only=local_files_only,
            trust_remote_code=False,
            use_safetensors=True,
            dtype=dtype,
            attn_implementation=self.hardware.attn_implementation,
        ).to(self.hardware.device)
        self._model.eval()
        self._cold_load_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._parity = self.verify_batch_parity() if verify_parity else None
        self._peak_vram_mib = (
            round(torch.cuda.max_memory_allocated(0) / (1024 * 1024), 2)
            if self.hardware.device == "cuda"
            else 0.0
        )

    def _raw_logits(self, pairs: Sequence[tuple[str, str]]) -> np.ndarray:
        encoded = self._tokenizer(
            [[q, d] for q, d in pairs],
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        ).to(self.hardware.device)
        return self._model(**encoded).logits.view(-1).float().cpu().numpy()

    def verify_batch_parity(
        self, sample_pairs: Sequence[tuple[str, str]] = _PARITY_SAMPLE_PAIRS
    ) -> dict[str, Any]:
        """Verify batch-vs-single parity in FP32 (< 1e-4) and zero non-tie rank inversions."""
        import torch

        orig_dtype = next(self._model.parameters()).dtype
        with torch.inference_mode():
            lowp_batch = self._raw_logits(sample_pairs)
            lowp_single = np.asarray(
                [float(self._raw_logits([pair])[0]) for pair in sample_pairs], dtype=np.float64
            )
            self._model.to(torch.float32)
            fp32_batch = self._raw_logits(sample_pairs)
            fp32_single = np.asarray(
                [float(self._raw_logits([pair])[0]) for pair in sample_pairs], dtype=np.float64
            )
            self._model.to(orig_dtype)

        fp32_max_diff = float(np.max(np.abs(fp32_batch - fp32_single)))
        if fp32_max_diff >= 1e-4:
            raise AssertionError(f"FP32 batch-vs-single logit diff too large: {fp32_max_diff}")

        inversions = sum(
            1
            for i in range(len(sample_pairs))
            for j in range(i + 1, len(sample_pairs))
            if abs(fp32_single[i] - fp32_single[j]) > 0.016
            and (lowp_batch[i] > lowp_batch[j]) != (lowp_single[i] > lowp_single[j])
        )
        if inversions > 0:
            raise AssertionError(
                f"{self.hardware.dtype_name} batch-vs-single rank inversion detected: {inversions}"
            )

        return {
            "fp32_max_abs_logit_diff": round(fp32_max_diff, 8),
            f"{self.hardware.dtype_name}_max_abs_logit_diff": round(
                float(np.max(np.abs(lowp_batch - lowp_single))), 6
            ),
            "non_tie_rank_inversions": inversions,
        }

    def score_pairs(self, text_pairs: Sequence[tuple[str, str]]) -> list[float]:
        """Score ordered ``(query, document)`` passage pairs as sigmoid probabilities."""
        if not text_pairs:
            return []
        import torch

        scores: list[float] = []
        with torch.inference_mode():
            for start in range(0, len(text_pairs), self.batch_size):
                batch = [[q, d] for q, d in text_pairs[start : start + self.batch_size]]
                encoded = self._tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                ).to(self.hardware.device)
                logits = self._model(**encoded).logits.view(-1).float()
                probs = torch.sigmoid(logits).cpu().tolist()
                scores.extend(float(p) for p in probs)
        return scores

    def telemetry(self) -> dict[str, Any]:
        """Return pinned revision, accelerator profile, memory usage, and parity check telemetry."""
        return {
            "model_id": self.model_id,
            "revision": self.revision,
            "license": self.license_name,
            **asdict(self.hardware),
            "cold_load_ms": self._cold_load_ms,
            "peak_vram_mib": self._peak_vram_mib,
            "parity_check": self._parity,
        }
