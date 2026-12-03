"use client";

import { ChevronDown, ChevronUp, ExternalLink, FileSearch, Info, Quote } from "lucide-react";
import { useState, type ReactNode } from "react";

import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import type { EvidenceSpan } from "@/lib/receipt-types";
import {
  FINDING_STANCE_LABELS,
  INDEPENDENCE_LABELS,
  SOURCE_ROLE_LABELS,
  type CitizenFindings,
  type ClaimFinding,
  type FindingPassage,
} from "../../lib/citizen-findings";
import type { CitizenLocale } from "../../lib/citizen-api";
import type { OpenQuestions as OpenQuestionsModel } from "../../lib/investigation-view-model";
import type { InvestigationTabId } from "./dossier-workspace";
import { OpenQuestions, type ContributionAccess } from "./open-questions";
import { QUESTION_FINDINGS_COPY } from "./question-findings-view";

const STANCE_TONE: Record<ClaimFinding["stance"], BadgeTone> = {
  conflicting: "danger",
  mixed: "warn",
  supporting: "info",
  repeated_only: "neutral",
  unresolved: "neutral",
};

function basisBadge(basis: ClaimFinding["basis"]): { label: string; tone: BadgeTone } | null {
  if (basis === "model") return { label: "Model-assisted", tone: "inferred" };
  if (basis === "rules_and_model") return { label: "Rules + model-assisted", tone: "inferred" };
  if (basis === "rules") return { label: "Rule match", tone: "observed" };
  return null;
}

function ReadButton({
  span,
  label,
  host,
  onSelectSpan,
}: {
  span: EvidenceSpan;
  label: string;
  host: string;
  onSelectSpan: (span: EvidenceSpan) => void;
}) {
  return (
    <button
      type="button"
      className="link inline-flex items-center gap-1 text-[13.5px] font-medium"
      aria-label={`${label} on ${host}`}
      onClick={() => onSelectSpan(span)}
    >
      <FileSearch aria-hidden className="size-3.5" />
      {label}
    </button>
  );
}

function PassageItem({
  passage,
  onSelectSpan,
}: {
  passage: FindingPassage;
  onSelectSpan: (span: EvidenceSpan) => void;
}) {
  const relationshipLabel =
    passage.relationship === "supports"
      ? "Supports"
      : passage.relationship === "contradicts"
        ? "Contradicts"
        : passage.relationship === "disagrees"
          ? "Statements disagree"
          : "Repeats";
  const origin =
    passage.origin === "model"
      ? "model_assisted"
      : passage.origin === "rule"
        ? "rule_derived"
        : passage.relationship === "disagrees"
          ? "no_finding"
          : "repeated";
  return (
    <li
      className="space-y-2 rounded-lg border border-line bg-surface/60 p-3.5"
      data-finding-origin={origin}
      data-relationship={passage.relationship}
      data-source-role={passage.source.role}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusBadge
          label={relationshipLabel}
          tone={
            passage.relationship === "supports"
              ? "info"
              : passage.relationship === "contradicts"
                ? "danger"
                : passage.relationship === "disagrees"
                  ? "warn"
                  : "neutral"
          }
        />
        {passage.origin === "model" ? <StatusBadge label="Model-assisted" tone="inferred" /> : null}
        {passage.origin === "rule" ? <StatusBadge label="Rule match" tone="observed" /> : null}
        <StatusBadge label={INDEPENDENCE_LABELS[passage.independence]} tone="neutral" />
        {passage.source.role !== "other" ? (
          <StatusBadge label={SOURCE_ROLE_LABELS[passage.source.role]} tone="neutral" />
        ) : null}
        {passage.source.samePublisherAsArticle && passage.source.role !== "submitted" ? (
          <StatusBadge label="Same site as the article" tone="warn" />
        ) : null}
      </div>
      <p className="text-[13.5px] font-medium text-fg">
        {passage.source.title} <span className="font-normal text-fg-3">· {passage.source.host}</span>
      </p>
      <blockquote className="dossier-quote-block">“{passage.span.quote}”</blockquote>
      <p className="text-[13.5px] text-fg-2">
        <span className="font-medium text-fg">Why:</span> {passage.detail}
      </p>
      {passage.uncertainty ? <p className="field-hint">Uncertainty: {passage.uncertainty}</p> : null}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        <ReadButton span={passage.span} label="Read exact passage" host={passage.source.host} onSelectSpan={onSelectSpan} />
        {passage.source.url ? (
          <a
            href={passage.source.url}
            target="_blank"
            rel="noopener noreferrer"
            className="link inline-flex items-center gap-1 text-[13px]"
          >
            Original page <ExternalLink aria-hidden className="size-3" />
          </a>
        ) : null}
      </div>
    </li>
  );
}

