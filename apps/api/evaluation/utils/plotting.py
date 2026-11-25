"""Publication-grade matplotlib visualizations for Stages 0, 2B, and 3."""

from __future__ import annotations

from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def plot_stage0_comparison(df_stage0: pd.DataFrame, arm_order: list[str]) -> None:
    """Plot Within-Family vs. Pooled 72-Doc Semantic nDCG@5 across Stage-0 cleaning arms."""
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.2), sharey=True)
    for ax, scope_name, title_str in [
        (axes[0], "in_family", "Within-Family Scope (8 docs/story)"),
        (axes[1], "pooled", "Pooled Multi-Story Scope (72 docs)"),
    ]:
        sub = df_stage0[df_stage0["Scope"] == scope_name]
        piv = sub.pivot(index="Cleaning Arm", columns="Retriever", values="Sem nDCG@5").reindex(
            arm_order
        )
        piv.plot(kind="bar", ax=ax, rot=18, color=["#7f8c8d", "#2980b9"])
        ax.set_title(title_str, fontweight="bold")
        ax.set_ylabel("Semantic nDCG@5 (Paraphrase + Cross-Language)")
        ax.set_xlabel("")
        ax.set_ylim(0, min(1.0, float(df_stage0["Sem nDCG@5"].max()) + 0.12))
        ax.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.show()


def plot_local_diagnostics(
    cal_curves: dict[str, tuple[list[float], list[float], float]],
    stage2_reports: list[dict[str, Any]],
    *,
    dataset: str = "bench_20",
    cleaning: str = "dom_2026",
    top_n: int = 20,
) -> None:
    """Plot 10-bin calibration reliability curves and French-vs-English cross-lingual MRR parity."""
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 4.6))

    # Left: Calibration Reliability Curves
    axes[0].plot([0, 1], [0, 1], "k--", alpha=0.5, label="Perfect Calibration")
    for m_key, (bx, by, ece_v) in cal_curves.items():
        axes[0].plot(bx, by, marker="o", linewidth=2, label=f"{m_key} (ECE={ece_v:.3f})")
    axes[0].set_xlabel("Mean Predicted Relevance Probability")
    axes[0].set_ylabel("Empirical Positive Fraction (Support + Syndication)")
    axes[0].set_title("1. Local Cross-Encoder Calibration Reliability", fontweight="bold")
    axes[0].legend(fontsize=8.5)
    axes[0].grid(True, alpha=0.3)

    # Right: French vs. English Paraphrase MRR Parity
    parity_reps = [
        r
        for r in stage2_reports
        if r["Dataset"] == dataset
        and r["Cleaning"] == cleaning
        and r["Top-N"] == top_n
        and not r["Model Arm"].startswith("1a:")
    ]
    x_pos = np.arange(len(parity_reps))
    w = 0.36
    axes[1].bar(
        x_pos - w / 2,
        [r["FR MRR"] or 0.0 for r in parity_reps],
        width=w,
        label="French Paraphrase MRR",
        color="#2980b9",
    )
    axes[1].bar(
        x_pos + w / 2,
        [r["EN MRR"] or 0.0 for r in parity_reps],
        width=w,
        label="English Translation MRR",
        color="#27ae60",
    )
    axes[1].set_xticks(x_pos)
    axes[1].set_xticklabels(
        [r["Model Arm"].split(": ")[-1][:18] for r in parity_reps],
        rotation=22,
        ha="right",
        fontsize=8.5,
    )
    axes[1].set_ylim(0, 1.08)
    axes[1].set_ylabel("Mean Reciprocal Rank (MRR)")
    axes[1].set_title(
        "2. Cross-Lingual Parity: French vs. English Corroboration", fontweight="bold"
    )
    axes[1].legend(fontsize=8.5)
    axes[1].grid(axis="y", alpha=0.3)

    plt.tight_layout()
    plt.show()


