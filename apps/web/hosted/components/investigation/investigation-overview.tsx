"use client";

import { AlertTriangle, Building2, FileText, GitBranch, HelpCircle } from "lucide-react";

import { StatusBadge } from "@/components/ui/status-badge";
import { useI18n } from "@/lib/i18n/react";
import type { InvestigationOverviewStats } from "../../lib/investigation-view-model";
import type { InvestigationTabId } from "./dossier-workspace";

export function InvestigationOverview({
  stats,
  onJumpToTab,
}: {
  stats: InvestigationOverviewStats;
  onJumpToTab: (tab: InvestigationTabId) => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  return (
    <section className="space-y-4" aria-label={t("liveOverview.label")} data-section="investigation-overview">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">{t("liveOverview.savedPages")}</span>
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
            {t("liveOverview.inspect")}
          </button>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">{t("liveOverview.diversity")}</span>
            <Building2 aria-hidden className="size-4 text-accent-deep" />
          </div>
          <div className="flex items-baseline gap-2">
            <p className="font-display text-[28px] font-semibold leading-none tabular-nums text-fg">
              {stats.publisherCount}
            </p>
            <span className="text-[13px] text-fg-2">
              {tr.plural("liveOverview.publishers", stats.publisherCount)}
            </span>
          </div>
          <p className="text-[13px] text-fg-2">
            {stats.singlePublisherConcentration
              ? t("liveOverview.allFrom", { count: stats.storedPages, publisher: stats.publishers[0] })
              : stats.publishers.slice(0, 2).join(", ") || t("liveOverview.noPublisher")}
          </p>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">{t("liveOverview.observed")}</span>
            <GitBranch aria-hidden className="size-4 text-accent-deep" />
          </div>
          <p className="font-display text-[28px] font-semibold leading-none tabular-nums text-fg">
            {stats.observedConnectionCount}
          </p>
          <button
            type="button"
            onClick={() => onJumpToTab("methodology")}
            className="link w-fit text-left text-[13.5px] font-medium"
          >
            {stats.modelSuggestionCount > 0
              ? tr.plural("liveOverview.suggestions", stats.modelSuggestionCount)
              : t("liveOverview.reviewConnections")}
          </button>
        </div>

        <div className="flex flex-col justify-between gap-2 rounded-xl border border-line bg-card p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2 text-fg-3">
            <span className="text-[13px] font-medium">{t("liveOverview.openGaps")}</span>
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
            {t(stats.openRequestCount > 0 ? "liveOverview.reviewRequests" : "liveOverview.noGaps")}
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
                <StatusBadge label={t("liveOverview.concentration")} tone="warn" />
              ) : null}
              {stats.failedAcquisitionCount > 0 ? (
                <StatusBadge
                  label={tr.plural("liveOverview.failed", stats.failedAcquisitionCount)}
                  tone="warn"
                />
              ) : null}
            </div>
            <p className="leading-relaxed">
              {stats.singlePublisherConcentration
                ? t("liveOverview.concentrationBody", { count: stats.storedPages, publisher: stats.publishers[0] })
                : null}{" "}
              {stats.failedAcquisitionCount > 0 ? t("liveOverview.seeMethodology") : null}
            </p>
          </div>
        </div>
      ) : null}
    </section>
  );
}
