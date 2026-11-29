export type AnalysisStatusKind =
  | "timeout"
  | "skipped"
  | "failed"
  | "unanchored"
  | "disabled"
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

export function classifyAnalysisStatus(
  limitations: readonly string[],
  inferredCount: number,
): AnalysisStatusSummary {
  const joined = limitations.join(" ").toLowerCase();

  if (joined.includes("did not finish within its time limit")) {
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
  if (joined.includes("retrieval was not started") || joined.includes("used most of the run's time")) {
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
    joined.includes("stopped unexpectedly") ||
    joined.includes("could not run") ||
    joined.includes("retrieval did not run") ||
    joined.includes("retrieval failed")
  ) {
    return {
      kind: "failed",
      badge: "Analysis failed",
      heading: "Automated analysis did not complete",
      detail:
        "Automated suggestion analysis encountered an error and its output was discarded. Only directly observed links and text are shown.",
      degraded: true,
      limitations,
    };
  }
  if (joined.includes("seed page") && joined.includes("not collected")) {
    return {
      kind: "unanchored",
      badge: "Analysis not run",
      heading: "Automated analysis did not run",
      detail:
        "The investigation's seed page was not collected in this version, so automated suggestions could not be anchored.",
      degraded: false,
      limitations,
    };
  }
  if (joined.includes("retrieval is disabled") || joined.includes("no retrieval")) {
    return {
      kind: "disabled",
      badge: "Analysis off",
      heading: "Automated suggestions are disabled",
      detail: "Automated suggestion analysis was disabled for this run.",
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
