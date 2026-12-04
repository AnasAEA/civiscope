"""Find saved passages for a citizen question: unified heading/table-aware hybrid retrieval
followed by conservative multilingual scope validation.

First stage: heading-aware windows, collapsed table rows, and compact structured fact cards
over the published artifacts (with conservative DOM chrome filtering and prose rescue),
ranked by multilingual-e5-small and multilingual-normalized BM25 via reciprocal rank fusion.

Second stage: evaluate_scope_and_tier drops passages whose region, period, metric, role,
acronym, or named entity does not fit the question, and demotes soft mismatches.

Every passage is published as context. Nothing here decides that a question is answered.
The scope check also says which part of the question no shown passage covers (the period, a
name, a firm outcome), so a request can ask for that part instead of a page already saved.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from time import monotonic

import bm25s
import numpy as np

from civiscope_api.acquisition.question_focus import fold, navigation
from civiscope_api.claim_comparison.semantic.models import Encoder
from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import (
    ArtifactVersion,
    EvidenceSpan,
    ExtractedPassageMeta,
    InvestigationRunResult,
)
from civiscope_api.contracts.common import MethodRef
from civiscope_api.investigation.multilingual_retrieval import (
    FIRST_STAGE_TOP,
    CandidatePassage,
    _extract_question_signals,
    evaluate_scope_and_tier,
    normalize_for_bm25,
)
from civiscope_api.investigation.question_findings import (
    MAX_ARTIFACTS,
    MAX_ITEMS,
    metadata,
    sentences,
)
from civiscope_api.retrieval.chunking import keep_passage_conservative_dom

MAX_BLOCKS_PER_ARTIFACT = 300
MAX_WINDOWS_PER_ARTIFACT = 140
MAX_WINDOW = 520
EMBED_BATCH = 32

METHOD_NAME = "civiscope-question-retrieval"
GENERATION = "2"
"""1 was question_findings.retrieve_question_passages, G2's regex-gated retrieval (up to 4ac0b1f).
Its bundles carry no question_retrieval record. 2 is this module."""
STAGES = ("p1-heading-windows-e5-bm25", "r2-scope-tier")
# Everything that decides which passages and which request a question gets.
_SOURCES = (
    "investigation/question_retrieval.py",
    "investigation/multilingual_retrieval.py",
    "investigation/question_findings.py",
    "acquisition/question_focus.py",
    "gaps/question_requests.py",
)

# Parts of a question a shown passage can leave uncovered. Categories only: the question's own
# words never leave this module.
PERIOD = "period"
NAMES = "names"
OUTCOME = "outcome"
_PERIOD_REASONS = (
    "period_range_missing",
    "month_absent",
    "multi_year_range_instead_of_single_year",
)
_YEAR_WORD = re.compile(r"\b(?:19|20)\d{2}\b")

_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})
_TABLE_CELL_TAGS = frozenset({"th", "td"})
_HAS_DIGIT = re.compile(r"\d")
_COLON_LEADIN_RE = re.compile(r":\s*$")
_KEY_VALUE_LINE_RE = re.compile(r"^(?:le |la |the )?[\wÀ-ÿ' -]{2,35}\s*[:–—]\s*\S", re.I)
_FILE_OR_CREDIT_RE = re.compile(r"\b(?:getty images|kb\s*-|mb\s*-|pdf|png|jpg|infographic)\b", re.I)


@dataclass(frozen=True, slots=True)
class Window:
    artifact: ArtifactVersion
    start: int
    end: int
    heading: str
    table_header: str = ""
    block_tag: str = "p"
    is_table_row: bool = False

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
        if self.table_header:
            parts.append(self.table_header)
        parts.append(self.text)
        return " | ".join(parts)


def _is_heading(text: str) -> bool:
    stripped = text.strip()
    if not (4 <= len(stripped) <= 130):
        return False
    if stripped.endswith((".", "!", "?", ";")):
        return False
    return len(stripped.split()) <= 18


def _is_low_value_label(text: str) -> bool:
    """Reject bare all-caps venue labels and short colon-only list lead-ins without facts."""
    stripped = text.strip()
    if not stripped:
        return True
    if stripped.isupper() and len(stripped) < 60 and not _HAS_DIGIT.search(stripped):
        return True
    return bool(
        _COLON_LEADIN_RE.search(stripped) and len(stripped) < 95 and not _HAS_DIGIT.search(stripped)
    )


def _keep_block(
    text: str,
    meta: ExtractedPassageMeta | None,
    *,
    relax_css_chrome: bool,
) -> bool:
    stripped = text.strip()
    if not stripped or metadata(stripped):
        return False
    if meta is None:
        return True
    if keep_passage_conservative_dom(stripped, meta):
        return True
    if (
        not meta.in_chrome_container
        and not meta.in_header
        and not meta.css_chrome_match
        and stripped.endswith(":")
        and _HAS_DIGIT.search(stripped)
        and len(stripped) >= 24
    ):
        return True
    return (
        relax_css_chrome
        and not meta.in_chrome_container
        and not meta.in_header
        and meta.block_tag in {"p", "blockquote"}
        and meta.link_density < 0.35
        and len(stripped) >= 80
    )


def extract_windows(
    artifacts: Sequence[ArtifactVersion],
    run: InvestigationRunResult | None = None,
) -> list[Window]:
    """Extract heading-aware windows, collapsed table rows, and structured fact cards."""
    windows_out: list[Window] = []
    seen: set[tuple[str, str]] = set()

    def add_window(
        art: ArtifactVersion,
        w_start: int,
        w_end: int,
        heading: str,
        *,
        table_header: str = "",
        block_tag: str = "p",
        is_table_row: bool = False,
    ) -> None:
        snippet = art.text[w_start:w_end]
        stripped = snippet.strip()
        if len(stripped) < 18 or metadata(stripped) or _is_low_value_label(stripped):
            return
        key = (art.version_id, fold(stripped))
        if key not in seen:
            seen.add(key)
            windows_out.append(
                Window(art, w_start, w_end, heading, table_header, block_tag, is_table_row)
            )

    for art in artifacts[:MAX_ARTIFACTS]:
        if navigation(art.source_url):
            continue
        structure = run.passage_structure_for(art) if run is not None else None
        raw_passages = art.passages[:MAX_BLOCKS_PER_ARTIFACT]

        # Rescue articles where an ancestor CSS class triggers css_chrome_match on body prose
        relax_css = False
        if structure is not None:
            strict_prose = sum(
                1
                for i, blk in enumerate(raw_passages)
                if i < len(structure)
                and structure[i].block_tag in {"p", "blockquote"}
                and len(art.passage_text(blk).strip()) >= 80
                and keep_passage_conservative_dom(art.passage_text(blk), structure[i])
            )
            relaxed_prose = sum(
                1
                for i, blk in enumerate(raw_passages)
                if i < len(structure)
                and structure[i].block_tag in {"p", "blockquote"}
                and not structure[i].in_chrome_container
                and not structure[i].in_header
                and structure[i].link_density < 0.35
                and len(art.passage_text(blk).strip()) >= 80
            )
            if strict_prose < 3 and relaxed_prose >= 3:
                relax_css = True

        heading = ""
        table_header = ""
        art_windows = 0
        i = 0
        n = len(raw_passages)
        while i < n and art_windows < MAX_WINDOWS_PER_ARTIFACT:
            block = raw_passages[i]
            meta = structure[i] if structure is not None and i < len(structure) else None
            tag = meta.block_tag if meta is not None else "p"
            raw = art.text[block.start : block.end]
            stripped = raw.strip()
            if not stripped or metadata(stripped):
                i += 1
                continue

            # 1. Collapse contiguous HTML table cells into row spans with column header context
            if tag in _TABLE_CELL_TAGS:
                row_start = block.start
                row_end = block.end
                row_tags = [tag]
                j = i + 1
                while j < n:
                    nxt = raw_passages[j]
                    nxt_meta = (
                        structure[j] if structure is not None and j < len(structure) else None
                    )
                    nxt_tag = nxt_meta.block_tag if nxt_meta is not None else "p"
                    if nxt_tag not in _TABLE_CELL_TAGS:
                        break
                    if nxt_tag == "th" and "td" in row_tags:
                        break
                    if (
                        nxt_tag == "th"
                        and "td" not in row_tags
                        and len(row_tags) >= 2
                        and j + 1 < n
                        and (
                            structure[j + 1].block_tag
                            if structure is not None and j + 1 < len(structure)
                            else "p"
                        )
                        == "td"
                    ):
                        break
                    if nxt.end - row_start > MAX_WINDOW:
                        break
                    row_end = nxt.end
                    row_tags.append(nxt_tag)
                    j += 1
                row_text = art.text[row_start:row_end].strip()
                if all(t == "th" for t in row_tags):
                    table_header = row_text[:180]
                elif row_text and len(row_text) >= 18:
                    before_n = len(windows_out)
                    add_window(
                        art,
                        row_start,
                        row_end,
                        heading,
                        table_header=table_header,
                        block_tag="tr",
                        is_table_row=True,
                    )
                    art_windows += len(windows_out) - before_n
                i = j
                continue

            # 2. Pair short numeric/currency <div> values with preceding short label <div>s
            if (
                tag == "div"
                and meta is not None
                and not meta.in_chrome_container
                and meta.link_density < 0.3
                and len(stripped) <= 40
                and _HAS_DIGIT.search(stripped)
                and not _FILE_OR_CREDIT_RE.search(stripped)
            ):
                g_start = block.start
                g_end = block.end
                k = i - 1
                back = 0
                while k >= 0 and back < 3:
                    prv = raw_passages[k]
                    prv_meta = (
                        structure[k] if structure is not None and k < len(structure) else None
                    )
                    if (
                        prv_meta is None
                        or prv_meta.block_tag != "div"
                        or prv_meta.in_chrome_container
                        or prv_meta.link_density >= 0.3
                    ):
                        break
                    prv_txt = art.text[prv.start : prv.end].strip()
                    if not prv_txt or len(prv_txt) > 65 or g_end - prv.start > 260:
                        break
                    if _HAS_DIGIT.search(prv_txt):
                        break
                    g_start = prv.start
                    back += 1
                    k -= 1
                j = i + 1
                if j < n:
                    nxt = raw_passages[j]
                    nxt_meta = (
                        structure[j] if structure is not None and j < len(structure) else None
                    )
                    nxt_txt = art.text[nxt.start : nxt.end].strip()
                    if (
                        nxt_meta is not None
                        and nxt_meta.block_tag == "div"
                        and not nxt_meta.in_chrome_container
                        and nxt_meta.link_density < 0.3
                        and 0 < len(nxt_txt) <= 40
                        and _HAS_DIGIT.search(nxt_txt)
                        and nxt.end - g_start <= 280
                    ):
                        g_end = nxt.end
                        j += 1
                if g_start < block.start or g_end > block.end:
                    before_n = len(windows_out)
                    add_window(art, g_start, g_end, heading, block_tag="div")
                    art_windows += len(windows_out) - before_n
                    i = j
                    continue

            # 3. Track headings; merge <h1..h4> + immediate short key-value/winner block ONLY
            is_hdr = tag in _HEADING_TAGS or _is_heading(stripped)
            if is_hdr:
                if not (meta and meta.in_chrome_container):
                    heading = stripped
                    table_header = ""
                if tag in _HEADING_TAGS and i + 1 < n:
                    nxt = raw_passages[i + 1]
                    nxt_meta = (
                        structure[i + 1]
                        if structure is not None and i + 1 < len(structure)
                        else None
                    )
                    nxt_tag = nxt_meta.block_tag if nxt_meta is not None else "p"
                    nxt_raw = art.text[nxt.start : nxt.end].strip()
                    gap = art.text[block.end : nxt.start]
                    if (
                        nxt_tag not in _HEADING_TAGS
                        and nxt_raw
                        and len(nxt_raw) <= 140
                        and _KEY_VALUE_LINE_RE.match(nxt_raw)
                        and not _FILE_OR_CREDIT_RE.search(nxt_raw)
                        and not gap.strip()
                        and nxt.end - block.start <= MAX_WINDOW
                        and _keep_block(nxt_raw, nxt_meta, relax_css_chrome=relax_css)
                    ):
                        before_n = len(windows_out)
                        add_window(art, block.start, nxt.end, heading, block_tag=nxt_tag)
                        art_windows += len(windows_out) - before_n
                        i += 2
                        continue
                # Keep long factual headings (>= 45 chars with digit or >= 8 words) as candidates
                if (
                    len(stripped) >= 45
                    and not _FILE_OR_CREDIT_RE.search(stripped)
                    and _keep_block(stripped, meta, relax_css_chrome=relax_css)
                    and (_HAS_DIGIT.search(stripped) or len(stripped.split()) >= 8)
                ):
                    before_n = len(windows_out)
                    add_window(art, block.start, block.end, heading, block_tag=tag)
                    art_windows += len(windows_out) - before_n
                i += 1
                continue

            if not _keep_block(stripped, meta, relax_css_chrome=relax_css):
                i += 1
                continue

            left = len(raw) - len(raw.lstrip())
            right = len(raw.rstrip())
            b_start = block.start + left
            b_end = block.start + right
            if b_end - b_start < 18:
                i += 1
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
                before_n = len(windows_out)
                add_window(art, w_start, w_end, heading, block_tag=tag)
                art_windows += len(windows_out) - before_n
                if art_windows >= MAX_WINDOWS_PER_ARTIFACT:
                    break
            i += 1
    return windows_out


def _bm25_tokens(text: str) -> list[str]:
    tokens = normalize_for_bm25(text, expand_concepts=True)
    return tokens if tokens else re.findall(r"[a-z0-9]+", fold(text))


def rank_hybrid(
    question: str,
    windows: list[Window],
    encoder: Encoder,
    top_k: int,
    deadline: float,
) -> list[tuple[float, float, Window]] | None:
    """E5 + multilingual BM25 RRF. Returns (rrf, e5 cosine, window), or None past deadline."""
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

    # Dense weighted 1.0, multilingual BM25 weighted 0.55 when it matched.
    scored = []
    for i, window in enumerate(windows):
        rrf = 1.0 / (60.0 + e5_rank[i])
        if bm25_scores[i] > 0:
            rrf += 0.55 / (60.0 + bm25_rank[i])
        scored.append((rrf, float(e5_scores[i]), window))
    scored.sort(key=lambda row: (-row[0], -row[1]))

    out: list[tuple[float, float, Window]] = []
    seen_text: set[str] = set()
    for rrf, cosine, window in scored:
        norm = fold(window.text)
        if norm in seen_text:
            continue
        seen_text.add(norm)
        out.append((rrf, cosine, window))
        if len(out) >= top_k:
            break
    return out


@dataclass(frozen=True, slots=True)
class QuestionEvidence:
    spans: tuple[EvidenceSpan, ...]
    uncovered: frozenset[str]
    """PERIOD, NAMES or OUTCOME when no shown span covers that part of the question. Empty when
    nothing is shown: then the whole question is open."""


def _open_parts(window: Window, reasons: Sequence[str], years: frozenset[str]) -> set[str]:
    """What this passage leaves open, from the scope check's soft reasons and the asked years."""
    parts = set()
    near = fold(f"{window.heading} {window.text}")
    if any(reason.startswith(_PERIOD_REASONS) for reason in reasons) or (
        years and not any(re.search(rf"\b{year}\b", near) for year in years)
    ):
        parts.add(PERIOD)
    for reason in reasons:
        if reason.startswith("partial_entity_absent:"):
            # "June 2026" comes out of the entity pattern too. It is a date, not a name.
            for missing in reason.split(":", 1)[1].split(","):
                parts.add(PERIOD if _YEAR_WORD.search(missing) else NAMES)
        elif reason == "speculative_or_nominee":
            parts.add(OUTCOME)
    return parts


