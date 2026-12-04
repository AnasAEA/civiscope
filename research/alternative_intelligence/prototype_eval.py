"""Isolated experimental evaluation of alternative intelligence architectures on K2's 60 unseen cases.

Compares:
  P1: Zero-regex structure-aware hybrid retrieval (multilingual-e5-small ONNX + BM25 RRF)
  P2: P1 top-8 retrieval + local small multilingual LLM (Ollama qwen3:8b, non-thinking)
      + deterministic exact-span grounding gate.

Runs 100% locally with zero external network transmission of questions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit

import bm25s
import numpy as np
from civiscope_api.acquisition.question_focus import fold, navigation
from civiscope_api.claim_comparison.semantic.models import Encoder, _record
from civiscope_api.claim_comparison.semantic.text import Unit
from civiscope_api.contracts import (
    ArtifactVersion,
    EvidenceSpan,
    InvestigationRunResult,
)
from civiscope_api.investigation.question_findings import metadata, sentences

K2_ROOT = Path("/Users/anasait/Documents/Developer/Hackathons/Civiscope/output/review-question-findings-k2-2026-12-04")
MODEL_DIR = Path("/tmp/civiscope-162-acceptance.myIKQa/srv/models/encoder-e5-small")
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"


@dataclass(frozen=True, slots=True)
class CandidatePassage:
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

    def to_span(self) -> EvidenceSpan:
        span = self.artifact.span(self.start, self.end)
        assert self.artifact.text[span.start : span.end] == span.quote
        return span


def _is_heading(text: str) -> bool:
    stripped = text.strip()
    if not (4 <= len(stripped) <= 130):
        return False
    if stripped.endswith((".", "!", "?", ";")):
        return False
    return len(stripped.split()) <= 18


def extract_candidates(run: InvestigationRunResult, max_artifacts: int = 12) -> list[CandidatePassage]:
    """Extract structure-aware passage windows with exact Unicode offsets into ArtifactVersion.text."""
    candidates: list[CandidatePassage] = []
    seen: set[tuple[str, str]] = set()

    for art in run.artifacts[:max_artifacts]:
        if navigation(art.source_url):
            continue
        heading = ""
        for block in art.passages[:300]:
            raw = art.text[block.start : block.end]
            stripped = raw.strip()
            if not stripped or metadata(stripped):
                continue
            if _is_heading(stripped):
                heading = stripped
                # Keep informative headings (e.g. headline with figure/name) as candidates too if >= 20 chars
                if len(stripped) < 20:
                    continue

            left = len(raw) - len(raw.lstrip())
            right = len(raw.rstrip())
            b_start = block.start + left
            b_end = block.start + right
            block_len = b_end - b_start

            if block_len < 18:
                continue

            if block_len <= 520:
                windows = [(b_start, b_end)]
            else:
                # Split long blocks into overlapping 2-sentence windows with exact offsets
                unit = Unit(art, b_start, b_end)
                sents = list(sentences(unit))
                if not sents:
                    windows = [(b_start, min(b_end, b_start + 520))]
                else:
                    windows = []
                    for idx in range(len(sents)):
                        s1 = sents[idx]
                        if idx + 1 < len(sents) and (sents[idx + 1].end - s1.start) <= 520:
                            windows.append((s1.start, sents[idx + 1].end))
                        elif (s1.end - s1.start) <= 520:
                            windows.append((s1.start, s1.end))
                        else:
                            windows.append((s1.start, s1.start + 520))

            for w_start, w_end in windows:
                snippet = art.text[w_start:w_end]
                if len(snippet.strip()) < 18 or metadata(snippet):
                    continue
                key = (art.version_id, fold(snippet))
                if key not in seen:
                    seen.add(key)
                    candidates.append(CandidatePassage(art, w_start, w_end, heading))
    return candidates


def _bm25_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def rank_candidates_hybrid(
    question: str,
    candidates: list[CandidatePassage],
    encoder: Encoder,
    top_k: int = 8,
) -> list[tuple[float, float, CandidatePassage]]:
    """Hybrid multilingual-e5-small + BM25 RRF ranking.

    Returns list of (rrf_score, e5_cosine, CandidatePassage).
    """
    if not candidates:
        return []

    # 1. Dense scoring with multilingual-e5-small
    q_vec = encoder.embed([f"query: {question}"])[0]
    passages_for_embed = [f"passage: {c.context_text[:600]}" for c in candidates]
    e5_scores_list: list[np.ndarray] = []
    for begin in range(0, len(passages_for_embed), 32):
        batch = passages_for_embed[begin : begin + 32]
        e5_scores_list.append(encoder.embed(batch) @ q_vec)
    e5_scores = np.concatenate(e5_scores_list)

    # 2. Lexical BM25 scoring
    corpus_tokens = [_bm25_tokens(c.context_text) for c in candidates]
    q_tokens = _bm25_tokens(question)
    bm25_scores = np.zeros(len(candidates), dtype=np.float32)
    if q_tokens and any(corpus_tokens):
        retriever = bm25s.BM25()
        retriever.index(corpus_tokens, show_progress=False)
        res_indices, res_scores = retriever.retrieve([q_tokens], k=len(candidates), show_progress=False)
        for idx, score in zip(res_indices[0], res_scores[0], strict=True):
            bm25_scores[int(idx)] = float(score)

    # 3. Reciprocal Rank Fusion (dense weighted 1.0, BM25 weighted 0.5)
    e5_order = np.argsort(-e5_scores)
    e5_rank = np.empty(len(candidates), dtype=np.int32)
    e5_rank[e5_order] = np.arange(len(candidates))

    bm25_order = np.argsort(-bm25_scores)
    bm25_rank = np.empty(len(candidates), dtype=np.int32)
    bm25_rank[bm25_order] = np.arange(len(candidates))

    scored = []
    for i, cand in enumerate(candidates):
        rrf = 1.0 / (60.0 + e5_rank[i])
        if bm25_scores[i] > 0:
            rrf += 0.5 / (60.0 + bm25_rank[i])
        scored.append((rrf, float(e5_scores[i]), cand))

    scored.sort(key=lambda row: (-row[0], -row[1]))

    # Deduplicate near-identical snippets while keeping up to top_k
    out: list[tuple[float, float, CandidatePassage]] = []
    seen_text: set[str] = set()
    for row in scored:
        norm = fold(row[2].text)
        if norm in seen_text:
            continue
        seen_text.add(norm)
        out.append(row)
        if len(out) >= top_k:
            break
    return out


READER_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["sufficient", "partial", "insufficient"]},
        "answer": {"type": ["string", "null"]},
        "cited_passage_ids": {"type": "array", "items": {"type": "integer"}},
        "verbatim_quotes": {"type": "array", "items": {"type": "string"}},
        "gap_description": {"type": ["string", "null"]},
    },
    "required": ["status", "answer", "cited_passage_ids", "verbatim_quotes", "gap_description"],
}

SYSTEM_PROMPT = """You are a strict evidence-grounded research analyst for Civiscope.
You are given a citizen's question (in English or French) and numbered passages [P1]..[Pn] extracted verbatim from saved public web pages (which may be in English or French).

