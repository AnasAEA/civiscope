import type { BadgeTone } from "@/components/ui/status-badge";
import type { LiveVisibility, PublicLiveInvestigation } from "@/lib/live-participation";

export type ContributionOutcomeSummary = {
  label: string;
  tone: BadgeTone;
  explanation: string;
  actionLabel: string;
};

/**
 * Translates backend contribution outcome codes into clear citizen-facing labels
 * and explains what happened without inventing unverifiable claims.
 */
export function describeContributionOutcome(
  outcome: string,
  version: number | null,
): ContributionOutcomeSummary {
  const normalized = outcome.trim().toLowerCase();
  if (normalized === "published" || normalized === "incorporated" || normalized === "complete") {
    return {
      label: version ? `Published in V${version}` : "Published",
      tone: "ok",
      explanation: version
        ? `Your source was archived and incorporated into version V${version}. Claims remain open for human review.`
        : "Your source was archived and linked to this investigation. Claims remain open for human review.",
      actionLabel: version ? `Inspect V${version}` : "Inspect investigation",
    };
  }
  if (normalized === "failed" || normalized === "error" || normalized === "rejected") {
    return {
      label: "Could not be archived",
      tone: "danger",
      explanation:
        "Civiscope could not fetch or archive this URL. Check that the link points to a reachable public page, then submit a direct primary source if the request is still open.",
      actionLabel: "Review open requests",
    };
  }
  if (normalized === "running" || normalized === "queued" || normalized === "pending" || normalized === "processing") {
    return {
      label: "In progress",
      tone: "info",
      explanation:
        "Civiscope is fetching and archiving your submitted source. Refresh in a moment to see the resulting version.",
      actionLabel: "Open investigation",
    };
  }
  return {
    label: outcome || "Recorded",
    tone: "neutral",
    explanation: "This contribution was recorded on the investigation history.",
    actionLabel: "Open investigation",
  };
}

/**
 * Summarizes an investigation's current publication and evidence state in plain English.
 */
export function describeInvestigationProgress(item: PublicLiveInvestigation): string {
  const versionText = item.latestVersion ? `Version V${item.latestVersion}` : "Initial version";
  const pagesText = `${item.storedArticles} archived ${item.storedArticles === 1 ? "source" : "sources"}`;

  if (item.visibility === "private") {
    const gapText =
      item.openRequestCount > 0
        ? `${item.openRequestCount} evidence ${item.openRequestCount === 1 ? "gap" : "gaps"} open`
        : "no open evidence gaps";
    return `Private draft (${versionText}, ${pagesText}, ${gapText}). Only visible to you until published.`;
  }
  if (item.visibility === "public_open") {
    if (item.openRequestCount > 0) {
      return `${versionText} with ${pagesText}. Open for any signed-in citizen to contribute primary sources.`;
    }
    return `${versionText} with ${pagesText}. Public and open to contributions, with no open evidence gaps right now.`;
  }
  return `${versionText} with ${pagesText}. Published read-only for public inspection.`;
}

const IN_PROGRESS_STATUSES = new Set(["running", "cancelling"]);

/**
 * Badge for the My investigations card. Counts jobs the gateway reports as running or cancelling;
 * complete, partial, failed and cancelled jobs are finished and never "active".
 */
export function describeMyInvestigationsBadge(items: ReadonlyArray<Pick<PublicLiveInvestigation, "status">>): {
  label: string;
  inProgress: number;
} {
  const inProgress = items.filter((item) => IN_PROGRESS_STATUSES.has(item.status)).length;
  if (inProgress > 0) return { label: `${inProgress} in progress`, inProgress };
  return { label: items.length > 0 ? "None in progress" : "None yet", inProgress };
}

/** Open requests across investigations, the unit the request cards show. */
export function countOpenRequests(items: ReadonlyArray<Pick<PublicLiveInvestigation, "openRequestCount">>): number {
  return items.reduce((total, item) => total + item.openRequestCount, 0);
}

export type EvidenceOpportunityBrief = {
  missing: string;
  whyItMatters: string;
  howToHelp: string;
};

/**
 * Produces truthful, actionable evidence-request guidance derived strictly from
 * the live investigation's real metadata.
 */
export function describeEvidenceOpportunity(item: PublicLiveInvestigation): EvidenceOpportunityBrief {
  const gapWord = item.openRequestCount === 1 ? "evidence request" : "evidence requests";
  const claimDetail =
    item.claimRequestCount > 0
      ? ` (${item.claimRequestCount} tied directly to specific claims)`
      : "";
  const publisherRef = item.publisher ? ` from ${item.publisher}` : "";

  return {
    missing: `${item.openRequestCount} open ${gapWord}${claimDetail} still need an independent primary source.`,
    whyItMatters: `Unverified claims${publisherRef} stay open until corroborated or challenged by archived public records.`,
    howToHelp:
      "Open the evidence requests on this dossier and submit a direct public URL to an official document, dataset, or primary report. Civiscope saves a dated copy and publishes a new version while preserving earlier versions.",
  };
}

/**
 * Formats a URL into a readable host + compact path so cards never break mid-extension.
 */
export function formatUrlDisplay(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const path = parsed.pathname === "/" ? "" : parsed.pathname;
    const compactPath = path.length > 42 ? `${path.slice(0, 22)}...${path.slice(-16)}` : path;
    return `${parsed.host}${compactPath}`;
  } catch {
    return rawUrl.length > 64 ? `${rawUrl.slice(0, 61)}...` : rawUrl;
  }
}

export const VISIBILITY_OPTIONS: Array<{
  value: LiveVisibility;
  label: string;
  hint: string;
}> = [
  {
    value: "private",
    label: "Private draft",
    hint: "Only visible to you and invited collaborators.",
  },
  {
    value: "public_read",
    label: "Public (read-only)",
    hint: "Listed publicly for anyone to read; only you can add sources.",
  },
  {
    value: "public_open",
    label: "Public (open to contributions)",
    hint: "Listed publicly; any signed-in citizen can submit primary sources.",
  },
];
