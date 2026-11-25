"""Document ranking aggregation, multi-axis IR metrics, short-passage audit & Sakai power sizing."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from civiscope_api.contracts import ArtifactVersion
from civiscope_api.evaluation.pooling import (
    ALL_CORROBORATIVE_POSITIVES,
    NON_VERBATIM_SEMANTIC_POSITIVES,
    CandidatePair,
    FamilyPairPool,
    PoolScope,
)
from civiscope_api.retrieval.evaluation import CandidateLabel, EventFamilyCase
from civiscope_api.retrieval.filtering import MIN_CHARS_AUDIT, PassageFilterMode, filter_passages

AggregationMode = Literal["best_any", "best_non_identical"]
PowerMetricName = Literal[
    "b1_semantic_ndcg_at_5", "b1_semantic_ndcg_at_10", "b1_semantic_mrr", "b1_all_ndcg_at_5"
]

GRADED_RELEVANCE_B1_ALL: Mapping[CandidateLabel, int] = {
    CandidateLabel.PARAPHRASE: 3,
    CandidateLabel.CROSS_LANGUAGE: 3,
    CandidateLabel.SYNDICATION: 2,
}

# Two-sided alpha=0.05 (z=1.95996) + 80% power (z=0.84162)
_Z_ALPHA_PLUS_BETA = 1.959963984540054 + 0.8416212335729143


@dataclass(frozen=True, slots=True)
class RankedDocument:
    """One document ranked by its best supporting passage pair in a Stage-1 pool."""

    version_id: str
    score: float
    best_pair: CandidatePair


@dataclass(frozen=True, slots=True)
class ShortPassageAudit:
    """Counts of short (< 80 char) passages dropped overall, in positives, and on titles."""

    family_id: str
    mode: PassageFilterMode
    total_short_passages: int
    dropped_short_passages: int
    dropped_positive_doc_short_passages: int
    dropped_headline_short_passages: int


@dataclass(frozen=True, slots=True)
class FamilyMultiAxisMetrics:
    """Per-family orthogonal evaluation metrics across semantic and dialectical axes."""

    family_id: str
    b1_semantic_ndcg_at_5: float
    b1_semantic_ndcg_at_10: float
    b1_semantic_mrr: float
    b1_semantic_recall_at_5: float
    b1_semantic_precision_at_5: float
    cross_lang_rank: int | None
    cross_lang_hit_at_5: int
    syndication_rank: int | None
    b1_all_ndcg_at_5: float
    b1_all_ndcg_at_10: float
    b1_all_recall_at_5: float
    b2_contradiction_recall_at_5: float
    b2_precursor_recall_at_5: float
    b2_unrelated_fp_at_5: int
    ranked_documents: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class MultiAxisBenchmarkReport:
    """Aggregated multi-axis evaluation report across all evaluated event families."""

    arm_name: str
    scope: PoolScope
    filter_mode: PassageFilterMode
    top_n: int
    aggregation: AggregationMode
    mean_b1_semantic_ndcg_at_5: float
    mean_b1_semantic_ndcg_at_10: float
    mean_b1_semantic_mrr: float
    mean_b1_semantic_recall_at_5: float
    mean_b1_semantic_precision_at_5: float
    cross_lang_hits_at_5: int
    mean_b1_all_ndcg_at_5: float
    mean_b1_all_ndcg_at_10: float
    mean_b1_all_recall_at_5: float
    mean_b2_contradiction_recall_at_5: float
    mean_b2_precursor_recall_at_5: float
    total_b2_unrelated_fp_at_5: int
    total_short_passages: int
    dropped_short_passages: int
    dropped_positive_doc_short_passages: int
    dropped_headline_short_passages: int
    spans_verified: bool
    families: tuple[FamilyMultiAxisMetrics, ...]


def binary_ndcg_at_k(
    ranked_vids: Sequence[str],
    positive_vids: frozenset[str],
    *,
    k: int,
) -> float:
    """Compute binary nDCG@k for a ranked list of document version IDs."""
    if not positive_vids or k <= 0:
        return 0.0
    dcg = sum(
        1.0 / math.log2(idx + 2) for idx, vid in enumerate(ranked_vids[:k]) if vid in positive_vids
    )
    ideal_hits = min(k, len(positive_vids))
    idcg = sum(1.0 / math.log2(i + 2) for i in range(ideal_hits))
    return dcg / idcg if idcg > 0.0 else 0.0


def graded_ndcg_at_k(
    ranked_vids: Sequence[str],
    gains_by_vid: Mapping[str, int],
    *,
    k: int,
) -> float:
    """Compute graded nDCG@k with exponential gain ``(2^g - 1)``."""
    positive_gains = sorted((g for g in gains_by_vid.values() if g > 0), reverse=True)
    if not positive_gains or k <= 0:
        return 0.0
    dcg = sum(
        float((2**g) - 1) / math.log2(idx + 2)
        for idx, vid in enumerate(ranked_vids[:k])
        if (g := gains_by_vid.get(vid, 0)) > 0
    )
    idcg = sum(float((2**g) - 1) / math.log2(i + 2) for i, g in enumerate(positive_gains[:k]))
    return dcg / idcg if idcg > 0.0 else 0.0


def reciprocal_rank(ranked_vids: Sequence[str], positive_vids: frozenset[str]) -> float:
    """Compute reciprocal rank of the highest-ranked positive document."""
    for idx, vid in enumerate(ranked_vids, start=1):
        if vid in positive_vids:
            return 1.0 / idx
    return 0.0


def aggregate_document_ranking(
    pairs: Sequence[CandidatePair],
    pair_scores: Sequence[float],
    *,
    top_n: int = 20,
    aggregation: AggregationMode = "best_any",
) -> tuple[RankedDocument, ...]:
    """Aggregate pair scores to document ranks over the top-N Stage-1 slice."""
    sliced_pairs = pairs[:top_n]
    sliced_scores = pair_scores[:top_n]

    best_any: dict[str, tuple[float, CandidatePair]] = {}
    best_non_id: dict[str, tuple[float, CandidatePair]] = {}
    for pair, score in zip(sliced_pairs, sliced_scores, strict=True):
        vid = pair.target_version_id
        sc = float(score)
        prev_any = best_any.get(vid)
        if prev_any is None or sc > prev_any[0]:
            best_any[vid] = (sc, pair)
        if pair.query_text != pair.document_text:
            prev_diff = best_non_id.get(vid)
            if prev_diff is None or sc > prev_diff[0]:
                best_non_id[vid] = (sc, pair)

    chosen = (
        {vid: best_non_id.get(vid, item) for vid, item in best_any.items()}
        if aggregation == "best_non_identical"
        else best_any
    )
    ranked = sorted(chosen.items(), key=lambda kv: (-kv[1][0], kv[0]))
    return tuple(
        RankedDocument(version_id=vid, score=round(sc, 6), best_pair=pair)
        for vid, (sc, pair) in ranked
    )


def audit_short_passages(case: EventFamilyCase, mode: PassageFilterMode) -> ShortPassageAudit:
    """Measure < 80-char passages dropped overall, in positive docs, and on extracted titles."""
    kept = filter_passages(case.artifacts, mode=mode)
    positive_ids = {
        vid for vid, lbl in case.labels.items() if lbl in ALL_CORROBORATIVE_POSITIVES
    } | {case.seed.version_id}

    total_short = 0
    dropped_short = 0
    dropped_pos = 0
    dropped_headline = 0

    for art in case.artifacts:
        kept_ids = kept[art.version_id]
        title_cf = (art.title or "").strip().casefold()
        for passage in art.passages:
            txt = art.passage_text(passage).strip()
            if len(txt) >= MIN_CHARS_AUDIT:
                continue
            total_short += 1
            if passage.passage_id not in kept_ids:
                dropped_short += 1
                if art.version_id in positive_ids:
                    dropped_pos += 1
                if title_cf and txt.casefold() == title_cf:
                    dropped_headline += 1

    return ShortPassageAudit(
        family_id=case.family_id,
        mode=mode,
        total_short_passages=total_short,
        dropped_short_passages=dropped_short,
        dropped_positive_doc_short_passages=dropped_pos,
        dropped_headline_short_passages=dropped_headline,
    )


def evaluate_family_pool(
    case: EventFamilyCase,
    pool: FamilyPairPool,
    pair_scores: Sequence[float],
    all_artifacts_by_id: Mapping[str, ArtifactVersion],
    *,
    top_n: int = 20,
    aggregation: AggregationMode = "best_any",
) -> FamilyMultiAxisMetrics:
    """Compute semantic, corroborative, and dialectical metrics for one family pool."""
    ranked = aggregate_document_ranking(
        pool.pairs, pair_scores, top_n=top_n, aggregation=aggregation
    )
    for item in ranked:
        pair = item.best_pair
        src_art = all_artifacts_by_id[pair.source_version_id]
        tgt_art = all_artifacts_by_id[pair.target_version_id]
        if not src_art.supports(pair.source_span) or not tgt_art.supports(pair.target_span):
            raise AssertionError(f"Span verification failed in {case.family_id}: {pair.pair_id}")

    ranked_vids = [item.version_id for item in ranked]
    top5_vids = set(ranked_vids[:5])

    sem_pos = frozenset(
        vid for vid, lbl in case.labels.items() if lbl in NON_VERBATIM_SEMANTIC_POSITIVES
    )
    all_pos = frozenset(
        vid for vid, lbl in case.labels.items() if lbl in ALL_CORROBORATIVE_POSITIVES
    )
    graded_gains = {vid: GRADED_RELEVANCE_B1_ALL.get(lbl, 0) for vid, lbl in case.labels.items()}
    denial_ids = frozenset(vid for vid, lbl in case.labels.items() if lbl is CandidateLabel.DENIAL)
    precursor_ids = frozenset(
        vid for vid, lbl in case.labels.items() if lbl is CandidateLabel.OLD_YEAR_OR_PLACE
    )
    xlang_ids = frozenset(
        vid for vid, lbl in case.labels.items() if lbl is CandidateLabel.CROSS_LANGUAGE
    )
    synd_ids = frozenset(
        vid for vid, lbl in case.labels.items() if lbl is CandidateLabel.SYNDICATION
    )

    xlang_rank = next((i for i, vid in enumerate(ranked_vids, 1) if vid in xlang_ids), None)
    synd_rank = next((i for i, vid in enumerate(ranked_vids, 1) if vid in synd_ids), None)

    sem_hits_5 = len(top5_vids & sem_pos)
    all_hits_5 = len(top5_vids & all_pos)
    unrelated_fp_5 = sum(
        1
        for vid in ranked_vids[:5]
        if case.labels.get(vid, CandidateLabel.UNRELATED) is CandidateLabel.UNRELATED
    )

    return FamilyMultiAxisMetrics(
        family_id=case.family_id,
        b1_semantic_ndcg_at_5=round(binary_ndcg_at_k(ranked_vids, sem_pos, k=5), 4),
        b1_semantic_ndcg_at_10=round(binary_ndcg_at_k(ranked_vids, sem_pos, k=10), 4),
        b1_semantic_mrr=round(reciprocal_rank(ranked_vids, sem_pos), 4),
        b1_semantic_recall_at_5=round(sem_hits_5 / len(sem_pos), 4) if sem_pos else 0.0,
        b1_semantic_precision_at_5=round(sem_hits_5 / 5.0, 4),
        cross_lang_rank=xlang_rank,
        cross_lang_hit_at_5=1 if (xlang_rank is not None and xlang_rank <= 5) else 0,
        syndication_rank=synd_rank,
        b1_all_ndcg_at_5=round(graded_ndcg_at_k(ranked_vids, graded_gains, k=5), 4),
        b1_all_ndcg_at_10=round(graded_ndcg_at_k(ranked_vids, graded_gains, k=10), 4),
        b1_all_recall_at_5=round(all_hits_5 / len(all_pos), 4) if all_pos else 0.0,
        b2_contradiction_recall_at_5=(
            round(len(top5_vids & denial_ids) / len(denial_ids), 4) if denial_ids else 0.0
        ),
        b2_precursor_recall_at_5=(
            round(len(top5_vids & precursor_ids) / len(precursor_ids), 4) if precursor_ids else 0.0
        ),
        b2_unrelated_fp_at_5=unrelated_fp_5,
        ranked_documents=tuple(
            {
                "rank": idx,
                "version_id": item.version_id,
                "label": str(case.labels.get(item.version_id, CandidateLabel.UNRELATED)),
                "role": item.best_pair.target_role,
                "score": item.score,
                "source_passage_id": item.best_pair.source_passage_id,
                "target_passage_id": item.best_pair.target_passage_id,
            }
            for idx, item in enumerate(ranked, start=1)
        ),
    )


def evaluate_multi_axis_arm(
    arm_name: str,
    cases: Sequence[EventFamilyCase],
    pools: Sequence[FamilyPairPool],
    pair_scorer: Callable[[FamilyPairPool], Sequence[float]],
    all_artifacts_by_id: Mapping[str, ArtifactVersion],
    *,
    top_n: int = 20,
    aggregation: AggregationMode = "best_any",
) -> MultiAxisBenchmarkReport:
    """Evaluate one scoring arm across all families and aggregate multi-axis metrics."""
    if not cases or len(cases) != len(pools):
        raise ValueError("cases and pools must be non-empty and aligned 1-to-1")

    scope = pools[0].scope
    filter_mode = pools[0].filter_mode
    fam_metrics: list[FamilyMultiAxisMetrics] = []
    short_audits: list[ShortPassageAudit] = []

    for case, pool in zip(cases, pools, strict=True):
        scores = pair_scorer(pool)
        fam_metrics.append(
            evaluate_family_pool(
                case,
                pool,
                scores,
                all_artifacts_by_id,
                top_n=top_n,
                aggregation=aggregation,
            )
        )
        short_audits.append(audit_short_passages(case, filter_mode))

    m = len(fam_metrics)
    return MultiAxisBenchmarkReport(
        arm_name=arm_name,
        scope=scope,
        filter_mode=filter_mode,
        top_n=top_n,
        aggregation=aggregation,
        mean_b1_semantic_ndcg_at_5=round(sum(f.b1_semantic_ndcg_at_5 for f in fam_metrics) / m, 4),
        mean_b1_semantic_ndcg_at_10=round(
            sum(f.b1_semantic_ndcg_at_10 for f in fam_metrics) / m, 4
        ),
        mean_b1_semantic_mrr=round(sum(f.b1_semantic_mrr for f in fam_metrics) / m, 4),
        mean_b1_semantic_recall_at_5=round(
            sum(f.b1_semantic_recall_at_5 for f in fam_metrics) / m, 4
        ),
        mean_b1_semantic_precision_at_5=round(
            sum(f.b1_semantic_precision_at_5 for f in fam_metrics) / m, 4
        ),
        cross_lang_hits_at_5=sum(f.cross_lang_hit_at_5 for f in fam_metrics),
        mean_b1_all_ndcg_at_5=round(sum(f.b1_all_ndcg_at_5 for f in fam_metrics) / m, 4),
        mean_b1_all_ndcg_at_10=round(sum(f.b1_all_ndcg_at_10 for f in fam_metrics) / m, 4),
        mean_b1_all_recall_at_5=round(sum(f.b1_all_recall_at_5 for f in fam_metrics) / m, 4),
        mean_b2_contradiction_recall_at_5=round(
            sum(f.b2_contradiction_recall_at_5 for f in fam_metrics) / m, 4
        ),
        mean_b2_precursor_recall_at_5=round(
            sum(f.b2_precursor_recall_at_5 for f in fam_metrics) / m, 4
        ),
        total_b2_unrelated_fp_at_5=sum(f.b2_unrelated_fp_at_5 for f in fam_metrics),
        total_short_passages=sum(s.total_short_passages for s in short_audits),
        dropped_short_passages=sum(s.dropped_short_passages for s in short_audits),
        dropped_positive_doc_short_passages=sum(
            s.dropped_positive_doc_short_passages for s in short_audits
        ),
        dropped_headline_short_passages=sum(
            s.dropped_headline_short_passages for s in short_audits
        ),
        spans_verified=True,
        families=tuple(fam_metrics),
    )


def compute_sakai_power_sizing(
    candidate_report: MultiAxisBenchmarkReport,
    baseline_report: MultiAxisBenchmarkReport,
    *,
    metric: PowerMetricName = "b1_semantic_ndcg_at_5",
    target_delta: float = 0.05,
    envelope: tuple[int, int] = (16, 30),
) -> dict[str, Any]:
    """Compute paired-difference standard deviation and Sakai (2016) topic-set sample size."""
    diffs = np.asarray(
        [
            float(getattr(c_fam, metric)) - float(getattr(b_fam, metric))
            for c_fam, b_fam in zip(
                candidate_report.families, baseline_report.families, strict=True
            )
        ],
        dtype=np.float64,
    )
    m_pilot = len(diffs)
    mean_diff = float(np.mean(diffs))
    sd_diff = float(np.std(diffs, ddof=1)) if m_pilot > 1 else 0.0
    dz = (mean_diff / sd_diff) if sd_diff > 1e-9 else 0.0

    raw_required_m = (
        envelope[0]
        if sd_diff <= 1e-9
        else int(math.ceil(((_Z_ALPHA_PLUS_BETA * sd_diff) / target_delta) ** 2))
    )
    recommended_m = max(envelope[0], min(envelope[1], raw_required_m))
    mde_by_m = {
        str(m_cand): round(_Z_ALPHA_PLUS_BETA * sd_diff / math.sqrt(m_cand), 4)
        for m_cand in (9, 16, 20, 24, 30)
    }
    return {
        "metric": metric,
        "candidate_arm": candidate_report.arm_name,
        "baseline_arm": baseline_report.arm_name,
        "pilot_families_count": m_pilot,
        "per_family_diffs": [round(float(x), 4) for x in diffs],
        "mean_paired_diff": round(mean_diff, 4),
        "sd_paired_diff": round(sd_diff, 4),
        "effect_size_dz": round(dz, 4),
        "target_delta": target_delta,
        "raw_required_m_80pct_power": raw_required_m,
        "recommended_test_families": recommended_m,
        "mde_at_80pct_power_alpha_0_05": mde_by_m,
    }
