"""High-performance Stage-1 passage-pair pooling, Pair-RRF, JSONL persistence & budget guard."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import bm25s
import numpy as np

from civiscope_api.contracts import ArtifactVersion, EvidenceSpan
from civiscope_api.contracts.common import sha256_digest
from civiscope_api.evaluation.corpus import assert_chunk_length_invariant
from civiscope_api.retrieval.chunking import IndexedChunk, chunk_artifacts
from civiscope_api.retrieval.encoder import EmbeddingBackend, EncoderSpec, l2_normalize
from civiscope_api.retrieval.evaluation import CandidateLabel, EventFamilyCase
from civiscope_api.retrieval.filtering import PassageFilterMode

PoolScope = Literal["in_family", "pooled"]

RRF_K_DEFAULT = 60
PER_DOC_PAIR_CAP_DEFAULT = 2
TOP_N_MAX_DEFAULT = 30
CLOUD_MAX_CALLS_CAP = 150
CLOUD_MAX_EST_COST_USD = 0.50

NON_VERBATIM_SEMANTIC_POSITIVES = frozenset(
    {CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE}
)
ALL_CORROBORATIVE_POSITIVES = frozenset(
    {CandidateLabel.SYNDICATION, CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE}
)

_DEFAULT_ENCODER_SPEC = EncoderSpec()
_BM25_TOKEN_PATTERN = r"(?u)\w+"


@dataclass(frozen=True, slots=True)
class CandidatePair:
    """One ordered ``(seed_chunk, target_chunk)`` pair in a frozen Stage-1 candidate pool."""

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
    scope: PoolScope
    filter_mode: PassageFilterMode
    seed_version_id: str
    seed_passage_count: int
    total_candidate_pairs_scored: int
    pairs: tuple[CandidatePair, ...]
    gold_semantic_survival_at_n: Mapping[int, float]
    gold_all_survival_at_n: Mapping[int, float]
    unique_seed_passages_at_20: int


def _tokenize_bm25(texts: Sequence[str]) -> Any:
    return bm25s.tokenize(
        list(texts), stopwords=None, token_pattern=_BM25_TOKEN_PATTERN, show_progress=False
    )


def score_bm25_pair_matrix(
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
    *,
    k1: float = 1.2,
    b: float = 0.75,
) -> np.ndarray:
    """Return shape ``(len(seed_chunks), len(cand_chunks))`` Lucene BM25 score matrix."""
    n_s, n_c = len(seed_chunks), len(cand_chunks)
    if n_s == 0 or n_c == 0:
        return np.zeros((n_s, n_c), dtype=np.float64)
    retriever = bm25s.BM25(method="lucene", k1=k1, b=b)
    retriever.index(_tokenize_bm25([c.text for c in cand_chunks]), show_progress=False)
    indices, scores = retriever.retrieve(
        _tokenize_bm25([c.text for c in seed_chunks]), k=n_c, show_progress=False
    )
    matrix = np.zeros((n_s, n_c), dtype=np.float64)
    row_idx = np.arange(n_s)[:, None]
    matrix[row_idx, indices] = scores.astype(np.float64, copy=False)
    return matrix


def score_e5_pair_matrix(
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
    backend: EmbeddingBackend,
    *,
    spec: EncoderSpec = _DEFAULT_ENCODER_SPEC,
) -> np.ndarray:
    """Return shape ``(len(seed_chunks), len(cand_chunks))`` cosine similarity matrix."""
    n_s, n_c = len(seed_chunks), len(cand_chunks)
    if n_s == 0 or n_c == 0:
        return np.zeros((n_s, n_c), dtype=np.float64)
    q_texts = [f"{spec.query_prefix}{c.text}" for c in seed_chunks]
    p_texts = [f"{spec.passage_prefix}{c.text}" for c in cand_chunks]
    q_vecs = l2_normalize(backend(q_texts))
    p_vecs = l2_normalize(backend(p_texts))
    return np.clip((q_vecs @ p_vecs.T).astype(np.float64), -1.0, 1.0)


def _rank_matrix_deterministic(
    matrix: np.ndarray,
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
) -> np.ndarray:
    """Assign 1-based deterministic ranks matching tuple sort ``(-score, c_vid, c_pid, s_pid)``."""
    n_s, n_c = matrix.shape
    if n_s == 0 or n_c == 0:
        return np.empty((n_s, n_c), dtype=np.int64)

    # Pre-assign integer tie-break ordinals once in O(n_s + n_c) instead of string-tuple sorts
    s_pids = [c.passage_id for c in seed_chunks]
    s_ord_map = {pid: idx for idx, pid in enumerate(sorted(set(s_pids)))}
    s_ord = np.asarray([s_ord_map[pid] for pid in s_pids], dtype=np.int64)

    c_keys = [(c.version_id, c.passage_id) for c in cand_chunks]
    c_ord_map = {k: idx for idx, k in enumerate(sorted(set(c_keys)))}
    c_ord = np.asarray([c_ord_map[k] for k in c_keys], dtype=np.int64)

    flat_scores = -matrix.ravel()
    flat_s_ord = np.repeat(s_ord, n_c)
    flat_c_ord = np.tile(c_ord, n_s)
    # lexsort sorts by last key first -> primary: score, secondary: cand, tertiary: seed
    order = np.lexsort((flat_s_ord, flat_c_ord, flat_scores))
    ranks = np.empty(n_s * n_c, dtype=np.int64)
    ranks[order] = np.arange(1, n_s * n_c + 1, dtype=np.int64)
    return ranks.reshape((n_s, n_c))


def _assemble_pool_from_matrices(
    case: EventFamilyCase,
    seed_chunks: Sequence[IndexedChunk],
    cand_chunks: Sequence[IndexedChunk],
    bm25_mat: np.ndarray,
    e5_mat: np.ndarray,
    labels_by_version: Mapping[str, CandidateLabel],
    roles_by_version: Mapping[str, str],
    *,
    filter_mode: PassageFilterMode,
    scope: PoolScope,
    rrf_k: int = RRF_K_DEFAULT,
    per_doc_cap: int = PER_DOC_PAIR_CAP_DEFAULT,
    top_n_max: int = TOP_N_MAX_DEFAULT,
) -> FamilyPairPool:
    """Fuse BM25 and E5 pair matrices via Pair-RRF with per-document cap and survival audit."""
    n_s, n_c = len(seed_chunks), len(cand_chunks)
    bm25_ranks = _rank_matrix_deterministic(bm25_mat, seed_chunks, cand_chunks)
    e5_ranks = _rank_matrix_deterministic(e5_mat, seed_chunks, cand_chunks)
    rrf_mat = (1.0 / (rrf_k + bm25_ranks)) + (1.0 / (rrf_k + e5_ranks))

    # Deterministic order: (-rrf, -e5, target_vid, target_pid, source_pid)
    s_pids = [c.passage_id for c in seed_chunks]
    s_ord_map = {pid: idx for idx, pid in enumerate(sorted(set(s_pids)))}
    s_ord = np.repeat(np.asarray([s_ord_map[pid] for pid in s_pids], dtype=np.int64), n_c)

    c_keys = [(c.version_id, c.passage_id) for c in cand_chunks]
    c_ord_map = {k: idx for idx, k in enumerate(sorted(set(c_keys)))}
    c_ord = np.tile(np.asarray([c_ord_map[k] for k in c_keys], dtype=np.int64), n_s)

    flat_order = np.lexsort((s_ord, c_ord, -e5_mat.ravel(), -rrf_mat.ravel()))

    doc_counts: dict[str, int] = defaultdict(int)
    selected: list[CandidatePair] = []
    for flat_idx in flat_order:
        s_idx, c_idx = divmod(int(flat_idx), n_c)
        c_ch = cand_chunks[c_idx]
        if doc_counts[c_ch.version_id] >= per_doc_cap:
            continue
        doc_counts[c_ch.version_id] += 1
        s_ch = seed_chunks[s_idx]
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
                bm25_rank=int(bm25_ranks[s_idx, c_idx]),
                e5_score=round(float(e5_mat[s_idx, c_idx]), 6),
                e5_rank=int(e5_ranks[s_idx, c_idx]),
                rrf_score=round(float(rrf_mat[s_idx, c_idx]), 8),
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

    return FamilyPairPool(
        family_id=case.family_id,
        scope=scope,
        filter_mode=filter_mode,
        seed_version_id=case.seed.version_id,
        seed_passage_count=n_s,
        total_candidate_pairs_scored=n_s * n_c,
        pairs=tuple(selected),
        gold_semantic_survival_at_n=sem_survival,
        gold_all_survival_at_n=all_survival,
        unique_seed_passages_at_20=len({p.source_passage_id for p in selected[:20]}),
    )


def build_stage1_pair_pool(
    case: EventFamilyCase,
    candidate_artifacts: Sequence[ArtifactVersion],
    labels_by_version: Mapping[str, CandidateLabel],
    roles_by_version: Mapping[str, str],
    *,
    filter_mode: PassageFilterMode,
    scope: PoolScope,
    e5_backend: EmbeddingBackend,
    rrf_k: int = RRF_K_DEFAULT,
    per_doc_cap: int = PER_DOC_PAIR_CAP_DEFAULT,
    top_n_max: int = TOP_N_MAX_DEFAULT,
) -> FamilyPairPool:
    """Build one frozen Stage-1 Pair-RRF candidate pool (top-N_max=30, c_max=2/doc)."""
    all_arts = (
        case.seed,
        *[a for a in candidate_artifacts if a.version_id != case.seed.version_id],
    )
    assert_chunk_length_invariant(all_arts)
    chunks = chunk_artifacts(
        all_arts, chunk_size=1000, chunk_overlap=150, passage_filter=filter_mode
    )
    seed_chunks = [c for c in chunks if c.version_id == case.seed.version_id]
    cand_chunks = [c for c in chunks if c.version_id != case.seed.version_id]

    bm25_mat = score_bm25_pair_matrix(seed_chunks, cand_chunks)
    e5_mat = score_e5_pair_matrix(seed_chunks, cand_chunks, e5_backend)
    return _assemble_pool_from_matrices(
        case,
        seed_chunks,
        cand_chunks,
        bm25_mat,
        e5_mat,
        labels_by_version,
        roles_by_version,
        filter_mode=filter_mode,
        scope=scope,
        rrf_k=rrf_k,
        per_doc_cap=per_doc_cap,
        top_n_max=top_n_max,
    )


class PooledStage1Index:
    """Pre-indexed O(M) Stage-1 corpus index eliminating redundant encoding across pooled families.

    When generating cross-family pooled candidate sets across M families, naive per-family pooling
    re-encodes every candidate passage M times (O(M^2)). This index encodes each unique passage
    text once and indexes the pooled BM25 corpus once, reducing encoding work by ~M times while
    preserving exact mathematical equivalence with ``build_stage1_pair_pool``.
    """

    def __init__(
        self,
        *,
        filter_mode: PassageFilterMode,
        cand_chunks: tuple[IndexedChunk, ...],
        cand_vecs: np.ndarray,
        bm25_retriever: bm25s.BM25,
        e5_backend: EmbeddingBackend,
        spec: EncoderSpec = _DEFAULT_ENCODER_SPEC,
    ) -> None:
        self.filter_mode = filter_mode
        self._cand_chunks = cand_chunks
        self._cand_vecs = cand_vecs
        self._bm25 = bm25_retriever
        self._e5_backend = e5_backend
        self._spec = spec
        self._query_vec_cache: dict[str, np.ndarray] = {}

    @classmethod
    def build(
        cls,
        candidate_artifacts: Sequence[ArtifactVersion],
        *,
        filter_mode: PassageFilterMode,
        e5_backend: EmbeddingBackend,
        spec: EncoderSpec = _DEFAULT_ENCODER_SPEC,
        k1: float = 1.2,
        b: float = 0.75,
    ) -> PooledStage1Index:
        """Chunk, filter, BM25-index, and E5-encode the pooled candidate corpus once."""
        assert_chunk_length_invariant(candidate_artifacts)
        cand_chunks = tuple(
            chunk_artifacts(
                candidate_artifacts, chunk_size=1000, chunk_overlap=150, passage_filter=filter_mode
            )
        )
        p_texts = [f"{spec.passage_prefix}{c.text}" for c in cand_chunks]
        cand_vecs = (
            l2_normalize(e5_backend(p_texts)) if p_texts else np.zeros((0, 8), dtype=np.float32)
        )
        retriever = bm25s.BM25(method="lucene", k1=k1, b=b)
        if cand_chunks:
            retriever.index(_tokenize_bm25([c.text for c in cand_chunks]), show_progress=False)
        return cls(
            filter_mode=filter_mode,
            cand_chunks=cand_chunks,
            cand_vecs=cand_vecs,
            bm25_retriever=retriever,
            e5_backend=e5_backend,
            spec=spec,
        )

    def _encode_queries(self, seed_chunks: Sequence[IndexedChunk]) -> np.ndarray:
        missing = [c.text for c in seed_chunks if c.text not in self._query_vec_cache]
        if missing:
            unique_missing = list(dict.fromkeys(missing))
            q_texts = [f"{self._spec.query_prefix}{t}" for t in unique_missing]
            vecs = l2_normalize(self._e5_backend(q_texts))
            for txt, vec in zip(unique_missing, vecs, strict=True):
                self._query_vec_cache[txt] = vec
        return np.stack([self._query_vec_cache[c.text] for c in seed_chunks], axis=0)

    def build_pool(
        self,
        case: EventFamilyCase,
        all_candidates: Sequence[ArtifactVersion],
        labels_by_version: Mapping[str, CandidateLabel],
        roles_by_version: Mapping[str, str],
        *,
        rrf_k: int = RRF_K_DEFAULT,
        per_doc_cap: int = PER_DOC_PAIR_CAP_DEFAULT,
        top_n_max: int = TOP_N_MAX_DEFAULT,
    ) -> FamilyPairPool:
        """Build a pooled Stage-1 Pair-RRF pool for ``case`` using cached candidate encodings.

        Note: Repeated-boilerplate counts for the seed follow the exact corpus distribution of
        ``(case.seed, *all_candidates)`` so seed filtering matches ``build_stage1_pair_pool``.
        """
        # Filter the seed against the full pooled artifact list so repetition counts match exactly
        seed_only_pool_arts = (
            case.seed,
            *[a for a in all_candidates if a.version_id != case.seed.version_id],
        )
        # Only extract chunks for the seed using the full repetition context
        all_filtered_chunks = chunk_artifacts(
            seed_only_pool_arts,
            chunk_size=1000,
            chunk_overlap=150,
            passage_filter=self.filter_mode,
        )
        seed_chunks = [c for c in all_filtered_chunks if c.version_id == case.seed.version_id]
        cand_chunks = [c for c in all_filtered_chunks if c.version_id != case.seed.version_id]

        # Fast path: if candidate chunk list matches pre-indexed corpus exactly, reuse BM25 + E5!
        cand_ids = tuple((c.version_id, c.passage_id) for c in cand_chunks)
        indexed_ids = tuple((c.version_id, c.passage_id) for c in self._cand_chunks)
        if cand_ids == indexed_ids and seed_chunks and cand_chunks:
            n_s, n_c = len(seed_chunks), len(cand_chunks)
            q_vecs = self._encode_queries(seed_chunks)
            e5_mat = np.clip((q_vecs @ self._cand_vecs.T).astype(np.float64), -1.0, 1.0)
            indices, scores = self._bm25.retrieve(
                _tokenize_bm25([c.text for c in seed_chunks]), k=n_c, show_progress=False
            )
            bm25_mat = np.zeros((n_s, n_c), dtype=np.float64)
            bm25_mat[np.arange(n_s)[:, None], indices] = scores.astype(np.float64, copy=False)
        else:
            # Fallback if adding case.seed flipped a repeated_count >= 4 boundary
            bm25_mat = score_bm25_pair_matrix(seed_chunks, cand_chunks)
            e5_mat = score_e5_pair_matrix(seed_chunks, cand_chunks, self._e5_backend)

        return _assemble_pool_from_matrices(
            case,
            seed_chunks,
            cand_chunks,
            bm25_mat,
            e5_mat,
            labels_by_version,
            roles_by_version,
            filter_mode=self.filter_mode,
            scope="pooled",
            rrf_k=rrf_k,
            per_doc_cap=per_doc_cap,
            top_n_max=top_n_max,
        )


def build_pools_for_scope(
    cases: Sequence[EventFamilyCase],
    roles_by_family: Mapping[str, Mapping[str, str]],
    *,
    scope: PoolScope,
    filter_mode: PassageFilterMode,
    e5_backend: EmbeddingBackend,
    rrf_k: int = RRF_K_DEFAULT,
    per_doc_cap: int = PER_DOC_PAIR_CAP_DEFAULT,
    top_n_max: int = TOP_N_MAX_DEFAULT,
) -> tuple[FamilyPairPool, ...]:
    """Build Stage-1 candidate pools for all families under ``scope`` and ``filter_mode``."""
    if scope == "in_family":
        return tuple(
            build_stage1_pair_pool(
                case,
                case.candidates,
                case.labels,
                roles_by_family[case.family_id],
                filter_mode=filter_mode,
                scope="in_family",
                e5_backend=e5_backend,
                rrf_k=rrf_k,
                per_doc_cap=per_doc_cap,
                top_n_max=top_n_max,
            )
            for case in cases
        )

    all_candidates = tuple(art for c in cases for art in c.candidates)
    pooled_index = PooledStage1Index.build(
        all_candidates, filter_mode=filter_mode, e5_backend=e5_backend
    )
    return tuple(
        pooled_index.build_pool(
            case,
            all_candidates,
            case.labels,
            roles_by_family[case.family_id],
            rrf_k=rrf_k,
            per_doc_cap=per_doc_cap,
            top_n_max=top_n_max,
        )
        for case in cases
    )


def serialize_pool_record(pool: FamilyPairPool) -> dict[str, Any]:
    """Convert a ``FamilyPairPool`` into a deterministic JSON-serializable dictionary."""
    raw = asdict(pool)
    for pair_dict in raw["pairs"]:
        pair_dict["source_span"] = pair_dict["source_span"].model_dump(mode="json")
        pair_dict["target_span"] = pair_dict["target_span"].model_dump(mode="json")
        pair_dict["target_label"] = str(pair_dict["target_label"])
    raw["gold_semantic_survival_at_n"] = {
        str(k): v for k, v in pool.gold_semantic_survival_at_n.items()
    }
    raw["gold_all_survival_at_n"] = {str(k): v for k, v in pool.gold_all_survival_at_n.items()}
    return raw


def deserialize_pool_record(raw: Mapping[str, Any]) -> FamilyPairPool:
    """Reconstruct an immutable ``FamilyPairPool`` from its serialized JSONL record."""
    pairs = tuple(
        CandidatePair(
            pair_id=p["pair_id"],
            family_id=p["family_id"],
            source_version_id=p["source_version_id"],
            source_passage_id=p["source_passage_id"],
            source_span=EvidenceSpan.model_validate(p["source_span"]),
            target_version_id=p["target_version_id"],
            target_passage_id=p["target_passage_id"],
            target_span=EvidenceSpan.model_validate(p["target_span"]),
            target_label=CandidateLabel(p["target_label"]),
            target_role=p["target_role"],
            bm25_score=float(p["bm25_score"]),
            bm25_rank=int(p["bm25_rank"]),
            e5_score=float(p["e5_score"]),
            e5_rank=int(p["e5_rank"]),
            rrf_score=float(p["rrf_score"]),
            rrf_rank=int(p["rrf_rank"]),
        )
        for p in raw["pairs"]
    )
    return FamilyPairPool(
        family_id=str(raw["family_id"]),
        scope=raw["scope"],
        filter_mode=raw["filter_mode"],
        seed_version_id=str(raw["seed_version_id"]),
        seed_passage_count=int(raw["seed_passage_count"]),
        total_candidate_pairs_scored=int(raw["total_candidate_pairs_scored"]),
        pairs=pairs,
        gold_semantic_survival_at_n={
            int(k): float(v) for k, v in raw["gold_semantic_survival_at_n"].items()
        },
        gold_all_survival_at_n={int(k): float(v) for k, v in raw["gold_all_survival_at_n"].items()},
        unique_seed_passages_at_20=int(raw["unique_seed_passages_at_20"]),
    )


def save_frozen_pools(pools: Sequence[FamilyPairPool], out_jsonl: Path) -> str:
    """Write ``pools`` as deterministic JSONL and return the file's SHA-256 digest."""
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(serialize_pool_record(p), sort_keys=True) for p in pools]
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    out_jsonl.write_bytes(payload)
    return sha256_digest(payload)


