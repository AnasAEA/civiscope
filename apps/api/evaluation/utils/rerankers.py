"""Stage-2 open-weights cross-encoders, revision-keyed score cache, and a hosted-reranker client."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer

from .corpus import BenchmarkCorpus
from .metrics import evaluate_scored_pools
from .runtime import RuntimeEnv, assert_not_holdout, ensure_model_cached, release_gpu_memory
from .stage1 import FrozenFamilyPool

BGE_V2_M3_ID = "BAAI/bge-reranker-v2-m3"
BGE_V2_M3_REV = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
QWEN3_06B_ID = "Qwen/Qwen3-Reranker-0.6B"
QWEN3_06B_REV = "e61197ed45024b0ed8a2d74b80b4d909f1255473"
QWEN3_4B_ID = "Qwen/Qwen3-Reranker-4B"
# Pinned to the Hub `main` commit as of 2026-11-25 (not yet downloaded or run locally).
QWEN3_4B_REV = "22e683669bc0f0bd69640a1354a6d0aebcfeede5"
QWEN3_8B_ID = "Qwen/Qwen3-Reranker-8B"
QWEN3_8B_REV = "77d193c791ed757ca307ee72715aa132723da912"
MXBAI_LARGE_V2_ID = "mixedbread-ai/mxbai-rerank-large-v2"
MXBAI_LARGE_V2_REV = "ca7e1ee484c37c0ddd8d178a9a5c33cec575c5e6"

_SANITY_PAIRS: list[tuple[str, str]] = [
    (
        "Urgence : l'usine déverse une boue bleue toxique dans la rivière",
        "A chemical factory discharged toxic blue sludge into the local river.",
    ),
    (
        "Urgence : l'usine déverse une boue bleue toxique dans la rivière",
        "Le tournoi municipal de basket-ball se tiendra dimanche au gymnase.",
    ),
]


class CrossEncoderScorer(Protocol):
    peak_vram_mib: float

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]: ...


class BgeSequenceCrossEncoder:
    """Encoder cross-encoder (XLM-RoBERTa-large backbone) with a float32 batch-parity check."""

    def __init__(
        self,
        env: RuntimeEnv,
        *,
        model_id: str = BGE_V2_M3_ID,
        revision: str | None = BGE_V2_M3_REV,
        batch_size: int = 16,
    ) -> None:
        self.env = env
        self.model_id = model_id
        self.revision = revision
        self.batch_size = batch_size
        self.peak_vram_mib = 0.0

        snap = ensure_model_cached(model_id, revision=revision)
        self.tok = AutoTokenizer.from_pretrained(str(snap), trust_remote_code=False)
        self.model = (
            AutoModelForSequenceClassification.from_pretrained(
                str(snap),
                trust_remote_code=False,
                use_safetensors=True,
                dtype=env.dtype,
                attn_implementation="sdpa",
            )
            .to(env.device)
            .eval()
        )
        self._verify_fp32_parity_and_sanity()

        if env.device == "cuda":
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats(0)
            self.peak_vram_mib = torch.cuda.max_memory_allocated(0) / (1024**2)

    def _verify_fp32_parity_and_sanity(self) -> None:
        orig_dt = next(self.model.parameters()).dtype
        with torch.inference_mode():
            self.model.to(torch.float32)
            enc_b = self.tok(
                [[q, d] for q, d in _SANITY_PAIRS],
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            ).to(self.env.device)
            b_log = self.model(**enc_b).logits.view(-1).cpu().numpy()
            s_log = np.asarray(
                [
                    float(
                        self.model(**self.tok([[q, d]], return_tensors="pt").to(self.env.device))
                        .logits.view(-1)
                        .cpu()
                        .item()
                    )
                    for q, d in _SANITY_PAIRS
                ]
            )
            self.model.to(orig_dt)
        max_diff = float(np.max(np.abs(b_log - s_log)))
        assert max_diff < 1e-4, f"BGE FP32 batch parity failed: max_diff={max_diff}"
        assert b_log[0] > b_log[1], (
            f"BGE sanity check failed: pos={b_log[0]:.3f} <= neg={b_log[1]:.3f}"
        )

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
        out: list[float] = []
        with torch.inference_mode():
            for i in range(0, len(pairs), self.batch_size):
                batch = [[q, d] for q, d in pairs[i : i + self.batch_size]]
                enc = self.tok(
                    batch, padding=True, truncation=True, max_length=512, return_tensors="pt"
                ).to(self.env.device)
                probs = torch.sigmoid(self.model(**enc).logits.view(-1).float()).cpu().tolist()
                out.extend(float(x) for x in probs)
        if self.env.device == "cuda":
            self.peak_vram_mib = max(
                self.peak_vram_mib, torch.cuda.max_memory_allocated(0) / (1024**2)
            )
        return out


class Qwen3YesNoCrossEncoder:
    """Qwen3-Reranker scorer: P("yes") over yes/no logits (left padding, ``logits_to_keep=1``)."""

    _PREFIX = (
        "<|im_start|>system\n"
        "Judge whether the Document meets the requirements based on the Query and the Instruct "
        "provided. "
        'Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
    )
    _SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    GENERIC_INSTRUCT = "Given a web search query, retrieve relevant passages that answer the query."
    CIVIC_INSTRUCT = (
        "Given a news claim passage, retrieve passages in any language that report, corroborate, "
        "translate, or directly address the same specific event and factual claim."
    )

    def __init__(
        self,
        env: RuntimeEnv,
        *,
        model_id: str = QWEN3_06B_ID,
        revision: str | None = QWEN3_06B_REV,
        instruction: str = CIVIC_INSTRUCT,
        batch_size: int = 8,
        max_length: int = 1024,
    ) -> None:
        self.env = env
        self.model_id = model_id
        self.revision = revision
        self.instruction = instruction
        self.batch_size = batch_size
        self.max_length = max_length
        self.peak_vram_mib = 0.0

        snap = ensure_model_cached(model_id, revision=revision)
        if env.device == "cuda":
            torch.cuda.reset_peak_memory_stats(0)
        self.tok = AutoTokenizer.from_pretrained(
            str(snap), padding_side="left", trust_remote_code=False
        )
        if self.tok.pad_token is None:
            self.tok.pad_token = self.tok.eos_token
        self.model = (
            AutoModelForCausalLM.from_pretrained(
                str(snap),
                trust_remote_code=False,
                use_safetensors=True,
                dtype=env.dtype,
                attn_implementation="sdpa",
            )
            .to(env.device)
            .eval()
        )
        self.true_id = self.tok.convert_tokens_to_ids("yes")
        self.false_id = self.tok.convert_tokens_to_ids("no")
        self.prefix_ids = self.tok.encode(self._PREFIX, add_special_tokens=False)
        self.suffix_ids = self.tok.encode(self._SUFFIX, add_special_tokens=False)
        if env.device == "cuda":
            self.peak_vram_mib = torch.cuda.max_memory_allocated(0) / (1024**2)

        sanity = self.score_pairs(_SANITY_PAIRS)
        assert sanity[0] > sanity[1] + 0.1, (
            f"Qwen3 sanity check failed: pos={sanity[0]:.4f}, neg={sanity[1]:.4f}"
        )

    def score_pairs(
        self, pairs: list[tuple[str, str]], *, instruction_override: str | None = None
    ) -> list[float]:
        instr = instruction_override or self.instruction
        out: list[float] = []
        budget = self.max_length - len(self.prefix_ids) - len(self.suffix_ids)
        with torch.inference_mode():
            for i in range(0, len(pairs), self.batch_size):
                chunk = pairs[i : i + self.batch_size]
                formatted = [
                    f"<Instruct>: {instr}\n<Query>: {q}\n<Document>: {d}" for q, d in chunk
                ]
                raw_enc = self.tok(
                    formatted,
                    padding=False,
                    truncation=True,
                    max_length=budget,
                    add_special_tokens=False,
                )
                wrapped = [
                    {"input_ids": self.prefix_ids + ids + self.suffix_ids}
                    for ids in raw_enc["input_ids"]
                ]
                padded = self.tok.pad(wrapped, padding=True, return_tensors="pt").to(
                    self.env.device
                )
                logits = self.model(**padded, logits_to_keep=1).logits[:, -1, :].float()
                two_cls = torch.stack([logits[:, self.false_id], logits[:, self.true_id]], dim=1)
                probs = torch.nn.functional.log_softmax(two_cls, dim=1)[:, 1].exp().cpu().tolist()
                out.extend(float(p) for p in probs)
        if self.env.device == "cuda":
            self.peak_vram_mib = max(
                self.peak_vram_mib, torch.cuda.max_memory_allocated(0) / (1024**2)
            )
        return out


class MxbaiV2CrossEncoder:
    """mxbai-rerank-*-v2 scorer (RL-tuned causal LM): ``sigmoid(logit("1") - logit("0"))``."""

    _PREFIX = (
        "<|endoftext|><|im_start|>system\n"
        "You are Qwen, created by Alibaba Cloud. You are a helpful assistant.\n"
        "<|im_end|>\n<|im_start|>user\n"
    )
    _SUFFIX = (
        "\nYou are a search relevance expert who evaluates how well documents match "
        "search queries. "
        "For each query-document pair, carefully analyze the semantic relationship between them, "
        "then provide your binary relevance judgment (0 for not relevant, 1 for relevant).\n"
        "Relevance:<|im_end|>\n<|im_start|>assistant\n"
    )

    def __init__(
        self,
        env: RuntimeEnv,
        *,
        model_id: str = MXBAI_LARGE_V2_ID,
        revision: str | None = MXBAI_LARGE_V2_REV,
        batch_size: int = 8,
        max_length: int = 1024,
    ) -> None:
        self.env = env
        self.model_id = model_id
        self.revision = revision
        self.batch_size = batch_size
        self.max_length = max_length
        self.peak_vram_mib = 0.0

        snap = ensure_model_cached(model_id, revision=revision)
        if env.device == "cuda":
            torch.cuda.reset_peak_memory_stats(0)
        self.tok = AutoTokenizer.from_pretrained(
            str(snap), padding_side="left", trust_remote_code=False
        )
        if self.tok.pad_token is None:
            self.tok.pad_token = self.tok.eos_token
        self.model = (
            AutoModelForCausalLM.from_pretrained(
                str(snap),
                trust_remote_code=False,
                use_safetensors=True,
                dtype=env.dtype,
                attn_implementation="sdpa",
            )
            .to(env.device)
            .eval()
        )
        self.yes_id = self.tok.convert_tokens_to_ids("1")
        self.no_id = self.tok.convert_tokens_to_ids("0")
        assert (
            isinstance(self.yes_id, int)
            and isinstance(self.no_id, int)
            and self.yes_id != self.no_id
        )
        self.prefix_ids = self.tok.encode(self._PREFIX, add_special_tokens=False)
        self.suffix_ids = self.tok.encode(self._SUFFIX, add_special_tokens=False)
        if env.device == "cuda":
            self.peak_vram_mib = torch.cuda.max_memory_allocated(0) / (1024**2)

        sanity = self.score_pairs(_SANITY_PAIRS)
        assert sanity[0] > sanity[1] + 0.1, (
            f"mxbai-v2 sanity check failed: pos={sanity[0]:.4f}, neg={sanity[1]:.4f}"
        )

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
        out: list[float] = []
        budget = self.max_length - len(self.prefix_ids) - len(self.suffix_ids)
        with torch.inference_mode():
            for i in range(0, len(pairs), self.batch_size):
                chunk = pairs[i : i + self.batch_size]
                formatted = [f"query: {q} \ndocument: {d} " for q, d in chunk]
                raw_enc = self.tok(
                    formatted,
                    padding=False,
                    truncation=True,
                    max_length=budget,
                    add_special_tokens=False,
                )
                wrapped = [
                    {"input_ids": self.prefix_ids + ids + self.suffix_ids}
                    for ids in raw_enc["input_ids"]
                ]
                padded = self.tok.pad(wrapped, padding=True, return_tensors="pt").to(
                    self.env.device
                )
                logits = self.model(**padded, logits_to_keep=1).logits[:, -1, :].float()
                probs = torch.sigmoid(logits[:, self.yes_id] - logits[:, self.no_id]).cpu().tolist()
                out.extend(float(p) for p in probs)
        if self.env.device == "cuda":
            self.peak_vram_mib = max(
                self.peak_vram_mib, torch.cuda.max_memory_allocated(0) / (1024**2)
            )
        return out


@dataclass
class Stage2BenchmarkBundle:
    """Stage-2 output: reports, pair scores, pinned revisions and the train-selected fusion base."""

    reports: list[dict[str, Any]]
    pair_scores_store: dict[tuple[str, str, str], dict[str, list[float]]]
    store_key_to_arm: dict[str, str]
    best_train_key: str
    pinned_revisions: dict[str, str | None]


class ScoreCache:
    """Pool-SHA + model-revision keyed JSON checkpoint store for Stage-2 cross-encoder scores."""

    def __init__(self, path: Path, *, enabled: bool = True) -> None:
        self.path = path
        self.enabled = enabled
        self.data: dict[str, Any] = (
            json.loads(path.read_text(encoding="utf-8")) if (enabled and path.exists()) else {}
        )

    def make_key(
        self, pool_sha: str, store_key: str, revision: str | None, dataset: str, cleaning: str
    ) -> str:
        rev_tag = (revision or "unpinned")[:12]
        return f"{pool_sha[:12]}::{store_key}@{rev_tag}::{dataset}::{cleaning}"

    def has_all(
        self,
        pool_sha: str,
        store_keys_with_rev: list[tuple[str, str | None]],
        configs: list[tuple[str, Any, str]],
    ) -> bool:
        if not self.enabled:
            return False
        return all(
            self.make_key(pool_sha, sk, rev, ds, cl) in self.data
            for sk, rev in store_keys_with_rev
            for ds, _c, cl in configs
        )

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")


def run_local_reranker_suite(
    env: RuntimeEnv,
    train_corpus: BenchmarkCorpus,
    bench_corpus: BenchmarkCorpus,
    pools_registry: dict[tuple[str, str, str], list[FrozenFamilyPool]],
    pools_sha256: str,
    *,
    enable_mxbai_large: bool = False,
    enable_heavy_4b_8b: bool | None = None,
    use_cache: bool = True,
) -> Stage2BenchmarkBundle:
    """Score Stage-1 baselines, pinned local cross-encoders, ablations and train-selected fusion."""
    if enable_heavy_4b_8b is None:
        enable_heavy_4b_8b = env.total_vram_mib >= 18_000.0

    cache = ScoreCache(env.artifacts_dir / "stage2a_curated_scores.json", enabled=use_cache)
    pair_scores_store: dict[tuple[str, str, str], dict[str, list[float]]] = {}
    store_key_to_arm: dict[str, str] = {}
    pinned_revs: dict[str, str | None] = {}
    reports: list[dict[str, Any]] = []

    target_configs: list[tuple[str, BenchmarkCorpus, str]] = [
        ("train_9", train_corpus, "raw"),
        ("train_9", train_corpus, "dom_2026"),
        ("bench_20", bench_corpus, "raw"),
        ("bench_20", bench_corpus, "dom_2026"),
    ]
    train_clean_pools = pools_registry[("train_9", "pooled", "dom_2026")]
    primary_pools = pools_registry[("bench_20", "pooled", "dom_2026")]

    # 1. Stage-1 Retrieval Baselines (zero extra GPU compute)
    for ds_name, corp, clean_key in target_configs:
        plist = pools_registry[(ds_name, "pooled", clean_key)]
        for arm_lbl, s_key, getter in [
            ("1a: BM25", "BM25", lambda x: x.bm25_score),
            ("1b: E5-small", "E5-small", lambda x: x.e5_score),
            ("2: BM25 + E5 Pair-RRF", "BM25 + E5 Pair-RRF", lambda x: x.rrf_score),
        ]:
            sc_map = {p.family_id: [float(getter(x)) for x in p.pairs] for p in plist}
            pair_scores_store[(ds_name, clean_key, s_key)] = sc_map
            store_key_to_arm[s_key] = arm_lbl
            reports.append(evaluate_scored_pools(arm_lbl, corp, plist, sc_map, top_n=20))
            if (
                ds_name == "bench_20"
                and clean_key == "dom_2026"
                and s_key in ("E5-small", "BM25 + E5 Pair-RRF")
            ):
                for n_alt in (10, 30):
                    reports.append(evaluate_scored_pools(arm_lbl, corp, plist, sc_map, top_n=n_alt))

    def _record(
        arm_label: str,
        store_key: str,
        revision: str | None,
        cfgs: list[tuple[str, BenchmarkCorpus, str]],
        scorer_fn: Callable[[list[tuple[str, str]]], list[float]] | None,
        vram_getter: Callable[[], float],
    ) -> None:
        pinned_revs[store_key] = revision
        for ds_name, corp, clean_key in cfgs:
            plist = pools_registry[(ds_name, "pooled", clean_key)]
            ck = cache.make_key(pools_sha256, store_key, revision, ds_name, clean_key)
            if cache.enabled and ck in cache.data:
                entry = cache.data[ck]
                sc_map = entry["scores"]
                ms_per_fam = float(entry["ms_per_fam"])
                vram_mib = float(entry["peak_vram_mib"])
            else:
                assert scorer_fn is not None
                t0 = time.perf_counter()
                sc_map = {
                    pool.family_id: scorer_fn([(x.query_text, x.document_text) for x in pool.pairs])
                    for pool in plist
                }
                ms_per_fam = ((time.perf_counter() - t0) * 1000.0) / len(plist)
                vram_mib = float(vram_getter())
                cache.data[ck] = {
                    "revision": revision,
                    "scores": sc_map,
                    "ms_per_fam": ms_per_fam,
                    "peak_vram_mib": vram_mib,
                }
                cache.save()

            pair_scores_store[(ds_name, clean_key, store_key)] = sc_map
            store_key_to_arm[store_key] = arm_label
            mean_pool_len = max(1.0, float(np.mean([len(p.pairs) for p in plist])))
            reports.append(
                evaluate_scored_pools(
                    arm_label,
                    corp,
                    plist,
                    sc_map,
                    top_n=20,
                    is_probability=True,
                    latency_ms_per_fam=ms_per_fam * (20.0 / mean_pool_len),
                    peak_vram_mib=vram_mib,
                )
            )
            if ds_name == "bench_20" and clean_key == "dom_2026":
                for n_alt in (10, 30):
                    reports.append(
                        evaluate_scored_pools(
                            arm_label,
                            corp,
                            plist,
                            sc_map,
                            top_n=n_alt,
                            is_probability=True,
                            latency_ms_per_fam=ms_per_fam * (n_alt / mean_pool_len),
                            peak_vram_mib=vram_mib,
                        )
                    )

    # 2. Family A: BAAI/bge-reranker-v2-m3 (0.57B Bi-Directional Encoder)
    if cache.has_all(pools_sha256, [("BGE-v2-m3", BGE_V2_M3_REV)], target_configs):
        print(f"  [score cache] BGE-reranker-v2-m3 @{BGE_V2_M3_REV[:12]}")
        _record(
            "3: BGE-reranker-v2-m3 (0.57B)",
            "BGE-v2-m3",
            BGE_V2_M3_REV,
            target_configs,
            None,
            lambda: 0.0,
        )
    else:
        print(f"Scoring Family A: {BGE_V2_M3_ID} @{BGE_V2_M3_REV[:12]} ...")
        m_bge = BgeSequenceCrossEncoder(env, model_id=BGE_V2_M3_ID, revision=BGE_V2_M3_REV)
        _record(
            "3: BGE-reranker-v2-m3 (0.57B)",
            "BGE-v2-m3",
            BGE_V2_M3_REV,
            target_configs,
            m_bge.score_pairs,
            lambda: m_bge.peak_vram_mib,
        )
        del m_bge
        release_gpu_memory(env.device)

    # 3. Family B: Qwen3-Reranker-0.6B (Civic Prompt + Generic Prompt Ablation)
    ablation_cfg = [("bench_20", bench_corpus, "dom_2026")]
    if cache.has_all(
        pools_sha256, [("Qwen3-0.6B", QWEN3_06B_REV)], target_configs
    ) and cache.has_all(pools_sha256, [("Qwen3-0.6B-Generic", QWEN3_06B_REV)], ablation_cfg):
        print(f"  [score cache] Qwen3-Reranker-0.6B (Civic & Generic) @{QWEN3_06B_REV[:12]}")
        _record(
            "4a: Qwen3-Reranker-0.6B (Civic)",
            "Qwen3-0.6B",
            QWEN3_06B_REV,
            target_configs,
            None,
            lambda: 0.0,
        )
        _record(
            "4b: Qwen3-Reranker-0.6B (Generic)",
            "Qwen3-0.6B-Generic",
            QWEN3_06B_REV,
            ablation_cfg,
            None,
            lambda: 0.0,
        )
    else:
        print(
            f"Scoring Family B: {QWEN3_06B_ID} @{QWEN3_06B_REV[:12]} "
            "(Civic + Generic Prompt Ablation) ..."
        )
        m_q06 = Qwen3YesNoCrossEncoder(
            env,
            model_id=QWEN3_06B_ID,
            revision=QWEN3_06B_REV,
            instruction=Qwen3YesNoCrossEncoder.CIVIC_INSTRUCT,
            batch_size=8,
        )
        _record(
            "4a: Qwen3-Reranker-0.6B (Civic)",
            "Qwen3-0.6B",
            QWEN3_06B_REV,
            target_configs,
            m_q06.score_pairs,
            lambda: m_q06.peak_vram_mib,
        )
        _record(
            "4b: Qwen3-Reranker-0.6B (Generic)",
            "Qwen3-0.6B-Generic",
            QWEN3_06B_REV,
            ablation_cfg,
            lambda ps: m_q06.score_pairs(
                ps, instruction_override=Qwen3YesNoCrossEncoder.GENERIC_INSTRUCT
            ),
            lambda: m_q06.peak_vram_mib,
        )
        del m_q06
        release_gpu_memory(env.device)

    # 4. Family C: mixedbread-ai/mxbai-rerank-large-v2 (1.5B GRPO RL)
    if enable_mxbai_large or cache.has_all(
        pools_sha256, [("mxbai-large-v2", MXBAI_LARGE_V2_REV)], target_configs
    ):
        if cache.has_all(pools_sha256, [("mxbai-large-v2", MXBAI_LARGE_V2_REV)], target_configs):
            print(f"  [score cache] mxbai-rerank-large-v2 @{MXBAI_LARGE_V2_REV[:12]}")
            _record(
                "5: mxbai-rerank-large-v2 (1.5B RL)",
                "mxbai-large-v2",
                MXBAI_LARGE_V2_REV,
                target_configs,
                None,
                lambda: 0.0,
            )
        else:
            print(
                f"Scoring Family C: {MXBAI_LARGE_V2_ID} @{MXBAI_LARGE_V2_REV[:12]} "
                "(1.5B GRPO RL) ..."
            )
            m_mxb = MxbaiV2CrossEncoder(
                env, model_id=MXBAI_LARGE_V2_ID, revision=MXBAI_LARGE_V2_REV, batch_size=8
            )
            _record(
                "5: mxbai-rerank-large-v2 (1.5B RL)",
                "mxbai-large-v2",
                MXBAI_LARGE_V2_REV,
                target_configs,
                m_mxb.score_pairs,
                lambda: m_mxb.peak_vram_mib,
            )
            del m_mxb
            release_gpu_memory(env.device)
    else:
        print("  [skipped] mxbai-rerank-large-v2 (set ENABLE_MXBAI_1_5B=True to benchmark)")

    # 5. Colab L4 / A100 Scaling-Law Arms (4B & 8B)
    for arm_lbl, s_key, m_id, m_rev, bs in [
        ("6: Qwen3-Reranker-4B", "Qwen3-4B", QWEN3_4B_ID, QWEN3_4B_REV, 4),
        ("7: Qwen3-Reranker-8B", "Qwen3-8B", QWEN3_8B_ID, QWEN3_8B_REV, 2),
    ]:
        if cache.has_all(pools_sha256, [(s_key, m_rev)], target_configs):
            print(f"  [score cache] {arm_lbl}")
            _record(arm_lbl, s_key, m_rev, target_configs, None, lambda: 0.0)
        elif enable_heavy_4b_8b:
            print(f"Scoring Scaling Arm: {m_id} ...")
            m_big = Qwen3YesNoCrossEncoder(
                env,
                model_id=m_id,
                revision=m_rev,
                instruction=Qwen3YesNoCrossEncoder.CIVIC_INSTRUCT,
                batch_size=bs,
            )
            _record(
                arm_lbl,
                s_key,
                m_rev,
                target_configs,
                m_big.score_pairs,
                lambda m=m_big: m.peak_vram_mib,
            )
            del m_big
            release_gpu_memory(env.device)
        else:
            print(
                f"  [deferred to Colab L4] {arm_lbl} (requires >= 18 GiB VRAM; "
                f"detected {env.total_vram_mib:.0f} MiB)"
            )

    # 6. Zero-GPU rank fusion: the base cross-encoder is selected on train_9 only, so bench_20
    #    plays no part in the choice.
    ce_keys = [
        k
        for k in ("BGE-v2-m3", "Qwen3-0.6B", "mxbai-large-v2", "Qwen3-4B", "Qwen3-8B")
        if ("train_9", "dom_2026", k) in pair_scores_store
    ]
    best_train_key = max(
        ce_keys,
        key=lambda k: evaluate_scored_pools(
            k,
            train_corpus,
            train_clean_pools,
            pair_scores_store[("train_9", "dom_2026", k)],
            top_n=20,
        )["Sem nDCG@5"],
    )
    fusion_map: dict[str, list[float]] = {}
    for pool in primary_pools:
        ce_sc = pair_scores_store[("bench_20", "dom_2026", best_train_key)][pool.family_id]
        rrf_ranks = [p.rrf_rank for p in pool.pairs]
        order = np.argsort(-np.asarray(ce_sc, dtype=np.float64), kind="mergesort")
        ce_ranks = np.empty(len(ce_sc), dtype=np.int64)
        ce_ranks[order] = np.arange(1, len(ce_sc) + 1)
        fusion_map[pool.family_id] = [
            (0.7 / (20.0 + float(cr))) + (0.3 / (20.0 + float(rr)))
            for cr, rr in zip(ce_ranks, rrf_ranks, strict=True)
        ]

    fusion_key = f"Meta-Fusion({best_train_key}+RRF)"
    fusion_arm = f"8: Meta-Fusion (RRF + {best_train_key})"
    pair_scores_store[("bench_20", "dom_2026", fusion_key)] = fusion_map
    store_key_to_arm[fusion_key] = fusion_arm
    best_lat = next(
        r["Latency (ms/fam)"]
        for r in reports
        if r["Dataset"] == "bench_20"
        and r["Cleaning"] == "dom_2026"
        and r["Top-N"] == 20
        and r["Model Arm"] == store_key_to_arm[best_train_key]
    )
    reports.append(
        evaluate_scored_pools(
            fusion_arm,
            bench_corpus,
            primary_pools,
            fusion_map,
            top_n=20,
            is_probability=False,
            latency_ms_per_fam=best_lat,
        )
    )

    return Stage2BenchmarkBundle(
        reports=reports,
        pair_scores_store=pair_scores_store,
        store_key_to_arm=store_key_to_arm,
        best_train_key=best_train_key,
        pinned_revisions=pinned_revs,
    )


class CloudRerankerClient:
    """Reusable recorded-playback client for Notebook 2 (Jina, Cohere, Voyage, Vertex AI)."""

    def __init__(self, cache_path: Path, *, max_calls_per_provider: int = 150) -> None:
        self.cache_path = cache_path
        self.max_calls = max_calls_per_provider
        self.playback: dict[str, Any] = (
            json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        )

    def score_pools(
        self,
        provider: str,
        pools: list[FrozenFamilyPool],
        *,
        top_n: int = 20,
    ) -> tuple[dict[str, list[float]], int]:
        import httpx

        planned_calls = sum(
            len({p.source_passage_id for p in pool.pairs[:top_n]}) for pool in pools
        )
        assert planned_calls <= self.max_calls, (
            f"Cloud call budget exceeded: {planned_calls} > {self.max_calls}"
        )
        for pool in pools:
            assert_not_holdout(pool.family_id)

        prov_cache = self.playback.setdefault(provider, {})
        sc_map: dict[str, list[float]] = {}
        live_calls = 0

        with httpx.Client(timeout=30.0) as client:
            for pool in pools:
                top_pairs = list(pool.pairs[:top_n])
                grouped: dict[str, list[int]] = defaultdict(list)
                for idx, pair in enumerate(top_pairs):
                    grouped[pair.source_passage_id].append(idx)
                fam_scores = [0.0] * len(top_pairs)
                for _spid, idxs in grouped.items():
                    q_txt = top_pairs[idxs[0]].query_text
                    d_txts = [top_pairs[i].document_text for i in idxs]
                    ck = hashlib.sha256(json.dumps([provider, q_txt, d_txts]).encode()).hexdigest()[
                        :16
                    ]
                    if ck in prov_cache:
                        grp_scores = prov_cache[ck]["scores"]
                    else:
                        if provider == "cohere" and live_calls > 0:
                            time.sleep(6.2)
                        grp_scores, model_name = self._dispatch(provider, q_txt, d_txts, client)
                        prov_cache[ck] = {"scores": grp_scores, "model": model_name}
                        live_calls += 1
                    for loc_i, pos in enumerate(idxs):
                        fam_scores[pos] = float(grp_scores[loc_i])
                sc_map[pool.family_id] = fam_scores + [0.0] * (len(pool.pairs) - len(top_pairs))

        self.cache_path.write_text(json.dumps(self.playback, indent=2), encoding="utf-8")
        return sc_map, live_calls

    @staticmethod
    def _dispatch(
        provider: str, query: str, docs: list[str], client: Any
    ) -> tuple[list[float], str]:
        if provider == "jina":
            resp = client.post(
                "https://api.jina.ai/v1/rerank",
                headers={"Authorization": f"Bearer {os.environ['JINA_API_KEY'].strip()}"},
                json={
                    "model": "jina-reranker-v2-base-multilingual",
                    "query": query,
                    "documents": docs,
                    "top_n": len(docs),
                },
            )
            resp.raise_for_status()
            data = resp.json()
            out = [0.0] * len(docs)
            for item in data["results"]:
                out[int(item["index"])] = float(item["relevance_score"])
            return out, str(data.get("model", "jina-reranker-v2-base-multilingual"))
        if provider == "cohere":
            resp = client.post(
                "https://api.cohere.com/v2/rerank",
                headers={"Authorization": f"Bearer {os.environ['COHERE_API_KEY'].strip()}"},
                json={
                    "model": "rerank-v3.5",
                    "query": query,
                    "documents": docs,
                    "top_n": len(docs),
                },
            )
            resp.raise_for_status()
            data = resp.json()
            out = [0.0] * len(docs)
            for item in data["results"]:
                out[int(item["index"])] = float(item["relevance_score"])
            return out, "rerank-v3.5"
        if provider == "voyage":
            resp = client.post(
                "https://api.voyageai.com/v1/rerank",
                headers={"Authorization": f"Bearer {os.environ['VOYAGE_API_KEY'].strip()}"},
                json={"model": "rerank-2.5", "query": query, "documents": docs, "top_k": len(docs)},
            )
            resp.raise_for_status()
            data = resp.json()
            out = [0.0] * len(docs)
            for item in data["data"]:
                out[int(item["index"])] = float(item["relevance_score"])
            return out, str(data.get("model", "rerank-2.5"))
        if provider == "vertex":
            proj = os.environ["GOOGLE_CLOUD_PROJECT"].strip()
            tok = os.environ["VERTEX_ACCESS_TOKEN"].strip()
            url = f"https://discoveryengine.googleapis.com/v1/projects/{proj}/locations/global/rankingConfigs/default_ranking_config:rank"
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "model": "semantic-ranker-default-004",
                    "query": query,
                    "records": [{"id": str(i), "content": d} for i, d in enumerate(docs)],
                    "topN": len(docs),
                },
            )
            resp.raise_for_status()
            data = resp.json()
            out = [0.0] * len(docs)
            for rec in data.get("records", []):
                out[int(rec["id"])] = float(rec.get("score", 0.0))
            return out, "semantic-ranker-default-004"
        raise ValueError(f"Unsupported cloud provider: {provider!r}")
