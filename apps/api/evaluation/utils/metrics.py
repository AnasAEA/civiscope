"""Unified IR evaluation metrics, calibration diagnostics, and exact randomization statistics."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import bm25s
import numpy as np

from civiscope_api.retrieval import CandidateLabel, EncoderSpec, l2_normalize

from .cleaners import CleaningResult, find_primary_headline_id
from .corpus import BenchmarkCorpus
from .stage1 import (
    ALL_POSITIVES,
    SEMANTIC_POSITIVES,
    FrozenFamilyPool,
    Stage1Pair,
    chunk_with_kept_ids,
)

GRADED_GAINS: dict[CandidateLabel, int] = {
    CandidateLabel.PARAPHRASE: 3,
    CandidateLabel.CROSS_LANGUAGE: 3,
    CandidateLabel.SYNDICATION: 2,
}


def binary_ndcg(ranked_vids: list[str], pos_vids: frozenset[str], k: int = 5) -> float:
    if not pos_vids:
        return 0.0
    dcg = sum(1.0 / math.log2(i + 2) for i, vid in enumerate(ranked_vids[:k]) if vid in pos_vids)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(k, len(pos_vids))))
    return dcg / idcg if idcg > 0 else 0.0


def graded_ndcg(ranked_vids: list[str], fam_labels: dict[str, CandidateLabel], k: int = 5) -> float:
    gains = sorted(
        (GRADED_GAINS.get(lbl, 0) for lbl in fam_labels.values() if GRADED_GAINS.get(lbl, 0) > 0),
        reverse=True,
    )
    if not gains:
        return 0.0
    dcg = sum(
        ((2 ** GRADED_GAINS.get(fam_labels.get(vid, CandidateLabel.UNRELATED), 0)) - 1)
        / math.log2(i + 2)
        for i, vid in enumerate(ranked_vids[:k])
    )
    idcg = sum(((2**g) - 1) / math.log2(i + 2) for i, g in enumerate(gains[:k]))
    return dcg / idcg if idcg > 0 else 0.0


def reciprocal_rank(ranked_vids: list[str], pos_vids: frozenset[str]) -> float:
    for i, vid in enumerate(ranked_vids, start=1):
        if vid in pos_vids:
            return 1.0 / i
    return 0.0


def binary_auroc(pos_scores: list[float], neg_scores: list[float]) -> float:
    if not pos_scores or not neg_scores:
        return 0.5
    wins = sum(1.0 if p > n else (0.5 if p == n else 0.0) for p in pos_scores for n in neg_scores)
    return round(wins / (len(pos_scores) * len(neg_scores)), 4)


def compute_ece_and_brier(
    probs: list[float], labels: list[int], n_bins: int = 10
) -> tuple[float, float]:
    if not probs:
        return 0.0, 0.0
    p_arr = np.clip(np.asarray(probs, dtype=np.float64), 0.0, 1.0)
    y_arr = np.asarray(labels, dtype=np.float64)
    brier = float(np.mean((p_arr - y_arr) ** 2))
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for b_i in range(n_bins):
        mask = (p_arr >= bins[b_i]) & (
            p_arr <= bins[b_i + 1] if b_i == n_bins - 1 else p_arr < bins[b_i + 1]
        )
        if np.any(mask):
            ece += (np.sum(mask) / len(p_arr)) * abs(
                float(np.mean(p_arr[mask])) - float(np.mean(y_arr[mask]))
            )
    return round(ece, 4), round(brier, 4)


def count_dropped_headlines(corpus: BenchmarkCorpus, kept_by_vid: dict[str, frozenset[str]]) -> int:
    dropped = 0
    for d in corpus.documents:
        if d.label not in ALL_POSITIVES and d.role != "seed":
            continue
        ph = find_primary_headline_id(list(corpus.dom_profiles[d.artifact.version_id]))
        if ph is not None and ph not in kept_by_vid[d.artifact.version_id]:
            dropped += 1
    return dropped


def evaluate_stage0_cleaning(
    corpus: BenchmarkCorpus,
    cleaning_results: list[CleaningResult],
    e5_spec: EncoderSpec,
    e5_encode: Callable[[list[str]], np.ndarray],
) -> list[dict[str, Any]]:
    """Evaluate all Stage-0 cleaning arms on BM25 and E5-small under in-family and pooled scopes."""
    rows: list[dict[str, Any]] = []
    all_cand_arts = [c.artifact for f in corpus.families for c in f.candidates]
    raw_total = corpus.total_passages

    for arm in cleaning_results:
        kept_by_vid = arm.kept_by_vid
        kept_total = sum(len(kept_by_vid[d.artifact.version_id]) for d in corpus.documents)
        dropped_h = count_dropped_headlines(corpus, kept_by_vid)

        all_chunks = chunk_with_kept_ids([d.artifact for d in corpus.documents], kept_by_vid)
        q_vecs = l2_normalize(e5_encode([f"{e5_spec.query_prefix}{c.text}" for c in all_chunks]))
        p_vecs = l2_normalize(e5_encode([f"{e5_spec.passage_prefix}{c.text}" for c in all_chunks]))
        q_map = {
            (c.version_id, c.passage_id, c.chunk_index): qv
            for c, qv in zip(all_chunks, q_vecs, strict=True)
        }
        p_map = {
            (c.version_id, c.passage_id, c.chunk_index): pv
            for c, pv in zip(all_chunks, p_vecs, strict=True)
        }

        for scope in ("in_family", "pooled"):
            pooled_c_chunks = (
                chunk_with_kept_ids(all_cand_arts, kept_by_vid) if scope == "pooled" else []
            )
            pooled_bm25 = None
            if scope == "pooled" and pooled_c_chunks:
                pooled_bm25 = bm25s.BM25(method="lucene", k1=1.2, b=0.75)
                pooled_bm25.index(
                    bm25s.tokenize(
                        [c.text for c in pooled_c_chunks],
                        stopwords=None,
                        token_pattern=r"(?u)\w+",
                        show_progress=False,
                    ),
                    show_progress=False,
                )

            for retriever_kind in ("bm25", "e5_small"):
                sem_ndcgs, sem_mrrs, all_ndcgs = [], [], []
                xlang_hits_5, unrel_fp_5 = 0, 0

                for fam in corpus.families:
                    seed_art = fam.seed.artifact
                    fam_labels = {
                        c.artifact.version_id: c.label
                        for c in fam.candidates
                        if c.label is not None
                    }
                    s_chunks = chunk_with_kept_ids([seed_art], kept_by_vid)
                    c_chunks = (
                        chunk_with_kept_ids([c.artifact for c in fam.candidates], kept_by_vid)
                        if scope == "in_family"
                        else pooled_c_chunks
                    )

                    if retriever_kind == "bm25":
                        if scope == "in_family":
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
                        else:
                            assert pooled_bm25 is not None
                            bm25 = pooled_bm25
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
                        mat = np.zeros((len(s_chunks), len(c_chunks)), dtype=np.float64)
                        mat[np.arange(len(s_chunks))[:, None], idxs] = scs
                    else:
                        qs = np.stack(
                            [q_map[(c.version_id, c.passage_id, c.chunk_index)] for c in s_chunks]
                        )
                        ps = np.stack(
                            [p_map[(c.version_id, c.passage_id, c.chunk_index)] for c in c_chunks]
                        )
                        mat = (qs @ ps.T).astype(np.float64)

                    best_doc_score: dict[str, float] = {}
                    for s_i, s_ch in enumerate(s_chunks):
                        assert seed_art.supports(s_ch.span)
                        for c_i, c_ch in enumerate(c_chunks):
                            sc = float(mat[s_i, c_i])
                            if (
                                c_ch.version_id not in best_doc_score
                                or sc > best_doc_score[c_ch.version_id]
                            ):
                                best_doc_score[c_ch.version_id] = sc

                    ranked_vids = [
                        vid
                        for vid, _ in sorted(best_doc_score.items(), key=lambda kv: (-kv[1], kv[0]))
                    ]
                    sem_pos = frozenset(
                        vid for vid, lbl in fam_labels.items() if lbl in SEMANTIC_POSITIVES
                    )
                    all_pos = frozenset(
                        vid for vid, lbl in fam_labels.items() if lbl in ALL_POSITIVES
                    )
                    xlang_pos = frozenset(
                        vid
                        for vid, lbl in fam_labels.items()
                        if lbl is CandidateLabel.CROSS_LANGUAGE
                    )

                    sem_ndcgs.append(binary_ndcg(ranked_vids, sem_pos, k=5))
                    sem_mrrs.append(reciprocal_rank(ranked_vids, sem_pos))
                    all_ndcgs.append(binary_ndcg(ranked_vids, all_pos, k=5))
                    if any(vid in xlang_pos for vid in ranked_vids[:5]):
                        xlang_hits_5 += 1
                    unrel_fp_5 += sum(
                        1
                        for vid in ranked_vids[:5]
                        if fam_labels.get(vid, CandidateLabel.UNRELATED) is CandidateLabel.UNRELATED
                    )

                rows.append(
                    {
                        "Scope": scope,
                        "Retriever": retriever_kind,
                        "Cleaning Arm": arm.display_name,
                        "Kept Passages": f"{kept_total}/{raw_total} ({kept_total / raw_total:.0%})",
                        "Headlines Dropped": dropped_h,
                        "Sem nDCG@5": round(float(np.mean(sem_ndcgs)), 4),
                        "Sem MRR": round(float(np.mean(sem_mrrs)), 4),
                        "XLang Hits@5": f"{xlang_hits_5}/{len(corpus.families)}",
                        "All nDCG@5": round(float(np.mean(all_ndcgs)), 4),
                        "Unrel FP@5": unrel_fp_5,
                        "ms/doc": arm.mean_latency_ms_per_doc,
                    }
                )
    return rows


def evaluate_scored_pools(
    arm_name: str,
    corpus: BenchmarkCorpus,
    pools: list[FrozenFamilyPool],
    pair_scores_by_fam: dict[str, list[float]],
    *,
    top_n: int = 20,
    is_probability: bool = False,
    latency_ms_per_fam: float = 0.0,
    peak_vram_mib: float = 0.0,
) -> dict[str, Any]:
    """Score a retrieval or cross-encoder arm on frozen Stage-1 pools with full civic IR metrics."""
    art_lookup = {d.artifact.version_id: d.artifact for d in corpus.documents}
    per_fam_sem_ndcg: list[float] = []
    per_fam_sem_mrr: list[float] = []
    per_fam_all_ndcg: list[float] = []
    fr_mrrs, en_mrrs = [], []
    xlang_hits_5 = 0
    denial_r5, precursor_r5 = [], []
    unrel_fp_5 = 0
    cal_probs, cal_labels = [], []

    for fam, pool in zip(corpus.families, pools, strict=True):
        fam_labels = {c.artifact.version_id: c.label for c in fam.candidates if c.label is not None}
        sliced_pairs = pool.pairs[:top_n]
        sliced_scores = pair_scores_by_fam[fam.family_id][:top_n]

        best_doc: dict[str, tuple[float, Stage1Pair]] = {}
        for pair, sc in zip(sliced_pairs, sliced_scores, strict=True):
            assert art_lookup[pair.source_version_id].supports(pair.source_span)
            assert art_lookup[pair.target_version_id].supports(pair.target_span)
            if is_probability:
                cal_probs.append(float(sc))
                cal_labels.append(1 if pair.target_label in ALL_POSITIVES else 0)
            prev = best_doc.get(pair.target_version_id)
            if prev is None or float(sc) > prev[0]:
                best_doc[pair.target_version_id] = (float(sc), pair)

        ranked_vids = [
            vid for vid, _ in sorted(best_doc.items(), key=lambda kv: (-kv[1][0], kv[0]))
        ]
        sem_pos = frozenset(vid for vid, lbl in fam_labels.items() if lbl in SEMANTIC_POSITIVES)
        fr_pos = frozenset(
            vid for vid, lbl in fam_labels.items() if lbl is CandidateLabel.PARAPHRASE
        )
        en_pos = frozenset(
            vid for vid, lbl in fam_labels.items() if lbl is CandidateLabel.CROSS_LANGUAGE
        )
        den_ids = frozenset(vid for vid, lbl in fam_labels.items() if lbl is CandidateLabel.DENIAL)
        prec_ids = frozenset(
            vid for vid, lbl in fam_labels.items() if lbl is CandidateLabel.OLD_YEAR_OR_PLACE
        )

        per_fam_sem_ndcg.append(binary_ndcg(ranked_vids, sem_pos, k=5))
        per_fam_sem_mrr.append(reciprocal_rank(ranked_vids, sem_pos))
        per_fam_all_ndcg.append(graded_ndcg(ranked_vids, fam_labels, k=5))
        if fr_pos:
            fr_mrrs.append(reciprocal_rank(ranked_vids, fr_pos))
        if en_pos:
            en_mrrs.append(reciprocal_rank(ranked_vids, en_pos))
        if any(vid in en_pos for vid in ranked_vids[:5]):
            xlang_hits_5 += 1
        top5 = set(ranked_vids[:5])
        if den_ids:
            denial_r5.append(len(top5 & den_ids) / len(den_ids))
        if prec_ids:
            precursor_r5.append(len(top5 & prec_ids) / len(prec_ids))
        unrel_fp_5 += sum(
            1
            for vid in ranked_vids[:5]
            if fam_labels.get(vid, CandidateLabel.UNRELATED) is CandidateLabel.UNRELATED
        )

    ece, brier = (
        compute_ece_and_brier(cal_probs, cal_labels) if is_probability else (np.nan, np.nan)
    )
    fr_mean = float(np.mean(fr_mrrs)) if fr_mrrs else np.nan
    en_mean = float(np.mean(en_mrrs)) if en_mrrs else np.nan
    delta_xling = (
        abs(fr_mean - en_mean) if (not np.isnan(fr_mean) and not np.isnan(en_mean)) else np.nan
    )
    pairs_per_sec = (
        round((top_n * 1000.0) / latency_ms_per_fam, 1) if latency_ms_per_fam > 0 else np.nan
    )

    return {
        "Dataset": pools[0].dataset,
        "Cleaning": pools[0].cleaning_arm,
        "Top-N": top_n,
        "Model Arm": arm_name,
        "Sem nDCG@5": round(float(np.mean(per_fam_sem_ndcg)), 4),
        "Sem MRR": round(float(np.mean(per_fam_sem_mrr)), 4),
        "FR MRR": round(fr_mean, 4) if not np.isnan(fr_mean) else None,
        "EN MRR": round(en_mean, 4) if not np.isnan(en_mean) else None,
        "Delta XLing": round(delta_xling, 4) if not np.isnan(delta_xling) else None,
        "XLang Hits@5": f"{xlang_hits_5}/{len(corpus.families)}",
        "All Graded nDCG@5": round(float(np.mean(per_fam_all_ndcg)), 4),
        "Denial R@5": round(float(np.mean(denial_r5)), 4) if denial_r5 else 0.0,
        "Precursor R@5": round(float(np.mean(precursor_r5)), 4) if precursor_r5 else 0.0,
        "Unrel FP@5": unrel_fp_5,
        "ECE": ece if not np.isnan(ece) else None,
        "Brier": brier if not np.isnan(brier) else None,
        "Latency (ms/fam)": round(latency_ms_per_fam, 1),
        "Pairs/s": pairs_per_sec if not np.isnan(pairs_per_sec) else None,
        "Peak VRAM (MiB)": round(peak_vram_mib, 1),
        "_per_family_sem_ndcg5": per_fam_sem_ndcg,
        "_per_family_sem_mrr": per_fam_sem_mrr,
    }


def summarize_role_probabilities(
    pools: list[FrozenFamilyPool],
    pair_scores_store: dict[tuple[str, str, str], dict[str, list[float]]],
    model_keys: list[str],
    *,
    dataset: str = "bench_20",
    cleaning: str = "dom_2026",
    top_n: int = 20,
) -> tuple[list[dict[str, Any]], dict[str, tuple[list[float], list[float], float]]]:
    """Return mean scores per civic role and 10-bin calibration curve points for each probability model."""
    rows: list[dict[str, Any]] = []
    cal_curves: dict[str, tuple[list[float], list[float], float]] = {}

    for m_key in model_keys:
        if (dataset, cleaning, m_key) not in pair_scores_store:
            continue
        sc_map = pair_scores_store[(dataset, cleaning, m_key)]
        probs_all, y_all = [], []
        buckets: dict[str, list[float]] = defaultdict(list)

        for pool in pools:
            for pair, sc in zip(pool.pairs[:top_n], sc_map[pool.family_id][:top_n], strict=True):
                p_val = float(sc)
                probs_all.append(p_val)
                y_all.append(1 if pair.target_label in ALL_POSITIVES else 0)
                if pair.target_label is CandidateLabel.PARAPHRASE:
                    buckets["FR Paraphrase"].append(p_val)
                elif pair.target_label is CandidateLabel.CROSS_LANGUAGE:
                    buckets["EN Translation"].append(p_val)
                elif pair.target_label is CandidateLabel.DENIAL:
                    buckets["Denial / Quote"].append(p_val)
                elif pair.target_label is CandidateLabel.OLD_YEAR_OR_PLACE:
                    buckets["Old-Year / Place"].append(p_val)
                elif pair.target_label is CandidateLabel.UNRELATED:
                    buckets["Unrelated"].append(p_val)

        p_arr = np.asarray(probs_all, dtype=np.float64)
        y_arr = np.asarray(y_all, dtype=np.float64)
        bins = np.linspace(0.0, 1.0, 11)
        bx, by = [], []
        for i in range(10):
            mask = (p_arr >= bins[i]) & (p_arr <= bins[i + 1] if i == 9 else p_arr < bins[i + 1])
            if np.sum(mask) >= 3:
                bx.append(float(np.mean(p_arr[mask])))
                by.append(float(np.mean(y_arr[mask])))
        ece_v, brier_v = compute_ece_and_brier(probs_all, y_all)
        cal_curves[m_key] = (bx, by, ece_v)
        rows.append(
            {
                "Local Model": m_key,
                "FR Paraphrase": round(float(np.mean(buckets["FR Paraphrase"])), 4)
                if buckets["FR Paraphrase"]
                else np.nan,
                "EN Translation": round(float(np.mean(buckets["EN Translation"])), 4)
                if buckets["EN Translation"]
                else np.nan,
                "Denial / Quote": round(float(np.mean(buckets["Denial / Quote"])), 4)
                if buckets["Denial / Quote"]
                else np.nan,
                "Old-Year / Place": round(float(np.mean(buckets["Old-Year / Place"])), 4)
                if buckets["Old-Year / Place"]
                else np.nan,
                "Unrelated": round(float(np.mean(buckets["Unrelated"])), 4)
                if buckets["Unrelated"]
                else np.nan,
                "ECE": ece_v,
                "Brier": brier_v,
            }
        )
    return rows, cal_curves


def exact_fisher_sign_flip_pvalue(diffs: np.ndarray) -> float:
    """Exact two-sided paired randomization test enumerating all ``2^M`` sign flips."""
    m = len(diffs)
    obs = abs(float(np.mean(diffs)))
    if obs <= 1e-12:
        return 1.0
    bits = (
        (np.arange(1 << m, dtype=np.uint32)[:, None] >> np.arange(m, dtype=np.uint32)) & 1
    ).astype(np.float64)
    signs = 2.0 * bits - 1.0
    perm_means = np.abs((signs @ diffs) / m)
    return float(np.mean(perm_means >= obs - 1e-12))


def bootstrap_ci_95(
    diffs: np.ndarray, *, n_boot: int = 10_000, seed: int = 47
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(diffs), size=(n_boot, len(diffs)))
    means = np.mean(diffs[idx], axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def holm_bonferroni(p_values: list[float]) -> list[float]:
    k = len(p_values)
    order = np.argsort(p_values)
    adj = [0.0] * k
    running_max = 0.0
    for rank_idx, orig_i in enumerate(order):
        val = min(1.0, p_values[orig_i] * (k - rank_idx))
        running_max = max(running_max, val)
        adj[orig_i] = round(running_max, 6)
    return adj


def run_stage3_statistical_tests(
    stage2_reports: list[dict[str, Any]],
    *,
    dataset: str = "bench_20",
    cleaning: str = "dom_2026",
    top_n: int = 20,
    baseline_arm: str = "2: BM25 + E5 Pair-RRF",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run exact ``2^20`` Fisher + Holm-Bonferroni tests vs. baseline and head-to-head pairwise tests."""
    clean_reps = {
        r["Model Arm"]: r
        for r in stage2_reports
        if r["Dataset"] == dataset and r["Cleaning"] == cleaning and r["Top-N"] == top_n
    }
    base_rep = clean_reps[baseline_arm]
    base_vec = np.asarray(base_rep["_per_family_sem_ndcg5"], dtype=np.float64)
    challengers = [n for n in clean_reps if not n.startswith(("1", "2:"))]

    raw_pvals, stat_rows = [], []
    for c_name in challengers:
        c_rep = clean_reps[c_name]
        diffs = np.asarray(c_rep["_per_family_sem_ndcg5"], dtype=np.float64) - base_vec
        p_exact = exact_fisher_sign_flip_pvalue(diffs)
        ci_lo, ci_hi = bootstrap_ci_95(diffs)
        sd = float(np.std(diffs, ddof=1))
        dz = float(np.mean(diffs)) / sd if sd > 1e-9 else 0.0
        raw_pvals.append(p_exact)
        stat_rows.append(
            {
                "Challenger Arm": c_name,
                "Sem nDCG@5": c_rep["Sem nDCG@5"],
                "Baseline RRF": base_rep["Sem nDCG@5"],
                "Mean Gain (Delta)": round(float(np.mean(diffs)), 4),
                "95% Bootstrap CI": f"[{ci_lo:+.4f}, {ci_hi:+.4f}]",
                "Cohen d_z": round(dz, 3),
                "Exact Fisher p (2^20)": round(p_exact, 6),
            }
        )

    for row, p_holm in zip(stat_rows, holm_bonferroni(raw_pvals), strict=True):
        row["Holm-Bonferroni p"] = p_holm
        row["Gate 1 (Delta>=+0.05 & p<0.05)"] = (
            "PASS" if (row["Mean Gain (Delta)"] >= 0.05 and p_holm < 0.05) else "FAIL"
        )

    # Head-to-head pairwise comparison among neural cross-encoders
    neural_arms = [n for n in challengers if not n.startswith("8:")]
    pair_rows: list[dict[str, Any]] = []
    for i in range(len(neural_arms)):
        for j in range(i + 1, len(neural_arms)):
            a_name, b_name = neural_arms[i], neural_arms[j]
            if ("Generic" in a_name or "Generic" in b_name) and not (
                "0.6B" in a_name and "0.6B" in b_name
            ):
                continue
            diffs_ab = np.asarray(
                clean_reps[b_name]["_per_family_sem_ndcg5"], dtype=np.float64
            ) - np.asarray(clean_reps[a_name]["_per_family_sem_ndcg5"], dtype=np.float64)
            ci_lo, ci_hi = bootstrap_ci_95(diffs_ab)
            pair_rows.append(
                {
                    "Model A": a_name.split(": ")[-1],
                    "Model B": b_name.split(": ")[-1],
                    "Delta (B - A)": round(float(np.mean(diffs_ab)), 4),
                    "95% Bootstrap CI": f"[{ci_lo:+.4f}, {ci_hi:+.4f}]",
                    "Exact Fisher p": round(exact_fisher_sign_flip_pvalue(diffs_ab), 6),
                }
            )
    return stat_rows, pair_rows
