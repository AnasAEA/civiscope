import hashlib
import json
import sys
from pathlib import Path

import pytest

from civiscope_api.claim_comparison.semantic import models
from civiscope_api.claim_comparison.semantic.models import ModelUnavailable, _record

LABELS = {"0": "entailment", "1": "neutral", "2": "contradiction"}


def _model(directory: Path, *, labels=LABELS, parity=None, int8=True) -> Path:
    directory.mkdir()
    contents = {
        "model.onnx": b"fp32 weights",
        "config.json": json.dumps({"id2label": labels} if labels else {}).encode(),
        "tokenizer.json": b'{"model": "tokens"}',
    }
    if int8:
        contents["model.int8.onnx"] = b"int8"
    files = {}
    for name, data in contents.items():
        (directory / name).write_bytes(data)
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    provenance = {
        "name": directory.name,
        "repository": "test/model",
        "revision": "a" * 40,
        "labels": LABELS,
        "kind": "classifier",
        "parity": parity or {"fp32": {"max_abs_diff": 1e-5, "argmax_agreement": 1.0}},
        "files": files,
    }
    (directory / "provenance.json").write_text(json.dumps(provenance))
    return directory


def test_a_matching_model_records_every_file_it_uses(tmp_path):
    record = _record(_model(tmp_path / "verifier"), "model.onnx", verify=True)
    assert [name for name, _, _ in record.files] == ["config.json", "model.onnx", "tokenizer.json"]


def test_the_other_precision_may_be_left_out(tmp_path):
    directory = _model(tmp_path / "verifier")
    (directory / "model.int8.onnx").unlink()
    assert _record(directory, "model.onnx", verify=False).weights == "model.onnx"


def test_an_edited_config_is_refused_even_without_digest_checks(tmp_path):
    directory = _model(tmp_path / "verifier")
    swapped = {"0": "contradiction", "1": "neutral", "2": "entailment"}
    (directory / "config.json").write_text(json.dumps({"id2label": swapped}).ljust(70))
    with pytest.raises(ModelUnavailable, match="config.json"):
        _record(directory, "model.onnx", verify=False)


def test_labels_that_differ_from_provenance_are_refused(tmp_path):
    swapped = {"0": "contradiction", "1": "neutral", "2": "entailment"}
    directory = _model(tmp_path / "verifier", labels=swapped)
    with pytest.raises(ModelUnavailable, match="labels differ"):
        _record(directory, "model.onnx", verify=False)


def test_an_encoder_needs_no_labels(tmp_path):
    directory = _model(tmp_path / "encoder", labels=None)
    provenance = json.loads((directory / "provenance.json").read_text())
    provenance["kind"] = "encoder"
    (directory / "provenance.json").write_text(json.dumps(provenance))
    assert _record(directory, "model.onnx", verify=True).name == "encoder"


def test_a_missing_tokenizer_is_refused(tmp_path):
    directory = _model(tmp_path / "verifier")
    (directory / "tokenizer.json").unlink()
    with pytest.raises(ModelUnavailable, match="tokenizer.json is missing"):
        _record(directory, "model.onnx", verify=False)


def test_weights_with_the_right_size_but_other_bytes_fail_the_digest_check(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "ALWAYS_HASHED", 0)  # these test weights are tiny
    directory = _model(tmp_path / "verifier")
    (directory / "model.onnx").write_bytes(b"FP32 weights")
    _record(directory, "model.onnx", verify=False)  # size only, as at every request
    with pytest.raises(ModelUnavailable, match="digest"):
        _record(directory, "model.onnx", verify=True)


def test_a_failed_recorded_parity_is_refused(tmp_path):
    parity = {"fp32": {"max_abs_diff": 0.02, "argmax_agreement": 0.98}}
    directory = _model(tmp_path / "verifier", parity=parity)
    with pytest.raises(ModelUnavailable, match="parity"):
        _record(directory, "model.onnx", verify=False)


@pytest.fixture
def export_onnx(monkeypatch):
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[1] / "evaluation" / "semantic_pipeline")
    )
    import export_onnx

    yield export_onnx
    sys.modules.pop("export_onnx", None)


@pytest.mark.parametrize(
    "fp32",
    [
        {"max_abs_diff": 2e-3, "argmax_agreement": 1.0},
        {"max_abs_diff": 1e-5, "argmax_agreement": 0.97},
        {},
    ],
)
def test_export_fails_on_a_parity_miss(export_onnx, fp32):
    with pytest.raises(export_onnx.ParityError):
        export_onnx.require_parity("verifier", {"fp32": fp32})


def test_export_accepts_matching_fp32_whatever_int8_does(export_onnx):
    export_onnx.require_parity(
        "encoder",
        {"fp32": {"max_abs_diff": 4e-6}, "int8": {"max_abs_diff": 0.2}},
    )
