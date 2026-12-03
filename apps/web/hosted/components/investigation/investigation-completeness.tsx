"use client";

import { CircleCheck, CircleDashed, Copy, ListChecks } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/primitives/button";
import { StatusBadge } from "@/components/ui/status-badge";
import type { BadgeTone } from "@/components/ui/status-badge";
import {
  coverageGapLabel,
  STAGE_LABELS,
  STOP_REASON_LABELS,
  type ClaimSettlement,
  type CompletenessStage,
  type InvestigationCompleteness as Completeness,
} from "../../lib/investigation-completeness";

const STAGE_TONES: Record<CompletenessStage, BadgeTone> = {
  not_assessed: "neutral",
  examined: "warn",
  partly_settled: "info",
  settled: "ok",
};

const VISIBLE_CLAIMS = 4;

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function settledLine(claim: ClaimSettlement): string {
  const verb = claim.status === "contradicts" ? "Contradicted" : "Supported";
  return `${verb} by ${plural(claim.decidingSources, "other saved page")}`;
}

function ClaimRow({
  claim,
  canContribute,
  onContributeRequest,
}: {
  claim: ClaimSettlement;
  canContribute: boolean;
  onContributeRequest: (requestId: string) => void;
}) {
  return (
    <li
      className="flex flex-col gap-2 border-t border-line py-3 first:border-t-0 sm:flex-row sm:items-start sm:justify-between"
      data-claim-settlement={claim.settled ? "settled" : "open"}
      data-claim-id={claim.claimId}
    >
      <div className="flex min-w-0 gap-2.5">
        {claim.settled ? (
          <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-accent-deep" />
        ) : claim.copiesOnly ? (
          <Copy aria-hidden className="mt-0.5 size-4 shrink-0 text-fg-3" />
        ) : (
          <CircleDashed aria-hidden className="mt-0.5 size-4 shrink-0 text-fg-3" />
        )}
        <div className="min-w-0 space-y-1">
          <p dir="auto" className="line-clamp-2 text-[14px] leading-snug text-fg [overflow-wrap:anywhere]">
            {claim.claimText}
          </p>
          <div className="flex flex-wrap items-center gap-1.5 text-[13px] text-fg-2">
            {claim.settled ? (
              <>
                <span>{settledLine(claim)}</span>
                {claim.basis === "model" ? <StatusBadge label="Model-assisted" tone="inferred" /> : null}
              </>
            ) : claim.copiesOnly ? (
              <span>Not settled: only the submitted story or copies of it repeat this</span>
            ) : (
              <span>Not settled: the saved pages neither support nor contradict it</span>
            )}
          </div>
        </div>
      </div>
      {!claim.settled && canContribute && claim.requestId ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="shrink-0 self-start"
          onClick={() => onContributeRequest(claim.requestId as string)}
        >
          Help settle this
        </Button>
      ) : null}
    </li>
  );
}

export function InvestigationCompleteness({
  completeness,
  canContribute,
  onContributeRequest,
  onShowMethodology,
}: {
  completeness: Completeness;
  canContribute: boolean;
  onContributeRequest: (requestId: string) => void;
  onShowMethodology: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const { claims, coverage } = completeness;
  const visible = expanded ? claims : claims.slice(0, VISIBLE_CLAIMS);
  const hidden = claims.length - visible.length;

  return (
    <section
      className="space-y-4 rounded-2xl border border-line bg-card p-5 shadow-xs"
      aria-labelledby="completeness-heading"
      data-section="investigation-completeness"
      data-stage={completeness.stage}
      data-settled={completeness.settledClaims}
      data-compared={completeness.comparedClaims}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <ListChecks aria-hidden className="size-5 text-accent-deep" />
            <h2 id="completeness-heading" className="text-[18px] font-semibold text-fg">
              How settled is this investigation?
            </h2>
          </div>
          {completeness.comparedClaims > 0 ? (
            <p className="text-[14px] text-fg-2">
              <span className="font-display text-[22px] font-semibold tabular-nums text-fg">
                {completeness.settledClaims} of {completeness.comparedClaims}
              </span>{" "}
              claims Civiscope compared are settled by the saved evidence
              {completeness.settledWithModel > 0
                ? `, ${completeness.settledWithModel} of them with model assistance`
                : ""}
              .
            </p>
          ) : (
            <p className="text-[14px] text-fg-2">
              This version compares no claims against the saved pages, so nothing can be settled yet.
            </p>
          )}
        </div>
        <StatusBadge label={STAGE_LABELS[completeness.stage]} tone={STAGE_TONES[completeness.stage]} />
      </div>

      {claims.length > 0 ? (
        <ul className="rounded-xl border border-line px-4" aria-label="Compared claims">
          {visible.map((claim) => (
            <ClaimRow
              key={claim.claimId}
              claim={claim}
              canContribute={canContribute}
              onContributeRequest={onContributeRequest}
            />
          ))}
        </ul>
      ) : null}
      {hidden > 0 || expanded ? (
        <Button type="button" variant="ghost" size="sm" onClick={() => setExpanded((value) => !value)}>
          {expanded ? "Show fewer claims" : `Show ${plural(hidden, "more claim")}`}
        </Button>
      ) : null}

      <div className="space-y-1 text-[13.5px] text-fg-2" data-section="completeness-coverage">
        <p>
          <span className="font-medium text-fg">Coverage:</span> reached {coverage.reached} of{" "}
          {plural(coverage.attempted, "page")} it tried
          {coverage.notReached.length > 0 ? ` (${coverage.notReached.map(coverageGapLabel).join(", ")})` : ""}.{" "}
          {coverage.stoppedEarly ? STOP_REASON_LABELS[coverage.stopReason] : null}
        </p>
        {completeness.profile === "semantic_fallback" ? (
          <p>The model-assisted reader was unavailable for this version, so only the rules compared claims.</p>
        ) : null}
        <p>
          Settled means at least one saved page other than the submitted story supports or contradicts the claim.
          It is not a verdict, and Civiscope can miss claims.{" "}
          <button type="button" className="link font-medium" onClick={onShowMethodology}>
            How this is measured
          </button>
        </p>
      </div>
    </section>
  );
}
