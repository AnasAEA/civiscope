"""BGE-v2-m3 cross-encoder relevance on CPU, at Salah's pinned revision (#47, PR #107).

The score says how relevant a passage is to a claim. It is not a stance and not a probability
that the claim is true: a denial of the claim is highly relevant to it.
"""

import platform
from collections.abc import Callable, Sequence
from typing import Literal

import numpy as np

BGE_RERANKER_ID = "BAAI/bge-reranker-v2-m3"
BGE_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
BGE_RERANKER_LICENSE = "Apache-2.0"

Quantization = Literal["fp32", "int8"]
PairScorer = Callable[[Sequence[tuple[str, str]]], np.ndarray]


def load_bge_reranker(
    *,
    quantization: Quantization = "fp32",
    threads: int | None = None,
    batch_size: int = 16,
    max_length: int = 512,
    local_files_only: bool = True,
) -> PairScorer:
    """(query, passage) pairs -> sigmoid relevance in [0, 1].

    ``int8`` applies PyTorch dynamic quantization to the Linear layers (weights int8, activations
    quantized on the fly). The embedding matrix stays fp32, so memory drops less than 4x.
    """
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    if threads is not None:
        torch.set_num_threads(threads)
    tokenizer = AutoTokenizer.from_pretrained(
        BGE_RERANKER_ID, revision=BGE_RERANKER_REVISION, local_files_only=local_files_only
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        BGE_RERANKER_ID,
        revision=BGE_RERANKER_REVISION,
        local_files_only=local_files_only,
        use_safetensors=True,
        torch_dtype=torch.float32,
    ).eval()
    if quantization == "int8":
        # qnnpack is the only int8 engine on Apple and ARM CPUs; x86 servers use x86 (fbgemm).
        engines = torch.backends.quantized.supported_engines
        arm = platform.machine().lower() in ("arm64", "aarch64")
        torch.backends.quantized.engine = "qnnpack" if arm or "x86" not in engines else "x86"
        model = torch.ao.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
    elif quantization != "fp32":
        raise ValueError(f"unknown quantization {quantization!r}; expected 'fp32' or 'int8'")

    def score(pairs: Sequence[tuple[str, str]]) -> np.ndarray:
        out = np.zeros(len(pairs), dtype=np.float32)
        order = sorted(range(len(pairs)), key=lambda i: len(pairs[i][0]) + len(pairs[i][1]))
        with torch.inference_mode():
            for b in range(0, len(order), batch_size):
                idx = order[b : b + batch_size]
                enc = tokenizer(
                    [[pairs[i][0], pairs[i][1]] for i in idx],
                    padding=True,
                    truncation=True,
                    max_length=max_length,
                    return_tensors="pt",
                )
                logits = model(**enc).logits.view(-1).float()
                out[idx] = torch.sigmoid(logits).numpy()
        return out

    return score