function ClaimQuote({
  claim,
  articleHost,
  onSelectSpan,
}: {
  claim: ClaimFinding;
  articleHost: string;
  onSelectSpan: (span: EvidenceSpan) => void;
}) {
  return (
    <div className="space-y-1.5">
      <p className="text-[12.5px] font-semibold uppercase tracking-wide text-fg-3">Claim in the article</p>
      <p className="flex items-start gap-2 font-serif text-[16.5px] leading-relaxed text-fg">
        <Quote aria-hidden className="mt-1 size-4 shrink-0 text-accent-deep" />
        <span>“{claim.claimText}”</span>
      </p>
      {claim.claimSpan ? (
        <ReadButton span={claim.claimSpan} label="Read it in the article" host={articleHost} onSelectSpan={onSelectSpan} />
      ) : null}
    </div>
  );
}

export function RequestLine({ claim }: { claim: ClaimFinding }) {
  const request = claim.request;
  if (!request) return null;
  const received = request.candidateSources.length > 0 || request.candidateNotCollected > 0;
  const hosts = [...new Set(request.candidateSources.map((source) => source.host))];
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3"
      data-section="finding-request"
      data-request-id={request.id}
    >
      <div className="min-w-0 space-y-1 text-[13px] text-fg-2">
        <p>
          Evidence request <code className="break-all">{request.id}</code>:{" "}
          {request.gap === "open" ? "open" : request.gap === "resolved" ? "closed" : "status unknown"}
          {request.listed ? "" : " (not listed in this version)"}
        </p>
        {received ? (
          <p data-field="candidate-received">
            A source was received{hosts.length > 0 ? ` (${hosts.join(", ")})` : ""}. Receiving a source does not verify the
            claim: what the saved pages say is shown above.
          </p>
        ) : null}
      </div>
      {request.listed && request.gap !== "resolved" ? (
        <a href={`#question-${request.id}`} className="link text-[13.5px] font-medium">
          Go to this open question
        </a>
      ) : null}
    </div>
  );
}

