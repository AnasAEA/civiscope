"""Production-path CPU-only validation for conservative_dom structural retrieval.

Exercises the real Civiscope pipeline end-to-end without mutating ArtifactVersion.passages:
  extract_html() -> ArtifactPassageStructure -> InvestigationRunResult
  -> AnalysisProcess (JSON IPC) -> SeedAnchoredBM25 / NeuralRetrieval(mode="e5", device="cpu")

Holdout boundary: ville_a is never read, loaded, or executed.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import math
import os
import platform
import random
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from civiscope_api.acquisition.extract import EXTRACTION_METHOD, extract_html
from civiscope_api.checkpoint_store import LEASE_SECONDS, LIVE_LEASE_SECONDS
from civiscope_api.contracts import (
    PASSAGE_STRUCTURE_META_VERSION,
    AcquisitionRequest,
    ArtifactPassageStructure,
    ArtifactVersion,
    BudgetConsumption,
    ConnectorKind,
    CoverageLimitation,
    CoverageLimitationCode,
    DiscoveryMethod,
    InferredRelationship,
    InvestigationRunResult,
    Passage,
    ProvenanceRef,
    RunStatus,
    SourcePolicyRef,
    StopReason,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.investigation.isolation import AnalysisProcess
from civiscope_api.investigation.retrieval import NeuralRetrieval, SeedAnchoredBM25
from civiscope_api.retrieval import (
    CandidateLabel,
    chunk_artifacts,
)
from civiscope_api.retrieval.evaluation import POSITIVE_LABELS
from civiscope_api.worker import ANALYSIS_TIMEOUT_SECONDS, PREPARE_TIMEOUT_SECONDS

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data/synthetic"

ROLE_TO_LABEL: dict[str, CandidateLabel] = {
    "syndication": CandidateLabel.SYNDICATION,
    "same_language_paraphrase": CandidateLabel.PARAPHRASE,
    "paraphrase": CandidateLabel.PARAPHRASE,
    "multilingual_paraphrase": CandidateLabel.CROSS_LANGUAGE,
    "cross_language": CandidateLabel.CROSS_LANGUAGE,
    "denial": CandidateLabel.DENIAL,
    "quote_only_denial": CandidateLabel.DENIAL,
    "opposing_cause": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "mechanism_or_quantity_dispute": CandidateLabel.SAME_TOPIC_OTHER_CLAIM,
    "temporal_conflict": CandidateLabel.OLD_YEAR_OR_PLACE,
    "multilingual_different_place": CandidateLabel.OLD_YEAR_OR_PLACE,
    "broken_login_wall": CandidateLabel.UNRELATED,
    "unrelated": CandidateLabel.UNRELATED,
}


def assert_not_holdout(value: str | Path) -> None:
    if "ville_a" in str(value).casefold():
        raise RuntimeError(f"Refusing to access reserved holdout: {value}")


@dataclass(frozen=True)
class FamilyDoc:
    family_id: str
    item_id: str
    role: str
    label: CandidateLabel | None
    artifact: ArtifactVersion
    structure: ArtifactPassageStructure
    raw_bytes: int


@dataclass(frozen=True)
class TrainFamily:
    family_id: str
    seed: FamilyDoc
    candidates: tuple[FamilyDoc, ...]

    @property
    def docs(self) -> tuple[FamilyDoc, ...]:
        return (self.seed, *self.candidates)


def _read_text_if_exists(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _runtime_resource_limits() -> dict:
    """Inspect host CPUs, scheduler affinity, and Linux cgroup v1/v2 CPU and memory quotas."""
    host_cpus = os.cpu_count()
    affinity_cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else host_cpus
    cgroup_cpu_quota: float | None = None
    cgroup_cpu_period_us: int | None = None
    cgroup_cpu_raw: str | None = None

    cpu_max = _read_text_if_exists(Path("/sys/fs/cgroup/cpu.max"))
    if cpu_max:
        cgroup_cpu_raw = cpu_max
        parts = cpu_max.split()
        if len(parts) == 2 and parts[0] != "max":
            quota_us, period_us = int(parts[0]), int(parts[1])
            if period_us > 0:
                cgroup_cpu_quota = round(quota_us / period_us, 3)
                cgroup_cpu_period_us = period_us
    else:
        quota_raw = _read_text_if_exists(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"))
        period_raw = _read_text_if_exists(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us"))
        if quota_raw and period_raw:
            cgroup_cpu_raw = f"{quota_raw} {period_raw}"
            quota_us, period_us = int(quota_raw), int(period_raw)
            if quota_us > 0 and period_us > 0:
                cgroup_cpu_quota = round(quota_us / period_us, 3)
                cgroup_cpu_period_us = period_us

    memory_limit_mb: float | None = None
    for mem_path in (
        Path("/sys/fs/cgroup/memory.max"),
        Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"),
    ):
        mem_raw = _read_text_if_exists(mem_path)
        if mem_raw and mem_raw.isdigit():
            mem_bytes = int(mem_raw)
            # Cgroup v1 reports huge sentinel values when unlimited.
            if 0 < mem_bytes < (1 << 50):
                memory_limit_mb = round(mem_bytes / (1024.0 * 1024.0), 2)
                break

    candidates = [x for x in (cgroup_cpu_quota, affinity_cpus, host_cpus) if x is not None]
    effective_cpu_limit = min(candidates) if candidates else None
    proc_cgroup = _read_text_if_exists(Path("/proc/1/cgroup")) or ""
    in_container = Path("/.dockerenv").exists() or any(
        tok in proc_cgroup for tok in ("docker", "containerd", "kubepods")
    )
    return {
        "host_cpu_count": host_cpus,
        "sched_affinity_cpus": affinity_cpus,
        "cgroup_cpu_quota": cgroup_cpu_quota,
        "cgroup_cpu_period_us": cgroup_cpu_period_us,
        "cgroup_cpu_raw": cgroup_cpu_raw,
        "effective_cpu_limit": effective_cpu_limit,
        "cgroup_memory_limit_mb": memory_limit_mb,
        "in_container": in_container,
    }


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _runtime_package_metadata() -> dict:
    torch_threads: int | None = None
    try:
        import torch

        torch_threads = int(torch.get_num_threads())
    except ImportError:
        torch_threads = None
    return {
        "hf_hub_offline": os.environ.get("HF_HUB_OFFLINE", "0") == "1",
        "bm25s": _pkg_version("bm25s"),
        "torch": _pkg_version("torch"),
        "torch_num_threads": torch_threads,
        "sentence_transformers": _pkg_version("sentence-transformers"),
        "transformers": _pkg_version("transformers"),
    }


def _timeout_breach_stats(values_ms: Sequence[float]) -> dict:
    threshold_ms = ANALYSIS_TIMEOUT_SECONDS * 1000.0
    exceeded = sum(1 for v in values_ms if v > threshold_ms)
    return {
        "exceeded_production_10s_count": exceeded,
        "exceeded_production_10s_fraction": f"{exceeded}/{len(values_ms)}",
    }


def _child_rss_mb(pid: int | None) -> float | None:
    if pid is None:
        return None
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)], text=True).strip()
    if not out:
        return None
    return round(int(out) / 1024.0, 2)


def _load_train_families() -> tuple[list[TrainFamily], dict]:
    family_ids = sorted(
        p.stem.removeprefix("dataset_")
        for p in DATA_DIR.glob("dataset_*.json")
        if "ville_a" not in p.name and "demo_dev" not in p.name
    )
    collected_at = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    families: list[TrainFamily] = []
    extract_times_ms: list[float] = []
    total_passages = 0
    kept_passages = 0

    for fam_id in family_ids:
        assert_not_holdout(fam_id)
        manifest = json.loads((DATA_DIR / f"dataset_{fam_id}.json").read_text(encoding="utf-8"))
        assert manifest.get("split") == "train", f"Refusing non-train split for {fam_id}"
        policy = SourcePolicyRef(policy_id=f"eval-{fam_id}", version="1")
        seed_doc: FamilyDoc | None = None
        cands: list[FamilyDoc] = []

        for entry in manifest["documents"]:
            html_path = REPO_ROOT / entry["fixture_path"]
            assert_not_holdout(html_path)
            raw_html = html_path.read_bytes()
            url = entry["fictional_source_url"]
            role = entry["intended_evidence_role"]

            t0 = time.perf_counter()
            ex = extract_html(raw_html, base_url=url, content_type="text/html; charset=utf-8")
            extract_times_ms.append((time.perf_counter() - t0) * 1000.0)
            assert len(ex.passage_meta) == len(ex.passages)

            art_id = artifact_id_for(url)
            t_dig = text_digest(ex.text)
            ver_id = artifact_version_id_for(art_id, t_dig, EXTRACTION_METHOD)
            c_dig = sha256_digest(raw_html)
            art = ArtifactVersion(
                artifact_id=art_id,
                version_id=ver_id,
                source_url=url,
                provenance=ProvenanceRef(
                    run_id=f"run-{fam_id}",
                    requested_url=url,
                    collected_at=collected_at,
                    connector=ConnectorKind.FIXTURE,
                    source_policy=policy,
                    discovery_method=(
                        DiscoveryMethod.SEED if role == "seed" else DiscoveryMethod.FEED
                    ),
                ),
                title=ex.title,
                language=ex.language,
                text=ex.text,
                passages=tuple(
                    Passage(passage_id=f"p{i:04d}", start=s, end=e)
                    for i, (s, e) in enumerate(ex.passages)
                ),
                extraction=EXTRACTION_METHOD,
                content_digest=c_dig,
                text_digest=t_dig,
                declared_published_at=ex.declared_published_at,
            )
            struct = ArtifactPassageStructure(
                version_id=ver_id,
                content_digest=c_dig,
                meta_version=PASSAGE_STRUCTURE_META_VERSION,
                passages=ex.passage_meta,
            )
            total_passages += len(art.passages)
            kept_chunks = chunk_artifacts(
                (art,), passage_filter="conservative_dom", passage_structure=(struct,)
            )
            kept_passages += len({c.passage_id for c in kept_chunks})

            fdoc = FamilyDoc(
                family_id=fam_id,
                item_id=entry["item_id"],
                role=role,
                label=None if role == "seed" else ROLE_TO_LABEL[role],
                artifact=art,
                structure=struct,
                raw_bytes=len(raw_html),
            )
            if role == "seed":
                seed_doc = fdoc
            else:
                cands.append(fdoc)

        assert seed_doc is not None
        families.append(TrainFamily(family_id=fam_id, seed=seed_doc, candidates=tuple(cands)))

    extract_stats = {
        "documents": len(extract_times_ms),
        "total_passages": total_passages,
        "kept_passages_conservative_dom": kept_passages,
        "extract_ms_p50": round(_percentile(extract_times_ms, 50), 3),
        "extract_ms_max": round(max(extract_times_ms), 3),
        "extract_ms_total": round(sum(extract_times_ms), 2),
    }
    return families, extract_stats


def _build_run(
    docs: Sequence[FamilyDoc],
    *,
    run_id: str,
    investigation_id: str,
    include_structure: bool = True,
) -> InvestigationRunResult:
    seed = docs[0]
    collected_at = seed.artifact.provenance.collected_at
    req = AcquisitionRequest(
        run_id=run_id,
        investigation_id=investigation_id,
        seed_url=seed.artifact.source_url,
        source_policy=seed.artifact.provenance.source_policy,
    )
    return InvestigationRunResult(
        request=req,
        connector=ConnectorKind.FIXTURE,
        status=RunStatus.COMPLETE,
        stop_reason=StopReason.FRONTIER_EXHAUSTED,
        started_at=collected_at,
        finished_at=collected_at,
        artifacts=tuple(d.artifact for d in docs),
        passage_structure=tuple(d.structure for d in docs) if include_structure else (),
        budget=BudgetConsumption(
            page_fetch_attempts=len(docs),
            discovery_requests=0,
            retries=0,
            bytes_received=sum(d.raw_bytes for d in docs),
            elapsed_seconds=0.1,
        ),
        coverage_limitations=(
            CoverageLimitation(
                code=CoverageLimitationCode.BOUNDED_SCOPE,
                detail="Offline evaluation run on train_9 (ville_a excluded).",
            ),
        ),
    )


def _percentile(values: Sequence[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return ordered[0]
    k = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def _ndcg_at_k(rels: Sequence[int], total_pos: int, k: int) -> float:
    if total_pos == 0:
        return 1.0 if not any(rels[:k]) else 0.0
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rels[:k]) if r > 0)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(k, total_pos)))
    return dcg / idcg if idcg > 0 else 0.0


def _paired_stats(a: Sequence[float], b: Sequence[float], *, seed: int = 42) -> dict:
    diffs = [x - y for x, y in zip(a, b, strict=True)]
    n = len(diffs)
    mean_diff = sum(diffs) / n
    rng = random.Random(seed)
    boot = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(10_000))
    ci_lo = boot[int(0.025 * len(boot))]
    ci_hi = boot[int(0.975 * len(boot))]
    # Exact two-sided sign-flip test over all 2^n sign assignments.
    obs = abs(mean_diff)
    extreme = 0
    for mask in range(1 << n):
        signed = sum(d if (mask >> i) & 1 else -d for i, d in enumerate(diffs)) / n
        if abs(signed) >= obs - 1e-12:
            extreme += 1
    p_val = extreme / (1 << n)
    wins = sum(1 for d in diffs if d > 1e-12)
    losses = sum(1 for d in diffs if d < -1e-12)
    ties = n - wins - losses
    return {
        "mean_diff": round(mean_diff, 4),
        "ci_95": [round(ci_lo, 4), round(ci_hi, 4)],
        "exact_sign_flip_p": round(p_val, 6),
        "wins_ties_losses": [wins, ties, losses],
    }


def _score_rankings(
    ranked_rels: Sequence[InferredRelationship],
    label_by_vid: dict[str, CandidateLabel],
    artifacts_by_vid: dict[str, ArtifactVersion],
) -> dict:
    # Verify exact spans on 100% of returned relationships.
    for rel in ranked_rels:
        for sp in rel.supporting_spans:
            assert artifacts_by_vid[sp.artifact_version_id].supports(sp)

    ordered_vids = [r.target_version_id for r in ranked_rels]
    rel_flags = [1 if label_by_vid.get(v) in POSITIVE_LABELS else 0 for v in ordered_vids]
    total_pos = sum(1 for lbl in label_by_vid.values() if lbl in POSITIVE_LABELS)

    def _hit(target_label: CandidateLabel, k: int | None) -> int:
        pool = ordered_vids if k is None else ordered_vids[:k]
        return int(any(label_by_vid.get(v) is target_label for v in pool))

    return {
        "ndcg_at_5": round(_ndcg_at_k(rel_flags, total_pos, 5), 4),
        "recall_at_5": round(sum(rel_flags[:5]) / max(1, total_pos), 4),
        "recall_at_10": round(sum(rel_flags[:10]) / max(1, total_pos), 4),
        "cross_lang_at_5": _hit(CandidateLabel.CROSS_LANGUAGE, 5),
        "denial_at_5": _hit(CandidateLabel.DENIAL, 5),
        "denial_at_10": _hit(CandidateLabel.DENIAL, 10),
        "denial_in_pool": _hit(CandidateLabel.DENIAL, None),
        "returned_count": len(ranked_rels),
    }


async def _benchmark_provider_in_process(
    name: str,
    provider,
    families: list[TrainFamily],
    all_docs: list[FamilyDoc],
    *,
    repeats_budget: int = 5,
    analysis_timeout_s: float = ANALYSIS_TIMEOUT_SECONDS,
) -> dict:
    proc = AnalysisProcess()
    try:
        t_prep0 = time.perf_counter()
        await proc.prepare(provider, timeout=PREPARE_TIMEOUT_SECONDS)
        prepare_s = round(time.perf_counter() - t_prep0, 3)
        rss_after_prepare_mb = _child_rss_mb(proc.process.pid if proc.process else None)

        # 1. In-family runs (8 docs each, n = 9 families).
        in_family_per_fam: dict[str, dict] = {}
        in_family_ms: list[float] = []
        ipc_ser_ms: list[float] = []
        ipc_deser_ms: list[float] = []
        method_versions: set[str] = set()

        for fam in families:
            run = _build_run(
                fam.docs,
                run_id=f"run-{name}-{fam.family_id}",
                investigation_id=f"inv-{fam.family_id}",
            )
            t_s0 = time.perf_counter()
            raw_json = run.model_dump_json()
            ipc_ser_ms.append((time.perf_counter() - t_s0) * 1000.0)
            t_d0 = time.perf_counter()
            InvestigationRunResult.model_validate_json(raw_json)
            ipc_deser_ms.append((time.perf_counter() - t_d0) * 1000.0)

            t0 = time.perf_counter()
            version = await proc.investigate(run, provider, timeout=analysis_timeout_s)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            in_family_ms.append(elapsed_ms)
            assert version is not None

            inferred = [r for r in version.relationships if isinstance(r, InferredRelationship)]
            inferred.sort(key=lambda r: (-r.score, r.target_version_id))
            for r in inferred:
                method_versions.add(f"{r.method.name}@{r.method.version}")

            label_by_vid = {
                c.artifact.version_id: c.label for c in fam.candidates if c.label is not None
            }
            art_by_vid = {d.artifact.version_id: d.artifact for d in fam.docs}
            metrics = _score_rankings(inferred, label_by_vid, art_by_vid)
            metrics["elapsed_ms"] = round(elapsed_ms, 2)
            in_family_per_fam[fam.family_id] = metrics

        rss_after_8doc_mb = _child_rss_mb(proc.process.pid if proc.process else None)

        # 2. All-corpus evaluation (72 docs/family, n=9) for quality and denial coverage.
        all_corpus_per_fam: dict[str, dict] = {}
        all_corpus_ms: list[float] = []
        for fam in families:
            others = [d for d in all_docs if d.family_id != fam.family_id]
            ordered = [fam.seed, *fam.candidates, *others]
            run = _build_run(
                ordered,
                run_id=f"run-all-{name}-{fam.family_id}",
                investigation_id=f"inv-all-{fam.family_id}",
            )
            t0 = time.perf_counter()
            version = await proc.investigate(run, provider, timeout=analysis_timeout_s)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            all_corpus_ms.append(elapsed_ms)
            assert version is not None
            inferred = [r for r in version.relationships if isinstance(r, InferredRelationship)]
            inferred.sort(key=lambda r: (-r.score, r.target_version_id))
            label_by_vid = {
                c.artifact.version_id: c.label for c in fam.candidates if c.label is not None
            }
            for d in others:
                label_by_vid[d.artifact.version_id] = CandidateLabel.UNRELATED
            art_by_vid = {d.artifact.version_id: d.artifact for d in ordered}
            metrics = _score_rankings(inferred, label_by_vid, art_by_vid)
            metrics["elapsed_ms"] = round(elapsed_ms, 2)
            all_corpus_per_fam[fam.family_id] = metrics

        rss_after_72doc_mb = _child_rss_mb(proc.process.pid if proc.process else None)

        # 3. Repeated realistic budget sweeps (16 and 32 docs, n = repeats_budget).
        budget_latencies: dict[str, dict] = {}
        for doc_budget in (16, 32):
            fam0 = families[0]
            others = [d for d in all_docs if d.family_id != fam0.family_id]
            subset = [fam0.seed, *fam0.candidates, *others[: doc_budget - len(fam0.docs)]]
            run = _build_run(
                subset,
                run_id=f"run-b{doc_budget}-{name}",
                investigation_id=f"inv-b{doc_budget}",
            )
            times: list[float] = []
            for _ in range(repeats_budget):
                t0 = time.perf_counter()
                version = await proc.investigate(run, provider, timeout=analysis_timeout_s)
                times.append((time.perf_counter() - t0) * 1000.0)
                assert version is not None
            budget_latencies[f"{doc_budget}_docs"] = {
                "n": repeats_budget,
                "p50_ms": round(_percentile(times, 50), 2),
                "p95_ms": round(_percentile(times, 95), 2),
                "max_ms": round(max(times), 2),
                **_timeout_breach_stats(times),
                "raw_ms": [round(x, 2) for x in times],
            }

        rss_peak_observed_mb = max(
            x
            for x in (rss_after_prepare_mb, rss_after_8doc_mb, rss_after_72doc_mb)
            if x is not None
        )

        def _agg(per_fam: dict[str, dict]) -> dict:
            vals = list(per_fam.values())
            n = len(vals)
            return {
                "ndcg_at_5": round(sum(v["ndcg_at_5"] for v in vals) / n, 4),
                "recall_at_5": round(sum(v["recall_at_5"] for v in vals) / n, 4),
                "recall_at_10": round(sum(v["recall_at_10"] for v in vals) / n, 4),
                "cross_lang_at_5": f"{sum(v['cross_lang_at_5'] for v in vals)}/{n}",
                "denial_at_5": f"{sum(v['denial_at_5'] for v in vals)}/{n}",
                "denial_at_10": f"{sum(v['denial_at_10'] for v in vals)}/{n}",
                "denial_in_pool": f"{sum(v['denial_in_pool'] for v in vals)}/{n}",
            }

        return {
            "provider": repr(provider),
            "method_versions": sorted(method_versions),
            "prepare_seconds": prepare_s,
            "rss_mb": {
                "after_prepare": rss_after_prepare_mb,
                "after_8doc": rss_after_8doc_mb,
                "after_72doc": rss_after_72doc_mb,
                "peak_observed": rss_peak_observed_mb,
            },
            "latency_8doc": {
                "n": len(in_family_ms),
                "first_call_ms": round(in_family_ms[0], 2),
                "warmed_p50_ms": round(_percentile(in_family_ms[1:], 50), 2),
                "warmed_max_ms": round(max(in_family_ms[1:]), 2),
                "all_p50_ms": round(_percentile(in_family_ms, 50), 2),
                "all_max_ms": round(max(in_family_ms), 2),
                "ipc_json_serialize_p50_ms": round(_percentile(ipc_ser_ms, 50), 3),
                "ipc_json_deserialize_p50_ms": round(_percentile(ipc_deser_ms, 50), 3),
                **_timeout_breach_stats(in_family_ms),
                "raw_ms": [round(x, 2) for x in in_family_ms],
            },
            "latency_72doc": {
                "n": len(all_corpus_ms),
                "p50_ms": round(_percentile(all_corpus_ms, 50), 2),
                "p95_ms": round(_percentile(all_corpus_ms, 95), 2),
                "max_ms": round(max(all_corpus_ms), 2),
                **_timeout_breach_stats(all_corpus_ms),
                "raw_ms": [round(x, 2) for x in all_corpus_ms],
            },
            "latency_budgets": budget_latencies,
            "in_family_summary": _agg(in_family_per_fam),
            "all_corpus_summary": _agg(all_corpus_per_fam),
            "in_family_per_family": in_family_per_fam,
            "all_corpus_per_family": all_corpus_per_fam,
        }
    finally:
        proc.stop()


async def _main(
    *,
    output_path: Path | None = None,
    environment_note: str | None = None,
    repeats_budget: int = 5,
    selected_arms: tuple[str, ...] | None = None,
    analysis_timeout_s: float = ANALYSIS_TIMEOUT_SECONDS,
) -> None:
    families, extract_stats = _load_train_families()
    all_docs = [d for fam in families for d in fam.docs]

    # Measure JSON sidecar payload delta on an 8-doc run.
    run_with = _build_run(
        families[0].docs, run_id="r-with", investigation_id="i-1", include_structure=True
    )
    run_without = _build_run(
        families[0].docs, run_id="r-without", investigation_id="i-1", include_structure=False
    )
    json_with_bytes = len(run_with.model_dump_json().encode("utf-8"))
    json_without_bytes = len(run_without.model_dump_json().encode("utf-8"))

    arms = {
        "bm25_none": SeedAnchoredBM25(passage_filter="none"),
        "bm25_conservative_dom": SeedAnchoredBM25(passage_filter="conservative_dom"),
        "e5_none": NeuralRetrieval("e5", passage_filter="none", device="cpu"),
        "e5_conservative_dom": NeuralRetrieval(
            "e5", passage_filter="conservative_dom", device="cpu"
        ),
    }
    if selected_arms is not None:
        unknown = [a for a in selected_arms if a not in arms]
        if unknown:
            raise ValueError(f"Unknown arm(s): {unknown}")
        arms = {k: arms[k] for k in selected_arms}

    results: dict[str, dict] = {}
    for arm_name, provider in arms.items():
        print(f"Running production AnalysisProcess CPU-only benchmark: {arm_name} ...")
        results[arm_name] = await _benchmark_provider_in_process(
            arm_name,
            provider,
            families,
            all_docs,
            repeats_budget=repeats_budget,
            analysis_timeout_s=analysis_timeout_s,
        )

    fam_order = [f.family_id for f in families]
    comparisons: dict[str, dict] = {}
    if {"e5_conservative_dom", "bm25_none"} <= results.keys():
        comparisons["in_family_e5_dom_vs_bm25_none"] = _paired_stats(
            [
                results["e5_conservative_dom"]["in_family_per_family"][f]["ndcg_at_5"]
                for f in fam_order
            ],
            [results["bm25_none"]["in_family_per_family"][f]["ndcg_at_5"] for f in fam_order],
        )
        comparisons["all_corpus_e5_dom_vs_bm25_none"] = _paired_stats(
            [
                results["e5_conservative_dom"]["all_corpus_per_family"][f]["ndcg_at_5"]
                for f in fam_order
            ],
            [results["bm25_none"]["all_corpus_per_family"][f]["ndcg_at_5"] for f in fam_order],
        )
    if {"e5_conservative_dom", "e5_none"} <= results.keys():
        comparisons["in_family_e5_dom_vs_e5_none"] = _paired_stats(
            [
                results["e5_conservative_dom"]["in_family_per_family"][f]["ndcg_at_5"]
                for f in fam_order
            ],
            [results["e5_none"]["in_family_per_family"][f]["ndcg_at_5"] for f in fam_order],
        )
        comparisons["all_corpus_e5_dom_vs_e5_none"] = _paired_stats(
            [
                results["e5_conservative_dom"]["all_corpus_per_family"][f]["ndcg_at_5"]
                for f in fam_order
            ],
            [results["e5_none"]["all_corpus_per_family"][f]["ndcg_at_5"] for f in fam_order],
        )

    resources = _runtime_resource_limits()
    packages = _runtime_package_metadata()
    default_note = (
        f"Measured on {platform.platform()} ({platform.machine()}, "
        f"effective_cpu_limit={resources['effective_cpu_limit']}, "
        f"cgroup_memory_limit_mb={resources['cgroup_memory_limit_mb']}, "
        f"explicit device='cpu')."
    )
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            **resources,
            "execution_device": "cpu",
            "packages": packages,
            "note": environment_note or default_note,
        },
        "worker_constraints": {
            "production_analysis_timeout_seconds": ANALYSIS_TIMEOUT_SECONDS,
            "configured_analysis_timeout_seconds": analysis_timeout_s,
            "timeout_override_active": analysis_timeout_s != ANALYSIS_TIMEOUT_SECONDS,
            "prepare_timeout_seconds": PREPARE_TIMEOUT_SECONDS,
            "lease_seconds": LEASE_SECONDS,
            "live_lease_seconds": LIVE_LEASE_SECONDS,
        },
        "extraction_and_sidecar": {
            **extract_stats,
            "sample_8doc_json_bytes_without_sidecar": json_without_bytes,
            "sample_8doc_json_bytes_with_sidecar": json_with_bytes,
            "sample_8doc_sidecar_delta_bytes": json_with_bytes - json_without_bytes,
        },
        "holdout_verified_untouched": "ville_a",
        "arms": results,
        "paired_comparisons_ndcg_at_5": comparisons,
    }

    if output_path is not None:
        out_path = output_path if output_path.is_absolute() else REPO_ROOT / output_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = REPO_ROOT / "docs/evaluation/results/conservative-retrieval-2026-11-26"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "validation_results.json"
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nWrote {out_path}")
    for arm_name, data in results.items():
        inf = data["in_family_summary"]
        allc = data["all_corpus_summary"]
        l8 = data["latency_8doc"]
        l72 = data["latency_72doc"]
        print(
            f"{arm_name:<22} prep={data['prepare_seconds']:5.2f}s "
            f"8doc(1st={l8['first_call_ms']:6.1f}ms, warm_p50={l8['warmed_p50_ms']:6.1f}ms) "
            f"72doc(p50={l72['p50_ms']:6.1f}ms, max={l72['max_ms']:6.1f}ms) "
            f"rss={data['rss_mb']['peak_observed']}MB | "
            f"in-fam nDCG@5={inf['ndcg_at_5']:.4f} "
            f"XL@5={inf['cross_lang_at_5']} Den@5={inf['denial_at_5']} | "
            f"all-72 nDCG@5={allc['ndcg_at_5']:.4f} "
            f"R@10={allc['recall_at_10']:.4f} Den@5={allc['denial_at_5']}"
        )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path for the JSON output (relative paths resolve from repo root).",
    )
    parser.add_argument(
        "--environment-note",
        type=str,
        default=None,
        help="Optional descriptive note stored in payload.environment.note.",
    )
    parser.add_argument(
        "--repeats-budget",
        type=int,
        default=5,
        help="Repeat count for 16-doc and 32-doc latency sweeps (default: 5).",
    )
    parser.add_argument(
        "--arms",
        type=str,
        default=None,
        help="Optional comma-separated subset of arms to run.",
    )
    parser.add_argument(
        "--analysis-timeout",
        type=float,
        default=ANALYSIS_TIMEOUT_SECONDS,
        help="Per-investigate timeout in seconds (default: production ANALYSIS_TIMEOUT_SECONDS).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    selected = tuple(a.strip() for a in args.arms.split(",") if a.strip()) if args.arms else None
    asyncio.run(
        _main(
            output_path=args.output,
            environment_note=args.environment_note,
            repeats_budget=args.repeats_budget,
            selected_arms=selected,
            analysis_timeout_s=args.analysis_timeout,
        )
    )
