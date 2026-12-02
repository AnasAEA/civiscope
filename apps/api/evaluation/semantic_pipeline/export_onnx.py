"""Export pinned Hugging Face checkpoints to ONNX and dynamic INT8 for the offline analyzer.

Run on a machine with network access and the benchmark stack (torch, transformers, onnx,
onnxruntime). The analyzer itself only needs onnxruntime, tokenizers and numpy.

    python evaluation/semantic_pipeline/export_onnx.py OUT_DIR [NAME ...]

An export that does not match PyTorch (fp32 logits within 1e-3 and the same argmax on every
check pair) is deleted and the command exits with status 1, so a build cannot ship it.
"""

import hashlib
import inspect
import json
import shutil
import sys
import time
from pathlib import Path

MAX_PARITY_DIFF = 1e-3


class ParityError(RuntimeError):
    """The exported graph does not compute what the PyTorch model computes."""


def require_parity(name: str, parity: dict) -> None:
    """fp32 must match PyTorch: logits within MAX_PARITY_DIFF and, for a classifier, the same
    label on every check pair. INT8 is recorded but not required to match (it is a different
    model on purpose)."""
    fp32 = parity.get("fp32") or {}
    if (
        fp32.get("max_abs_diff", float("inf")) > MAX_PARITY_DIFF
        or fp32.get("argmax_agreement", 1.0) < 1.0
    ):
        raise ParityError(f"{name}: fp32 parity failed {fp32}")


