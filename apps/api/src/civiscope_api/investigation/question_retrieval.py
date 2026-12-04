"""Find saved passages for a citizen question: G3's first stage, then R2's scope check.

First stage, from G3's P1 prototype (research/alternative_intelligence/prototype_eval.py
at 6d73057): heading-aware windows over the published artifacts, ranked by
multilingual-e5-small and BM25 with reciprocal rank fusion. The window and ranking code
below is that prototype's, with two changes: it reads the artifacts it is given instead of
run.artifacts, and it stops at the deadline between embedding batches.

Second stage, from R2 (multilingual_retrieval.py, a032d19): evaluate_scope_and_tier drops
passages whose region, period, metric, role or named entity does not fit the question.

Every passage is published as context. Nothing here decides that a question is answered.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from time import monotonic

import bm25s
import numpy as np

from civiscope_api.acquisition.question_focus import fold, navigation
from civiscope_api.claim_comparison.semantic.models import Encoder
from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import ArtifactVersion, EvidenceSpan, InvestigationRunResult
from civiscope_api.investigation.multilingual_retrieval import (
    FIRST_STAGE_TOP,
    CandidatePassage,
    _extract_question_signals,
    evaluate_scope_and_tier,
)
from civiscope_api.investigation.question_findings import (
    MAX_ARTIFACTS,
    MAX_ITEMS,
    metadata,
    sentences,
)

MAX_BLOCKS_PER_ARTIFACT = 300
MAX_WINDOW = 520
EMBED_BATCH = 32


@dataclass(frozen=True, slots=True)
class Window:
    artifact: ArtifactVersion
    start: int
    end: int
    heading: str

    @property
    def text(self) -> str:
        return self.artifact.text[self.start : self.end]

    @property
    def context_text(self) -> str:
        parts = []
        if self.artifact.title:
            parts.append(self.artifact.title.strip())
        if self.heading and self.heading != (self.artifact.title or "").strip():
            parts.append(self.heading)
        parts.append(self.text)
        return " | ".join(parts)


def _is_heading(text: str) -> bool:
    stripped = text.strip()
    if not (4 <= len(stripped) <= 130):
        return False
    if stripped.endswith((".", "!", "?", ";")):
        return False
    return len(stripped.split()) <= 18


def extract_windows(artifacts: Sequence[ArtifactVersion]) -> list[Window]:
    """Whole blocks up to 520 characters, longer blocks as overlapping 2-sentence windows."""
    windows_out: list[Window] = []
    seen: set[tuple[str, str]] = set()

    for art in artifacts[:MAX_ARTIFACTS]:
        if navigation(art.source_url):
            continue
        heading = ""
        for block in art.passages[:MAX_BLOCKS_PER_ARTIFACT]:
            raw = art.text[block.start : block.end]
            stripped = raw.strip()
            if not stripped or metadata(stripped):
                continue
            if _is_heading(stripped):
                heading = stripped
                # A long heading can carry the figure or the name, so it stays a candidate.
                if len(stripped) < 20:
                    continue

            left = len(raw) - len(raw.lstrip())
            right = len(raw.rstrip())
            b_start = block.start + left
            b_end = block.start + right
            if b_end - b_start < 18:
                continue

            if b_end - b_start <= MAX_WINDOW:
                spans = [(b_start, b_end)]
            else:
                sents = list(sentences(Unit(art, b_start, b_end)))
                if not sents:
                    spans = [(b_start, min(b_end, b_start + MAX_WINDOW))]
                else:
                    spans = []
                    for idx, first in enumerate(sents):
                        if idx + 1 < len(sents) and sents[idx + 1].end - first.start <= MAX_WINDOW:
                            spans.append((first.start, sents[idx + 1].end))
                        elif first.end - first.start <= MAX_WINDOW:
                            spans.append((first.start, first.end))
                        else:
                            spans.append((first.start, first.start + MAX_WINDOW))

            for w_start, w_end in spans:
                snippet = art.text[w_start:w_end]
                if len(snippet.strip()) < 18 or metadata(snippet):
                    continue
                key = (art.version_id, fold(snippet))
                if key not in seen:
                    seen.add(key)
                    windows_out.append(Window(art, w_start, w_end, heading))
    return windows_out


def _bm25_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def rank_hybrid(
    question: str,
    windows: list[Window],
    encoder: Encoder,
    top_k: int,
    deadline: float,
) -> list[tuple[float, Window]] | None:
    """E5 + BM25 reciprocal rank fusion. Returns (e5 cosine, window), or None past the deadline."""
    if not windows:
        return []

    query = encoder.embed([f"query: {question}"])[0]
    texts = [f"passage: {w.context_text[:600]}" for w in windows]
    e5_batches: list[np.ndarray] = []
    for begin in range(0, len(texts), EMBED_BATCH):
        if monotonic() >= deadline:
            return None
        e5_batches.append(encoder.embed(texts[begin : begin + EMBED_BATCH]) @ query)
    e5_scores = np.concatenate(e5_batches)

    corpus_tokens = [_bm25_tokens(w.context_text) for w in windows]
    query_tokens = _bm25_tokens(question)
    bm25_scores = np.zeros(len(windows), dtype=np.float32)
    if query_tokens and any(corpus_tokens):
        retriever = bm25s.BM25()
        retriever.index(corpus_tokens, show_progress=False)
        indices, scores = retriever.retrieve([query_tokens], k=len(windows), show_progress=False)
        for idx, score in zip(indices[0], scores[0], strict=True):
            bm25_scores[int(idx)] = float(score)

    e5_rank = np.empty(len(windows), dtype=np.int32)
    e5_rank[np.argsort(-e5_scores)] = np.arange(len(windows))
    bm25_rank = np.empty(len(windows), dtype=np.int32)
    bm25_rank[np.argsort(-bm25_scores)] = np.arange(len(windows))

    # Dense weighted 1.0, BM25 weighted 0.5, and BM25 only counts when it matched something.
    scored = []
    for i, window in enumerate(windows):
        rrf = 1.0 / (60.0 + e5_rank[i])
        if bm25_scores[i] > 0:
            rrf += 0.5 / (60.0 + bm25_rank[i])
        scored.append((rrf, float(e5_scores[i]), window))
    scored.sort(key=lambda row: (-row[0], -row[1]))

    out: list[tuple[float, Window]] = []
    seen_text: set[str] = set()
    for _, cosine, window in scored:
        norm = fold(window.text)
        if norm in seen_text:
            continue
        seen_text.add(norm)
        out.append((cosine, window))
        if len(out) >= top_k:
            break
    return out


def retrieve_question_passages(
    run: InvestigationRunResult,
    artifacts: tuple[ArtifactVersion, ...],
    question: str,
    encoder: Encoder | None,
    deadline: float,
) -> tuple[EvidenceSpan, ...] | None:
    """Up to three exact spans for reading. None means retrieval was unavailable."""
    del run  # same signature as question_findings.retrieve_question_passages
    if encoder is None or monotonic() >= deadline:
        return None
    ranked = rank_hybrid(question, extract_windows(artifacts), encoder, FIRST_STAGE_TOP, deadline)
    if ranked is None or monotonic() >= deadline:
        return None

    signals = _extract_question_signals(question)
    selected: list[Window] = []
    for cosine, window in ranked:
        candidate = CandidatePassage(
            unit=Unit(window.artifact, window.start, window.end),
            heading=window.heading,
            table_header="",
            prev_sentence="",
            block_tag="p",
            is_table_row=False,
        )
        tier, _, _ = evaluate_scope_and_tier(
            question, candidate, dense_score=cosine, rerank_score=cosine, q_signals=signals
        )
        if tier == "topic_relevant":
            continue
        if any(
            kept.artifact.version_id == window.artifact.version_id
            and kept.start < window.end
            and window.start < kept.end
            for kept in selected
        ):
            continue
        selected.append(window)
        if len(selected) == MAX_ITEMS:
            break
    if monotonic() >= deadline:
        return None
    return tuple(window.artifact.span(window.start, window.end) for window in selected)
