"use client";

import { ChevronDown, ChevronUp, FileSearch, Quote } from "lucide-react";
import { useState } from "react";

import { ClaimComparisonPanel, ComparisonProfileNotice } from "@/components/claim-comparison-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import {
  indexComparisonsByRequestId,
  type ClaimComparisonEntry,
  type ClaimComparisonSidecar,
  type ComparisonProfile,
} from "@/lib/claim-comparison";
import type { EvidenceSourceView } from "@/lib/evidence-requests";
import type {
  EvidenceRequestGroup,
  GroupedEvidenceRequests as GroupedModel,
  PrioritizedEvidenceRequest,
} from "../../lib/investigation-view-model";

function RequestCard({
  item,
  comparison,
  comparisonMethod,
  comparisonProfile,
  canContribute,
  onSelectSource,
  onContribute,
}: {
  item: PrioritizedEvidenceRequest;
  comparison?: ClaimComparisonEntry;
  comparisonMethod?: { name: string; version: string };
  comparisonProfile?: ComparisonProfile | null;
  canContribute: boolean;
  onSelectSource: (source: EvidenceSourceView) => void;
  onContribute: (requestId: string) => void;
}) {
  const { request, isLikelyLegalReferenceFigure } = item;
  const primarySource = request.sources[0] ?? null;
  const candidateSources = request.candidate?.sources ?? [];

  return (
    <article
      className="rounded-xl border border-line bg-card p-5 shadow-xs space-y-3.5"
      data-request-id={request.id}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusBadge
            label={request.gap === "resolved" ? "Gap addressed" : "Open evidence gap"}
            tone={request.gap === "resolved" ? "ok" : "warn"}
          />
          {candidateSources.length > 0 ? (
            <StatusBadge label="Candidate evidence received" tone="info" />
          ) : null}
          {isLikelyLegalReferenceFigure ? (
            <StatusBadge label="Regulatory / statutory reference" tone="neutral" />
          ) : null}
        </div>
        <span className="text-[12px] text-fg-3">
          <code>{request.id.slice(0, 14)}…</code>
        </span>
      </div>

      <div className="space-y-1.5">
        <h4 className="text-[17px] font-semibold leading-snug text-fg">{request.title}</h4>
        {request.reason ? (
          <p className="text-[14.5px] leading-relaxed text-fg-2">{request.reason}</p>
        ) : null}
      </div>

      {primarySource?.quote ? (
        <blockquote className="rounded-lg border border-line bg-surface/70 px-4 py-3 space-y-2">
          <p className="flex items-start gap-2 font-serif text-[15.5px] leading-relaxed text-fg">
            <Quote aria-hidden className="mt-1 size-4 shrink-0 text-accent-deep" />
            <span>“{primarySource.quote}”</span>
          </p>
          <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-fg-2">
            <span>From {primarySource.label}</span>
            <button
              type="button"
              onClick={() => onSelectSource(primarySource)}
              className="link inline-flex items-center gap-1 font-medium"
            >
              <FileSearch aria-hidden className="size-3.5" />
              Read exact passage
            </button>
          </div>
        </blockquote>
      ) : null}

      {isLikelyLegalReferenceFigure ? (
        <p className="rounded-lg border border-line bg-muted/50 px-3 py-2 text-[13px] text-fg-2">
          This passage cites a statutory or competition regulation article. The most useful primary record is usually
          the published regulation text, official decision or award reasons, or formal federation submission — not a
          numerical table.
        </p>
      ) : null}

      {request.action ? (
        <p className="text-[14px] text-fg">
          <span className="font-semibold">What helps:</span> {request.action}
        </p>
      ) : null}

      {candidateSources.length > 0 ? (
        <div className="rounded-lg border border-teal-600/25 bg-band/40 px-3.5 py-2.5 text-[13.5px] space-y-1">
          <p className="font-semibold text-accent-deep">Candidate evidence received</p>
          <ul className="space-y-1">
            {candidateSources.map((cand, idx) => (
              <li key={`${cand.versionId}-${idx}`} className="text-fg-2">
                <code>{cand.label}</code>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {comparison && comparisonMethod ? (
        <ClaimComparisonPanel
          comparison={comparison}
          method={comparisonMethod}
          profile={comparisonProfile ?? null}
          spanHref={(span) => `#reader-${span.artifact_version_id}`}
          onSelectSpan={(span) =>
            onSelectSource({
              label: span.artifact_version_id,
              recordId: "",
              versionId: span.artifact_version_id,
              span: { start: span.start, end: span.end },
              quote: span.quote,
            })
          }
        />
      ) : null}

      {request.gap !== "resolved" && canContribute ? (
        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button
            type="button"
            className="button-primary"
            aria-label={`Submit primary source for “${request.title}”`}
            onClick={() => onContribute(request.id)}
          >
            Submit primary source
          </button>
          <span className="text-[12.5px] text-fg-3">
            Publishes a new version while preserving earlier versions.
          </span>
        </div>
      ) : null}
    </article>
  );
}

function GroupSection({
  group,
  comparisonsByRequest,
  comparisonMethod,
  comparisonProfile,
  canContribute,
  onSelectSource,
  onContribute,
}: {
  group: EvidenceRequestGroup;
  comparisonsByRequest: ReadonlyMap<string, ClaimComparisonEntry>;
  comparisonMethod?: { name: string; version: string };
  comparisonProfile?: ComparisonProfile | null;
  canContribute: boolean;
  onSelectSource: (source: EvidenceSourceView) => void;
  onContribute: (requestId: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);

  return (
    <section
      className="space-y-4 rounded-2xl border border-line bg-surface/40 p-5"
      aria-labelledby={`group-${group.id}`}
      data-section={`evidence-group-${group.id}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 id={`group-${group.id}`} className="text-[19px] font-semibold text-fg">
              {group.title}
            </h3>
            <StatusBadge label={`${group.openCount} open`} tone={group.openCount > 0 ? "warn" : "ok"} />
            {group.legalRefCount > 0 ? (
              <StatusBadge
                label={`${group.legalRefCount} statutory ${group.legalRefCount === 1 ? "ref" : "refs"}`}
                tone="neutral"
              />
            ) : null}
          </div>
          <p className="max-w-[68ch] text-[14px] leading-relaxed text-fg-2">{group.guidance}</p>
        </div>
      </div>

      <div className="space-y-3">
        {group.featured.map((item) => (
          <RequestCard
            key={item.request.id}
            item={item}
            comparison={comparisonsByRequest.get(item.request.id)}
            comparisonMethod={comparisonMethod}
            comparisonProfile={comparisonProfile}
            canContribute={canContribute}
            onSelectSource={onSelectSource}
            onContribute={onContribute}
          />
        ))}
      </div>

      {group.additional.length > 0 ? (
        <div className="space-y-3 pt-1">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
            className="button-secondary inline-flex items-center gap-2"
          >
            {expanded ? (
              <>
                <ChevronUp aria-hidden className="size-4" />
                Hide {group.additional.length} additional{" "}
                {group.additional.length === 1 ? "request" : "requests"}
              </>
            ) : (
              <>
                <ChevronDown aria-hidden className="size-4" />
                Show {group.additional.length} more{" "}
                {group.additional.length === 1 ? "request" : "requests"} in this group
              </>
            )}
          </button>

          {expanded ? (
            <div className="space-y-3">
              {group.additional.map((item) => (
                <RequestCard
                  key={item.request.id}
                  item={item}
                  comparison={comparisonsByRequest.get(item.request.id)}
                  comparisonMethod={comparisonMethod}
                  comparisonProfile={comparisonProfile}
                  canContribute={canContribute}
                  onSelectSource={onSelectSource}
                  onContribute={onContribute}
                />
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

export function GroupedEvidenceRequests({
  grouped,
  claimComparisons,
  comparisonProfile,
  canContribute,
  onSelectSource,
  onContribute,
}: {
  grouped: GroupedModel;
  claimComparisons?: ClaimComparisonSidecar | null;
  comparisonProfile?: ComparisonProfile | null;
  canContribute: boolean;
  onSelectSource: (source: EvidenceSourceView) => void;
  onContribute: (requestId: string) => void;
}) {
  const comparisonsByRequest = claimComparisons
    ? indexComparisonsByRequestId(claimComparisons)
    : new Map<string, ClaimComparisonEntry>();

  if (!grouped.available || grouped.groups.length === 0) {
    return (
      <section className="rounded-2xl border border-line bg-card p-6 text-[15px] text-fg-2">
        No open evidence requests were generated for this version.
      </section>
    );
  }

  return (
    <div className="space-y-5" data-section="grouped-evidence-requests">
      {comparisonProfile ? <ComparisonProfileNotice profile={comparisonProfile} /> : null}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[22px] font-semibold text-fg">
            Prioritized evidence requests ({grouped.totalOpen} open)
          </h2>
          <p className="mt-1 text-[14.5px] text-fg-2">
            Grouped by evidence type with highest-signal claims shown first. Every underlying request remains
            inspectable and open for primary-source contributions.
          </p>
        </div>
      </div>

      {grouped.groups.map((group) => (
        <GroupSection
          key={group.id}
          group={group}
          comparisonsByRequest={comparisonsByRequest}
          comparisonMethod={claimComparisons?.method}
          comparisonProfile={comparisonProfile}
          canContribute={canContribute}
          onSelectSource={onSelectSource}
          onContribute={onContribute}
        />
      ))}
    </div>
  );
}
