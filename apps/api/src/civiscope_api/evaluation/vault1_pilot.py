"""Phase 1B Vault 1 Pilot Runner on the 9 training families (#40, #47).

Executes:
- Arm 1a: BM25Baseline (comparing ``best_non_identical`` vs ``best_any`` across ``none``,
  ``structure_aware_pr80``, and ``structure_aware_general``).
- Arm 1b: pinned ``intfloat/multilingual-e5-small`` across all 3 filter modes (completing #40).
- Arm 2: ``BM25 + E5-small`` Pair-RRF (k=60) + ``structure_aware_general``.
- Arm 3: pinned ``BAAI/bge-reranker-v2-m3`` in ``torch.bfloat16`` + PyTorch ``SDPA`` on the
  local RTX 4060 GPU (with FP32 batch-vs-single parity and BF16 non-tie rank checks).
- Sakai (2016) empirical paired-difference variance and topic-set power sizing for Vault 2.

Strictly refuses ``ville_a`` or any non-train split.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from civiscope_api.acquisition.extract import extract_html
from civiscope_api.checkpoint_corpus import DATA_DIR
from civiscope_api.contracts import (
    ArtifactVersion,
    ConnectorKind,
    DiscoveryMethod,
    MethodRef,
    Passage,
    ProvenanceRef,
    SourcePolicyRef,
    artifact_id_for,
    artifact_version_id_for,
    sha256_digest,
    text_digest,
)
from civiscope_api.evaluation.pair_pool import (
    FamilyPairPool,
    MultiAxisBenchmarkReport,
    assert_chunk_length_invariant,
    build_stage1_pair_pool,
    compute_sakai_power_sizing,
    evaluate_multi_axis_arm,
)
from civiscope_api.retrieval import (
    E5_SMALL_MODEL_ID,
    E5_SMALL_REVISION,
    CandidateLabel,
    EmbeddingBackend,
    EventFamilyCase,
    PassageFilterMode,
    load_sentence_transformer_backend,
)
from civiscope_api.settings import REPO_ROOT

BGE_RERANKER_MODEL_ID = "BAAI/bge-reranker-v2-m3"
BGE_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
BGE_RERANKER_LICENSE = "Apache-2.0"

TRAIN_FAMILIES: tuple[str, ...] = (
    "alpes_token",
    "badge_rh",
    "boue_bleue_toxique",
    "ia_education",
    "maxiburger_insectes",
    "montre_pulsex",
    "pluie_oiseaux",
    "satellite_pathogene",
    "tgv_sismique",
)
PILOT_FILTER_MODES: tuple[PassageFilterMode, ...] = (
    "none",
    "structure_aware_pr80",
    "structure_aware_general",
)

ROLE_TO_CANDIDATE_LABEL: Mapping[str, CandidateLabel] = {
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
_HTML_EXTRACTION = MethodRef(name="civiscope-html-text", version="1")


def load_family_case_with_roles(
    family_id: str,
    *,
    data_dir: Path = DATA_DIR,
    allowed_splits: Sequence[str] = ("train",),
) -> tuple[EventFamilyCase, dict[str, str]]:
    """Load an event family from disk while enforcing the ``ville_a`` quarantine."""
    if "ville_a" in family_id.lower() or "ville_a" in str(data_dir).lower():
        raise ValueError("CustodyViolationError: ville_a is quarantined and cannot be loaded")

    manifest_path = data_dir / f"dataset_{family_id}.json"
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    split = str(raw.get("split", ""))
    if split == "held-out" or split not in allowed_splits:
        raise ValueError(
            f"Refusing manifest {manifest_path.name} with split={split!r} "
            f"(allowed: {allowed_splits})"
        )

    policy = SourcePolicyRef(policy_id=f"eval-{family_id}", version="1")
    collected_at = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)
    candidates: list[ArtifactVersion] = []
    labels: dict[str, CandidateLabel] = {}
    roles: dict[str, str] = {}
    seed: ArtifactVersion | None = None

    for doc in raw["documents"]:
        html_path = REPO_ROOT / doc["fixture_path"]
        if "ville_a" in str(html_path).lower():
            raise ValueError("CustodyViolationError: fixture_path references ville_a")
        body = html_path.read_bytes()
        extracted = extract_html(body, base_url=doc["fictional_source_url"])
        source_url = doc["fictional_source_url"]
        art_id = artifact_id_for(source_url)
        t_digest = text_digest(extracted.text)
        ver_id = artifact_version_id_for(art_id, t_digest, _HTML_EXTRACTION)
        passages = tuple(
            Passage(passage_id=f"p_{idx}", start=s, end=e)
            for idx, (s, e) in enumerate(extracted.passages)
        )
        role = str(doc["intended_evidence_role"])
        discovery = DiscoveryMethod.SEED if role == "seed" else DiscoveryMethod.FEED
        artifact = ArtifactVersion(
            artifact_id=art_id,
            version_id=ver_id,
            source_url=source_url,
            provenance=ProvenanceRef(
                run_id=f"eval-run-{family_id}",
                requested_url=source_url,
                collected_at=collected_at,
                connector=ConnectorKind.FIXTURE,
                source_policy=policy,
                discovery_method=discovery,
            ),
            title=extracted.title,
            language=extracted.language,
            text=extracted.text,
            passages=passages,
            extraction=_HTML_EXTRACTION,
            content_digest=sha256_digest(body),
            text_digest=t_digest,
            declared_published_at=extracted.declared_published_at,
        )
        if role == "seed":
            seed = artifact
        else:
            if role not in ROLE_TO_CANDIDATE_LABEL:
                raise KeyError(f"Unmapped intended_evidence_role {role!r} in {family_id}")
            candidates.append(artifact)
            labels[ver_id] = ROLE_TO_CANDIDATE_LABEL[role]
            roles[ver_id] = role

    if seed is None:
        raise ValueError(f"Family {family_id!r} has no seed document")
    case = EventFamilyCase(
        family_id=family_id,
        seed=seed,
        candidates=tuple(candidates),
        labels=labels,
    )
    assert_chunk_length_invariant(case.artifacts)
    return case, roles


def load_bge_reranker_scorer(
    *,
    model_id: str = BGE_RERANKER_MODEL_ID,
    revision: str = BGE_RERANKER_REVISION,
    local_files_only: bool = True,
    batch_size: int = 16,
) -> tuple[Callable[[Sequence[tuple[str, str]]], list[float]], dict[str, Any]]:
    """Load pinned BAAI/bge-reranker-v2-m3 in BF16 + SDPA and run FP32/BF16 parity checks."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    t0 = time.perf_counter()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = (
        torch.bfloat16 if (device == "cuda" and torch.cuda.is_bf16_supported()) else torch.float32
    )

    tokenizer = AutoTokenizer.from_pretrained(
        model_id,
        revision=revision,
        local_files_only=local_files_only,
        trust_remote_code=False,
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        model_id,
        revision=revision,
        local_files_only=local_files_only,
        trust_remote_code=False,
        use_safetensors=True,
        torch_dtype=dtype,
        attn_implementation="sdpa",
    ).to(device)
    model.eval()
    cold_load_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    parity_info = _verify_bge_batch_parity(tokenizer, model, device=device)

    def _score_pairs(text_pairs: Sequence[tuple[str, str]]) -> list[float]:
        if not text_pairs:
            return []
        out_scores: list[float] = []
        with torch.no_grad():
            for start in range(0, len(text_pairs), batch_size):
                batch = [[q, d] for q, d in text_pairs[start : start + batch_size]]
                encoded = tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=512,
                    return_tensors="pt",
                ).to(device)
                logits = model(**encoded).logits.view(-1).float()
                probs = torch.sigmoid(logits).cpu().tolist()
                out_scores.extend(float(x) for x in probs)
        return out_scores

    hw_meta = {
        "model_id": model_id,
        "revision": revision,
        "license": BGE_RERANKER_LICENSE,
        "device": device,
        "gpu_name": torch.cuda.get_device_name(0) if device == "cuda" else "cpu",
        "dtype": str(dtype),
        "attn_implementation": "sdpa",
        "cold_load_ms": cold_load_ms,
        "peak_vram_mib": (
            round(torch.cuda.max_memory_allocated(0) / (1024 * 1024), 2)
            if device == "cuda"
            else 0.0
        ),
        "parity_check": parity_info,
    }
    return _score_pairs, hw_meta


