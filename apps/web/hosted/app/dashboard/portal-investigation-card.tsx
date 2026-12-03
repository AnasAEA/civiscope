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
  VISIBILITY_OPTIONS,
} from "./portal-helpers";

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
  const vis = visibilityMeta(item.visibility);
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
      const nextMeta = visibilityMeta(selectedVisibility);
      setVisFeedback({
        kind: "ok",
        text: `Visibility updated to ${nextMeta.shortLabel}.`,
      });
    } catch (err) {
      setVisFeedback({
        kind: "error",
        text: err instanceof Error ? err.message : "Could not update visibility right now.",
      });
    } finally {
      setVisBusy(false);
    }
  }

  const opportunity =
    variant === "opportunity" && item.openRequestCount > 0
      ? describeEvidenceOpportunity(item)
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
              label={item.role === "owner" ? "Owner" : "Contributor"}
              tone="info"
            />
          ) : null}
          {item.openRequestCount > 0 ? (
            <StatusBadge
              label={`${item.openRequestCount} open ${item.openRequestCount === 1 ? "request" : "requests"}`}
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
        <p className="hosted-subnote">{describeInvestigationProgress(item)}</p>
      </div>

      {opportunity ? (
        <dl className="portal-opportunity-brief">
          <div>
            <dt>What is missing</dt>
            <dd>{opportunity.missing}</dd>
          </div>
          <div>
            <dt>Why it matters</dt>
            <dd>{opportunity.whyItMatters}</dd>
          </div>
          <div>
            <dt>How you can help</dt>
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
              {VISIBILITY_OPTIONS.map((opt) => (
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
              {visBusy ? "Updating..." : "Update visibility"}
            </button>
          </div>
          <p className="field-hint">
            {VISIBILITY_OPTIONS.find((opt) => opt.value === selectedVisibility)?.hint}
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
            Contribute evidence
          </Link>
        ) : null}
        <Link href={detailHref} className={canContributePublicly ? "button-secondary" : "button-primary"}>
          Inspect investigation
        </Link>
      </div>
    </article>
  );
}
