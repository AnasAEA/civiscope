"use client";

import { ChevronDown, ChevronUp, FileSearch, Quote } from "lucide-react";
import { useState } from "react";

import { ClaimComparisonPanel, ComparisonProfileNotice } from "@/components/claim-comparison-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import type {
  ClaimComparisonEntry,
  ClaimComparisonSidecar,
  ComparisonProfile,
} from "@/lib/claim-comparison";
import type { EvidenceSourceView } from "@/lib/evidence-requests";
import type { EvidenceSpan } from "@/lib/receipt-types";
import {
  evidenceRequestGuidance,
  placeClaimComparisons,
  type EvidenceRequestGroup,
  type GroupedEvidenceRequests as GroupedModel,
  type PrioritizedEvidenceRequest,
} from "../../lib/investigation-view-model";

type ComparisonContext = {
  sidecar: ClaimComparisonSidecar;
  profile: ComparisonProfile | null;
  discoveryMethodFor?: (artifactVersionId: string) => string | null;
  onSelectSource: (source: EvidenceSourceView) => void;
};

function spanSource(span: EvidenceSpan): EvidenceSourceView {
  return {
    label: span.artifact_version_id,
    recordId: "",
    versionId: span.artifact_version_id,
    span: { start: span.start, end: span.end },
    quote: span.quote,
  };
}

function ComparisonRows({
  rows,
  context,
  showClaimText,
}: {
  rows: readonly ClaimComparisonEntry[];
  context: ComparisonContext;
  showClaimText: boolean;
}) {
  return (
    <>
      {rows.map((comparison) => (
        <ClaimComparisonPanel
          key={comparison.claimId}
          comparison={comparison}
          method={context.sidecar.method}
          profile={context.profile}
          versionRecordId={context.sidecar.versionRecordId}
          discoveryMethodFor={context.discoveryMethodFor}
          showClaimText={showClaimText}
          spanHref={(span) => `#reader-${span.artifact_version_id}`}
          onSelectSpan={(span) => context.onSelectSource(spanSource(span))}
        />
      ))}
    </>
  );
}