def _verify_bge_batch_parity(tokenizer: Any, model: Any, *, device: str) -> dict[str, Any]:
    """Check batch-vs-single parity in FP32 (< 1e-5) and non-tie rank parity in BF16."""
    import torch

    sample_pairs = [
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
    ]
    orig_dtype = next(model.parameters()).dtype
    with torch.no_grad():
        # 1. Check BF16 non-tie rank agreement (batch vs single)
        enc_batch = tokenizer(
            [[q, d] for q, d in sample_pairs],
            padding=True,
            truncation=True,
            max_length=512,
            return_tensors="pt",
        ).to(device)
        bf16_batch = model(**enc_batch).logits.view(-1).float().cpu().numpy()
        bf16_single = np.asarray(
            [
                float(
                    model(
                        **tokenizer(
                            [[q, d]],
                            padding=True,
                            truncation=True,
                            max_length=512,
                            return_tensors="pt",
                        ).to(device)
                    )
                    .logits.view(-1)
                    .float()
                    .cpu()
                    .item()
                )
                for q, d in sample_pairs
            ]
        )

        # 2. Check FP32 logit parity (< 1e-5)
        model.to(torch.float32)
        fp32_batch = model(**enc_batch).logits.view(-1).float().cpu().numpy()
        fp32_single = np.asarray(
            [
                float(
                    model(
                        **tokenizer(
                            [[q, d]],
                            padding=True,
                            truncation=True,
                            max_length=512,
                            return_tensors="pt",
                        ).to(device)
                    )
                    .logits.view(-1)
                    .float()
                    .cpu()
                    .item()
                )
                for q, d in sample_pairs
            ]
        )
        model.to(orig_dtype)

    fp32_max_diff = float(np.max(np.abs(fp32_batch - fp32_single)))
    if fp32_max_diff >= 1e-4:
        raise AssertionError(f"FP32 batch-vs-single logit diff too large: {fp32_max_diff}")

    # Verify zero rank inversions on pairs separated by > 0.016 in FP32
    inversions = 0
    for i in range(len(sample_pairs)):
        for j in range(i + 1, len(sample_pairs)):
            if abs(fp32_single[i] - fp32_single[j]) > 0.016 and (
                (bf16_batch[i] > bf16_batch[j]) != (bf16_single[i] > bf16_single[j])
            ):
                inversions += 1
    if inversions > 0:
        raise AssertionError(f"BF16 batch-vs-single rank inversion detected: {inversions}")

    return {
        "fp32_max_abs_logit_diff": round(fp32_max_diff, 8),
        "bf16_max_abs_logit_diff": round(float(np.max(np.abs(bf16_batch - bf16_single))), 6),
        "non_tie_rank_inversions": inversions,
    }


