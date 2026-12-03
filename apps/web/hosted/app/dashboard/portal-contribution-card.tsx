"use client";

import Link from "next/link";

import { StatusBadge } from "@/hosted/components/status-badge";
import { formatEpochSeconds, type MyLiveContribution } from "@/lib/live-participation";
import { useI18n } from "@/lib/i18n/react";
import { describeContributionOutcome, formatUrlDisplay } from "./portal-helpers";

export function PortalContributionCard({
  item,
  investigationTitle,
}: {
  item: MyLiveContribution;
  investigationTitle?: string;
}) {
  const tr = useI18n();
  const { t } = tr;
  const outcome = describeContributionOutcome(item.outcome, item.version, tr);
  const targetHref =
    item.accessible
      ? `/investigations/${item.jobId}${item.version ? `?v=${item.version}` : ""}${
          outcome.tone === "danger" ? "#evidence-requests" : ""
        }`
      : null;

  return (
    <article className="portal-card portal-contribution-card">
      <div className="portal-card-top">
        <div className="citizen-hero-badges">
          <StatusBadge label={outcome.label} tone={outcome.tone} />
          {item.version ? <StatusBadge label={`V${item.version}`} tone="neutral" /> : null}
        </div>
        {item.submittedAt ? (
          <span className="portal-card-time">{formatEpochSeconds(item.submittedAt)}</span>
        ) : null}
      </div>

      <div className="portal-card-body">
        <h4 className="portal-card-title">
          {investigationTitle ?? t("portal.reviews.untitled", { id: item.jobId.slice(0, 8) })}
        </h4>
        <p className="portal-contribution-url" title={item.submittedUrl}>
          <span className="portal-meta-label">{t("portal.portalcontributioncard.1")}</span>{" "}
          <span className="portal-url-chip">{formatUrlDisplay(item.submittedUrl)}</span>
        </p>
        <p className="hosted-subnote">{outcome.explanation}</p>
      </div>

      <div className="portal-card-footer">
        {item.evidenceRequestId ? (
          <span className="portal-meta-muted">
            {t("portal.contribution.request")} <code>{item.evidenceRequestId}</code>
          </span>
        ) : (
          <span className="portal-meta-muted">{t("portal.portalcontributioncard.2")}</span>
        )}
        {targetHref ? (
          <Link href={targetHref} className="link text-[14px] font-medium">
            {outcome.actionLabel}
          </Link>
        ) : (
          <span className="text-[13px] text-fg-3">{t("portal.portalcontributioncard.3")}</span>
        )}
      </div>
    </article>
  );
}
