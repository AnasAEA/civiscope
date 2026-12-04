"""Freeze and verify SHA-256 checksums for the untouched held-out evaluation corpus.

The public manifest committed to the repository contains ONLY cryptographic hashes and
aggregate distribution counts (domain, language direction, epistemic status, challenge tags).
It never contains held-out questions, expected answers, markers, or source URLs.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .schema import ALL_DIRECTIONS, ALL_DOMAINS, EvalCase


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_cases(cases_path: Path) -> list[EvalCase]:
    raw = json.loads(cases_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"expected a JSON list in {cases_path}")
    return [EvalCase.from_dict(item) for item in raw]


def build_heldout_manifest(heldout_dir: Path) -> dict[str, Any]:
    """Compute a leak-free frozen manifest for a private held-out directory."""
    cases_path = heldout_dir / "heldout_cases.json"
    captures_dir = heldout_dir / "heldout_captures"
    if not cases_path.is_file():
        raise FileNotFoundError(f"missing {cases_path}")
    if not captures_dir.is_dir():
        raise FileNotFoundError(f"missing {captures_dir}")

    cases = load_cases(cases_path)
    if not cases:
        raise ValueError("held-out corpus is empty")
    if any(case.split != "heldout" for case in cases):
        raise ValueError("all cases in heldout_cases.json must have split='heldout'")

    capture_hashes: dict[str, str] = {}
    for cap_path in sorted(captures_dir.iterdir()):
        if cap_path.is_file() and cap_path.name.endswith((".json", ".json.gz")):
            # Hash by opaque digest so capture filenames cannot leak topics.
            name_hash = hashlib.sha256(cap_path.name.encode()).hexdigest()[:16]
            capture_hashes[f"cap-{name_hash}"] = sha256_file(cap_path)

    # Also compute a single combined Merkle-like digest over all sorted capture hashes + cases file.
    cases_sha = sha256_file(cases_path)
    combined = hashlib.sha256()
    combined.update(f"cases:{cases_sha}\n".encode())
    for key, digest in sorted(capture_hashes.items()):
        combined.update(f"{key}:{digest}\n".encode())

    domain_counts = Counter(c.domain for c in cases)
    direction_counts = Counter(c.direction for c in cases)
    epistemic_counts = Counter(c.epistemic_status for c in cases)
    tag_counts = Counter(tag for c in cases for tag in c.challenge_tags)

    missing_domains = [d for d in ALL_DOMAINS if domain_counts[d] == 0]
    missing_dirs = [d for d in ALL_DIRECTIONS if direction_counts[d] == 0]
    if missing_domains:
        raise ValueError(f"held-out corpus missing domains: {missing_domains}")
    if missing_dirs:
        raise ValueError(f"held-out corpus missing directions: {missing_dirs}")

    return {
        "manifest_version": 1,
        "corpus_name": "citizen-usefulness-v1-heldout",
        "frozen_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_cases": len(cases),
        "rapid_slice_cases": sum(1 for c in cases if c.rapid_acceptance),
        "total_captures": len(capture_hashes),
        "cases_file_sha256": cases_sha,
        "bundle_sha256": combined.hexdigest(),
        "capture_digests": capture_hashes,
        "distribution": {
            "by_domain": dict(sorted(domain_counts.items())),
            "by_direction": dict(sorted(direction_counts.items())),
            "by_epistemic_status": dict(sorted(epistemic_counts.items())),
            "by_challenge_tag": dict(sorted(tag_counts.items())),
        },
    }


def verify_heldout_against_manifest(heldout_dir: Path, manifest_path: Path) -> list[str]:
    """Return a list of integrity errors (empty list means exact frozen match)."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    cases_path = heldout_dir / "heldout_cases.json"
    captures_dir = heldout_dir / "heldout_captures"

    if not cases_path.is_file():
        return [f"missing {cases_path}"]
    actual_cases_sha = sha256_file(cases_path)
    if actual_cases_sha != manifest["cases_file_sha256"]:
        errors.append(
            "cases_file_sha256 mismatch: "
            f"expected {manifest['cases_file_sha256']}, got {actual_cases_sha}"
        )

    expected_caps = manifest["capture_digests"]
    actual_caps: dict[str, str] = {}
    if captures_dir.is_dir():
        for cap_path in sorted(captures_dir.iterdir()):
            if cap_path.is_file() and (
                cap_path.name.endswith(".json") or cap_path.name.endswith(".json.gz")
            ):
                name_hash = hashlib.sha256(cap_path.name.encode("utf-8")).hexdigest()[:16]
                actual_caps[f"cap-{name_hash}"] = sha256_file(cap_path)

    if set(actual_caps.keys()) != set(expected_caps.keys()):
        errors.append(
            f"capture set mismatch: expected {len(expected_caps)} captures, got {len(actual_caps)}"
        )
    for key, expected_sha in expected_caps.items():
        got = actual_caps.get(key)
        if got != expected_sha:
            errors.append(f"capture {key} sha256 mismatch: expected {expected_sha}, got {got}")

    return errors