def retrieve_question_passages(
    run: InvestigationRunResult,
    artifacts: tuple[ArtifactVersion, ...],
    question: str,
    encoder: Encoder | None,
    deadline: float,
) -> tuple[EvidenceSpan, ...] | None:
    """Up to three exact spans for reading. None means retrieval was unavailable."""
    evidence = retrieve_question_evidence(run, artifacts, question, encoder, deadline)
    return None if evidence is None else evidence.spans


def retrieve_question_evidence(
    run: InvestigationRunResult,
    artifacts: tuple[ArtifactVersion, ...],
    question: str,
    encoder: Encoder | None,
    deadline: float,
) -> QuestionEvidence | None:
    """The spans to show and the parts of the question none of them covers."""
    if encoder is None or monotonic() >= deadline:
        return None
    ranked = rank_hybrid(
        question, extract_windows(artifacts, run=run), encoder, FIRST_STAGE_TOP, deadline
    )
    if ranked is None or monotonic() >= deadline:
        return None

    signals = _extract_question_signals(question)
    accepted: list[tuple[float, float, Window, tuple[str, ...]]] = []
    for rrf, cosine, window in ranked:
        candidate = CandidatePassage(
            unit=Unit(window.artifact, window.start, window.end),
            heading=window.heading,
            table_header=window.table_header,
            prev_sentence="",
            block_tag=window.block_tag,
            is_table_row=window.is_table_row,
        )
        tier, reasons, adj = evaluate_scope_and_tier(
            question, candidate, dense_score=cosine, rerank_score=cosine, q_signals=signals
        )
        if tier == "topic_relevant":
            continue
        # Preserve hybrid RRF ordering while letting scope alignment break ties / demote soft noise
        adjusted_score = rrf + 0.015 * adj
        accepted.append((adjusted_score, cosine, window, reasons))

    accepted.sort(key=lambda row: (-row[0], -row[1]))

    selected: list[Window] = []
    open_parts: list[set[str]] = []
    best_cosine = accepted[0][1] if accepted else 0.0
    # Dynamic-k precision cutoff: when rank 1 is a strong high-confidence match, prune distant
    # lower-cosine runners-up that only add distractor noise.
    cosine_margin = 0.015 if best_cosine >= 0.885 else 0.032
    for _, cosine, window, reasons in accepted:
        if selected and best_cosine >= 0.86 and cosine < best_cosine - cosine_margin:
            continue
        if any(
            kept.artifact.version_id == window.artifact.version_id
            and kept.start < window.end
            and window.start < kept.end
            for kept in selected
        ):
            continue
        selected.append(window)
        open_parts.append(_open_parts(window, reasons, signals["target_years"]))
        if len(selected) == MAX_ITEMS:
            break
    if monotonic() >= deadline:
        return None
    # A part is uncovered only when every shown passage leaves it open.
    uncovered = frozenset(set.intersection(*open_parts)) if open_parts else frozenset()
    return QuestionEvidence(
        spans=tuple(window.artifact.span(window.start, window.end) for window in selected),
        uncovered=uncovered,
    )


def implementation(model_fingerprint: str | None) -> MethodRef:
    """Which retrieval and request code produced a question's findings.

    The findings keep method version "1" because the deployed reader accepts no other. This
    version changes with the source of every module in _SOURCES and with the model bundle, so two
    releases with different behaviour never share it.
    """
    material = f"{_source_digest(_SOURCES)}|{model_fingerprint or 'no-model'}"
    digest = hashlib.sha256(material.encode()).hexdigest()[:12]
    return MethodRef(name=METHOD_NAME, version=f"{GENERATION}-{digest}")


@cache
def _source_digest(sources: tuple[str, ...]) -> str:
    package = Path(__file__).resolve().parents[1]
    sha = hashlib.sha256()
    for name in sources:
        sha.update(name.encode())
        sha.update((package / name).read_bytes())
    return sha.hexdigest()
