"use client";

import Link from "next/link";
import { useState } from "react";

import { StatusBadge } from "@/hosted/components/status-badge";
import {
  formatEpochSeconds,
  visibilityMeta,
  type LiveVisibility,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";
import {
  describeEvidenceOpportunity,
  describeInvestigationProgress,
  visibilityOptions,
} from "./portal-helpers";
import { useI18n } from "@/lib/i18n/react";
import { visibilityText } from "../../lib/live-i18n";

export type PortalLiveInvestigationItem = PublicLiveInvestigation & {
  role?: "owner" | "contributor";
};

export function PortalInvestigationCard({
  item,
  variant = "default",
  onChangeVisibility,
}: {
  item: PortalLiveInvestigationItem;
  variant?: "default" | "opportunity" | "owned";
  onChangeVisibility?: (jobId: string, nextVisibility: LiveVisibility) => Promise<void>;
}) {
  const tr = useI18n();
  const { t } = tr;
  const vis = { ...visibilityMeta(item.visibility), ...visibilityText(tr, item.visibility) };
  const options = visibilityOptions(tr);
  const detailHref = `/investigations/${item.id}${item.latestVersion ? `?v=${item.latestVersion}` : ""}`;
  const contributeHref = `${detailHref}${detailHref.includes("?") ? "&" : "?"}tab=evidence#evidence-requests`;
  const canContributePublicly = item.visibility === "public_open" && item.openRequestCount > 0;
  const isOwner = item.role === "owner";

  const [selectedVisibility, setSelectedVisibility] = useState<LiveVisibility>(item.visibility);
  const [visBusy, setVisBusy] = useState(false);
  const [visFeedback, setVisFeedback] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  // Sync local selector if parent refreshed visibility from backend
  const [trackedVis, setTrackedVis] = useState<LiveVisibility>(item.visibility);
  if (trackedVis !== item.visibility) {
    setTrackedVis(item.visibility);
    setSelectedVisibility(item.visibility);
  }

  async function handleSaveVisibility() {
    if (!onChangeVisibility || selectedVisibility === item.visibility) return;
    setVisBusy(true);
    setVisFeedback(null);
    try {
      await onChangeVisibility(item.id, selectedVisibility);
      const nextMeta = visibilityText(tr, selectedVisibility);
      setVisFeedback({
        kind: "ok",
        text: t("live.visibility.updated", { label: nextMeta.shortLabel }),
      });
    } catch (err) {
      setVisFeedback({
        kind: "error",
        text: err instanceof Error ? err.message : t("portal.portalinvestigationcard.2"),
      });
    } finally {
      setVisBusy(false);
    }
  }

  const opportunity =
    variant === "opportunity" && item.openRequestCount > 0
      ? describeEvidenceOpportunity(item, tr)
      : null;

  return (
    <article
      className={`portal-card ${
        variant === "opportunity"
          ? "portal-card--opportunity"
          : item.visibility === "private"
            ? "portal-card--private"
            : ""
      }`}
    >
      <div className="portal-card-top">
        <div className="citizen-hero-badges">
          <StatusBadge label={vis.shortLabel} tone={vis.tone} />
          {item.role ? (
            <StatusBadge
              label={item.role === "owner" ? t("portal.portalinvestigationcard.3") : t("portal.portalinvestigationcard.4")}
              tone="info"
            />
          ) : null}
          {item.openRequestCount > 0 ? (
            <StatusBadge
              label={tr.plural("cases.openRequests", item.openRequestCount)}
              tone="warn"
            />
          ) : null}
        </div>
        {item.updatedAt ? (
          <span className="portal-card-time">{formatEpochSeconds(item.updatedAt)}</span>
        ) : null}
      </div>

      <div className="portal-card-body">
        <h3 className="portal-card-title">{item.title}</h3>
        {item.question ? <p className="portal-card-question">{item.question}</p> : null}
        <p className="portal-card-meta">
          {item.publisher ? <code>{item.publisher}</code> : null}
          {item.publisher ? " · " : ""}
          {item.storedArticles} archived {item.storedArticles === 1 ? "source" : "sources"}
          {item.latestVersion ? ` · V${item.latestVersion}` : ""}
        </p>
        <p className="hosted-subnote">{describeInvestigationProgress(item, tr)}</p>
      </div>

      {opportunity ? (
        <dl className="portal-opportunity-brief">
          <div>
            <dt>{t("portal.portalinvestigationcard.5")}</dt>
            <dd>{opportunity.missing}</dd>
          </div>
          <div>
            <dt>{t("portal.portalinvestigationcard.6")}</dt>
            <dd>{opportunity.whyItMatters}</dd>
          </div>
          <div>
            <dt>{t("portal.portalinvestigationcard.7")}</dt>
            <dd>{opportunity.howToHelp}</dd>
          </div>
        </dl>
      ) : null}

      {isOwner && onChangeVisibility ? (
        <div className="portal-owner-controls" data-section="owner-visibility-controls">
          <label className="portal-owner-label" htmlFor={`vis-${item.id}`}>
            Publication &amp; visibility
          </label>
          <div className="portal-owner-row">
            <select
              id={`vis-${item.id}`}
              className="field-input portal-owner-select"
              value={selectedVisibility}
              disabled={visBusy}
              onChange={(event) => {
                setSelectedVisibility(event.target.value as LiveVisibility);
                setVisFeedback(null);
              }}
            >
              {options.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="button-secondary"
              disabled={visBusy || selectedVisibility === item.visibility}
              onClick={() => void handleSaveVisibility()}
            >
              {visBusy ? t("portal.portalinvestigationcard.8") : t("portal.portalinvestigationcard.9")}
            </button>
          </div>
          <p className="field-hint">
            {options.find((opt) => opt.value === selectedVisibility)?.hint}
          </p>
          {visFeedback ? (
            <p
              role={visFeedback.kind === "error" ? "alert" : "status"}
              className={visFeedback.kind === "error" ? "form-alert" : "portal-status-ok"}
            >
              {visFeedback.text}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="portal-card-actions">
        {canContributePublicly ? (
          <Link href={contributeHref} className="button-primary">
            {t("portal.portalinvestigationcard.10")}
          </Link>
        ) : null}
        <Link href={detailHref} className={canContributePublicly ? "button-secondary" : "button-primary"}>
          {t("portal.portalinvestigationcard.11")}
        </Link>
      </div>
    </article>
  );
}
