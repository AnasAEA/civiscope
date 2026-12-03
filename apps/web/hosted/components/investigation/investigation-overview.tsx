"use client";

import { AlertTriangle, Building2, FileText, GitBranch, HelpCircle } from "lucide-react";

import { StatusBadge } from "@/components/ui/status-badge";
import type { InvestigationOverviewStats } from "../../lib/investigation-view-model";

export function InvestigationOverview({
  stats,
  onJumpToTab,
}: {
  stats: InvestigationOverviewStats;
  onJumpToTab: (tab: "overview" | "evidence" | "sources" | "connections" | "methodology") => void;
}) {
  return (
    <section className="space-y-4" aria-label="Investigation overview" data-section="investigation-overview">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">Saved pages</span>
            <FileText aria-hidden className="size-4 text-accent-deep" />
          </div>
          <p className="font-display text-[28px] font-semibold leading-none tabular-nums text-fg">
            {stats.storedPages}
          </p>
          <button
            type="button"
            onClick={() => onJumpToTab("sources")}
            className="link w-fit text-left text-[13.5px] font-medium"
          >
            Inspect saved copies
          </button>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">Publisher diversity</span>
            <Building2 aria-hidden className="size-4 text-accent-deep" />
          </div>
          <div className="flex items-baseline gap-2">
            <p className="font-display text-[28px] font-semibold leading-none tabular-nums text-fg">
              {stats.publisherCount}
            </p>
            <span className="text-[13px] text-fg-2">
              {stats.publisherCount === 1 ? "publisher" : "publishers"}
            </span>
          </div>
          <p className="text-[13px] text-fg-2">
            {stats.singlePublisherConcentration
              ? `All ${stats.storedPages} saved pages come from ${stats.publishers[0]}.`
              : stats.publishers.slice(0, 2).join(", ") || "No stored publisher yet"}
          </p>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">Observed connections</span>
            <GitBranch aria-hidden className="size-4 text-accent-deep" />
          </div>
          <p className="font-display text-[28px] font-semibold leading-none tabular-nums text-fg">
            {stats.observedConnectionCount}
          </p>
          <button
            type="button"
            onClick={() => onJumpToTab("connections")}
            className="link w-fit text-left text-[13.5px] font-medium"
          >
            {stats.modelSuggestionCount > 0
              ? `${stats.modelSuggestionCount} model ${stats.modelSuggestionCount === 1 ? "suggestion" : "suggestions"} kept separate`
              : "Review links & passages"}
          </button>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">Open evidence gaps</span>
            <HelpCircle aria-hidden className="size-4 text-amber-700" />
          </div>
          <p className="font-display text-[28px] font-semibold leading-none tabular-nums text-fg">
            {stats.openRequestCount}
          </p>
          <button
            type="button"
            onClick={() => onJumpToTab("evidence")}
            className="link w-fit text-left text-[13.5px] font-medium"
          >
            {stats.openRequestCount > 0 ? "Review open requests" : "No open gaps right now"}
          </button>
        </div>
      </div>

      {stats.singlePublisherConcentration || stats.failedAcquisitionCount > 0 ? (
        <div
          className="flex flex-wrap items-start gap-3 rounded-xl border border-amber-500/35 bg-amber-50/70 px-4 py-3 text-[14px] text-amber-950"
          data-section="coverage-callout"
        >
          <AlertTriangle aria-hidden className="mt-0.5 size-4 shrink-0 text-amber-700" />
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              {stats.singlePublisherConcentration ? (
                <StatusBadge label="Single-publisher concentration" tone="warn" />
              ) : null}
              {stats.failedAcquisitionCount > 0 ? (
                <StatusBadge
                  label={`${stats.failedAcquisitionCount} unreachable ${stats.failedAcquisitionCount === 1 ? "link" : "links"}`}
                  tone="warn"
                />
              ) : null}
            </div>
            <p className="leading-relaxed">
              {stats.singlePublisherConcentration
                ? `All ${stats.storedPages} stored pages in this version were collected from one domain (${stats.publishers[0]}). Hyperlinks within one publisher do not establish independent corroboration.`
                : null}{" "}
              {stats.failedAcquisitionCount > 0
                ? `${stats.failedAcquisitionCount} linked ${stats.failedAcquisitionCount === 1 ? "page could" : "pages could"} not be retrieved during collection. Inspect Methodology & Limitations for exact fetch outcomes.`
                : null}
            </p>
          </div>
        </div>
      ) : null}
    </section>
  );
}