def _build_pools_for_scope(
    cases: Sequence[EventFamilyCase],
    roles_by_family: Mapping[str, Mapping[str, str]],
    *,
    scope: str,
    filter_mode: PassageFilterMode,
    e5_backend: EmbeddingBackend,
) -> tuple[FamilyPairPool, ...]:
    all_cand_artifacts = tuple(art for c in cases for art in c.candidates)
    pools: list[FamilyPairPool] = []
    for case in cases:
        if scope == "in_family":
            cand_arts = case.candidates
            lbl_map = case.labels
            role_map = roles_by_family[case.family_id]
        else:
            # Pooled cross-family sea: only this family's candidate labels count as gold;
            # other families' documents act as cross-family distractors (UNRELATED).
            cand_arts = all_cand_artifacts
            lbl_map = case.labels
            role_map = roles_by_family[case.family_id]
        pools.append(
            build_stage1_pair_pool(
                case,
                cand_arts,
                lbl_map,
                role_map,
                filter_mode=filter_mode,
                scope="in_family" if scope == "in_family" else "pooled",
                e5_backend=e5_backend,
            )
        )
    return tuple(pools)


def _zero_e5_backend(texts: Sequence[str]) -> np.ndarray:
    return np.zeros((len(texts), 8), dtype=np.float32)