Your job:
1. Determine whether the passages DIRECTLY and UNAMBIGUOUSLY answer the question.
2. Check EVERY constraint in the question strictly:
   - Exact entity / country / organization / person (e.g., Spain != Euro area; France != Belgium; Europe != global; Apollo Gallery != Louvre Museum).
   - Exact metric / index / sub-component (e.g., HICP/IPCH != headline CPI/IPC; CPIH != CPI; core inflation != headline; food/energy != headline).
   - Exact time period and aggregation (e.g., single year 2025 != 3-year average 2023-2025; October 2025 != October 2026; inaugural flight != first commercial flight != second commercial flight).
   - Exact award category and gender (e.g., men's vs women's; coach vs player vs goalkeeper vs club).
3. Status rules:
   - "sufficient": At least one passage directly states the answer and satisfies ALL constraints in the question. Provide a concise 1-2 sentence answer in the same language as the question, list the supporting passage numbers in cited_passage_ids (1 to 3 max), and copy exact verbatim substrings from those passages in verbatim_quotes.
   - "partial": Passages discuss the topic or provide related context, but do NOT satisfy all constraints or leave the answer incomplete. Set answer to null or a brief caveat, cite only relevant context passages, and explain the exact missing evidence in gap_description.
   - "insufficient": No passage answers the question (e.g., wrong country, wrong year, wrong category, gallery still closed, or topic absent). Set answer to null, cited_passage_ids to [], verbatim_quotes to [], and explain concretely what is missing in gap_description.