function RequestCard({
  item,
  comparisons,
  comparisonContext,
  canContribute,
  onSelectSource,
  onContribute,
}: {
  item: PrioritizedEvidenceRequest;
  comparisons: readonly ClaimComparisonEntry[];
  comparisonContext: ComparisonContext | null;
  canContribute: boolean;
  onSelectSource: (source: EvidenceSourceView) => void;
  onContribute: (requestId: string) => void;
}) {
  const { request, isLikelyLegalReferenceFigure } = item;
  const guidance = evidenceRequestGuidance(item);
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
          {isLikelyLegalReferenceFigure ? <StatusBadge label="Legal reference" tone="neutral" /> : null}
        </div>
        <span className="text-[12px] text-fg-3">
          <code>{request.id.slice(0, 14)}…</code>
        </span>
      </div>

      <div className="space-y-1.5">
        <h4 className="text-[17px] font-semibold leading-snug text-fg">{guidance.title}</h4>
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

      {guidance.whatHelps ? (
        <p className="text-[14px] text-fg" data-field="what-helps">
          <span className="font-semibold">What helps:</span> {guidance.whatHelps}
        </p>
      ) : null}

      {guidance.published ? (
        <details className="rounded-lg border border-line bg-muted/40 px-3 py-2 text-[13px] text-fg-2">
          <summary className="cursor-pointer font-medium text-fg-2">Published request wording</summary>
          <p className="mt-1.5" data-field="published-request-wording">
            “{guidance.published.title}”
            {guidance.published.action ? ` ${guidance.published.action}` : ""} The engine words every claim request
            as a figure to source. This passage cites numbered legal provisions, so the reader asks for the legal text
            instead. The request ID and quoted span are unchanged.
          </p>
        </details>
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

      {comparisonContext && comparisons.length > 0 ? (
        <ComparisonRows rows={comparisons} context={comparisonContext} showClaimText={comparisons.length > 1} />
      ) : null}

      {request.gap !== "resolved" && canContribute ? (
        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button
            type="button"
            className="button-primary"
            aria-label={`Submit primary source for “${guidance.title}”`}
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

const NO_COMPARISONS: readonly ClaimComparisonEntry[] = [];

function GroupSection({
  group,
  comparisonsByRequest,
  comparisonContext,
  canContribute,
  onSelectSource,
  onContribute,
}: {
  group: EvidenceRequestGroup;
  comparisonsByRequest: ReadonlyMap<string, ClaimComparisonEntry[]>;
  comparisonContext: ComparisonContext | null;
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
                label={`${group.legalRefCount} legal ${group.legalRefCount === 1 ? "reference" : "references"}`}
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
            comparisons={comparisonsByRequest.get(item.request.id) ?? NO_COMPARISONS}
            comparisonContext={comparisonContext}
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
                  comparisons={comparisonsByRequest.get(item.request.id) ?? NO_COMPARISONS}
                  comparisonContext={comparisonContext}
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

function StandaloneComparisons({
  rows,
  context,
}: {
  rows: readonly ClaimComparisonEntry[];
  context: ComparisonContext;
}) {
  const decided = rows.filter((row) => row.status !== "abstains");
  const abstained = rows.filter((row) => row.status === "abstains");
  return (
    <section
      className="space-y-4 rounded-2xl border border-line bg-surface/40 p-5"
      aria-labelledby="standalone-comparisons-heading"
      data-section="standalone-claim-comparisons"
    >
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 id="standalone-comparisons-heading" className="text-[19px] font-semibold text-fg">
            Other compared claims
          </h3>
          <StatusBadge label={`${rows.length} ${rows.length === 1 ? "claim" : "claims"}`} tone="neutral" />
        </div>
        <p className="max-w-[68ch] text-[14px] leading-relaxed text-fg-2">
          The comparison also read these claims from the saved pages. They have no evidence request in this version, so
          there is nothing to contribute against them here, but each finding links to its exact saved passage.
        </p>
      </div>
      <div className="space-y-3">
        <ComparisonRows rows={decided} context={context} showClaimText />
      </div>
      {abstained.length > 0 ? (
        <div className="space-y-3" data-section="standalone-abstentions">
          <h4 className="text-[15px] font-semibold text-fg">
            Where the comparison abstained ({abstained.length})
          </h4>
          <ComparisonRows rows={abstained} context={context} showClaimText />
        </div>
      ) : null}
    </section>
  );
}

export function GroupedEvidenceRequests({
  grouped,
  claimComparisons,
  comparisonProfile,
  discoveryMethodFor,
  canContribute,
  onSelectSource,
  onContribute,
}: {
  grouped: GroupedModel;
  claimComparisons?: ClaimComparisonSidecar | null;
  comparisonProfile?: ComparisonProfile | null;
  discoveryMethodFor?: (artifactVersionId: string) => string | null;
  canContribute: boolean;
  onSelectSource: (source: EvidenceSourceView) => void;
  onContribute: (requestId: string) => void;
}) {
  const placement = placeClaimComparisons(claimComparisons, grouped);
  const comparisonContext: ComparisonContext | null = claimComparisons
    ? { sidecar: claimComparisons, profile: comparisonProfile ?? null, discoveryMethodFor, onSelectSource }
    : null;
  // The profile notice belongs to the version, not to its requests: a semantic run that fell back
  // still says so when it produced no requests at all.
  const notice = (
    <ComparisonProfileNotice profile={comparisonProfile ?? null} method={claimComparisons?.method ?? null} />
  );
  const standalone =
    comparisonContext && placement.standalone.length > 0 ? (
      <StandaloneComparisons rows={placement.standalone} context={comparisonContext} />
    ) : null;

  if (!grouped.available || grouped.groups.length === 0) {
    return (
      <div className="space-y-5" data-section="grouped-evidence-requests">
        {notice}
        <section className="rounded-2xl border border-line bg-card p-6 text-[15px] text-fg-2">
          No open evidence requests were generated for this version.
        </section>
        {standalone}
      </div>
    );
  }

  return (
    <div className="space-y-5" data-section="grouped-evidence-requests">
      {notice}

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
          comparisonsByRequest={placement.byRequestId}
          comparisonContext={comparisonContext}
          canContribute={canContribute}
          onSelectSource={onSelectSource}
          onContribute={onContribute}
        />
      ))}

      {standalone}
    </div>
  );
}
