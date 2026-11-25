"""Ordered passage-pair pooling, Reciprocal Rank Fusion (RRF), and multi-axis evaluation (#47).

Implements the Phase 1A functional core of RFC-0047 v2.2:
- Atomic unit: ordered passage pair ``e = (s_chunk, t_chunk)`` with verified character spans.
- Stage-1 Pair-RRF (k=60) combining Lucene BM25 and multilingual-e5-small pair ranks.
- Per-target-document diversification cap (c_max=2) and frozen top-N_max=30 candidate pools.
- Document aggregation via ``best_any`` (fixing ``best_non_identical`` exact-copy demotion).
- Orthogonal evaluation across Axis B1-Semantic (non-verbatim), Axis B1-All, and Axis B2.
- Sakai (2016) empirical paired-difference variance and topic-set power sizing.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

import bm25s
import numpy as np

from civiscope_api.contracts import ArtifactVersion, EvidenceSpan
from civiscope_api.retrieval.chunking import IndexedChunk, chunk_artifacts
from civiscope_api.retrieval.encoder import EmbeddingBackend, EncoderSpec, l2_normalize
from civiscope_api.retrieval.evaluation import CandidateLabel, EventFamilyCase
from civiscope_api.retrieval.filtering import MIN_CHARS_AUDIT, PassageFilterMode, filter_passages

RRF_K_DEFAULT = 60
PER_DOC_PAIR_CAP_DEFAULT = 2
TOP_N_MAX_DEFAULT = 30
MAX_PASSAGE_CHARS_INVARIANT = 1000

NON_VERBATIM_SEMANTIC_POSITIVES = frozenset(
    {CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE}
)
ALL_CORROBORATIVE_POSITIVES = frozenset(
    {CandidateLabel.SYNDICATION, CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE}
)
GRADED_RELEVANCE_B1_ALL: Mapping[CandidateLabel, int] = {
    CandidateLabel.PARAPHRASE: 3,
    CandidateLabel.CROSS_LANGUAGE: 3,
    CandidateLabel.SYNDICATION: 2,
}


@dataclass(frozen=True, slots=True)
class CandidatePair:
    """One ordered ``(seed_chunk, target_chunk)`` candidate pair in a Stage-1 pool."""

    pair_id: str
    family_id: str
    source_version_id: str
    source_passage_id: str
    source_span: EvidenceSpan
    target_version_id: str
    target_passage_id: str
    target_span: EvidenceSpan
    target_label: CandidateLabel
    target_role: str
    bm25_score: float
    bm25_rank: int
    e5_score: float
    e5_rank: int
    rrf_score: float
    rrf_rank: int

    @property
    def query_text(self) -> str:
        return self.source_span.quote

    @property
    def document_text(self) -> str:
        return self.target_span.quote


@dataclass(frozen=True, slots=True)
class FamilyPairPool:
    """Frozen Stage-1 top-N candidate pair pool for one event family."""

    family_id: str
    scope: Literal["in_family", "pooled"]
    filter_mode: PassageFilterMode
    seed_version_id: str
    seed_passage_count: int
    total_candidate_pairs_scored: int
    pairs: tuple[CandidatePair, ...]
    gold_semantic_survival_at_n: Mapping[int, float]
    gold_all_survival_at_n: Mapping[int, float]
    unique_seed_passages_at_20: int


@dataclass(frozen=True, slots=True)
class ShortPassageAudit:
    """Short-passage (< 80 char) retention counts for one family and filter mode."""

    family_id: str
    mode: PassageFilterMode
    total_short_passages: int
    dropped_short_passages: int
    dropped_positive_doc_short_passages: int
    dropped_headline_short_passages: int


@dataclass(frozen=True, slots=True)
class FamilyMultiAxisMetrics:
    """Per-family orthogonal evaluation metrics across Axes B1-Semantic, B1-All, and B2."""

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
    scope: Literal["in_family", "pooled"]
    filter_mode: PassageFilterMode
    top_n: int
    aggregation: Literal["best_any", "best_non_identical"]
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


def assert_chunk_length_invariant(artifacts: Sequence[ArtifactVersion]) -> int:
    """Verify every extracted passage has length <= 1000 chars so c1200 and c1000 match."""
    max_len = 0
    for art in artifacts:
        for p in art.passages:
            txt = art.passage_text(p).strip()
            max_len = max(max_len, len(txt))
            if len(txt) > MAX_PASSAGE_CHARS_INVARIANT:
                raise ValueError(
                    f"Passage {art.version_id}:{p.passage_id} has length {len(txt)} > "
                    f"{MAX_PASSAGE_CHARS_INVARIANT}, breaking c1200/c1000 chunk identity"
                )
    return max_len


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
        for p in art.passages:
            txt = art.passage_text(p).strip()
            if len(txt) >= MIN_CHARS_AUDIT:
                continue
            total_short += 1
            if p.passage_id not in kept_ids:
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


def score_bm25_pair_matrix(
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
    *,
    k1: float = 1.2,
    b: float = 0.75,
) -> np.ndarray:
    """Return shape ``(len(seed_chunks), len(cand_chunks))`` Lucene BM25 pair score matrix."""
    if not seed_chunks or not cand_chunks:
        return np.zeros((len(seed_chunks), len(cand_chunks)), dtype=np.float64)
    retriever = bm25s.BM25(method="lucene", k1=k1, b=b)
    cand_tokens = bm25s.tokenize(
        [c.text for c in cand_chunks], stopwords=None, token_pattern=r"(?u)\w+", show_progress=False
    )
    seed_tokens = bm25s.tokenize(
        [c.text for c in seed_chunks], stopwords=None, token_pattern=r"(?u)\w+", show_progress=False
    )
    retriever.index(cand_tokens, show_progress=False)
    indices, scores = retriever.retrieve(seed_tokens, k=len(cand_chunks), show_progress=False)
    matrix = np.zeros((len(seed_chunks), len(cand_chunks)), dtype=np.float64)
    for s_idx in range(len(seed_chunks)):
        for r_idx in range(indices.shape[1]):
            c_idx = int(indices[s_idx, r_idx])
            matrix[s_idx, c_idx] = float(scores[s_idx, r_idx])
    return matrix


_DEFAULT_ENCODER_SPEC = EncoderSpec()


def score_e5_pair_matrix(
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
    backend: EmbeddingBackend,
    *,
    spec: EncoderSpec = _DEFAULT_ENCODER_SPEC,
) -> np.ndarray:
    """Return shape ``(len(seed_chunks), len(cand_chunks))`` cosine similarity matrix."""
    if not seed_chunks or not cand_chunks:
        return np.zeros((len(seed_chunks), len(cand_chunks)), dtype=np.float64)
    q_texts = [f"{spec.query_prefix}{c.text}" for c in seed_chunks]
    p_texts = [f"{spec.passage_prefix}{c.text}" for c in cand_chunks]
    vecs = l2_normalize(backend([*q_texts, *p_texts]))
    q_vecs = vecs[: len(q_texts)]
    p_vecs = vecs[len(q_texts) :]
    return np.clip((q_vecs @ p_vecs.T).astype(np.float64), -1.0, 1.0)


def _rank_pairs_from_matrix(
    matrix: np.ndarray,
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
) -> dict[tuple[int, int], int]:
    """Assign 1-based deterministic ranks to all ``(s_idx, c_idx)`` pairs by descending score."""
    items: list[tuple[float, str, str, str, int, int]] = []
    for s_idx, s_ch in enumerate(seed_chunks):
        for c_idx, c_ch in enumerate(cand_chunks):
            items.append(
                (
                    -float(matrix[s_idx, c_idx]),
                    c_ch.version_id,
                    c_ch.passage_id,
                    s_ch.passage_id,
                    s_idx,
                    c_idx,
                )
            )
    items.sort()
    return {(s_idx, c_idx): rank for rank, (*_, s_idx, c_idx) in enumerate(items, start=1)}


def build_stage1_pair_pool(
    case: EventFamilyCase,
    candidate_artifacts: Sequence[ArtifactVersion],
    labels_by_version: Mapping[str, CandidateLabel],
    roles_by_version: Mapping[str, str],
    *,
    filter_mode: PassageFilterMode,
    scope: Literal["in_family", "pooled"],
    e5_backend: EmbeddingBackend,
    rrf_k: int = RRF_K_DEFAULT,
    per_doc_cap: int = PER_DOC_PAIR_CAP_DEFAULT,
    top_n_max: int = TOP_N_MAX_DEFAULT,
) -> FamilyPairPool:
    """Build the frozen Stage-1 Pair-RRF candidate pool (top-N_max=30, c_max=2/doc)."""
    all_arts = (
        case.seed,
        *[a for a in candidate_artifacts if a.version_id != case.seed.version_id],
    )
    assert_chunk_length_invariant(all_arts)
    # Chunk size 1000 matches E5 and BM25 identically because all passages are <= 1000 chars
    chunks = chunk_artifacts(
        all_arts, chunk_size=1000, chunk_overlap=150, passage_filter=filter_mode
    )
    seed_chunks = [c for c in chunks if c.version_id == case.seed.version_id]
    cand_chunks = [c for c in chunks if c.version_id != case.seed.version_id]

    bm25_mat = score_bm25_pair_matrix(seed_chunks, cand_chunks)
    e5_mat = score_e5_pair_matrix(seed_chunks, cand_chunks, e5_backend)
    bm25_ranks = _rank_pairs_from_matrix(bm25_mat, seed_chunks, cand_chunks)
    e5_ranks = _rank_pairs_from_matrix(e5_mat, seed_chunks, cand_chunks)

    raw_pairs: list[tuple[float, float, str, str, str, int, int]] = []
    for s_idx, s_ch in enumerate(seed_chunks):
        for c_idx, c_ch in enumerate(cand_chunks):
            r_bm25 = bm25_ranks[(s_idx, c_idx)]
            r_e5 = e5_ranks[(s_idx, c_idx)]
            rrf = (1.0 / (rrf_k + r_bm25)) + (1.0 / (rrf_k + r_e5))
            e5_sc = float(e5_mat[s_idx, c_idx])
            raw_pairs.append(
                (-rrf, -e5_sc, c_ch.version_id, c_ch.passage_id, s_ch.passage_id, s_idx, c_idx)
            )
    raw_pairs.sort()

    doc_counts: dict[str, int] = defaultdict(int)
    selected: list[CandidatePair] = []
    for neg_rrf, _neg_e5, target_vid, _t_pid, _s_pid, s_idx, c_idx in raw_pairs:
        if doc_counts[target_vid] >= per_doc_cap:
            continue
        doc_counts[target_vid] += 1
        s_ch = seed_chunks[s_idx]
        c_ch = cand_chunks[c_idx]
        rrf_rank = len(selected) + 1
        selected.append(
            CandidatePair(
                pair_id=f"{case.family_id}:{scope}:{filter_mode}:r{rrf_rank:02d}",
                family_id=case.family_id,
                source_version_id=s_ch.version_id,
                source_passage_id=s_ch.passage_id,
                source_span=s_ch.span,
                target_version_id=c_ch.version_id,
                target_passage_id=c_ch.passage_id,
                target_span=c_ch.span,
                target_label=labels_by_version.get(c_ch.version_id, CandidateLabel.UNRELATED),
                target_role=roles_by_version.get(c_ch.version_id, "unrelated"),
                bm25_score=round(float(bm25_mat[s_idx, c_idx]), 6),
                bm25_rank=bm25_ranks[(s_idx, c_idx)],
                e5_score=round(float(e5_mat[s_idx, c_idx]), 6),
                e5_rank=e5_ranks[(s_idx, c_idx)],
                rrf_score=round(-neg_rrf, 8),
                rrf_rank=rrf_rank,
            )
        )
        if len(selected) >= top_n_max:
            break

    sem_gold_ids = {
        vid for vid, lbl in case.labels.items() if lbl in NON_VERBATIM_SEMANTIC_POSITIVES
    }
    all_gold_ids = {vid for vid, lbl in case.labels.items() if lbl in ALL_CORROBORATIVE_POSITIVES}

    sem_survival: dict[int, float] = {}
    all_survival: dict[int, float] = {}
    for n_cut in (10, 20, 30):
        present = {p.target_version_id for p in selected[:n_cut]}
        sem_survival[n_cut] = (
            round(len(present & sem_gold_ids) / len(sem_gold_ids), 4) if sem_gold_ids else 1.0
        )
        all_survival[n_cut] = (
            round(len(present & all_gold_ids) / len(all_gold_ids), 4) if all_gold_ids else 1.0
        )

    unique_seeds_20 = len({p.source_passage_id for p in selected[:20]})
    return FamilyPairPool(
        family_id=case.family_id,
        scope=scope,
        filter_mode=filter_mode,
        seed_version_id=case.seed.version_id,
        seed_passage_count=len(seed_chunks),
        total_candidate_pairs_scored=len(raw_pairs),
        pairs=tuple(selected),
        gold_semantic_survival_at_n=sem_survival,
        gold_all_survival_at_n=all_survival,
        unique_seed_passages_at_20=unique_seeds_20,
    )


def aggregate_document_ranking(
    pairs: Sequence[CandidatePair],
    pair_scores: Sequence[float],
    *,
    top_n: int = 20,
    aggregation: Literal["best_any", "best_non_identical"] = "best_any",
) -> list[tuple[str, float, CandidatePair]]:
    """Aggregate Stage-2 pair scores to document ranks over the top-N Stage-1 slice."""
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

    if aggregation == "best_non_identical":
        chosen = {vid: best_non_id.get(vid, item) for vid, item in best_any.items()}
    else:
        chosen = best_any

    ranked = sorted(chosen.items(), key=lambda kv: (-kv[1][0], kv[0]))
    return [(vid, round(sc, 6), pair) for vid, (sc, pair) in ranked]


def _binary_ndcg_at_k(
    ranked_vids: Sequence[str],
    positive_vids: frozenset[str],
    *,
    k: int,
) -> float:
    if not positive_vids or k <= 0:
        return 0.0
    dcg = 0.0
    for idx, vid in enumerate(ranked_vids[:k]):
        if vid in positive_vids:
            dcg += 1.0 / math.log2(idx + 2)
    ideal_hits = min(k, len(positive_vids))
    idcg = sum(1.0 / math.log2(i + 2) for i in range(ideal_hits))
    return dcg / idcg if idcg > 0.0 else 0.0


def _graded_ndcg_at_k(
    ranked_vids: Sequence[str],
    gains_by_vid: Mapping[str, int],
    *,
    k: int,
) -> float:
    positive_gains = sorted((g for g in gains_by_vid.values() if g > 0), reverse=True)
    if not positive_gains or k <= 0:
        return 0.0
    dcg = 0.0
    for idx, vid in enumerate(ranked_vids[:k]):
        g = gains_by_vid.get(vid, 0)
        if g > 0:
            dcg += float((2**g) - 1) / math.log2(idx + 2)
    idcg = sum(float((2**g) - 1) / math.log2(i + 2) for i, g in enumerate(positive_gains[:k]))
    return dcg / idcg if idcg > 0.0 else 0.0


def _mrr(ranked_vids: Sequence[str], positive_vids: frozenset[str]) -> float:
    for idx, vid in enumerate(ranked_vids, start=1):
        if vid in positive_vids:
            return 1.0 / idx
    return 0.0


def evaluate_family_pool(
    case: EventFamilyCase,
    pool: FamilyPairPool,
    pair_scores: Sequence[float],
    all_artifacts_by_id: Mapping[str, ArtifactVersion],
    *,
    top_n: int = 20,
    aggregation: Literal["best_any", "best_non_identical"] = "best_any",
) -> FamilyMultiAxisMetrics:
    """Compute Axis B1-Semantic, Axis B1-All, and Axis B2 metrics for one family pool."""
    ranked = aggregate_document_ranking(
        pool.pairs, pair_scores, top_n=top_n, aggregation=aggregation
    )
    for _vid, _sc, pair in ranked:
        src_art = all_artifacts_by_id[pair.source_version_id]
        tgt_art = all_artifacts_by_id[pair.target_version_id]
        if not src_art.supports(pair.source_span) or not tgt_art.supports(pair.target_span):
            raise AssertionError(f"Span verification failed in {case.family_id}: {pair.pair_id}")

    ranked_vids = [vid for vid, _sc, _pair in ranked]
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
        b1_semantic_ndcg_at_5=round(_binary_ndcg_at_k(ranked_vids, sem_pos, k=5), 4),
        b1_semantic_ndcg_at_10=round(_binary_ndcg_at_k(ranked_vids, sem_pos, k=10), 4),
        b1_semantic_mrr=round(_mrr(ranked_vids, sem_pos), 4),
        b1_semantic_recall_at_5=round(sem_hits_5 / len(sem_pos), 4) if sem_pos else 0.0,
        b1_semantic_precision_at_5=round(sem_hits_5 / 5.0, 4),
        cross_lang_rank=xlang_rank,
        cross_lang_hit_at_5=1 if (xlang_rank is not None and xlang_rank <= 5) else 0,
        syndication_rank=synd_rank,
        b1_all_ndcg_at_5=round(_graded_ndcg_at_k(ranked_vids, graded_gains, k=5), 4),
        b1_all_ndcg_at_10=round(_graded_ndcg_at_k(ranked_vids, graded_gains, k=10), 4),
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
                "version_id": vid,
                "label": str(case.labels.get(vid, CandidateLabel.UNRELATED)),
                "role": pair.target_role,
                "score": sc,
                "source_passage_id": pair.source_passage_id,
                "target_passage_id": pair.target_passage_id,
            }
            for idx, (vid, sc, pair) in enumerate(ranked, start=1)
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
    aggregation: Literal["best_any", "best_non_identical"] = "best_any",
) -> MultiAxisBenchmarkReport:
    """Evaluate a scoring arm across all families and return a MultiAxisBenchmarkReport."""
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
    metric: Literal[
        "b1_semantic_ndcg_at_5", "b1_semantic_ndcg_at_10", "b1_semantic_mrr", "b1_all_ndcg_at_5"
    ] = "b1_semantic_ndcg_at_5",
    target_delta: float = 0.05,
    envelope: tuple[int, int] = (16, 30),
) -> dict[str, Any]:
    """Compute empirical paired difference SD and Sakai (2016) topic-set power sizing."""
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

    # Two-sided alpha=0.05 (z=1.95996), power=0.80 (z=0.84162) -> (z_alpha/2 + z_beta)^2 = 7.8489
    z_factor = 1.959963984540054 + 0.8416212335729143
    if sd_diff <= 1e-9:
        raw_required_m = envelope[0]
    else:
        raw_required_m = int(math.ceil(((z_factor * sd_diff) / target_delta) ** 2))
    recommended_m = max(envelope[0], min(envelope[1], raw_required_m))

    mde_by_m = {
        str(m_cand): round(z_factor * sd_diff / math.sqrt(m_cand), 4)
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
        "recommended_vault2_m_in_envelope": recommended_m,
        "mde_at_80pct_power_alpha_0_05": mde_by_m,
        "report_dict": asdict(candidate_report)["arm_name"],
    }