def plot_stage3_verdict(
    stage2_reports: list[dict[str, Any]],
    *,
    dataset: str = "bench_20",
    cleaning: str = "dom_2026",
    top_n: int = 20,
) -> dict[str, Any]:
    """Render the 3-panel executive verdict (Gain Decomposition, Pareto Frontier, GCP FinOps)."""
    clean_reps = {
        r["Model Arm"]: r
        for r in stage2_reports
        if r["Dataset"] == dataset and r["Cleaning"] == cleaning and r["Top-N"] == top_n
    }
    raw_bm25 = next(
        r["Sem nDCG@5"]
        for r in stage2_reports
        if r["Dataset"] == dataset
        and r["Cleaning"] == "raw"
        and r["Top-N"] == top_n
        and r["Model Arm"] == "1a: BM25"
    )
    raw_e5 = next(
        r["Sem nDCG@5"]
        for r in stage2_reports
        if r["Dataset"] == dataset
        and r["Cleaning"] == "raw"
        and r["Top-N"] == top_n
        and r["Model Arm"] == "1b: E5-small"
    )
    clean_rrf = clean_reps["2: BM25 + E5 Pair-RRF"]["Sem nDCG@5"]

    single_ce_arms = [n for n in clean_reps if not n.startswith(("1", "2:", "8:"))]
    best_ce_name = max(single_ce_arms, key=lambda n: clean_reps[n]["Sem nDCG@5"])
    best_ce_ndcg = clean_reps[best_ce_name]["Sem nDCG@5"]

    fig, axes = plt.subplots(1, 3, figsize=(16.5, 4.7))

    # Panel 1: Stepwise Gain Decomposition
    labels = [
        "Raw BM25\n(Prod Default)",
        "Raw E5-small\n(Uncleaned)",
        "S0-C Clean +\nBM25+E5 RRF",
        f"S0-C Clean +\n{best_ce_name.split(': ')[-1][:18]}",
    ]
    vals = [raw_bm25, raw_e5, clean_rrf, best_ce_ndcg]
    bars = axes[0].bar(labels, vals, color=["#7f8c8d", "#e67e22", "#2980b9", "#27ae60"], width=0.58)
    for rect, v in zip(bars, vals, strict=True):
        axes[0].text(
            rect.get_x() + rect.get_width() / 2,
            v + 0.015,
            f"{v:.3f}",
            ha="center",
            fontweight="bold",
        )
    axes[0].set_ylim(0, min(1.08, max(vals) + 0.14))
    axes[0].set_ylabel("Semantic nDCG@5 (200-Doc Pooled)")
    axes[0].set_title("1. Gain Decomposition: Cleaning vs. Reranker", fontweight="bold")
    axes[0].grid(axis="y", alpha=0.3)

    # Panel 2: Local Accuracy vs. Latency Pareto Frontier
    for arm_k, rep_k in clean_reps.items():
        lat = max(1.0, float(rep_k["Latency (ms/fam)"]))
        axes[1].scatter(lat, rep_k["Sem nDCG@5"], s=110)
        axes[1].annotate(
            arm_k.split(": ")[-1][:18],
            (lat, rep_k["Sem nDCG@5"]),
            xytext=(5, 4),
            textcoords="offset points",
            fontsize=8,
        )
    axes[1].set_xscale("log")
    axes[1].set_xlabel("Stage-2 Latency per Investigation Family (ms, log scale)")
    axes[1].set_ylabel("Semantic nDCG@5")
    axes[1].set_title("2. Local Accuracy vs. Latency Pareto Frontier", fontweight="bold")
    axes[1].grid(True, alpha=0.3)

    # Panel 3: Self-Hosted Google Cloud Run Monthly FinOps Curve
    daily_vols = np.array([10, 50, 200, 1000, 5000], dtype=np.float64)
    monthly_inv = daily_vols * 30.0
    axes[2].plot(
        daily_vols, monthly_inv * 0.000018, marker="o", label="Cloud Run CPU (S0-C & Pair-RRF)"
    )
    axes[2].plot(
        daily_vols, monthly_inv * 0.00060, marker="s", label="Cloud Run Serverless L4 (Local CE)"
    )
    axes[2].plot(
        daily_vols,
        np.full_like(monthly_inv, 510.0),
        linestyle="--",
        label="Dedicated GCE L4 24/7 ($510/mo)",
    )
    axes[2].set_xscale("log")
    axes[2].set_yscale("log")
    axes[2].set_xlabel("Investigations / Day (log scale)")
    axes[2].set_ylabel("Estimated Monthly Cost USD (log scale)")
    axes[2].set_title("3. Self-Hosted GCP FinOps (30-Day Month)", fontweight="bold")
    axes[2].legend(fontsize=8, loc="lower right")
    axes[2].grid(True, alpha=0.3)

    plt.tight_layout()
    plt.show()

    total_gain = best_ce_ndcg - raw_bm25
    return {
        "raw_bm25_sem_ndcg5": raw_bm25,
        "raw_e5_sem_ndcg5": raw_e5,
        "clean_s0c_rrf_sem_ndcg5": clean_rrf,
        "best_local_ce_arm": best_ce_name,
        "best_local_ce_sem_ndcg5": best_ce_ndcg,
        "cleaning_plus_rrf_share_of_total_gain": round(
            (clean_rrf - raw_bm25) / max(1e-9, total_gain), 4
        ),
        "marginal_ce_gain_over_clean_rrf": round(best_ce_ndcg - clean_rrf, 4),
    }