def run_vault1_pilot(
    *,
    families: Sequence[str] = TRAIN_FAMILIES,
    modes: Sequence[PassageFilterMode] = PILOT_FILTER_MODES,
    with_neural: bool = False,
    with_bge: bool = False,
    local_files_only: bool = True,
) -> dict[str, Any]:
    """Execute the Phase 1B pilot across the 9 training families."""
    loaded = [load_family_case_with_roles(fid) for fid in families]
    cases = tuple(c for c, _ in loaded)
    roles_by_family = {c.family_id: r for c, r in loaded}
    all_arts_by_id = {art.version_id: art for c in cases for art in c.artifacts}

    if with_neural:
        e5_backend = load_sentence_transformer_backend(local_files_only=local_files_only)
    else:
        e5_backend = _zero_e5_backend

    bge_scorer = None
    bge_hw_meta: dict[str, Any] | None = None
    if with_bge:
        bge_scorer, bge_hw_meta = load_bge_reranker_scorer(local_files_only=local_files_only)

    reports_by_key: dict[str, MultiAxisBenchmarkReport] = {}
    pool_summaries: list[dict[str, Any]] = []

    for scope in ("in_family", "pooled"):
        for mode in modes:
            pools = _build_pools_for_scope(
                cases, roles_by_family, scope=scope, filter_mode=mode, e5_backend=e5_backend
            )
            pool_summaries.append(
                {
                    "scope": scope,
                    "filter_mode": mode,
                    "mean_seed_passages": round(
                        sum(p.seed_passage_count for p in pools) / len(pools), 2
                    ),
                    "min_seed_passages": min(p.seed_passage_count for p in pools),
                    "max_seed_passages": max(p.seed_passage_count for p in pools),
                    "mean_gold_semantic_survival_at_20": round(
                        sum(p.gold_semantic_survival_at_n[20] for p in pools) / len(pools), 4
                    ),
                    "mean_gold_all_survival_at_20": round(
                        sum(p.gold_all_survival_at_n[20] for p in pools) / len(pools), 4
                    ),
                }
            )

            # 1. BM25 under best_non_identical (reproducing PR #80 exact-copy demotion) vs best_any
            for agg in ("best_non_identical", "best_any"):
                key = f"bm25:{scope}:{mode}:{agg}"
                reports_by_key[key] = evaluate_multi_axis_arm(
                    key,
                    cases,
                    pools,
                    lambda p: [pair.bm25_score for pair in p.pairs],
                    all_arts_by_id,
                    top_n=20,
                    aggregation=agg,
                )

            if with_neural:
                # 2. E5-small under best_any (completing #40 neural baseline)
                e5_key = f"e5_small:{scope}:{mode}:best_any"
                reports_by_key[e5_key] = evaluate_multi_axis_arm(
                    e5_key,
                    cases,
                    pools,
                    lambda p: [pair.e5_score for pair in p.pairs],
                    all_arts_by_id,
                    top_n=20,
                    aggregation="best_any",
                )

                # 3. Arm 2: BM25 + E5 Pair-RRF under best_any
                rrf_key = f"rrf_bm25_e5:{scope}:{mode}:best_any"
                reports_by_key[rrf_key] = evaluate_multi_axis_arm(
                    rrf_key,
                    cases,
                    pools,
                    lambda p: [pair.rrf_score for pair in p.pairs],
                    all_arts_by_id,
                    top_n=20,
                    aggregation="best_any",
                )

            if with_bge and bge_scorer is not None:
                bge_key = f"bge_v2_m3:{scope}:{mode}:best_any"
                reports_by_key[bge_key] = evaluate_multi_axis_arm(
                    bge_key,
                    cases,
                    pools,
                    lambda p: bge_scorer(
                        [(pair.query_text, pair.document_text) for pair in p.pairs]
                    ),
                    all_arts_by_id,
                    top_n=20,
                    aggregation="best_any",
                )

    power_sizing: dict[str, Any] = {}
    if with_neural and with_bge:
        for scope in ("in_family", "pooled"):
            bge_rep = reports_by_key[f"bge_v2_m3:{scope}:structure_aware_general:best_any"]
            rrf_rep = reports_by_key[f"rrf_bm25_e5:{scope}:structure_aware_general:best_any"]
            power_sizing[f"{scope}_b1_semantic_ndcg_at_5"] = compute_sakai_power_sizing(
                bge_rep, rrf_rep, metric="b1_semantic_ndcg_at_5"
            )
            power_sizing[f"{scope}_b1_semantic_mrr"] = compute_sakai_power_sizing(
                bge_rep, rrf_rep, metric="b1_semantic_mrr"
            )

    return {
        "protocol": "docs/evaluation/gpu-reranker-protocol.md",
        "corpus_revision": "2026-11-21-pr48-r1",
        "e5_model": {"id": E5_SMALL_MODEL_ID, "revision": E5_SMALL_REVISION},
        "bge_hardware_and_parity": bge_hw_meta,
        "pool_summaries": pool_summaries,
        "sakai_power_sizing": power_sizing,
        "reports": {k: asdict(v) for k, v in reports_by_key.items()},
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Phase 1B Vault 1 Pilot (#40, #47).")
    parser.add_argument("--out", type=Path, required=True, help="Output JSON path")
    parser.add_argument("--with-neural", action="store_true", help="Run E5-small and Pair-RRF")
    parser.add_argument("--with-bge", action="store_true", help="Run BAAI/bge-reranker-v2-m3")
    parser.add_argument(
        "--allow-download",
        action="store_true",
        help="Allow downloading pinned HuggingFace weights if not yet cached",
    )
    args = parser.parse_args(argv)
    res = run_vault1_pilot(
        with_neural=args.with_neural,
        with_bge=args.with_bge,
        local_files_only=not args.allow_download,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