function FindingCard({
  claim,
  articleHost,
  onSelectSpan,
}: {
  claim: ClaimFinding;
  articleHost: string;
  onSelectSpan: (span: EvidenceSpan) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const passages = [...claim.conflicting, ...claim.supporting];
  const shown = expanded ? passages : passages.slice(0, 2);
  const basis = basisBadge(claim.basis);
  return (
    <article
      className="space-y-4 rounded-xl border border-line bg-card p-5 shadow-xs"
      data-section="claim-finding"
      data-claim-id={claim.claimId}
      data-stance={claim.stance}
      data-basis={claim.basis ?? undefined}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusBadge label={FINDING_STANCE_LABELS[claim.stance]} tone={STANCE_TONE[claim.stance]} />
        {basis ? <StatusBadge label={basis.label} tone={basis.tone} /> : null}
        <StatusBadge label="Independence not checked" tone="neutral" />
      </div>
      <ClaimQuote claim={claim} articleHost={articleHost} onSelectSpan={onSelectSpan} />
      <p className="max-w-[72ch] text-[14.5px] leading-relaxed text-fg" data-field="interpretation">
        {claim.interpretation}
      </p>
      <ul className="space-y-2.5" aria-label="Passages behind this finding">
        {shown.map((passage, index) => (
          <PassageItem
            key={`${passage.span.artifact_version_id}:${passage.span.start}:${index}`}
            passage={passage}
            onSelectSpan={onSelectSpan}
          />
        ))}
      </ul>
      {passages.length > 2 ? (
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
          className="button-secondary inline-flex items-center gap-2"
        >
          {expanded ? <ChevronUp aria-hidden className="size-4" /> : <ChevronDown aria-hidden className="size-4" />}
          {expanded ? "Show fewer passages" : `Show all ${passages.length} passages`}
        </button>
      ) : null}
      <RequestLine claim={claim} />
    </article>
  );
}

function UnsettledItem({
  claim,
  articleHost,
  onSelectSpan,
}: {
  claim: ClaimFinding;
  articleHost: string;
  onSelectSpan: (span: EvidenceSpan) => void;
}) {
  const [open, setOpen] = useState(false);
  // Only an abstained row keeps passages that point somewhere. They stay visible, every side of them.
  const weighed = [...claim.disagreeing, ...claim.conflicting, ...claim.supporting];
  return (
    <li
      className="space-y-3 rounded-xl border border-line bg-card p-4"
      data-section="claim-finding"
      data-claim-id={claim.claimId}
      data-stance={claim.stance}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusBadge label={FINDING_STANCE_LABELS[claim.stance]} tone={STANCE_TONE[claim.stance]} />
        {claim.request ? <StatusBadge label="Has an evidence request" tone="warn" /> : null}
      </div>
      <ClaimQuote claim={claim} articleHost={articleHost} onSelectSpan={onSelectSpan} />
      <p className="text-[14px] leading-relaxed text-fg-2" data-field="interpretation">
        {claim.interpretation}
      </p>
      {weighed.length > 0 ? (
        <ul className="space-y-2.5" aria-label="Passages the comparison weighed" data-field="weighed-passages">
          {weighed.map((passage, index) => (
            <PassageItem
              key={`${passage.span.artifact_version_id}:${passage.span.start}:${index}`}
              passage={passage}
              onSelectSpan={onSelectSpan}
            />
          ))}
        </ul>
      ) : null}
      {claim.repeated.length > 0 ? (
        <div className="space-y-2">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((value) => !value)}
            className="link inline-flex items-center gap-1 text-[13.5px] font-medium"
          >
            {open ? <ChevronUp aria-hidden className="size-3.5" /> : <ChevronDown aria-hidden className="size-3.5" />}
            {open ? "Hide" : "Show"} {claim.repeated.length} related{" "}
            {claim.repeated.length === 1 ? "passage" : "passages"} that do not count
          </button>
          {open ? (
            <ul className="space-y-2.5">
              {claim.repeated.map((passage, index) => (
                <PassageItem
                  key={`${passage.span.artifact_version_id}:${passage.span.start}:${index}`}
                  passage={passage}
                  onSelectSpan={onSelectSpan}
                />
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      <RequestLine claim={claim} />
    </li>
  );
}

function FindingGroup({
  id,
  title,
  description,
  claims,
  articleHost,
  onSelectSpan,
}: {
  id: string;
  title: string;
  description: string;
  claims: ClaimFinding[];
  articleHost: string;
  onSelectSpan: (span: EvidenceSpan) => void;
}) {
  return (
    <section className="space-y-4" aria-labelledby={`${id}-heading`} data-section={id} id={id}>
      <div className="space-y-1">
        <h3 id={`${id}-heading`} className="text-[20px] font-semibold text-fg">
          {title} ({claims.length})
        </h3>
        <p className="max-w-[72ch] text-[14px] leading-relaxed text-fg-2">{description}</p>
      </div>
      <div className="space-y-4">
        {claims.map((claim) => (
          <FindingCard
            key={claim.claimId}
            claim={claim}
            articleHost={articleHost}
            onSelectSpan={onSelectSpan}
          />
        ))}
      </div>
    </section>
  );
}

const UNSETTLED_PREVIEW = 4;

export function FindingsView({
  findings,
  questions,
  questionContext,
  focusedLocale,
  access,
  onSelectSpan,
  onContributeRequest,
  onOpenTab,
}: {
  findings: CitizenFindings;
  questions: OpenQuestionsModel;
  questionContext: ReactNode;
  focusedLocale?: CitizenLocale;
  access: ContributionAccess;
  onSelectSpan: (span: EvidenceSpan) => void;
  onContributeRequest: (requestId: string) => void;
  onOpenTab: (tab: InvestigationTabId) => void;
}) {
  const [showAllUnsettled, setShowAllUnsettled] = useState(false);
  const conflicting = findings.claims.filter((claim) => claim.stance === "conflicting" || claim.stance === "mixed");
  const supporting = findings.claims.filter((claim) => claim.stance === "supporting");
  const unsettled = findings.claims.filter((claim) => claim.stance === "unresolved" || claim.stance === "repeated_only");
  // Claims with an evidence request come first: those are the ones a citizen can act on.
  const unsettledOrdered = [
    ...unsettled.filter((claim) => claim.request),
    ...unsettled.filter((claim) => !claim.request),
  ];
  const unsettledShown = showAllUnsettled ? unsettledOrdered : unsettledOrdered.slice(0, UNSETTLED_PREVIEW);
  const { counts } = findings;

  return (
    <div className="space-y-8" data-section="citizen-findings" data-findings-state={findings.state}>
      {questionContext}
      <section
        className="space-y-4 rounded-2xl border border-line bg-card p-5 shadow-xs sm:p-6"
        aria-labelledby="findings-summary-heading"
        data-section="findings-summary"
      >
        <div className="space-y-2">
          <h2 id="findings-summary-heading" lang={focusedLocale} className="text-[22px] font-semibold leading-tight text-fg">
            {focusedLocale ? QUESTION_FINDINGS_COPY[focusedLocale].claimComparisons : "What the saved evidence shows"}
          </h2>
          <p className="max-w-[75ch] text-[15.5px] leading-relaxed text-fg" data-field="findings-headline">
            {findings.headline}
          </p>
        </div>

        {findings.counts.compared > 0 ? (
          <dl className="grid gap-3 sm:grid-cols-3" data-section="findings-counts">
            <div className="rounded-lg border border-line bg-surface/60 p-3">
              <dt className="text-[13px] text-fg-3">Conflicting passage</dt>
              <dd className="mt-1 text-[24px] font-semibold tabular-nums text-fg">{counts.conflicting + counts.mixed}</dd>
              <dd className="text-[12.5px] text-fg-3">
                {counts.mixed > 0 ? `${counts.mixed} where saved pages disagree` : "claims a saved page contradicts"}
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-surface/60 p-3">
              <dt className="text-[13px] text-fg-3">Supporting passage</dt>
              <dd className="mt-1 text-[24px] font-semibold tabular-nums text-fg">{counts.supporting}</dd>
              <dd className="text-[12.5px] text-fg-3">
                {counts.modelOnly > 0 ? `${counts.modelOnly} found only by a language model` : "claims another saved page states"}
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-surface/60 p-3">
              <dt className="text-[13px] text-fg-3">Not settled</dt>
              <dd className="mt-1 text-[24px] font-semibold tabular-nums text-fg">
                {counts.unresolved + counts.repeatedOnly}
              </dd>
              <dd className="text-[12.5px] text-fg-3">
                {counts.repeatedOnly > 0 ? `${counts.repeatedOnly} only in copies or reports` : "claims the evidence does not settle"}
              </dd>
            </div>
          </dl>
        ) : null}

        <p className="flex items-start gap-2 rounded-lg bg-muted/60 px-3.5 py-2.5 text-[13.5px] leading-relaxed text-fg-2">
          <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-accent-deep" />
          <span>
            Civiscope compares claims with saved passages. It does not rate the article as true or false, and a supporting
            passage is not independent confirmation until someone checks where that page got its information.
          </span>
        </p>

        {findings.caveats.length > 0 ? (
          <div className="space-y-1.5" data-section="findings-caveats">
            <p className="text-[13.5px] font-semibold text-fg">Limits of this version</p>
            <ul className="list-disc space-y-1 pl-5 text-[13.5px] text-fg-2">
              {findings.caveats.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
            <button
              type="button"
              className="link text-[13.5px] font-medium"
              onClick={() => onOpenTab("methodology")}
            >
              How this version was collected and compared
            </button>
          </div>
        ) : null}
      </section>

      {findings.state === "unavailable" || findings.state === "not_compared" ? (
        <section
          className="space-y-2 rounded-2xl border border-dashed border-line-2 bg-card p-5"
          data-section="findings-empty"
          aria-labelledby="findings-empty-heading"
        >
          <h3 id="findings-empty-heading" className="text-[18px] font-semibold text-fg">
            No claim findings in this version
          </h3>
          <p className="max-w-[72ch] text-[14.5px] leading-relaxed text-fg-2">
            {findings.state === "unavailable"
              ? "The analysis for this version is missing or could not be read, so there are no compared claims to show. Saved pages, if any, are still listed under Sources."
              : "This version has no claim comparisons. That says nothing about whether the article is accurate: Civiscope has simply not compared its claims with other saved pages yet."}{" "}
            {!focusedLocale && questions.total > 0 ? "The open questions below are what would help most." : ""}
          </p>
          <button type="button" className="link text-[14px] font-medium" onClick={() => onOpenTab("sources")}>
            Read the saved pages
          </button>
        </section>
      ) : null}

      {conflicting.length > 0 ? (
        <FindingGroup
          id="findings-conflicting"
          title="Where a saved page conflicts with the article"
          description="Each card shows the claim, the passage that conflicts with it and how the conflict was found. Read both passages: a conflict can come from a different date, scope or definition."
          claims={conflicting}
          articleHost={findings.article.host}
          onSelectSpan={onSelectSpan}
        />
      ) : null}

      {supporting.length > 0 ? (
        <FindingGroup
          id="findings-supporting"
          title="Where another saved page says the same thing"
          description="Another saved page states the claim. That is not independent confirmation: the page may repeat the same original source, and Civiscope has not checked where it got its information."
          claims={supporting}
          articleHost={findings.article.host}
          onSelectSpan={onSelectSpan}
        />
      ) : null}

      {findings.state === "insufficient" ? (
        <p
          className="rounded-xl border border-line bg-surface/60 px-4 py-3 text-[14.5px] leading-relaxed text-fg-2"
          data-section="findings-insufficient"
        >
          No saved passage supports or contradicts any compared claim yet. Every claim Civiscope compared is listed below
          with what was read for it.
        </p>
      ) : null}

      {!focusedLocale ? (
        <OpenQuestions
          questions={questions}
          access={access}
          onSelectSpan={onSelectSpan}
          onContributeRequest={onContributeRequest}
          onOpenTab={onOpenTab}
        />
      ) : null}

      {unsettled.length > 0 ? (
        <section className="space-y-4" aria-labelledby="findings-unsettled-heading" data-section="findings-unsettled" id="findings-unsettled">
          <div className="space-y-1">
            <h3 id="findings-unsettled-heading" className="text-[20px] font-semibold text-fg">
              Claims the evidence does not settle ({unsettled.length})
            </h3>
            <p className="max-w-[72ch] text-[14px] leading-relaxed text-fg-2">
              Civiscope compared these claims but found no passage on another page that supports or contradicts them.
              Unsettled is not the same as wrong.
            </p>
          </div>
          <ul className="space-y-3">
            {unsettledShown.map((claim) => (
              <UnsettledItem
                key={claim.claimId}
                claim={claim}
                articleHost={findings.article.host}
                onSelectSpan={onSelectSpan}
              />
            ))}
          </ul>
          {unsettledOrdered.length > UNSETTLED_PREVIEW ? (
            <button
              type="button"
              aria-expanded={showAllUnsettled}
              onClick={() => setShowAllUnsettled((value) => !value)}
              className="button-secondary inline-flex items-center gap-2"
            >
              {showAllUnsettled ? <ChevronUp aria-hidden className="size-4" /> : <ChevronDown aria-hidden className="size-4" />}
              {showAllUnsettled
                ? "Show fewer claims"
                : `Show ${unsettledOrdered.length - UNSETTLED_PREVIEW} more unsettled ${unsettledOrdered.length - UNSETTLED_PREVIEW === 1 ? "claim" : "claims"}`}
            </button>
          ) : null}
        </section>
      ) : null}

    </div>
  );
}
