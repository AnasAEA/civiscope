export type AnalysisStatusKind =
  | "timeout"
  | "skipped"
  | "failed"
  | "unanchored"
  | "disabled"
  | "suppressed"
  | "empty_ok"
  | "ok";

export interface AnalysisStatusSummary {
  readonly kind: AnalysisStatusKind;
  readonly badge: string;
  readonly heading: string;
  readonly detail: string;
  readonly degraded: boolean;
  readonly limitations: readonly string[];
}

// Exact backend limitation constants from apps/api/src/civiscope_api/:
// worker.py, investigation/pipeline.py, reassembly.py, investigation/retrieval.py,
// investigation/orchestration.py, retrieval/bm25.py, retrieval/encoder.py, retrieval/verifier.py.
export const BACKEND_LIMITATIONS = {
  BASE: "Suggested relationships come from an automatic method. They indicate material worth reading together, not agreement, coordination, origin or truth.",
  BM25: "Lexical overlap (bm25s Lucene BM25) only; does not distinguish negation, paraphrase, or date/place changes.",
  BM25_SCORE:
    "BM25 scores are unnormalised lexical match strengths against the submitted page. They are comparable only within one run, are not probabilities, and say nothing about agreement.",
  ENCODER:
    "Multilingual bi-encoder cosine similarity (intfloat/multilingual-e5-small, MIT); captures cross-language and paraphrase similarity but does not prove agreement, factual accuracy, or shared event date/location.",
  VERIFIED:
    "Two-stage retrieval (multilingual-e5-small + mDeBERTa-v3-base-xnli + date/location check); separates same_assertion, opposing_stance and topical_similarity, but remains a machine suggestion requiring human review.",
  CONTEXT_MISMATCH:
    "Explicit year or location mismatch between passages; downgraded to topical_similarity.",
  TIMEOUT:
    "Retrieval did not finish within its time limit and was stopped. Related material may exist that is not suggested here.",
  SKIPPED:
    "Collection used most of the run's time, so retrieval was not started for this version.",
  PROCESS_FAILED:
    "The retrieval process stopped unexpectedly or returned an invalid result, so it was discarded.",
  RETRIEVAL_FAILED:
    "The retrieval method failed, so no related material is suggested for this version.",
  ANCHOR_MISSING:
    "The investigation's original page could not be collected, so no related material is suggested: suggestions are always ranked against that page.",
  NO_RETRIEVAL:
    "No retrieval method is installed. Only hyperlinks and identical passages observed during collection are listed; related material that is paraphrased or unlinked is not suggested.",
} as const;

const KNOWN_NORMAL_LIMITATIONS = new Set<string>([
  BACKEND_LIMITATIONS.BASE,
  BACKEND_LIMITATIONS.BM25,
  BACKEND_LIMITATIONS.BM25_SCORE,
  BACKEND_LIMITATIONS.ENCODER,
  BACKEND_LIMITATIONS.VERIFIED,
  BACKEND_LIMITATIONS.CONTEXT_MISMATCH,
]);

export function classifyAnalysisStatus(
  limitations: readonly string[],
  inferredCount: number,
  suppressedCount = 0,
): AnalysisStatusSummary {
  const present = new Set(limitations);

  // Specific degradation states take precedence over generic RETRIEVAL_FAILED_LIMITATION.
  if (present.has(BACKEND_LIMITATIONS.TIMEOUT)) {
    return {
      kind: "timeout",
      badge: "Analysis timed out",
      heading: "Automated analysis timed out",
      detail:
        "Retrieval exceeded its time budget and was stopped. Only directly observed links and text are shown for this version.",
      degraded: true,
      limitations,
    };
  }
  if (present.has(BACKEND_LIMITATIONS.SKIPPED)) {
    return {
      kind: "skipped",
      badge: "Analysis skipped",
      heading: "Automated analysis was skipped",
      detail:
        "Collection used most of the run's time budget, so automated suggestion analysis did not run for this version.",
      degraded: true,
      limitations,
    };
  }
  if (
    present.has(BACKEND_LIMITATIONS.PROCESS_FAILED) ||
    present.has(BACKEND_LIMITATIONS.RETRIEVAL_FAILED)
  ) {
    return {
      kind: "failed",
      badge: "Analysis failed",
      heading: "Automated analysis did not complete",
      detail:
        "Automated suggestion analysis could not complete for this version. Only directly observed links and text are shown.",
      degraded: true,
      limitations,
    };
  }
  if (present.has(BACKEND_LIMITATIONS.ANCHOR_MISSING)) {
    return {
      kind: "unanchored",
      badge: "Analysis not run",
      heading: "Automated analysis did not run",
      detail:
        "The investigation's original page could not be collected, so automated suggestions could not be ranked against it.",
      degraded: false,
      limitations,
    };
  }
  if (present.has(BACKEND_LIMITATIONS.NO_RETRIEVAL)) {
    return {
      kind: "disabled",
      badge: "Analysis off",
      heading: "Automated suggestions are disabled",
      detail: "No retrieval method was enabled for this run.",
      degraded: false,
      limitations,
    };
  }

  // Never let an unrecognised limitation string imply a normal empty completion.
  const hasUnknownLimitation = limitations.some((item) => !KNOWN_NORMAL_LIMITATIONS.has(item));
  if (inferredCount === 0 && hasUnknownLimitation) {
    return {
      kind: "failed",
      badge: "Analysis incomplete",
      heading: "Automated analysis reported an unrecognised limitation",
      detail:
        "Automated analysis recorded a limitation that could not be verified as a normal completion. Review the limitations below.",
      degraded: true,
      limitations,
    };
  }

  if (inferredCount === 0 && suppressedCount > 0) {
    return {
      kind: "suppressed",
      badge: "Suggestions suppressed",
      heading: "Machine suggestions were suppressed by reviewer corrections",
      detail: `${suppressedCount} machine ${suppressedCount === 1 ? "suggestion was" : "suggestions were"} suppressed by reviewer corrections in this version.`,
      degraded: false,
      limitations,
    };
  }

  if (inferredCount === 0) {
    return {
      kind: "empty_ok",
      badge: "Analysis complete",
      heading: "No machine suggestions found",
      detail:
        "Automated analysis completed normally for this version and found no machine suggestions above threshold.",
      degraded: false,
      limitations,
    };
  }

  return {
    kind: "ok",
    badge: "Analysis complete",
    heading: "Analysis notes",
    detail: "",
    degraded: false,
    limitations,
  };
}