def load_frozen_pools(jsonl_path: Path) -> tuple[FamilyPairPool, ...]:
    """Load all frozen ``FamilyPairPool`` records from ``jsonl_path``."""
    return tuple(
        deserialize_pool_record(json.loads(line))
        for line in jsonl_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    )


def verify_cloud_api_preflight_budget(
    pools: Sequence[FamilyPairPool],
    *,
    max_calls: int = CLOUD_MAX_CALLS_CAP,
    max_cost_usd: float = CLOUD_MAX_EST_COST_USD,
) -> dict[str, Any]:
    """Verify planned Cloud API calls and cost on pooled + structure_aware_general (top-20)."""
    target_pools = [
        p for p in pools if p.scope == "pooled" and p.filter_mode == "structure_aware_general"
    ]
    total_calls = 0
    total_est_tokens = 0
    for pool in target_pools:
        by_seed: dict[str, list[str]] = defaultdict(list)
        seed_text_by_pid: dict[str, str] = {}
        for pair in pool.pairs[:20]:
            by_seed[pair.source_passage_id].append(pair.document_text)
            seed_text_by_pid[pair.source_passage_id] = pair.query_text
        total_calls += len(by_seed)
        for pid, doc_texts in by_seed.items():
            q_tok = max(1, len(seed_text_by_pid[pid]) // 3)
            d_tok = sum(max(1, len(dt) // 3) for dt in doc_texts)
            total_est_tokens += (q_tok * len(doc_texts)) + d_tok

    est_voyage_usd = round((total_est_tokens / 1_000_000.0) * 0.05, 4)
    est_vertex_usd = round((total_calls / 1000.0) * 1.00, 4)
    est_cohere_paid_usd = round((total_calls / 1000.0) * 2.00, 4)

    if total_calls > max_calls:
        raise RuntimeError(
            f"CloudPreFlightBudgetError: planned calls {total_calls} > cap {max_calls}"
        )
    if max(est_voyage_usd, est_vertex_usd, est_cohere_paid_usd) > max_cost_usd:
        raise RuntimeError(
            f"CloudPreFlightBudgetError: max estimated paid cost exceeds ${max_cost_usd:.2f}"
        )

    return {
        "cell": "pooled:structure_aware_general:top_n=20",
        "family_count": len(target_pools),
        "total_planned_api_calls_per_provider": total_calls,
        "max_calls_cap": max_calls,
        "total_estimated_input_tokens": total_est_tokens,
        "estimated_cost_usd_free_tier": 0.0,
        "estimated_cost_usd_voyage_paid": est_voyage_usd,
        "estimated_cost_usd_vertex_paid": est_vertex_usd,
        "estimated_cost_usd_cohere_paid": est_cohere_paid_usd,
        "preflight_passed": True,
    }
