"""Publication-grade matplotlib visualizations for Stages 0, 2B, and 3."""

from __future__ import annotations

from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

_SHORT_ARM_LABELS = {
    "1a: BM25": "BM25",
    "1b: E5-small": "E5-small",
    "2: BM25 + E5 Pair-RRF": "RRF (BM25+E5)",
    "3: BGE-reranker-v2-m3 (0.57B)": "BGE-v2-m3",
    "4a: Qwen3-Reranker-0.6B (Civic)": "Qwen3-0.6B civic",
    "4b: Qwen3-Reranker-0.6B (Generic)": "Qwen3-0.6B default",
    "5: mxbai-rerank-large-v2 (1.5B RL)": "mxbai-large-v2",
    "6: Qwen3-Reranker-4B": "Qwen3-4B civic",
    "7: Qwen3-Reranker-8B": "Qwen3-8B civic",
}


def short_arm_label(arm: str) -> str:
    """Unambiguous short label for figures and tables (avoids truncating Qwen3-0.6B variants)."""
    if arm in _SHORT_ARM_LABELS:
        return _SHORT_ARM_LABELS[arm]
    if arm.startswith("8:"):
        return "Rank fusion (RRF+CE)"
    return arm.split(": ")[-1]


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
    """Plot raw-score vs. document-role alignment curves and French-vs-English MRR comparison."""
    fig, axes = plt.subplots(1, 2, figsize=(14.5, 4.6))

    # Left: Raw Score vs. Document-Role Alignment (not passage-level calibration)
    axes[0].plot([0, 1], [0, 1], "k--", alpha=0.5, label="Diagonal Reference")
    for m_key, (bx, by, ece_v) in cal_curves.items():
        axes[0].plot(bx, by, marker="o", linewidth=2, label=f"{m_key} (Role-ECE={ece_v:.3f})")
    axes[0].set_xlabel("Mean Raw Model Score (Model-Specific Transform)")
    axes[0].set_ylabel("Fraction of pairs from paraphrase, translation or syndication docs")
    axes[0].set_title("(a) Raw score vs. document-role label", fontweight="bold")
    axes[0].legend(fontsize=8.5)
    axes[0].grid(True, alpha=0.3)

    # Right: French vs. English Paraphrase MRR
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
        [short_arm_label(r["Model Arm"]) for r in parity_reps],
        rotation=22,
        ha="right",
        fontsize=8.5,
    )
    axes[1].set_ylim(0, 1.08)
    axes[1].set_ylabel("Mean Reciprocal Rank (MRR, N=20 families)")
    axes[1].set_title("(b) French paraphrase vs. English translation MRR", fontweight="bold")
    axes[1].legend(fontsize=8.5)
    axes[1].grid(axis="y", alpha=0.3)

    plt.tight_layout()
    plt.show()


