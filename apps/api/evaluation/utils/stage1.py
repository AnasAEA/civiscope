"""Stage 1 hybrid sparse-dense retrieval (BM25 + E5 Pair-RRF) and SHA-256 frozen candidate pools."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import bm25s
import numpy as np

from civiscope_api.contracts import ArtifactVersion, EvidenceSpan, sha256_digest
from civiscope_api.retrieval import (
    CandidateLabel,
    EncoderSpec,
    IndexedChunk,
    l2_normalize,
    load_sentence_transformer_backend,
)
from civiscope_api.retrieval.chunking import _split_passage_ranges

from .corpus import BenchmarkCorpus
from .runtime import ensure_model_cached

SEMANTIC_POSITIVES = frozenset({CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE})
ALL_POSITIVES = frozenset(
    {CandidateLabel.SYNDICATION, CandidateLabel.PARAPHRASE, CandidateLabel.CROSS_LANGUAGE}
)


@dataclass(frozen=True)
class Stage1Pair:
    """An ordered seed-to-candidate passage pair with verified character-offset EvidenceSpans."""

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


@dataclass(frozen=True)
class FrozenFamilyPool:
    """Deterministic Stage-1 Top-N candidate pair pool for one event family."""

    dataset: str
    family_id: str
    scope: str
    cleaning_arm: str
    seed_version_id: str
    seed_passage_count: int
    pairs: tuple[Stage1Pair, ...]
    sem_survival: dict[int, float]
    all_survival: dict[int, float]
    unique_queries_at_20: int


def load_e5_encoder() -> tuple[EncoderSpec, Callable[[list[str]], np.ndarray]]:
    """Ensure ``intfloat/multilingual-e5-small`` is cached and return ``(EncoderSpec, encode_fn)``."""
    spec = EncoderSpec()
    ensure_model_cached(spec.model_id, revision=spec.revision)
    encode_fn = load_sentence_transformer_backend(spec, local_files_only=True)
    return spec, encode_fn


def chunk_with_kept_ids(
    artifacts: list[ArtifactVersion],
    kept_by_vid: dict[str, frozenset[str]],
    *,
    chunk_size: int = 1000,
    chunk_overlap: int = 150,
) -> list[IndexedChunk]:
    """Chunk only the kept passage IDs while asserting ``artifact.supports(span)`` on every span."""
    chunks: list[IndexedChunk] = []
    for art in artifacts:
        allowed = kept_by_vid[art.version_id]
        for passage in art.passages:
            if passage.passage_id not in allowed:
                continue
            raw = art.passage_text(passage)
            for c_idx, (rel_s, rel_e) in enumerate(
                _split_passage_ranges(raw, chunk_size, chunk_overlap)
            ):
                span = art.span(passage.start + rel_s, passage.start + rel_e)
                assert art.supports(span), f"Span provenance violation in {art.version_id}"
                chunks.append(IndexedChunk(art.version_id, passage.passage_id, c_idx, span))
    return chunks


def _rank_matrix_lex(
    mat: np.ndarray,
    s_chunks: list[IndexedChunk],
    c_chunks: list[IndexedChunk],
) -> np.ndarray:
    n_s, n_c = mat.shape
    s_ord_map = {pid: i for i, pid in enumerate(sorted({c.passage_id for c in s_chunks}))}
    s_ord = np.repeat(np.asarray([s_ord_map[c.passage_id] for c in s_chunks], dtype=np.int64), n_c)
    c_keys = [(c.version_id, c.passage_id) for c in c_chunks]
    c_ord_map = {k: i for i, k in enumerate(sorted(set(c_keys)))}
    c_ord = np.tile(np.asarray([c_ord_map[k] for k in c_keys], dtype=np.int64), n_s)
    order = np.lexsort((s_ord, c_ord, -mat.ravel()))
    ranks = np.empty(n_s * n_c, dtype=np.int64)
    ranks[order] = np.arange(1, n_s * n_c + 1, dtype=np.int64)
    return ranks.reshape((n_s, n_c))


def build_stage1_pools(
    corpus: BenchmarkCorpus,
    kept_by_vid: dict[str, frozenset[str]],
    e5_spec: EncoderSpec,
    e5_encode: Callable[[list[str]], np.ndarray],
    *,
    scope: str = "pooled",
    cleaning_arm: str,
    rrf_k: int = 60,
    per_doc_cap: int = 2,
    top_n_max: int = 30,
) -> list[FrozenFamilyPool]:
    """Build deterministic Pair-RRF (BM25 + E5) Top-N pools with per-document diversity cap."""
    all_docs = corpus.documents
    all_cand_arts = [c.artifact for f in corpus.families for c in f.candidates]

    all_chunks = chunk_with_kept_ids([d.artifact for d in all_docs], kept_by_vid)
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

    pooled_cand_chunks = (
        chunk_with_kept_ids(all_cand_arts, kept_by_vid) if scope == "pooled" else []
    )
    pooled_bm25 = None
    if scope == "pooled" and pooled_cand_chunks:
        pooled_bm25 = bm25s.BM25(method="lucene", k1=1.2, b=0.75)
        pooled_bm25.index(
            bm25s.tokenize(
                [c.text for c in pooled_cand_chunks],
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
        if scope == "in_family":
            c_chunks = chunk_with_kept_ids([c.artifact for c in fam.candidates], kept_by_vid)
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
        else:
            c_chunks = pooled_cand_chunks
            assert pooled_bm25 is not None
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
        rrf_mat = (1.0 / (rrf_k + r_bm25)) + (1.0 / (rrf_k + r_e5))

        s_ord_map = {pid: i for i, pid in enumerate(sorted({c.passage_id for c in s_chunks}))}
        s_ord = np.repeat(
            np.asarray([s_ord_map[c.passage_id] for c in s_chunks], dtype=np.int64), n_c
        )
        c_keys = [(c.version_id, c.passage_id) for c in c_chunks]
        c_ord_map = {k: i for i, k in enumerate(sorted(set(c_keys)))}
        c_ord = np.tile(np.asarray([c_ord_map[k] for k in c_keys], dtype=np.int64), n_s)
        flat_order = np.lexsort((s_ord, c_ord, -e5_mat.ravel(), -rrf_mat.ravel()))

        doc_counts: dict[str, int] = defaultdict(int)
        selected: list[Stage1Pair] = []
        for flat_idx in flat_order:
            s_i, c_i = divmod(int(flat_idx), n_c)
            c_ch = c_chunks[c_i]
            if doc_counts[c_ch.version_id] >= per_doc_cap:
                continue
            doc_counts[c_ch.version_id] += 1
            s_ch = s_chunks[s_i]
            rrf_rank = len(selected) + 1
            selected.append(
                Stage1Pair(
                    pair_id=f"{corpus.name}:{fam.family_id}:{scope}:{cleaning_arm}:r{rrf_rank:02d}",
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
                    rrf_score=round(float(rrf_mat[s_i, c_i]), 8),
                    rrf_rank=rrf_rank,
                )
            )
            if len(selected) >= top_n_max:
                break

        sem_gold = {vid for vid, lbl in fam_labels.items() if lbl in SEMANTIC_POSITIVES}
        all_gold = {vid for vid, lbl in fam_labels.items() if lbl in ALL_POSITIVES}
        sem_surv = {
            n: round(len({p.target_version_id for p in selected[:n]} & sem_gold) / len(sem_gold), 4)
            for n in (10, 20, 30)
        }
        all_surv = {
            n: round(len({p.target_version_id for p in selected[:n]} & all_gold) / len(all_gold), 4)
            for n in (10, 20, 30)
        }

        pools.append(
            FrozenFamilyPool(
                dataset=corpus.name,
                family_id=fam.family_id,
                scope=scope,
                cleaning_arm=cleaning_arm,
                seed_version_id=seed_art.version_id,
                seed_passage_count=n_s,
                pairs=tuple(selected),
                sem_survival=sem_surv,
                all_survival=all_surv,
                unique_queries_at_20=len({p.source_passage_id for p in selected[:20]}),
            )
        )
    return pools


def freeze_pools_manifest(
    pools_registry: dict[tuple[str, str, str], list[FrozenFamilyPool]],
    out_path: Path,
) -> tuple[str, list[dict[str, Any]]]:
    """Serialize frozen pools to JSONL with a cryptographic SHA-256 digest and return survival summary rows."""
    lines: list[str] = []
    summary_rows: list[dict[str, Any]] = []

    for (ds, sc, cl), plist in sorted(pools_registry.items()):
        for pool in plist:
            lines.append(
                json.dumps(
                    {
                        "dataset": pool.dataset,
                        "family_id": pool.family_id,
                        "scope": pool.scope,
                        "cleaning_arm": pool.cleaning_arm,
                        "seed_passage_count": pool.seed_passage_count,
                        "sem_survival": pool.sem_survival,
                        "unique_queries_at_20": pool.unique_queries_at_20,
                        "pair_ids": [p.pair_id for p in pool.pairs],
                    },
                    sort_keys=True,
                )
            )
        summary_rows.append(
            {
                "Dataset": ds,
                "Scope": sc,
                "Cleaning Arm": cl,
                "Mean Seed Passages": round(
                    float(np.mean([p.seed_passage_count for p in plist])), 2
                ),
                "Sem Recall@10": round(float(np.mean([p.sem_survival[10] for p in plist])), 4),
                "Sem Recall@20": round(float(np.mean([p.sem_survival[20] for p in plist])), 4),
                "Sem Recall@30": round(float(np.mean([p.sem_survival[30] for p in plist])), 4),
                "All Recall@20": round(float(np.mean([p.all_survival[20] for p in plist])), 4),
            }
        )

    payload = ("\n".join(lines) + "\n").encode("utf-8")
    out_path.write_bytes(payload)
    return sha256_digest(payload), summary_rows
