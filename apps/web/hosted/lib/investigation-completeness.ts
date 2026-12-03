// How settled an investigation is, computed from the analysis bundle alone.
// Zero value imports so Node's native test runner can test this directly.
//
// "Complete" on a job only says the run finished. This measures what a citizen needs to know:
// how many of the claims Civiscope compared the stored evidence actually settles, and how much
// of the web the collection reached. It is not a verdict and never reads as one: a settled
// claim can be contradicted, and the count is limited to the claims Civiscope identified.

import type { ClaimComparisonEntry, ComparisonStatus } from "@/lib/claim-comparison";
import type { ParsedLiveBundle } from "@/lib/live-bundle";

export const COMPLETENESS_METHOD = { name: "civiscope-investigation-completeness", version: "1" } as const;

/** Copies of the submitted story restate a claim; they do not settle it. */
const NOT_INDEPENDENT = new Set(["same_story", "shared_wording"]);
/** Kept in step with classifyEvidenceFinding in lib/claim-comparison.ts (a test checks it). */
const MODEL_REASONS = new Set(["semantic_entailment", "semantic_contradiction"]);
/** Stop reasons that mean the collection ended before it ran out of links to follow. */
const EARLY_STOPS = new Set(["page_budget_exhausted", "time_budget_exhausted", "cancelled"]);

export type CompletenessStage = "not_assessed" | "examined" | "partly_settled" | "settled";

export type ClaimSettlement = {
  claimId: string;
  claimText: string;
  requestId: string | null;
  status: ComparisonStatus;
  settled: boolean;
  /** For a settled claim: whether any deciding source was read by the rules, or only by the model. */
  basis: "rules" | "model" | null;
  /** Distinct stored pages, other than the claim's own page, that decide it. */
  decidingSources: number;
  /** The comparison found support or contradiction only in copies of the submitted story. */
  copiesOnly: boolean;
};

export type CoverageGap = { fetchStatus: string; count: number };

export type InvestigationCompleteness = {
  method: typeof COMPLETENESS_METHOD;
  stage: CompletenessStage;
  comparedClaims: number;
  settledClaims: number;
  settledByRules: number;
  settledWithModel: number;
  claims: ClaimSettlement[];
  coverage: {
    attempted: number;
    reached: number;
    notReached: CoverageGap[];
    stoppedEarly: boolean;
    stopReason: string;
  };
  /** The comparison profile that produced these counts, so a profile change explains a change. */
  profile: "deterministic" | "semantic" | "semantic_fallback";
};

export type CompletenessInput = Pick<
  ParsedLiveBundle,
  "claimComparisons" | "comparisonProfile" | "acquisitions" | "stopReason"
>;

function settleClaim(entry: ClaimComparisonEntry): ClaimSettlement {
  const ownPage = entry.claimSpan?.artifact_version_id ?? null;
  const decisive = entry.status === "abstains" ? [] : entry.evidence.filter((item) => item.relationship === entry.status);
  const independent = decisive.filter(
    (item) => !NOT_INDEPENDENT.has(item.sourceIndependence) && item.span.artifact_version_id !== ownPage
  );
  const settled = independent.length > 0;
  const byRules = independent.some((item) => !MODEL_REASONS.has(item.reason));
  return {
    claimId: entry.claimId,
    claimText: entry.claimText,
    requestId: entry.requestId,
    status: entry.status,
    settled,
    basis: settled ? (byRules ? "rules" : "model") : null,
    decidingSources: new Set(independent.map((item) => item.span.artifact_version_id)).size,
    copiesOnly:
      !settled &&
      entry.status !== "abstains" &&
      entry.evidence.some((item) => item.relationship === entry.status || item.relationship === "repeated"),
  };
}

function stageOf(compared: number, settled: number): CompletenessStage {
  if (compared === 0) return "not_assessed";
  if (settled === 0) return "examined";
  return settled === compared ? "settled" : "partly_settled";
}

function profileOf(bundle: CompletenessInput): InvestigationCompleteness["profile"] {
  const profile = bundle.comparisonProfile;
  if (profile?.requested === "semantic" && profile.used === "deterministic") return "semantic_fallback";
  if (profile?.used === "semantic") return "semantic";
  if (bundle.claimComparisons?.method.name === "civiscope-semantic-claim-comparison") return "semantic";
  return "deterministic";
}

export function buildInvestigationCompleteness(bundle: CompletenessInput): InvestigationCompleteness {
  const claims = (bundle.claimComparisons?.comparisons ?? []).map(settleClaim);
  const settled = claims.filter((claim) => claim.settled);
  const settledByRules = settled.filter((claim) => claim.basis === "rules").length;

  const gaps = new Map<string, number>();
  for (const item of bundle.acquisitions) {
    if (item.fetchStatus !== "fetched") gaps.set(item.fetchStatus, (gaps.get(item.fetchStatus) ?? 0) + 1);
  }
  const notReached = [...gaps].map(([fetchStatus, count]) => ({ fetchStatus, count }));
  notReached.sort((a, b) => b.count - a.count || a.fetchStatus.localeCompare(b.fetchStatus));

  return {
    method: COMPLETENESS_METHOD,
    stage: stageOf(claims.length, settled.length),
    comparedClaims: claims.length,
    settledClaims: settled.length,
    settledByRules,
    settledWithModel: settled.length - settledByRules,
    claims,
    coverage: {
      attempted: bundle.acquisitions.length,
      reached: bundle.acquisitions.length - notReached.reduce((sum, gap) => sum + gap.count, 0),
      notReached,
      stoppedEarly: EARLY_STOPS.has(bundle.stopReason),
      stopReason: bundle.stopReason,
    },
    profile: profileOf(bundle),
  };
}

export const STAGE_LABELS: Record<CompletenessStage, string> = {
  not_assessed: "No claims compared",
  examined: "Examined, nothing settled yet",
  partly_settled: "Partly settled",
  settled: "Settled",
};

const FETCH_STATUS_LABELS: Record<string, string> = {
  blocked_by_policy: "outside the collection policy",
  blocked_by_robots: "blocked by the site's robots rules",
  blocked_destination: "blocked for network safety",
  login_required: "behind a login",
  http_error: "returned an error",
  timeout: "timed out",
  network_error: "unreachable",
  response_too_large: "too large to save",
  unsupported_content: "not a readable page",
  access_check: "behind an access check",
};

export function coverageGapLabel(gap: CoverageGap): string {
  return `${gap.count} ${FETCH_STATUS_LABELS[gap.fetchStatus] ?? "not saved"}`;
}

export const STOP_REASON_LABELS: Record<string, string> = {
  page_budget_exhausted: "Collection stopped at its page limit, so some linked pages were not read.",
  time_budget_exhausted: "Collection stopped at its time limit, so some linked pages were not read.",
  cancelled: "Collection was cancelled before it finished.",
};