def plot_stage3_verdict(
    stage2_reports: list[dict[str, Any]],
    rows_2x2: list[dict[str, Any]],
    *,
    dataset: str = "bench_20",
    cleaning: str = "dom_2026",
    top_n: int = 20,
    assumed_l4_active_usd_per_s: float = 0.00032,
    assumed_dedicated_l4_usd_per_month: float = 510.0,
) -> dict[str, Any]:
    """Render the Stage-3 figure: cleaning x model (2x2), accuracy vs. latency, and a compute bound.

    Panel 3 is illustrative. Both prices are assumptions, not measurements: an active-time
    rate for one L4 GPU with its minimum CPU/memory allocation, and an on-demand monthly
    price for a dedicated L4 VM. Verify both against the current price list before quoting.
    The GPU curve multiplies measured Stage-2 latency by that rate, so it excludes cold
    starts, model loading, idle instance time and Stage-0/1 CPU work.
    """
    clean_reps = {
        r["Model Arm"]: r
        for r in stage2_reports
        if r["Dataset"] == dataset and r["Cleaning"] == cleaning and r["Top-N"] == top_n
    }
    single_ce_arms = [n for n in clean_reps if not n.startswith(("1", "2:", "8:"))]
    best_ce_name = max(single_ce_arms, key=lambda n: clean_reps[n]["Sem nDCG@5"])
    best_ce_rep = clean_reps[best_ce_name]

    fig, axes = plt.subplots(1, 3, figsize=(17.0, 4.8))

    # Panel 1: 2x2 cleaning (raw vs. S0-C, applied to Stages 0-2) x model arm
    x_pos = np.arange(len(rows_2x2))
    w = 0.36
    raw_vals = [r["Raw Sem nDCG@5"] for r in rows_2x2]
    clean_vals = [r["Clean Sem nDCG@5"] for r in rows_2x2]
    axes[0].bar(x_pos - w / 2, raw_vals, width=w, label="Raw HTML", color="#95a5a6")
    axes[0].bar(x_pos + w / 2, clean_vals, width=w, label="S0-C Clean", color="#27ae60")
    axes[0].set_xticks(x_pos)
    axes[0].set_xticklabels(
        [short_arm_label(r["Model Arm"]) for r in rows_2x2], rotation=22, ha="right", fontsize=8
    )
    axes[0].set_ylim(0, min(1.05, max(clean_vals) + 0.14))
    axes[0].set_ylabel("Semantic nDCG@5 (200-Doc Pooled, Top-20)")
    axes[0].set_title("(a) Cleaning x model, Sem nDCG@5", fontweight="bold")
    axes[0].legend(fontsize=8.5)
    axes[0].grid(axis="y", alpha=0.3)

    # Panel 2: accuracy vs. measured Stage-2 latency (clean text, Top-20)
    for arm_k, rep_k in clean_reps.items():
        lat = max(1.0, float(rep_k["Latency (ms/fam)"]))
        axes[1].scatter(lat, rep_k["Sem nDCG@5"], s=110)
        axes[1].annotate(
            short_arm_label(arm_k),
            (lat, rep_k["Sem nDCG@5"]),
            xytext=(5, 4),
            textcoords="offset points",
            fontsize=8,
        )
    axes[1].set_xscale("log")
    axes[1].set_xlabel("Measured Stage-2 latency per family (ms, log scale; 0 ms plotted at 1 ms)")
    axes[1].set_ylabel("Semantic nDCG@5 (Top-20)")
    axes[1].set_title("(b) Accuracy vs. Stage-2 latency", fontweight="bold")
    axes[1].grid(True, alpha=0.3)

    # Panel 3: illustrative active-time lower bound for Stage-2 GPU compute (assumed prices).
    daily_vols = np.array([10, 50, 200, 1000, 5000], dtype=np.float64)
    monthly_inv = daily_vols * 30.0
    measured_sec = float(best_ce_rep["Latency (ms/fam)"]) / 1000.0
    active_l4_cost = monthly_inv * measured_sec * assumed_l4_active_usd_per_s
    axes[2].plot(
        daily_vols,
        active_l4_cost,
        marker="s",
        label=f"L4 active time only ({measured_sec:.2f} s/family, assumed rate)",
    )
    axes[2].plot(
        daily_vols,
        np.full_like(monthly_inv, assumed_dedicated_l4_usd_per_month),
        linestyle="--",
        label=f"Dedicated L4 VM, 24/7 (assumed ${assumed_dedicated_l4_usd_per_month:.0f}/month)",
    )
    axes[2].set_xscale("log")
    axes[2].set_yscale("log")
    axes[2].set_xlabel("Investigations per day (log scale)")
    axes[2].set_ylabel("Monthly compute, USD (log scale)")
    axes[2].set_title("(c) Stage-2 GPU cost, lower bound", fontweight="bold")
    axes[2].legend(fontsize=7.5, loc="lower right")
    axes[2].grid(True, alpha=0.3)

    plt.tight_layout()
    plt.show()

    clean_e5 = clean_reps["1b: E5-small"]["Sem nDCG@5"]
    clean_rrf = clean_reps["2: BM25 + E5 Pair-RRF"]["Sem nDCG@5"]
    best_row_2x2 = next(r for r in rows_2x2 if r["Model Arm"] == best_ce_name)
    return {
        "best_local_ce_arm": best_ce_name,
        "best_local_ce_raw_sem_ndcg5": best_row_2x2["Raw Sem nDCG@5"],
        "best_local_ce_clean_sem_ndcg5": best_ce_rep["Sem nDCG@5"],
        "best_local_ce_clean_graded_ndcg5": best_ce_rep["All Graded nDCG@5"],
        "cleaning_gain_holding_best_ce_fixed": best_row_2x2[
            "Cleaning Gain, Stages 0-2 (Clean - Raw)"
        ],
        "clean_e5_sem_ndcg5": clean_e5,
        "clean_rrf_sem_ndcg5": clean_rrf,
        "reranker_gain_over_clean_e5": round(best_ce_rep["Sem nDCG@5"] - clean_e5, 4),
        "reranker_gain_over_clean_rrf": round(best_ce_rep["Sem nDCG@5"] - clean_rrf, 4),
    }