4. NEVER use outside knowledge. If the answer is not explicitly in the provided passages, you MUST return "insufficient" (or "partial" only if genuine partial context exists)."""


def call_local_reader(
    question: str,
    ranked: list[tuple[float, float, CandidatePassage]],
    model: str = "qwen3:8b",
) -> dict[str, Any]:
    """Call local Ollama instruction model with structured JSON output (non-thinking mode)."""
    passage_lines = []
    for idx, (_, _, cand) in enumerate(ranked, start=1):
        host = urlsplit(cand.artifact.source_url).netloc
        title = (cand.artifact.title or "").strip()
        pub = cand.artifact.declared_published_at or ""
        header = f"[P{idx}] Source: {host}"
        if title:
            header += f" | Title: {title}"
        if pub:
            header += f" | Date: {pub}"
        if cand.heading and cand.heading != title:
            header += f" | Section: {cand.heading}"
        passage_lines.append(f"{header}\n{cand.text}")

    user_content = f"Question: {question}\n\nSaved passages:\n\n" + "\n\n".join(passage_lines)
    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "format": READER_SCHEMA,
        "options": {"temperature": 0.0, "num_predict": 450},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    }
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw = data["message"]["content"]
    return json.loads(raw)


def deterministic_grounding_gate(
    llm_out: dict[str, Any],
    ranked: list[tuple[float, float, CandidatePassage]],
) -> dict[str, Any]:
    """Enforce exact Unicode span provenance against ArtifactVersion.text."""
    status = llm_out.get("status", "insufficient")
    cited_ids = [
        pid for pid in llm_out.get("cited_passage_ids", []) if isinstance(pid, int) and 1 <= pid <= len(ranked)
    ]
    # Deduplicate while preserving order, cap at 3
    cited_ids = list(dict.fromkeys(cited_ids))[:3]
    verbatim_quotes = [q.strip() for q in llm_out.get("verbatim_quotes", []) if isinstance(q, str) and q.strip()]

    grounded_spans: list[EvidenceSpan] = []
    exact_quote_matched = 0
    for pid in cited_ids:
        cand = ranked[pid - 1][2]
        art = cand.artifact
        matched_span: EvidenceSpan | None = None
        for quote in verbatim_quotes:
            pos = cand.text.find(quote)
            if pos != -1 and len(quote) >= 12:
                abs_start = cand.start + pos
                abs_end = abs_start + len(quote)
                matched_span = art.span(abs_start, abs_end)
                assert art.text[matched_span.start : matched_span.end] == matched_span.quote
                exact_quote_matched += 1
                break
        if matched_span is None:
            matched_span = cand.to_span()
        grounded_spans.append(matched_span)

    # Hard invariant: never publish sufficient/partial without at least one verified saved span
    if status in ("sufficient", "partial") and not grounded_spans:
        status = "insufficient"

    return {
        "status": status,
        "answer": llm_out.get("answer") if status != "insufficient" else None,
        "spans": grounded_spans,
        "exact_quote_matched": exact_quote_matched,
        "gap_description": llm_out.get("gap_description"),
    }


def check_markers(texts: list[str], markers: tuple[str, ...] | None) -> bool:
    if not markers:
        return False
    combined = fold(" ".join(texts))
    return any(fold(m) in combined for m in markers)


def evaluate(limit: int | None = None, model: str = "qwen3:8b", skip_llm: bool = False) -> dict[str, Any]:
    sys.path.insert(0, str(K2_ROOT / "scripts"))
    import k2_cases  # type: ignore

    record = _record(MODEL_DIR, "model.int8.onnx", verify=False)
    encoder = Encoder(record, threads=4)

    cases = k2_cases.CASES[:limit] if limit else k2_cases.CASES
    results = []

    p1_latencies = []
    p2_latencies = []

    for idx, case in enumerate(cases, start=1):
        cap_name = case.sources[0]
        cap_path = K2_ROOT / "captures" / f"{cap_name}-capture.json"
        run = InvestigationRunResult.model_validate_json(cap_path.read_text())

        t0 = perf_counter()
        candidates = extract_candidates(run)
        ranked = rank_candidates_hybrid(case.question, candidates, encoder, top_k=8)
        t_p1 = perf_counter() - t0
        p1_latencies.append(t_p1)

        p1_top1_text = [ranked[0][2].text] if ranked else []
        p1_top3_texts = [r[2].text for r in ranked[:3]]
        p1_top8_texts = [r[2].text for r in ranked[:8]]

        answerable = case.answer is not None
        p1_hit_1 = check_markers(p1_top1_text, case.answer) if answerable else False
        p1_hit_3 = check_markers(p1_top3_texts, case.answer) if answerable else False
        p1_hit_8 = check_markers(p1_top8_texts, case.answer) if answerable else False
        p1_forbid_1 = check_markers(p1_top1_text, case.forbid)

        row: dict[str, Any] = {
            "name": case.name,
            "family": case.family,
            "direction": case.direction,
            "answerable": answerable,
            "question": case.question,
            "num_candidates": len(candidates),
            "p1_top1_e5": round(ranked[0][1], 4) if ranked else 0.0,
            "p1_hit_1": p1_hit_1,
            "p1_hit_3": p1_hit_3,
            "p1_hit_8": p1_hit_8,
            "p1_forbid_1": p1_forbid_1,
            "p1_latency_s": round(t_p1, 3),
        }

        if not skip_llm:
            t1 = perf_counter()
            llm_raw = call_local_reader(case.question, ranked, model=model)
            grounded = deterministic_grounding_gate(llm_raw, ranked)
            t_p2 = t_p1 + (perf_counter() - t1)
            p2_latencies.append(t_p2)

            span_quotes = [s.quote for s in grounded["spans"]]
            answer_and_quotes = span_quotes + ([grounded["answer"]] if grounded["answer"] else [])
            p2_status = grounded["status"]

            if answerable:
                has_ans = check_markers(answer_and_quotes, case.answer)
                has_forbid = check_markers(span_quotes, case.forbid) and not check_markers(span_quotes, case.answer)
                if p2_status == "sufficient":
                    verdict = "correct-decisive" if (has_ans and not has_forbid) else "WRONG-DECISIVE"
                elif p2_status == "partial":
                    verdict = "partial-hit" if has_ans else "partial-miss"
                else:
                    verdict = "missed"
            else:
                if p2_status == "insufficient":
                    verdict = "correct-abstain"
                elif p2_status == "partial":
                    verdict = "partial-on-unanswerable"
                else:
                    verdict = "WRONG-DECISIVE-UNANSWERABLE"

            row.update(
                {
                    "p2_status": p2_status,
                    "p2_verdict": verdict,
                    "p2_answer": grounded["answer"],
                    "p2_quotes": span_quotes,
                    "p2_gap": grounded["gap_description"],
                    "p2_exact_quote_matched": grounded["exact_quote_matched"],
                    "p2_span_count": len(grounded["spans"]),
                    "p2_latency_s": round(t_p2, 3),
                }
            )
            print(
                f"[{idx:02d}/{len(cases)}] {case.name:28s} ({case.direction}) "
                f"P1@1={int(p1_hit_1)} P1@3={int(p1_hit_3)} P1@8={int(p1_hit_8)} | "
                f"P2={p2_status:12s} {verdict:26s} ({t_p2:.2f}s)",
                flush=True,
            )
        else:
            print(
                f"[{idx:02d}/{len(cases)}] {case.name:28s} ({case.direction}) "
                f"P1@1={int(p1_hit_1)} P1@3={int(p1_hit_3)} P1@8={int(p1_hit_8)} "
                f"e5={row['p1_top1_e5']:.3f} ({t_p1:.2f}s)",
                flush=True,
            )

        results.append(row)

    ans_rows = [r for r in results if r["answerable"]]
    unans_rows = [r for r in results if not r["answerable"]]

    summary: dict[str, Any] = {
        "total": len(results),
        "answerable": len(ans_rows),
        "unanswerable": len(unans_rows),
        "p1": {
            "recall_at_1": sum(r["p1_hit_1"] for r in ans_rows),
            "recall_at_3": sum(r["p1_hit_3"] for r in ans_rows),
            "recall_at_8": sum(r["p1_hit_8"] for r in ans_rows),
            "e5_top1_median_answerable": round(median(r["p1_top1_e5"] for r in ans_rows), 4) if ans_rows else 0,
            "e5_top1_median_unanswerable": round(median(r["p1_top1_e5"] for r in unans_rows), 4) if unans_rows else 0,
            "latency_p50_s": round(median(p1_latencies), 3),
            "latency_p95_s": round(sorted(p1_latencies)[int(0.95 * (len(p1_latencies) - 1))], 3),
        },
    }
    if not skip_llm:
        verdicts: dict[str, int] = {}
        for r in results:
            v = r["p2_verdict"]
            verdicts[v] = verdicts.get(v, 0) + 1
        by_dir: dict[str, dict[str, int]] = {}
        for r in ans_rows:
            d = by_dir.setdefault(r["direction"], {"total": 0, "correct_decisive": 0, "partial_hit": 0, "wrong_decisive": 0, "missed": 0})
            d["total"] += 1
            if r["p2_verdict"] == "correct-decisive":
                d["correct_decisive"] += 1
            elif r["p2_verdict"] == "partial-hit":
                d["partial_hit"] += 1
            elif r["p2_verdict"] == "WRONG-DECISIVE":
                d["wrong_decisive"] += 1
            else:
                d["missed"] += 1
        by_family: dict[str, dict[str, int]] = {}
        for r in ans_rows:
            f = by_family.setdefault(r["family"], {"total": 0, "correct_decisive": 0, "partial_hit": 0, "wrong_decisive": 0, "missed": 0})
            f["total"] += 1
            if r["p2_verdict"] == "correct-decisive":
                f["correct_decisive"] += 1
            elif r["p2_verdict"] == "partial-hit":
                f["partial_hit"] += 1
            elif r["p2_verdict"] == "WRONG-DECISIVE":
                f["wrong_decisive"] += 1
            else:
                f["missed"] += 1

        summary["p2"] = {
            "model": model,
            "verdicts": verdicts,
            "by_direction_answerable": by_dir,
            "by_family_answerable": by_family,
            "span_integrity_verified": "100% (asserted on every returned EvidenceSpan)",
            "latency_p50_s": round(median(p2_latencies), 3),
            "latency_p95_s": round(sorted(p2_latencies)[int(0.95 * (len(p2_latencies) - 1))], 3),
        }

    return {"summary": summary, "cases": results}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--skip-llm", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    report = evaluate(limit=args.limit, model=args.model, skip_llm=args.skip_llm)
    print("\n=== SUMMARY ===")
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
        print(f"Wrote full report to {args.out}")


if __name__ == "__main__":
    main()
