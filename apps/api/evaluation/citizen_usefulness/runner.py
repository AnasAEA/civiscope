"""Reproducible CLI runner for the Civiscope citizen-usefulness evaluation suite.

Supports running against any Civiscope API tree (origin/main or candidate branches like
G2, G3, R1, R2) without modifying implementation code.

Examples:
  # Run rapid acceptance suite on the current worktree's analyzer
  uv run --frozen python -m evaluation.citizen_usefulness.runner --suite rapid

  # Run full dev corpus against an external candidate tree (e.g. a frozen git worktree)
  uv run --frozen --extra semantic python -m evaluation.citizen_usefulness.runner \
      --suite dev --target-api /path/to/candidate/apps/api --out results-dev.json

  # Run private held-out suite (K2 / V1 only) with mandatory SHA-256 verification
  uv run --frozen --extra semantic python -m evaluation.citizen_usefulness.runner \
      --suite heldout --heldout-dir /path/to/heldout --target-api /path/to/candidate/apps/api \
      --aggregate-only --out results-heldout-aggregate.json
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

from .freeze import load_cases, verify_heldout_against_manifest
from .schema import EvalCase
from .scoring import score_case, summarize_results

HERE = Path(__file__).resolve().parent
DEV_CASES_PATH = HERE / "dev_cases.json"
DEV_CAPTURES_DIR = HERE / "dev_captures"
HELDOUT_MANIFEST_PATH = HERE / "heldout_manifest.json"


def load_capture(captures_dir: Path, capture_id: str) -> dict[str, Any]:
    gz_path = captures_dir / f"{capture_id}.json.gz"
    if gz_path.is_file():
        with gzip.open(gz_path, "rb") as handle:
            return json.loads(handle.read())
    plain_path = captures_dir / f"{capture_id}.json"
    if plain_path.is_file():
        return json.loads(plain_path.read_bytes())
    raise FileNotFoundError(f"capture {capture_id} not found in {captures_dir}")


def _question_ref_for(case_id: str) -> str:
    return hashlib.sha256(f"civiscope-eval-v1:{case_id}".encode()).hexdigest()[:32]


def _serialize_bundle(obj: Any) -> dict[str, Any]:
    return json.loads(
        json.dumps(
            obj,
            ensure_ascii=False,
            default=lambda item: (
                item.model_dump(mode="json") if hasattr(item, "model_dump") else str(item)
            ),
        )
    )


def _load_target_analyzer(target_api: Path):
    """Import analyze() from a target apps/api tree (either local or another worktree)."""
    eval_dir = str((target_api / "evaluation").resolve())
    src_dir = str((target_api / "src").resolve())
    # Prepend target paths so an external candidate tree takes precedence over the harness tree.
    for path in (eval_dir, src_dir):
        if path in sys.path:
            sys.path.remove(path)
        sys.path.insert(0, path)

    import public_web_demo  # type: ignore[import-not-found]

    return public_web_demo.analyze


def _invoke_analyze(
    analyze_fn, capture: dict[str, Any], case: EvalCase, question_ref: str
) -> dict[str, Any]:
    """Call analyze() supporting both question-aware branches and baseline origin/main."""
    # Check whether analyze() accepts {"capture": ..., "question_context": ...}.
    # Candidate branches unwrap payload["capture"] when question_context is provided;
    # origin/main passes payload straight to validate_capture() which rejects the wrapper.
    capture_copy = json.loads(json.dumps(capture))
    capture_copy["request"]["investigation_id"] = f"eval-{case.case_id}"[:64]

    wrapped = {
        "capture": capture_copy,
        "question_context": {"question": case.question, "question_ref": question_ref},
    }
    try:
        raw = analyze_fn(wrapped, [])
        return _serialize_bundle(raw)
    except ValueError as err:
        msg = str(err)
        if "format-1 acquisition" in msg or "question_context" in msg or "Extra inputs" in msg:
            # Baseline branch without question_context support: run bare capture.
            raw = analyze_fn(capture_copy, [])
            return _serialize_bundle(raw)
        raise


def _model_provenance() -> dict[str, Any]:
    """Read semantic model fingerprints from SEMANTIC_MODEL_DIR without leaking local paths."""
    profile = os.environ.get("CLAIM_COMPARISON_PROFILE", "deterministic")
    model_dir = os.environ.get("SEMANTIC_MODEL_DIR")
    info: dict[str, Any] = {"claim_comparison_profile": profile, "bundle_fingerprint": None}
    if not model_dir:
        return info
    bundle_path = None
    for candidate in ("model-bundle.json", "exports.json"):
        path = Path(model_dir) / candidate
        if path.is_file():
            bundle_path = path
            break
    if bundle_path is None:
        return info
    raw = bundle_path.read_bytes()
    info["bundle_manifest_sha256"] = hashlib.sha256(raw).hexdigest()
    parsed = json.loads(raw)
    if isinstance(parsed, dict):
        info["bundle_fingerprint"] = parsed.get("fingerprint") or parsed.get("bundle_fingerprint")
        models = parsed.get("models")
    elif isinstance(parsed, list):
        models = parsed
    else:
        models = None
    if isinstance(models, list):
        extracted = []
        for item in models:
            if not isinstance(item, dict):
                continue
            files = item.get("files") or {}
            weights = item.get("weights")
            if not weights:
                weights = next((k for k in files if k.endswith(".onnx")), None)
            extracted.append(
                {
                    "name": item.get("name"),
                    "repository": item.get("repository"),
                    "revision": item.get("revision"),
                    "weights": weights,
                    "weights_sha256": (files.get(weights) or {}).get("sha256") if weights else None,
                }
            )
        info["models"] = extracted
    return info


def _git_rev(target_api: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(target_api), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except Exception:
        return "unknown"


def verify_corpus_ground_truth(cases: list[EvalCase], captures_dir: Path) -> list[str]:
    """Verify every case's capture exists and every verified_quote_excerpt appears verbatim."""
    errors: list[str] = []
    seen_ids: set[str] = set()
    for case in cases:
        if case.case_id in seen_ids:
            errors.append(f"duplicate case_id: {case.case_id}")
        seen_ids.add(case.case_id)
        if len(case.question) > 280:
            errors.append(f"{case.case_id}: question exceeds 280 chars ({len(case.question)})")
        try:
            capture = load_capture(captures_dir, case.capture_id)
        except FileNotFoundError as exc:
            errors.append(f"{case.case_id}: {exc}")
            continue
        arts = capture.get("artifacts") or []
        by_url = {a.get("source_url"): a.get("text", "") for a in arts}
        all_text = "\n".join(by_url.values())
        for url in case.evidence_spec.target_artifact_urls:
            if url not in by_url:
                errors.append(f"{case.case_id}: target_artifact_url not in capture: {url}")
        if case.evidence_spec.requires_beyond_seed:
            seed_url = (capture.get("request") or {}).get("seed_url")
            non_seed_targets = [
                u for u in case.evidence_spec.target_artifact_urls if u != seed_url and u in by_url
            ]
            if not non_seed_targets:
                errors.append(
                    f"{case.case_id}: requires_beyond_seed=True but no non-seed target in capture"
                )
        for excerpt in case.evidence_spec.verified_quote_excerpts:
            if excerpt not in all_text:
                errors.append(
                    f"{case.case_id}: verified quote excerpt not found verbatim: {excerpt!r}"
                )
    return errors


