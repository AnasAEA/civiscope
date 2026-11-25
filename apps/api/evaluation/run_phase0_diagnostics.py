"""Phase 0 (Pre-M3) diagnostics, telemetry, and content-addressed parity exports for Issue #47.

Runs strictly inside ``apps/api/evaluation/`` using cached pinned Hugging Face snapshots without
modifying any production code under ``apps/api/src/`` or reading the reserved ``ville_a`` split.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import bm25s
import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer

_API_DIR = Path(__file__).resolve().parent.parent
if str(_API_DIR) not in sys.path:
    sys.path.insert(0, str(_API_DIR))

from evaluation.utils import (  # noqa: E402
    ALL_POSITIVES,
    BGE_V2_M3_ID,
    BGE_V2_M3_REV,
    MXBAI_LARGE_V2_ID,
    MXBAI_LARGE_V2_REV,
    QWEN3_06B_ID,
    QWEN3_06B_REV,
    SEMANTIC_POSITIVES,
    BenchmarkCorpus,
    BgeSequenceCrossEncoder,
    FrozenFamilyPool,
    MxbaiV2CrossEncoder,
    PassageDOMProfile,
    Qwen3YesNoCrossEncoder,
    RuntimeEnv,
    Stage1Pair,
    assert_not_holdout,
    bootstrap_ci_95,
    build_stage1_pools,
    chunk_with_kept_ids,
    classify_dom_structural,
    configure_runtime,
    ensure_model_cached,
    evaluate_scored_pools,
    exact_fisher_sign_flip_pvalue,
    load_e5_encoder,
    load_training_corpus,
    materialize_benchmark_corpus,
    release_gpu_memory,
    run_deterministic_cleaner,
)
from evaluation.utils.stage1 import _rank_matrix_lex  # noqa: E402


def _profiles_with_rep_scope(
    corpus: BenchmarkCorpus, scope: str
) -> dict[str, tuple[PassageDOMProfile, ...]]:
    """Recompute ``repeated_count`` under ``pooled``, ``per_family``, or ``disabled`` scope."""
    if scope == "pooled":
        return corpus.dom_profiles
    if scope == "disabled":
        return {
            vid: tuple(dataclasses.replace(p, repeated_count=1) for p in profs)
            for vid, profs in corpus.dom_profiles.items()
        }
    if scope == "per_family":
        out: dict[str, tuple[PassageDOMProfile, ...]] = {}
        for fam in corpus.families:
            fam_freq: Counter[str] = Counter()
            for doc in fam.documents:
                texts = {doc.artifact.passage_text(p).strip() for p in doc.artifact.passages}
                for t in texts:
                    if t:
                        fam_freq[t] += 1
            for doc in fam.documents:
                vid = doc.artifact.version_id
                out[vid] = tuple(
                    dataclasses.replace(p, repeated_count=fam_freq.get(p.text.strip(), 1))
                    for p in corpus.dom_profiles[vid]
                )
        return out
    raise ValueError(f"Unknown repetition scope: {scope!r}")


def _run_s0c_variant(
    corpus: BenchmarkCorpus,
    *,
    rep_scope: str,
    drop_metrics_literal: bool = True,
) -> tuple[dict[str, frozenset[str]], dict[tuple[str, str], tuple[bool, str]]]:
    """Run S0-C with configurable repetition scope and optional removal of the 'metrics' rule."""
    profiles_map = _profiles_with_rep_scope(corpus, rep_scope)
    kept_by_vid: dict[str, frozenset[str]] = {}
    decisions: dict[tuple[str, str], tuple[bool, str]] = {}
    for doc in corpus.documents:
        vid = doc.artifact.version_id
        profs = profiles_map[vid]
        kept_ids: list[str] = []
        for p in profs:
            dec = classify_dom_structural(p)
            if (
                not drop_metrics_literal
                and not dec.kept
                and dec.reason == "synthetic_or_widget_banner"
                and p.text.strip().casefold() == "metrics"
            ):
                kept, reason = True, "kept_no_metrics_literal"
            else:
                kept, reason = dec.kept, dec.reason
            decisions[(vid, p.passage_id)] = (kept, reason)
            if kept:
                kept_ids.append(p.passage_id)
        if not kept_ids:
            kept_ids = [p.passage_id for p in profs if p.text.strip()]
        kept_by_vid[vid] = frozenset(kept_ids)
    return kept_by_vid, decisions


def _build_custom_stage1_pools(
    corpus: BenchmarkCorpus,
    kept_by_vid: dict[str, frozenset[str]],
    e5_spec: Any,
    e5_encode: Any,
    *,
    mode: str,
    rrf_k: int = 60,
    per_doc_cap: int = 2,
    top_n_max: int = 30,
) -> list[FrozenFamilyPool]:
    """Build pooled Stage-1 Top-30 pools under ``rrf_equal``, ``e5_only``, or ``e5_weighted``."""
    if mode == "rrf_equal":
        return build_stage1_pools(
            corpus,
            kept_by_vid,
            e5_spec,
            e5_encode,
            scope="pooled",
            cleaning_arm="dom_2026",
            rrf_k=rrf_k,
            per_doc_cap=per_doc_cap,
            top_n_max=top_n_max,
        )

    all_docs = corpus.documents
    all_cand_arts = [c.artifact for f in corpus.families for c in f.candidates]
    all_chunks = chunk_with_kept_ids([d.artifact for d in all_docs], kept_by_vid)
    from civiscope_api.retrieval import CandidateLabel, l2_normalize

    q_vecs = l2_normalize(e5_encode([f"{e5_spec.query_prefix}{c.text}" for c in all_chunks]))
    p_vecs = l2_normalize(e5_encode([f"{e5_spec.passage_prefix}{c.text}" for c in all_chunks]))
    q_lookup = {
        (c.version_id, c.passage_id, c.chunk_index): qv
        for c, qv in zip(all_chunks, q_vecs, strict=True)
    }
    p_lookup = {
        (c.version_id, c.passage_id, c.chunk_index): pv
        for c, pv in zip(all_chunks, p_vecs, strict=True)
    }
    c_chunks = chunk_with_kept_ids(all_cand_arts, kept_by_vid)
    pooled_bm25 = bm25s.BM25(method="lucene", k1=1.2, b=0.75)
    pooled_bm25.index(
        bm25s.tokenize(
            [c.text for c in c_chunks],
            stopwords=None,
            token_pattern=r"(?u)\w+",
            show_progress=False,
        ),
        show_progress=False,
    )
    global_roles = {d.artifact.version_id: f"{d.family_id}:{d.role}" for d in all_docs}
    pools: list[FrozenFamilyPool] = []

    for fam in corpus.families:
        seed_art = fam.seed.artifact
        fam_labels = {c.artifact.version_id: c.label for c in fam.candidates if c.label is not None}
        fam_roles = {c.artifact.version_id: c.role for c in fam.candidates}
        s_chunks = chunk_with_kept_ids([seed_art], kept_by_vid)

        idxs, scs = pooled_bm25.retrieve(
            bm25s.tokenize(
                [c.text for c in s_chunks],
                stopwords=None,
                token_pattern=r"(?u)\w+",
                show_progress=False,
            ),
            k=len(c_chunks),
            show_progress=False,
        )
        bm25_mat = np.zeros((len(s_chunks), len(c_chunks)), dtype=np.float64)
        bm25_mat[np.arange(len(s_chunks))[:, None], idxs] = scs

        qs = np.stack([q_lookup[(c.version_id, c.passage_id, c.chunk_index)] for c in s_chunks])
        ps = np.stack([p_lookup[(c.version_id, c.passage_id, c.chunk_index)] for c in c_chunks])
        e5_mat = np.clip((qs @ ps.T).astype(np.float64), -1.0, 1.0)

        n_s, n_c = len(s_chunks), len(c_chunks)
        r_bm25 = _rank_matrix_lex(bm25_mat, s_chunks, c_chunks)
        r_e5 = _rank_matrix_lex(e5_mat, s_chunks, c_chunks)
        if mode == "e5_only":
            score_mat = e5_mat
        elif mode == "e5_weighted_80_20":
            score_mat = (0.8 / (rrf_k + r_e5)) + (0.2 / (rrf_k + r_bm25))
        else:
            raise ValueError(f"Unknown Stage-1 mode: {mode!r}")

        s_ord_map = {pid: i for i, pid in enumerate(sorted({c.passage_id for c in s_chunks}))}
        s_ord = np.repeat(
            np.asarray([s_ord_map[c.passage_id] for c in s_chunks], dtype=np.int64), n_c
        )
        c_keys = [(c.version_id, c.passage_id) for c in c_chunks]
        c_ord_map = {k: i for i, k in enumerate(sorted(set(c_keys)))}
        c_ord = np.tile(np.asarray([c_ord_map[k] for k in c_keys], dtype=np.int64), n_s)
        flat_order = np.lexsort((s_ord, c_ord, -e5_mat.ravel(), -score_mat.ravel()))

        doc_counts: dict[str, int] = defaultdict(int)
        selected: list[Stage1Pair] = []
        for flat_idx in flat_order:
            s_i, c_i = divmod(int(flat_idx), n_c)
            c_ch = c_chunks[c_i]
            if doc_counts[c_ch.version_id] >= per_doc_cap:
                continue
            doc_counts[c_ch.version_id] += 1
            s_ch = s_chunks[s_i]
            rank_pos = len(selected) + 1
            selected.append(
                Stage1Pair(
                    pair_id=f"{corpus.name}:{fam.family_id}:pooled:{mode}:r{rank_pos:02d}",
                    family_id=fam.family_id,
                    source_version_id=s_ch.version_id,
                    source_passage_id=s_ch.passage_id,
                    source_span=s_ch.span,
                    target_version_id=c_ch.version_id,
                    target_passage_id=c_ch.passage_id,
                    target_span=c_ch.span,
                    target_label=fam_labels.get(c_ch.version_id, CandidateLabel.UNRELATED),
                    target_role=fam_roles.get(
                        c_ch.version_id,
                        f"cross_family({global_roles.get(c_ch.version_id, 'other')})",
                    ),
                    bm25_score=round(float(bm25_mat[s_i, c_i]), 6),
                    bm25_rank=int(r_bm25[s_i, c_i]),
                    e5_score=round(float(e5_mat[s_i, c_i]), 6),
                    e5_rank=int(r_e5[s_i, c_i]),
                    rrf_score=round(float(score_mat[s_i, c_i]), 8),
                    rrf_rank=rank_pos,
                )
            )
            if len(selected) >= top_n_max:
                break

        sem_gold = {vid for vid, lbl in fam_labels.items() if lbl in SEMANTIC_POSITIVES}
        all_gold = {vid for vid, lbl in fam_labels.items() if lbl in ALL_POSITIVES}
        pools.append(
            FrozenFamilyPool(
                dataset=corpus.name,
                family_id=fam.family_id,
                scope="pooled",
                cleaning_arm=mode,
                seed_version_id=seed_art.version_id,
                seed_passage_count=n_s,
                pairs=tuple(selected),
                sem_survival={
                    n: round(
                        len({p.target_version_id for p in selected[:n]} & sem_gold) / len(sem_gold),
                        4,
                    )
                    for n in (10, 20, 30)
                },
                all_survival={
                    n: round(
                        len({p.target_version_id for p in selected[:n]} & all_gold) / len(all_gold),
                        4,
                    )
                    for n in (10, 20, 30)
                },
                unique_queries_at_20=len({p.source_passage_id for p in selected[:20]}),
            )
        )
    return pools


def _count_truncations(pools: list[FrozenFamilyPool]) -> dict[str, Any]:
    """Count exact pairs exceeding max_length across Top-20 and Top-30 for each reranker."""
    bge_snap = ensure_model_cached(BGE_V2_M3_ID, revision=BGE_V2_M3_REV)
    qwen_snap = ensure_model_cached(QWEN3_06B_ID, revision=QWEN3_06B_REV)
    mxb_snap = ensure_model_cached(MXBAI_LARGE_V2_ID, revision=MXBAI_LARGE_V2_REV)

    bge_tok = AutoTokenizer.from_pretrained(str(bge_snap), trust_remote_code=False)
    qwen_tok = AutoTokenizer.from_pretrained(str(qwen_snap), trust_remote_code=False)
    mxb_tok = AutoTokenizer.from_pretrained(str(mxb_snap), trust_remote_code=False)

    q_pref = len(qwen_tok.encode(Qwen3YesNoCrossEncoder._PREFIX, add_special_tokens=False))
    q_suff = len(qwen_tok.encode(Qwen3YesNoCrossEncoder._SUFFIX, add_special_tokens=False))
    m_pref = len(mxb_tok.encode(MxbaiV2CrossEncoder._PREFIX, add_special_tokens=False))
    m_suff = len(mxb_tok.encode(MxbaiV2CrossEncoder._SUFFIX, add_special_tokens=False))

    out: dict[str, Any] = {}
    for top_n in (20, 30):
        pairs = [(p.query_text, p.document_text) for pool in pools for p in pool.pairs[:top_n]]
        bge_lens = [len(bge_tok.encode(q, d, truncation=False)) for q, d in pairs]
        q_civic_lens = [
            q_pref
            + q_suff
            + len(
                qwen_tok.encode(
                    f"<Instruct>: {Qwen3YesNoCrossEncoder.CIVIC_INSTRUCT}\n"
                    f"<Query>: {q}\n<Document>: {d}",
                    add_special_tokens=False,
                )
            )
            for q, d in pairs
        ]
        q_def_lens = [
            q_pref
            + q_suff
            + len(
                qwen_tok.encode(
                    f"<Instruct>: {Qwen3YesNoCrossEncoder.GENERIC_INSTRUCT}\n"
                    f"<Query>: {q}\n<Document>: {d}",
                    add_special_tokens=False,
                )
            )
            for q, d in pairs
        ]
        mxb_lens = [
            m_pref
            + m_suff
            + len(mxb_tok.encode(f"query: {q} \ndocument: {d} ", add_special_tokens=False))
            for q, d in pairs
        ]

        def _stat(lens: list[int], cap: int) -> dict[str, Any]:
            trunc = sum(1 for x in lens if x > cap)
            return {
                "max_tokens_cap": cap,
                "total_pairs": len(lens),
                "truncated_pairs": trunc,
                "truncated_pct": round(100.0 * trunc / max(1, len(lens)), 2),
                "max_observed_tokens": max(lens) if lens else 0,
                "p95_tokens": int(np.percentile(lens, 95)) if lens else 0,
            }

        out[f"top_{top_n}"] = {
            "BGE-v2-m3": _stat(bge_lens, 512),
            "Qwen3-0.6B (civic)": _stat(q_civic_lens, 1024),
            "Qwen3-0.6B (default)": _stat(q_def_lens, 1024),
            "mxbai-large-v2": _stat(mxb_lens, 1024),
        }
    return out


def _measure_gpu_latency_and_score_pools(
    env: RuntimeEnv,
    primary_pools: list[FrozenFamilyPool],
    extra_pools: dict[str, list[FrozenFamilyPool]],
) -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, list[float]]]]:
    """Measure model load, cold fam-0, warm p50/p95/mean GPU latency and score extra pools."""
    gpu_stats: dict[str, Any] = {}
    extra_scores: dict[tuple[str, str], dict[str, list[float]]] = {}

    specs = [
        (
            "BGE-v2-m3",
            lambda: BgeSequenceCrossEncoder(env, model_id=BGE_V2_M3_ID, revision=BGE_V2_M3_REV),
            None,
        ),
        (
            "Qwen3-0.6B",
            lambda: Qwen3YesNoCrossEncoder(
                env,
                model_id=QWEN3_06B_ID,
                revision=QWEN3_06B_REV,
                instruction=Qwen3YesNoCrossEncoder.CIVIC_INSTRUCT,
                batch_size=8,
            ),
            Qwen3YesNoCrossEncoder.GENERIC_INSTRUCT,
        ),
        (
            "mxbai-large-v2",
            lambda: MxbaiV2CrossEncoder(
                env, model_id=MXBAI_LARGE_V2_ID, revision=MXBAI_LARGE_V2_REV, batch_size=8
            ),
            None,
        ),
    ]

    for key, loader, alt_instr in specs:
        t_load0 = time.perf_counter()
        model = loader()
        load_s = round(time.perf_counter() - t_load0, 3)

        fam_ms_30: list[float] = []
        for pool in primary_pools:
            pairs = [(p.query_text, p.document_text) for p in pool.pairs]
            if env.device == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            model.score_pairs(pairs)
            if env.device == "cuda":
                torch.cuda.synchronize()
            fam_ms_30.append((time.perf_counter() - t0) * 1000.0)

        warm = np.asarray(fam_ms_30[1:], dtype=np.float64)
        gpu_stats[key] = {
            "model_load_s": load_s,
            "peak_vram_mib": round(float(model.peak_vram_mib), 1),
            "top30_cold_fam0_ms": round(fam_ms_30[0], 1),
            "top30_warm_mean_ms": round(float(np.mean(warm)), 1),
            "top30_warm_p50_ms": round(float(np.percentile(warm, 50)), 1),
            "top30_warm_p95_ms": round(float(np.percentile(warm, 95)), 1),
            "top30_warm_max_ms": round(float(np.max(warm)), 1),
            "top20_scaled_warm_p50_ms": round(float(np.percentile(warm, 50)) * (20.0 / 30.0), 1),
            "top20_scaled_warm_p95_ms": round(float(np.percentile(warm, 95)) * (20.0 / 30.0), 1),
        }

        for pool_name, plist in extra_pools.items():
            extra_scores[(pool_name, key)] = {
                pool.family_id: model.score_pairs(
                    [(p.query_text, p.document_text) for p in pool.pairs]
                )
                for pool in plist
            }
            if alt_instr is not None and isinstance(model, Qwen3YesNoCrossEncoder):
                extra_scores[(pool_name, "Qwen3-0.6B-Generic")] = {
                    pool.family_id: model.score_pairs(
                        [(p.query_text, p.document_text) for p in pool.pairs],
                        instruction_override=alt_instr,
                    )
                    for pool in plist
                }

        del model
        release_gpu_memory(env.device)

    return gpu_stats, extra_scores


def _measure_full_path_cpu_latency(
    bench_corpus: BenchmarkCorpus,
    kept_by_vid: dict[str, frozenset[str]],
    e5_spec: Any,
) -> dict[str, Any]:
    """Measure full single-investigation analysis path on CPU vs. 10.0s worker budget."""
    from sentence_transformers import SentenceTransformer

    from civiscope_api.retrieval import l2_normalize

    sample_fams = bench_corpus.families[:3]

    t_e5_0 = time.perf_counter()
    e5_cpu = SentenceTransformer(
        e5_spec.model_id, revision=e5_spec.revision, local_files_only=True, device="cpu"
    )
    e5_load_s = round(time.perf_counter() - t_e5_0, 3)

    stage1_timings: list[dict[str, Any]] = []
    sample_pairs_by_fam: dict[str, list[tuple[str, str]]] = {}

    for fam in sample_fams:
        t0 = time.perf_counter()
        s_chunks = chunk_with_kept_ids([fam.seed.artifact], kept_by_vid)
        c_chunks = chunk_with_kept_ids([c.artifact for c in fam.candidates], kept_by_vid)
        q_vecs = l2_normalize(
            e5_cpu.encode(
                [f"{e5_spec.query_prefix}{c.text}" for c in s_chunks],
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        )
        p_vecs = l2_normalize(
            e5_cpu.encode(
                [f"{e5_spec.passage_prefix}{c.text}" for c in c_chunks],
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        )
        t_e5_done = time.perf_counter()

        bm25 = bm25s.BM25(method="lucene", k1=1.2, b=0.75)
        bm25.index(
            bm25s.tokenize(
                [c.text for c in c_chunks],
                stopwords=None,
                token_pattern=r"(?u)\w+",
                show_progress=False,
            ),
            show_progress=False,
        )
        idxs, scs = bm25.retrieve(
            bm25s.tokenize(
                [c.text for c in s_chunks],
                stopwords=None,
                token_pattern=r"(?u)\w+",
                show_progress=False,
            ),
            k=len(c_chunks),
            show_progress=False,
        )
        bm25_mat = np.zeros((len(s_chunks), len(c_chunks)), dtype=np.float64)
        bm25_mat[np.arange(len(s_chunks))[:, None], idxs] = scs
        e5_mat = np.clip((q_vecs @ p_vecs.T).astype(np.float64), -1.0, 1.0)
        r_bm25 = _rank_matrix_lex(bm25_mat, s_chunks, c_chunks)
        r_e5 = _rank_matrix_lex(e5_mat, s_chunks, c_chunks)
        rrf_mat = (1.0 / (60.0 + r_bm25)) + (1.0 / (60.0 + r_e5))
        flat_order = np.argsort(-rrf_mat.ravel(), kind="mergesort")
        doc_counts: dict[str, int] = defaultdict(int)
        pairs: list[tuple[str, str]] = []
        for flat_idx in flat_order:
            s_i, c_i = divmod(int(flat_idx), len(c_chunks))
            vid = c_chunks[c_i].version_id
            if doc_counts[vid] >= 2:
                continue
            doc_counts[vid] += 1
            pairs.append((s_chunks[s_i].text, c_chunks[c_i].text))
            if len(pairs) >= 30:
                break
        t_s1_done = time.perf_counter()
        sample_pairs_by_fam[fam.family_id] = pairs
        stage1_timings.append(
            {
                "family_id": fam.family_id,
                "docs": len(fam.documents),
                "chunks": len(s_chunks) + len(c_chunks),
                "pool_pairs": len(pairs),
                "e5_encode_ms": round((t_e5_done - t0) * 1000.0, 1),
                "bm25_rrf_ms": round((t_s1_done - t_e5_done) * 1000.0, 1),
            }
        )

    del e5_cpu

    # CPU reranker timings: BGE-v2-m3 (18 pairs in-family / up to 30 pairs) & Qwen3-0.6B
    # Also test a synthetic 30-pair batch (taken from pooled Top-30) to bound worst-case 30 pairs.
    pooled_30_pairs = (
        sample_pairs_by_fam[sample_fams[0].family_id]
        + sample_pairs_by_fam[sample_fams[1].family_id]
    )[:30]

    cpu_results: dict[str, Any] = {
        "worker_analysis_timeout_s": 10.0,
        "e5_cpu_load_s": e5_load_s,
        "single_family_stage1_samples": stage1_timings,
        "rerankers_cpu": {},
    }

    # BGE-v2-m3 CPU
    bge_snap = ensure_model_cached(BGE_V2_M3_ID, revision=BGE_V2_M3_REV)
    t_b0 = time.perf_counter()
    bge_tok = AutoTokenizer.from_pretrained(str(bge_snap), trust_remote_code=False)
    bge_mod = AutoModelForSequenceClassification.from_pretrained(
        str(bge_snap), trust_remote_code=False, use_safetensors=True, dtype=torch.float32
    ).eval()
    bge_load_s = round(time.perf_counter() - t_b0, 3)

    bge_fam_ms: list[float] = []
    with torch.inference_mode():
        for fam in sample_fams:
            ps = sample_pairs_by_fam[fam.family_id]
            t0 = time.perf_counter()
            for i in range(0, len(ps), 8):
                enc = bge_tok(
                    [[q, d] for q, d in ps[i : i + 8]],
                    padding=True,
                    truncation=True,
                    max_length=512,
                    return_tensors="pt",
                )
                _ = torch.sigmoid(bge_mod(**enc).logits.view(-1))
            bge_fam_ms.append((time.perf_counter() - t0) * 1000.0)
        t30 = time.perf_counter()
        for i in range(0, len(pooled_30_pairs), 8):
            enc = bge_tok(
                [[q, d] for q, d in pooled_30_pairs[i : i + 8]],
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            _ = torch.sigmoid(bge_mod(**enc).logits.view(-1))
        bge_30_ms = round((time.perf_counter() - t30) * 1000.0, 1)
    del bge_mod, bge_tok

    s1_warm_ms = float(np.mean([x["e5_encode_ms"] + x["bm25_rrf_ms"] for x in stage1_timings[1:]]))
    cpu_results["rerankers_cpu"]["BGE-v2-m3"] = {
        "model_load_s": bge_load_s,
        "in_family_rerank_ms": [round(x, 1) for x in bge_fam_ms],
        "rerank_30_pairs_ms": bge_30_ms,
        "est_full_path_30_pairs_s": round((s1_warm_ms + bge_30_ms) / 1000.0, 2),
        "fits_10s_worker_budget": (s1_warm_ms + bge_30_ms) < 10_000.0,
    }

    # Qwen3-0.6B CPU (time 1 family + 30 pairs)
    q_snap = ensure_model_cached(QWEN3_06B_ID, revision=QWEN3_06B_REV)
    t_q0 = time.perf_counter()
    q_tok = AutoTokenizer.from_pretrained(str(q_snap), padding_side="left", trust_remote_code=False)
    if q_tok.pad_token is None:
        q_tok.pad_token = q_tok.eos_token
    q_mod = AutoModelForCausalLM.from_pretrained(
        str(q_snap), trust_remote_code=False, use_safetensors=True, dtype=torch.float32
    ).eval()
    q_load_s = round(time.perf_counter() - t_q0, 3)

    pref_ids = q_tok.encode(Qwen3YesNoCrossEncoder._PREFIX, add_special_tokens=False)
    suff_ids = q_tok.encode(Qwen3YesNoCrossEncoder._SUFFIX, add_special_tokens=False)
    budget = 1024 - len(pref_ids) - len(suff_ids)

    def _score_qwen_cpu(ps: list[tuple[str, str]], tok: Any, mod: Any) -> float:
        t0 = time.perf_counter()
        with torch.inference_mode():
            for i in range(0, len(ps), 4):
                chunk = ps[i : i + 4]
                fmt = [
                    f"<Instruct>: {Qwen3YesNoCrossEncoder.CIVIC_INSTRUCT}\n"
                    f"<Query>: {q}\n<Document>: {d}"
                    for q, d in chunk
                ]
                raw_enc = tok(
                    fmt, padding=False, truncation=True, max_length=budget, add_special_tokens=False
                )
                wrapped = [{"input_ids": pref_ids + ids + suff_ids} for ids in raw_enc["input_ids"]]
                padded = tok.pad(wrapped, padding=True, return_tensors="pt")
                _ = mod(**padded, logits_to_keep=1).logits[:, -1, :]
        return round((time.perf_counter() - t0) * 1000.0, 1)

    q_fam0_ms = _score_qwen_cpu(sample_pairs_by_fam[sample_fams[0].family_id], q_tok, q_mod)
    q_30_ms = _score_qwen_cpu(pooled_30_pairs, q_tok, q_mod)
    del q_mod, q_tok

    cpu_results["rerankers_cpu"]["Qwen3-0.6B"] = {
        "model_load_s": q_load_s,
        "in_family_fam0_rerank_ms": q_fam0_ms,
        "rerank_30_pairs_ms": q_30_ms,
        "est_full_path_30_pairs_s": round((s1_warm_ms + q_30_ms) / 1000.0, 2),
        "fits_10s_worker_budget": (s1_warm_ms + q_30_ms) < 10_000.0,
    }
    return cpu_results


def _export_parity_fixtures(
    env: RuntimeEnv,
    train_corpus: BenchmarkCorpus,
    bench_corpus: BenchmarkCorpus,
    bench_raw_pools: list[FrozenFamilyPool],
    bench_dom_pools: list[FrozenFamilyPool],
) -> dict[str, Any]:
    """Export static train_9 S0-C parity fixture and content-addressed bench_20 pool fixture."""
    from civiscope_api.contracts import sha256_digest

    # 1. Static train_9 S0-C decisions fixture (excluding ville_a)
    s0_dom_train = run_deterministic_cleaner(train_corpus, "dom_2026")
    train_rows: list[dict[str, Any]] = []
    for fam in train_corpus.families:
        assert_not_holdout(fam.family_id)
        for doc in fam.documents:
            vid = doc.artifact.version_id
            for prof in train_corpus.dom_profiles[vid]:
                dec = s0_dom_train.decisions[(vid, prof.passage_id)]
                is_metrics_lit = (
                    not dec.kept
                    and dec.reason == "synthetic_or_widget_banner"
                    and prof.text.strip().casefold() == "metrics"
                )
                train_rows.append(
                    {
                        "family_id": fam.family_id,
                        "item_id": doc.item_id,
                        "role": doc.role,
                        "source_url": doc.artifact.source_url,
                        "passage_index": prof.index,
                        "start": prof.start,
                        "end": prof.end,
                        "block_tag": prof.block_tag,
                        "kept_s0c_notebook": dec.kept,
                        "reason_s0c_notebook": dec.reason,
                        "metrics_literal_exception": is_metrics_lit,
                        "kept_production_without_metrics": True if is_metrics_lit else dec.kept,
                    }
                )
    train_fixture_path = env.artifacts_dir / "parity_train9_s0c_decisions.json"
    train_fixture_payload = {
        "corpus": "train_9",
        "excluded_splits": ["ville_a"],
        "total_families": len(train_corpus.families),
        "total_documents": len(train_corpus.documents),
        "total_passages": len(train_rows),
        "metrics_literal_exceptions": sum(1 for r in train_rows if r["metrics_literal_exception"]),
        "decisions": train_rows,
    }
    train_fixture_path.write_text(json.dumps(train_fixture_payload, indent=2), encoding="utf-8")

    # 2. Content-addressed bench_20 pooled (raw and dom_2026) Top-30 pool parity fixture
    pool_records: list[dict[str, Any]] = []
    for cleaning_arm, plist in (("raw", bench_raw_pools), ("dom_2026", bench_dom_pools)):
        for pool in plist:
            pool_records.append(
                {
                    "dataset": pool.dataset,
                    "scope": pool.scope,
                    "cleaning_arm": cleaning_arm,
                    "family_id": pool.family_id,
                    "seed_version_id": pool.seed_version_id,
                    "pairs": [
                        {
                            "rank": p.rrf_rank,
                            "source_version_id": p.source_version_id,
                            "source_start": p.source_span.start,
                            "source_end": p.source_span.end,
                            "target_version_id": p.target_version_id,
                            "target_start": p.target_span.start,
                            "target_end": p.target_span.end,
                            "bm25_rank": p.bm25_rank,
                            "e5_rank": p.e5_rank,
                            "rrf_score": p.rrf_score,
                        }
                        for p in pool.pairs
                    ],
                }
            )
    canonical_bytes = json.dumps(pool_records, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    content_sha = sha256_digest(canonical_bytes)
    pools_fixture_path = env.artifacts_dir / "parity_bench20_pools.json"
    pools_fixture_path.write_text(
        json.dumps(
            {
                "content_sha256": content_sha,
                "chunk_size": 1000,
                "chunk_overlap": 150,
                "bm25_index_scope": "candidates_only_seed_excluded",
                "rrf_k": 60,
                "per_doc_cap": 2,
                "top_n": 30,
                "pools": pool_records,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {
        "train9_s0c_fixture": str(train_fixture_path.name),
        "train9_total_passages": len(train_rows),
        "train9_metrics_literal_exceptions": train_fixture_payload["metrics_literal_exceptions"],
        "bench20_pools_fixture": str(pools_fixture_path.name),
        "bench20_pools_content_sha256": content_sha,
    }


def _build_per_family_raw_ranks(
    bench_corpus: BenchmarkCorpus,
    primary_pools: list[FrozenFamilyPool],
    stage2_cache: dict[str, Any],
) -> dict[str, Any]:
    """Export raw per-family ranked candidate lists and scores for issue_47_local_verdict.json."""
    fam_by_id = {f.family_id: f for f in bench_corpus.families}
    models_to_export: dict[str, dict[str, list[float]]] = {
        "1b: E5-small": {p.family_id: [float(x.e5_score) for x in p.pairs] for p in primary_pools},
        "2: BM25 + E5 Pair-RRF": {
            p.family_id: [float(x.rrf_score) for x in p.pairs] for p in primary_pools
        },
    }
    cache_map = {
        "3: BGE-reranker-v2-m3 (0.57B)": f"BGE-v2-m3@{BGE_V2_M3_REV[:12]}",
        "4a: Qwen3-Reranker-0.6B (Civic)": f"Qwen3-0.6B@{QWEN3_06B_REV[:12]}",
        "4b: Qwen3-Reranker-0.6B (Generic)": f"Qwen3-0.6B-Generic@{QWEN3_06B_REV[:12]}",
        "5: mxbai-rerank-large-v2 (1.5B RL)": f"mxbai-large-v2@{MXBAI_LARGE_V2_REV[:12]}",
    }
    for arm_lbl, needle in cache_map.items():
        match = next(
            (
                v["scores"]
                for k, v in stage2_cache.items()
                if f"::{needle}::bench_20::dom_2026" in k
            ),
            None,
        )
        if match is not None:
            models_to_export[arm_lbl] = match

    per_depth: dict[str, Any] = {}
    for top_n in (20, 30):
        arm_out: dict[str, Any] = {}
        for arm_lbl, sc_map in models_to_export.items():
            rep = evaluate_scored_pools(arm_lbl, bench_corpus, primary_pools, sc_map, top_n=top_n)
            fam_entries: list[dict[str, Any]] = []
            for idx, pool in enumerate(primary_pools):
                fam = fam_by_id[pool.family_id]
                best_doc: dict[str, tuple[float, Stage1Pair]] = {}
                for pair, sc in zip(
                    pool.pairs[:top_n], sc_map[pool.family_id][:top_n], strict=True
                ):
                    prev = best_doc.get(pair.target_version_id)
                    if prev is None or float(sc) > prev[0]:
                        best_doc[pair.target_version_id] = (float(sc), pair)
                ranked = sorted(best_doc.items(), key=lambda kv: (-kv[1][0], kv[0]))
                fam_entries.append(
                    {
                        "family_id": fam.family_id,
                        "sem_ndcg5": round(float(rep["_per_family_sem_ndcg5"][idx]), 6),
                        "graded_ndcg5": round(float(rep["_per_family_all_ndcg5"][idx]), 6),
                        "sem_mrr": round(float(rep["_per_family_sem_mrr"][idx]), 6),
                        "ranked_top10": [
                            {
                                "rank": rk,
                                "target_version_id": vid,
                                "role": pair.target_role,
                                "label": pair.target_label.value,
                                "score": round(sc, 6),
                            }
                            for rk, (vid, (sc, pair)) in enumerate(ranked[:10], start=1)
                        ],
                    }
                )
            arm_out[arm_lbl] = fam_entries
        per_depth[f"top_{top_n}"] = arm_out
    return per_depth


def main() -> None:
    env = configure_runtime()
    print(f"Device: {env.gpu_name} | {env.total_vram_mib:.0f} MiB | {env.dtype}")
    train_corpus = load_training_corpus(env)
    bench_corpus = materialize_benchmark_corpus(env)
    e5_spec, e5_encode = load_e5_encoder()

    # 1. Repetition-scope ablation on train_9 and bench_20
    print("\n=== 1. Repetition-Scope Ablation (pooled vs. per_family vs. disabled) ===")
    rep_ablation: dict[str, Any] = {}
    bench_kept_by_scope: dict[str, dict[str, frozenset[str]]] = {}
    for ds_name, corp in (("train_9", train_corpus), ("bench_20", bench_corpus)):
        base_kept, base_dec = _run_s0c_variant(corp, rep_scope="pooled", drop_metrics_literal=True)
        ds_res: dict[str, Any] = {}
        for label, scope_arg, drop_met in (
            ("pooled_baseline", "pooled", True),
            ("pooled_no_metrics_literal", "pooled", False),
            ("per_family_no_metrics", "per_family", False),
            ("disabled_no_metrics", "disabled", False),
        ):
            kept_map, dec_map = _run_s0c_variant(
                corp, rep_scope=scope_arg, drop_metrics_literal=drop_met
            )
            diffs: list[dict[str, Any]] = []
            for doc in corp.documents:
                vid = doc.artifact.version_id
                for p in corp.dom_profiles[vid]:
                    b_k, b_r = base_dec[(vid, p.passage_id)]
                    c_k, c_r = dec_map[(vid, p.passage_id)]
                    if b_k != c_k:
                        diffs.append(
                            {
                                "family_id": doc.family_id,
                                "item_id": doc.item_id,
                                "passage_id": p.passage_id,
                                "tag": p.block_tag,
                                "text": p.text[:80],
                                "pooled_decision": f"{b_k}:{b_r}",
                                "variant_decision": f"{c_k}:{c_r}",
                            }
                        )
            pools = build_stage1_pools(
                corp, kept_map, e5_spec, e5_encode, scope="pooled", cleaning_arm=label
            )
            e5_sc = {p.family_id: [float(x.e5_score) for x in p.pairs] for p in pools}
            rrf_sc = {p.family_id: [float(x.rrf_score) for x in p.pairs] for p in pools}
            e5_rep = evaluate_scored_pools("E5-small", corp, pools, e5_sc, top_n=20)
            rrf_rep = evaluate_scored_pools("Pair-RRF", corp, pools, rrf_sc, top_n=20)
            ds_res[label] = {
                "kept_passages": sum(len(v) for v in kept_map.values()),
                "total_passages": corp.total_passages,
                "decision_flips_vs_pooled": len(diffs),
                "flipped_passages": diffs[:15],
                "sem_recall_at_20": round(float(np.mean([p.sem_survival[20] for p in pools])), 4),
                "sem_recall_at_30": round(float(np.mean([p.sem_survival[30] for p in pools])), 4),
                "e5_sem_ndcg5_top20": e5_rep["Sem nDCG@5"],
                "rrf_sem_ndcg5_top20": rrf_rep["Sem nDCG@5"],
            }
            if ds_name == "bench_20":
                bench_kept_by_scope[label] = kept_map
            print(
                f"  {ds_name} | {label:26s} | kept={ds_res[label]['kept_passages']:4d} | "
                f"flips={len(diffs):3d} | R@20={ds_res[label]['sem_recall_at_20']:.4f} | "
                f"R@30={ds_res[label]['sem_recall_at_30']:.4f} | E5={e5_rep['Sem nDCG@5']:.4f}"
            )
        rep_ablation[ds_name] = ds_res

    # 2. Stage-1 pool generation comparison on bench_20 (dom_2026)
    print("\n=== 2. Stage-1 Pool Generation Comparison (bench_20, S0-C, Top-30, cap=2) ===")
    bench_dom = run_deterministic_cleaner(bench_corpus, "dom_2026")
    bench_raw = run_deterministic_cleaner(bench_corpus, "raw")
    bench_raw_pools = build_stage1_pools(
        bench_corpus, bench_raw.kept_by_vid, e5_spec, e5_encode, scope="pooled", cleaning_arm="raw"
    )
    pool_variants = {
        mode: _build_custom_stage1_pools(
            bench_corpus, bench_dom.kept_by_vid, e5_spec, e5_encode, mode=mode
        )
        for mode in ("rrf_equal", "e5_only", "e5_weighted_80_20")
    }
    for mode, plist in pool_variants.items():
        print(
            f"  {mode:18s} | Sem R@10={np.mean([p.sem_survival[10] for p in plist]):.4f} | "
            f"R@20={np.mean([p.sem_survival[20] for p in plist]):.4f} | "
            f"R@30={np.mean([p.sem_survival[30] for p in plist]):.4f} | "
            f"All R@20={np.mean([p.all_survival[20] for p in plist]):.4f}"
        )

    # Also build per_family / disabled pools if any flips occurred on bench_20
    extra_pools_to_score: dict[str, list[FrozenFamilyPool]] = {
        "e5_only": pool_variants["e5_only"],
        "e5_weighted_80_20": pool_variants["e5_weighted_80_20"],
    }
    for lbl in ("per_family_no_metrics", "disabled_no_metrics"):
        if rep_ablation["bench_20"][lbl]["decision_flips_vs_pooled"] > 0:
            extra_pools_to_score[f"rep_{lbl}"] = build_stage1_pools(
                bench_corpus,
                bench_kept_by_scope[lbl],
                e5_spec,
                e5_encode,
                scope="pooled",
                cleaning_arm=lbl,
            )

    # 3. Truncation accounting
    print("\n=== 3. Truncation Accounting (bench_20, S0-C) ===")
    truncation_stats = _count_truncations(pool_variants["rrf_equal"])
    print(json.dumps(truncation_stats, indent=2))

    # 4. GPU latency breakdown (load, cold fam-0, warm p50/p95/mean) + score Stage-1 pool variants
    print("\n=== 4. GPU Latency Breakdown & Stage-1 Pool Variant Reranking ===")
    gpu_latency, extra_scores = _measure_gpu_latency_and_score_pools(
        env, pool_variants["rrf_equal"], extra_pools_to_score
    )
    print(json.dumps(gpu_latency, indent=2))

    # Evaluate Stage-1 pool variants against rrf_equal using cached rrf_equal scores
    stage2_cache = json.loads(
        (env.artifacts_dir / "stage2a_curated_scores.json").read_text(encoding="utf-8")
    )
    rrf_scores_by_key = {
        "BGE-v2-m3": next(
            v["scores"]
            for k, v in stage2_cache.items()
            if f"::BGE-v2-m3@{BGE_V2_M3_REV[:12]}::bench_20::dom_2026" in k
        ),
        "Qwen3-0.6B": next(
            v["scores"]
            for k, v in stage2_cache.items()
            if f"::Qwen3-0.6B@{QWEN3_06B_REV[:12]}::bench_20::dom_2026" in k
        ),
        "Qwen3-0.6B-Generic": next(
            v["scores"]
            for k, v in stage2_cache.items()
            if f"::Qwen3-0.6B-Generic@{QWEN3_06B_REV[:12]}::bench_20::dom_2026" in k
        ),
        "mxbai-large-v2": next(
            v["scores"]
            for k, v in stage2_cache.items()
            if f"::mxbai-large-v2@{MXBAI_LARGE_V2_REV[:12]}::bench_20::dom_2026" in k
        ),
    }

    stage1_comparison: dict[str, Any] = {
        "pool_recall": {
            mode: {
                "sem_recall_10": round(float(np.mean([p.sem_survival[10] for p in plist])), 4),
                "sem_recall_20": round(float(np.mean([p.sem_survival[20] for p in plist])), 4),
                "sem_recall_30": round(float(np.mean([p.sem_survival[30] for p in plist])), 4),
                "all_recall_20": round(float(np.mean([p.all_survival[20] for p in plist])), 4),
                "all_recall_30": round(float(np.mean([p.all_survival[30] for p in plist])), 4),
            }
            for mode, plist in pool_variants.items()
        },
        "reranker_outcomes": [],
    }
    for top_n in (20, 30):
        for m_key in ("BGE-v2-m3", "Qwen3-0.6B", "Qwen3-0.6B-Generic", "mxbai-large-v2"):
            base_rep = evaluate_scored_pools(
                m_key,
                bench_corpus,
                pool_variants["rrf_equal"],
                rrf_scores_by_key[m_key],
                top_n=top_n,
            )
            base_sem = np.asarray(base_rep["_per_family_sem_ndcg5"], dtype=np.float64)
            base_grd = np.asarray(base_rep["_per_family_all_ndcg5"], dtype=np.float64)
            row: dict[str, Any] = {
                "top_n": top_n,
                "model": m_key,
                "rrf_equal_sem": base_rep["Sem nDCG@5"],
                "rrf_equal_graded": base_rep["All Graded nDCG@5"],
                "rrf_equal_xlang": base_rep["XLang Hits@5"],
            }
            for mode in ("e5_only", "e5_weighted_80_20"):
                rep = evaluate_scored_pools(
                    m_key,
                    bench_corpus,
                    pool_variants[mode],
                    extra_scores[(mode, m_key)],
                    top_n=top_n,
                )
                d_sem = np.asarray(rep["_per_family_sem_ndcg5"], dtype=np.float64) - base_sem
                d_grd = np.asarray(rep["_per_family_all_ndcg5"], dtype=np.float64) - base_grd
                ci_lo, ci_hi = bootstrap_ci_95(d_sem)
                row[f"{mode}_sem"] = rep["Sem nDCG@5"]
                row[f"{mode}_graded"] = rep["All Graded nDCG@5"]
                row[f"{mode}_xlang"] = rep["XLang Hits@5"]
                row[f"{mode}_sem_delta_vs_rrf"] = round(float(np.mean(d_sem)), 4)
                row[f"{mode}_sem_ci95"] = f"[{ci_lo:+.4f}, {ci_hi:+.4f}]"
                row[f"{mode}_sem_exact_p"] = round(exact_fisher_sign_flip_pvalue(d_sem), 6)
                row[f"{mode}_graded_delta_vs_rrf"] = round(float(np.mean(d_grd)), 4)
                row[f"{mode}_graded_exact_p"] = round(exact_fisher_sign_flip_pvalue(d_grd), 6)
            stage1_comparison["reranker_outcomes"].append(row)
            e5_str = (
                f"{row['e5_only_sem']:.4f} ({row['e5_only_xlang']}, "
                f"d={row['e5_only_sem_delta_vs_rrf']:+.4f}, p={row['e5_only_sem_exact_p']:.4f})"
            )
            w_str = (
                f"{row['e5_weighted_80_20_sem']:.4f} ({row['e5_weighted_80_20_xlang']}, "
                f"d={row['e5_weighted_80_20_sem_delta_vs_rrf']:+.4f}, "
                f"p={row['e5_weighted_80_20_sem_exact_p']:.4f})"
            )
            print(
                f"  Top-{top_n} | {m_key:18s} | "
                f"RRF={row['rrf_equal_sem']:.4f} ({row['rrf_equal_xlang']}) | "
                f"E5-only={e5_str} | E5-80/20={w_str}"
            )

    # Also report repetition-scope reranker deltas if any bench_20 flips occurred
    rep_reranker_deltas: list[dict[str, Any]] = []
    for lbl in ("per_family_no_metrics", "disabled_no_metrics"):
        pkey = f"rep_{lbl}"
        if pkey not in extra_pools_to_score:
            continue
        for m_key in ("BGE-v2-m3", "Qwen3-0.6B"):
            rep = evaluate_scored_pools(
                m_key,
                bench_corpus,
                extra_pools_to_score[pkey],
                extra_scores[(pkey, m_key)],
                top_n=20,
            )
            rep_reranker_deltas.append(
                {
                    "rep_scope": lbl,
                    "model": m_key,
                    "sem_ndcg5_top20": rep["Sem nDCG@5"],
                    "graded_ndcg5_top20": rep["All Graded nDCG@5"],
                    "xlang_top20": rep["XLang Hits@5"],
                }
            )

    # 5. Full-path CPU latency benchmark
    print("\n=== 5. Full-Path CPU Latency Check (Single Family + 30 Pairs vs. 10.0s Budget) ===")
    cpu_latency = _measure_full_path_cpu_latency(bench_corpus, bench_dom.kept_by_vid, e5_spec)
    print(json.dumps(cpu_latency, indent=2))

    # 6. Export parity fixtures and enrich issue_47_local_verdict.json
    print("\n=== 6. Exporting Parity Fixtures & Updating Verdict Telemetry ===")
    parity_meta = _export_parity_fixtures(
        env, train_corpus, bench_corpus, bench_raw_pools, pool_variants["rrf_equal"]
    )
    per_family_raw_ranks = _build_per_family_raw_ranks(
        bench_corpus, pool_variants["rrf_equal"], stage2_cache
    )

    phase0_path = env.artifacts_dir / "phase0_pre_m3_diagnostics.json"
    phase0_payload = {
        "gpu": env.gpu_name,
        "repetition_scope_ablation": rep_ablation,
        "repetition_scope_reranker_deltas": rep_reranker_deltas,
        "stage1_pool_comparison": stage1_comparison,
        "truncation_accounting": truncation_stats,
        "gpu_latency_breakdown": gpu_latency,
        "full_path_cpu_latency": cpu_latency,
        "parity_fixtures": parity_meta,
    }
    phase0_path.write_text(json.dumps(phase0_payload, indent=2), encoding="utf-8")

    # Enrich issue_47_local_verdict.json with the previously missing #47 telemetry fields
    verdict_path = env.artifacts_dir / "issue_47_local_verdict.json"
    verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
    verdict["truncation_accounting"] = truncation_stats
    verdict["gpu_latency_breakdown"] = gpu_latency
    verdict["full_path_cpu_latency"] = cpu_latency
    verdict["per_family_raw_ranks"] = per_family_raw_ranks
    verdict["parity_fixtures"] = parity_meta
    verdict_path.write_text(json.dumps(verdict, indent=2), encoding="utf-8")

    print(f"\nSaved Phase-0 diagnostics : {phase0_path}")
    print(f"Updated verdict telemetry : {verdict_path}")
    print(f"Exported parity fixtures  : {parity_meta}")


if __name__ == "__main__":
    main()
