import type { BadgeTone } from "@/components/ui/status-badge";
import type { Translator } from "@/lib/i18n/translator";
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
  tr: Translator,
): ContributionOutcomeSummary {
  const { t } = tr;
  const normalized = outcome.trim().toLowerCase();
  if (normalized === "published" || normalized === "incorporated" || normalized === "complete") {
    return {
      label: version ? t("portalHelp.published", { version }) : t("portalHelp.publishedPlain"),
      tone: "ok",
      explanation: version ? t("portalHelp.publishedBody", { version }) : t("portalHelp.publishedBodyPlain"),
      actionLabel: version ? t("portalHelp.inspect", { version }) : t("portalHelp.inspectPlain"),
    };
  }
  if (normalized === "failed" || normalized === "error" || normalized === "rejected") {
    return {
      label: t("portalHelp.failed"),
      tone: "danger",
      explanation: t("portalHelp.failedBody"),
      actionLabel: t("portalHelp.reviewOpen"),
    };
  }
  if (normalized === "running" || normalized === "queued" || normalized === "pending" || normalized === "processing") {
    return {
      label: t("submit.status.inProgress"),
      tone: "info",
      explanation: t("portalHelp.runningBody"),
      actionLabel: t("submit.status.open"),
    };
  }
  return {
    label: outcome || t("portalHelp.recorded"),
    tone: "neutral",
    explanation: t("portalHelp.recordedBody"),
    actionLabel: t("submit.status.open"),
  };
}

/**
 * Summarizes an investigation's current publication and evidence state in plain words.
 */
export function describeInvestigationProgress(item: PublicLiveInvestigation, tr: Translator): string {
  const { t } = tr;
  const version = item.latestVersion ? t("portalHelp.version", { version: item.latestVersion }) : t("portalHelp.initialVersion");
  const pages = tr.plural("portalHelp.sources", item.storedArticles);

  if (item.visibility === "private") {
    const gaps = item.openRequestCount > 0 ? tr.plural("portalHelp.gapsOpen", item.openRequestCount) : t("portalHelp.noGaps");
    return t("portalHelp.private", { version, pages, gaps });
  }
  if (item.visibility === "public_open") {
    return t(item.openRequestCount > 0 ? "portalHelp.openWithGaps" : "portalHelp.openNoGaps", { version, pages });
  }
  return t("portalHelp.readOnly", { version, pages });
}

const IN_PROGRESS_STATUSES = new Set(["running", "cancelling"]);

/**
 * Badge for the My investigations card. Counts jobs the gateway reports as running or cancelling;
 * complete, partial, failed and cancelled jobs are finished and never "active".
 */
export function describeMyInvestigationsBadge(
  items: ReadonlyArray<Pick<PublicLiveInvestigation, "status">>,
  tr: Translator,
): {
  label: string;
  inProgress: number;
} {
  const inProgress = items.filter((item) => IN_PROGRESS_STATUSES.has(item.status)).length;
  if (inProgress > 0) return { label: tr.t("portalHelp.inProgressCount", { count: inProgress }), inProgress };
  return { label: tr.t(items.length > 0 ? "portalHelp.noneInProgress" : "portalHelp.noneYet"), inProgress };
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
export function describeEvidenceOpportunity(item: PublicLiveInvestigation, tr: Translator): EvidenceOpportunityBrief {
  const { t } = tr;
  const claims = item.claimRequestCount > 0 ? t("portalHelp.claimDetail", { count: item.claimRequestCount }) : "";
  return {
    missing: tr.plural("portalHelp.missing", item.openRequestCount, { claims }),
    whyItMatters: item.publisher
      ? t("portalHelp.whyPublisher", { publisher: item.publisher })
      : t("portalHelp.why"),
    howToHelp: t("portalHelp.how"),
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

export function visibilityOptions(tr: Translator): Array<{ value: LiveVisibility; label: string; hint: string }> {
  return (["private", "public_read", "public_open"] as const).map((value) => ({
    value,
    label: tr.t(`portalHelp.visibility.${value}.label`),
    hint: tr.t(`portalHelp.visibility.${value}.hint`),
  }));
}
