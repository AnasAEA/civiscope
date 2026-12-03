"""Compare INT8 quantization variants with the fp32 export on real claim-evidence pairs.

    python evaluation/semantic_pipeline/quantize_check.py MODEL_DIR scifact-frozen.json
Writes model.int8.onnx with the best variant that keeps argmax agreement >= 0.97.
"""

import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from civiscope_api.claim_comparison.semantic.models import PairClassifier, _record  # noqa: E402

VARIANTS = {
    "matmul_s8_reduced": {
        "op_types_to_quantize": ["MatMul"],
        "reduce_range": True,
        "weight": "QInt8",
    },
    "matmul_u8": {"op_types_to_quantize": ["MatMul"], "reduce_range": False, "weight": "QUInt8"},
    "all_s8_reduced": {"op_types_to_quantize": None, "reduce_range": True, "weight": "QInt8"},
}


def main() -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    directory, pairs_file = Path(sys.argv[1]), Path(sys.argv[2])
    data = json.loads(pairs_file.read_text())
    rows = data["train"] + data["dev"]
    premises = [r["passage"] for r in rows]
    claims = [r["claim"] for r in rows]
    reference = _record(directory, "model.onnx", False)
    fp32 = PairClassifier(reference, 4)
    started = time.perf_counter()
    base = fp32.nli(premises, claims)
    fp32_ms = 1000 * (time.perf_counter() - started) / len(rows)
    report = {
        "model": directory.name,
        "pairs": len(rows),
        "fp32_ms_per_pair": round(fp32_ms, 2),
        "variants": {},
    }
    best = None
    provenance = json.loads((directory / "provenance.json").read_text())
    for name, options in VARIANTS.items():
        target = directory / f"model.{name}.onnx"
        quantize_dynamic(
            str(directory / "model.onnx"),
            str(target),
            weight_type=getattr(QuantType, options["weight"]),
            per_channel=True,
            reduce_range=options["reduce_range"],
            op_types_to_quantize=options["op_types_to_quantize"],
        )
        provenance["files"][target.name] = {"sha256": "", "bytes": target.stat().st_size}
        (directory / "provenance.json").write_text(json.dumps(provenance, indent=1))
        session = PairClassifier(_record(directory, target.name, False), 4)
        started = time.perf_counter()
        probs = session.nli(premises, claims)
        ms = 1000 * (time.perf_counter() - started) / len(rows)
        agreement = float((probs.argmax(1) == base.argmax(1)).mean())
        drift = float(abs(probs - base).max())
        report["variants"][name] = {
            "argmax_agreement": round(agreement, 4),
            "max_prob_drift": round(drift, 4),
            "ms_per_pair": round(ms, 2),
            "bytes": target.stat().st_size,
        }
        if agreement >= 0.97 and (best is None or ms < report["variants"][best]["ms_per_pair"]):
            best = name
    report["selected"] = best
    if best:
        shutil.copyfile(directory / f"model.{best}.onnx", directory / "model.int8.onnx")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