CHECKPOINTS = {
    # name: (repository, pinned commit, kind)
    "verifier-deberta-base-fever": (
        "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli",
        "6f5cf0a2b59cabb106aca4c287eed12e357e90eb",
        "classifier",
    ),
    "verifier-deberta-small-long": (
        "tasksource/deberta-small-long-nli",
        "9a77395d4d3751be9e2a69c4ae318491d9b3fffb",
        "classifier",
    ),
    "verifier-deberta-large-wanli": (
        "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli",
        "b3546ea6b0346eb6f8d5d68b13c7dc6d0376b3d7",
        "classifier",
    ),
    "reranker-minilm-l6": (
        "cross-encoder/ms-marco-MiniLM-L6-v2",
        "233902d25c440f23af6f7d6e94d2946bac0bee0a",
        "classifier",
    ),
    "encoder-e5-small": (
        "intfloat/multilingual-e5-small",
        "614241f622f53c4eeff9890bdc4f31cfecc418b3",
        "encoder",
    ),
}
PARITY_PAIRS = [
    ("Prices rose 0.4% in October.", "Consumer prices increased 0.4% in October."),
    ("The bridge opened in 1932 and carries six lanes.", "The bridge opened in 1950."),
    ("The agency reported 451,499 cholera cases.", "Measles spread in Pennsylvania."),
    ("Shelter costs rose 0.3% and made up a third of the increase.", "Housing costs rose."),
] * 4


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def export(name: str, out: Path) -> dict:
    import numpy as np
    import onnxruntime as ort
    import torch
    from huggingface_hub import snapshot_download
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

    repo, revision, kind = CHECKPOINTS[name]
    local = snapshot_download(
        repo,
        revision=revision,
        allow_patterns=["*.json", "*.txt", "*.model", "model.safetensors", "pytorch_model.bin"],
    )
    tokenizer = AutoTokenizer.from_pretrained(local)
    loader = AutoModelForSequenceClassification if kind == "classifier" else AutoModel
    model = loader.from_pretrained(local, dtype=torch.float32).eval()
    target = out / name
    target.mkdir(parents=True, exist_ok=True)
    tokenizer.save_pretrained(target)
    model.config.save_pretrained(target)
    sample = tokenizer(
        [p for p, _ in PARITY_PAIRS] if kind == "classifier" else [h for _, h in PARITY_PAIRS],
        [h for _, h in PARITY_PAIRS] if kind == "classifier" else None,
        padding=True,
        truncation=True,
        max_length=512,
        return_tensors="pt",
    )
    forward = inspect.signature(model.forward).parameters
    names = [
        n for n in ("input_ids", "attention_mask", "token_type_ids") if n in sample and n in forward
    ]
    if (
        model.config.model_type.startswith("deberta")
        and getattr(model.config, "type_vocab_size", 0) == 0
    ):
        names = [n for n in names if n != "token_type_ids"]
    inputs = tuple(sample[n] for n in names)
    output_name = "logits" if kind == "classifier" else "last_hidden_state"

    class Wrapper(torch.nn.Module):
        def __init__(self, inner):
            super().__init__()
            self.inner = inner

        def forward(self, *args):
            result = self.inner(**dict(zip(names, args, strict=True)))
            return result.logits if kind == "classifier" else result.last_hidden_state

    fp32 = target / "model.onnx"
    started = time.perf_counter()
    # Check on a batch whose lengths differ from the traced sample, so a sequence length that
    # was folded into the graph shows up as a parity failure.
    check = tokenizer(
        [p * 3 for p, _ in PARITY_PAIRS[:5]]
        if kind == "classifier"
        else [h * 3 for _, h in PARITY_PAIRS[:5]],
        [h for _, h in PARITY_PAIRS[:5]] if kind == "classifier" else None,
        padding=True,
        truncation=True,
        max_length=512,
        return_tensors="pt",
    )
    with torch.inference_mode():
        reference = Wrapper(model)(*(check[n] for n in names)).numpy()
    feeds = {n: check[n].numpy() for n in names}
    exporter = None
    for dynamo in (False, True):
        torch.onnx.export(
            Wrapper(model),
            inputs,
            str(fp32),
            input_names=names,
            output_names=[output_name],
            dynamic_axes={
                **{n: {0: "batch", 1: "sequence"} for n in names},
                output_name: {0: "batch", 1: "sequence"} if kind == "encoder" else {0: "batch"},
            },
            opset_version=17 if not dynamo else 18,
            dynamo=dynamo,
            **({"external_data": False} if dynamo else {}),
        )
        got = ort.InferenceSession(str(fp32), providers=["CPUExecutionProvider"]).run(None, feeds)[
            0
        ]
        if float(np.abs(got - reference).max()) <= MAX_PARITY_DIFF:
            exporter = "dynamo" if dynamo else "torchscript"
            break
    if exporter is None:
        raise ParityError(f"{name}: neither exporter matches PyTorch within {MAX_PARITY_DIFF}")
    int8 = target / "model.int8.onnx"
    # Dynamic INT8 changed 15% of DeBERTa verifier decisions on SciFact pairs (quantize_check.py),
    # so verifiers ship in fp32 and only the retrieval models are quantized.
    quantized = not name.startswith("verifier-")
    if quantized:
        quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8, per_channel=True)
    export_seconds = time.perf_counter() - started
    parity = {}
    for label, path in (("fp32", fp32), ("int8", int8)) if quantized else (("fp32", fp32),):
        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        got = session.run(None, feeds)[0]
        entry = {"max_abs_diff": float(np.abs(got - reference).max())}
        if kind == "classifier":
            entry["argmax_agreement"] = float((got.argmax(-1) == reference.argmax(-1)).mean())
        parity[label] = entry
    require_parity(name, parity)
    record = {
        "name": name,
        "repository": repo,
        "revision": revision,
        "kind": kind,
        "inputs": names,
        "labels": getattr(model.config, "id2label", None),
        "parameters": sum(p.numel() for p in model.parameters()),
        "files": {
            path.name: {"sha256": digest(path), "bytes": path.stat().st_size}
            for path in sorted(target.iterdir())
            if path.is_file()
        },
        "export": {
            "torch": torch.__version__,
            "onnxruntime": ort.__version__,
            "exporter": exporter,
            "quantization": "dynamic QInt8 weights, per-channel" if quantized else "none",
            "seconds": round(export_seconds, 2),
        },
        "parity": parity,
    }
    (target / "provenance.json").write_text(json.dumps(record, indent=1))
    return record


def main() -> None:
    out = Path(sys.argv[1])
    names = sys.argv[2:] or list(CHECKPOINTS)
    records = []
    failed = []
    for name in names:
        try:
            records.append(export(name, out))
            print(json.dumps({"exported": name, "parity": records[-1]["parity"]}), flush=True)
        except Exception as error:  # report every failure, then fail the run
            failed.append(name)
            shutil.rmtree(out / name, ignore_errors=True)
            print(json.dumps({"failed": name, "error": repr(error)[:500]}), flush=True)
    (out / "exports.json").write_text(json.dumps(records, indent=1))
    if failed:
        sys.exit(f"export failed for {', '.join(failed)}")


if __name__ == "__main__":
    main()