def run_suite(
    *,
    suite: str,
    target_api: Path,
    heldout_dir: Path | None = None,
    case_filter: set[str] | None = None,
    aggregate_only: bool = False,
) -> dict[str, Any]:
    if suite in {"dev", "rapid"}:
        cases = load_cases(DEV_CASES_PATH)
        captures_dir = DEV_CAPTURES_DIR
        if suite == "rapid":
            cases = [c for c in cases if c.rapid_acceptance]
    elif suite in {"heldout", "heldout_rapid"}:
        if heldout_dir is None:
            raise ValueError("--heldout-dir is required for held-out suites")
        manifest_errors = verify_heldout_against_manifest(heldout_dir, HELDOUT_MANIFEST_PATH)
        if manifest_errors:
            raise RuntimeError("Held-out integrity check FAILED: " + "; ".join(manifest_errors))
        cases = load_cases(heldout_dir / "heldout_cases.json")
        captures_dir = heldout_dir / "heldout_captures"
        if suite == "heldout_rapid":
            cases = [c for c in cases if c.rapid_acceptance]
    else:
        raise ValueError(f"unknown suite: {suite}")

    if case_filter:
        cases = [c for c in cases if c.case_id in case_filter]

    gt_errors = verify_corpus_ground_truth(cases, captures_dir)
    if gt_errors:
        raise RuntimeError("Corpus ground-truth check failed: " + "; ".join(gt_errors[:5]))

    analyze_fn = _load_target_analyzer(target_api)
    sig = str(inspect.signature(analyze_fn))
    results = []
    for case in cases:
        capture = load_capture(captures_dir, case.capture_id)
        qref = _question_ref_for(case.case_id)
        started = perf_counter()
        bundle = _invoke_analyze(analyze_fn, capture, case, qref)
        elapsed = perf_counter() - started
        res = score_case(case, capture, bundle, submitted_question_ref=qref, seconds=elapsed)
        results.append(res)
        if not aggregate_only:
            print(
                f"{res.layer3_fidelity.verdict:26s} "
                f"status={res.layer3_fidelity.status:12s} "
                f"L1={res.layer1_acquisition.score:.2f} "
                f"L2={res.layer2_retrieval.score:.2f} "
                f"L3={res.layer3_fidelity.score:.2f} "
                f"L4={res.layer4_usefulness.score:.2f} "
                f"L5={res.layer5_contributions.score:.2f} "
                f"L6={res.layer6_integrity.score:.2f} "
                f"({res.seconds:5.2f}s) {res.case_id}"
            )

    summary = summarize_results(results)
    report: dict[str, Any] = {
        "suite": suite,
        "capture_mode": "fixed_replay",
        "target_commit": _git_rev(target_api),
        "analyzer_signature": sig,
        "model_provenance": _model_provenance(),
        "summary": summary,
    }
    if not aggregate_only:
        report["cases"] = [r.to_dict() for r in results]
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite",
        choices=("rapid", "dev", "heldout_rapid", "heldout"),
        default="rapid",
    )
    parser.add_argument(
        "--target-api",
        type=Path,
        default=HERE.parent.parent,
        help="Path to target apps/api directory to evaluate (defaults to current tree)",
    )
    parser.add_argument(
        "--heldout-dir",
        type=Path,
        default=None,
        help="Private held-out directory (required for heldout / heldout_rapid)",
    )
    parser.add_argument(
        "--case",
        action="append",
        dest="cases",
        help="Optional case_id(s) to run",
    )
    parser.add_argument(
        "--aggregate-only",
        action="store_true",
        help="Emit only aggregate metrics (never leak per-case held-out details)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional JSON output file path",
    )
    args = parser.parse_args()

    # Use --aggregate-only whenever sharing held-out results.
    report = run_suite(
        suite=args.suite,
        target_api=args.target_api.resolve(),
        heldout_dir=args.heldout_dir.resolve() if args.heldout_dir else None,
        case_filter=set(args.cases) if args.cases else None,
        aggregate_only=args.aggregate_only,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
        print(f"Wrote report to {args.out}")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
