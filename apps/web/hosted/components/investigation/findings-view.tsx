"use client";

import { ChevronDown, ChevronUp, ExternalLink, FileSearch, Info, Quote } from "lucide-react";
import { useState, type ReactNode } from "react";

import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { backendText } from "@/lib/i18n/backend";
import { useI18n } from "@/lib/i18n/react";
import type { Translator } from "@/lib/i18n/translator";
import type { EvidenceSpan } from "@/lib/receipt-types";
import {
  type CitizenFindings,
  type ClaimFinding,
  type FindingPassage,
} from "../../lib/citizen-findings";
import type { OpenQuestions as OpenQuestionsModel } from "../../lib/investigation-view-model";
import type { InvestigationTabId } from "./dossier-workspace";
import { OpenQuestions, type ContributionAccess } from "./open-questions";

const STANCE_TONE: Record<ClaimFinding["stance"], BadgeTone> = {
  conflicting: "danger",
  mixed: "warn",
  supporting: "info",
  repeated_only: "neutral",
  unresolved: "neutral",
};

function basisBadge({ t }: Translator, basis: ClaimFinding["basis"]): { label: string; tone: BadgeTone } | null {
  if (basis === "model") return { label: t("findings.basisModel"), tone: "inferred" };
  if (basis === "rules_and_model") return { label: t("findings.basisMixed"), tone: "inferred" };
  if (basis === "rules") return { label: t("findings.basisRules"), tone: "observed" };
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
  const { t } = useI18n();
  return (
    <button
      type="button"
      className="link inline-flex items-center gap-1 text-[13.5px] font-medium"
      aria-label={t("findings.readOn", { label, host })}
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
  const tr = useI18n();
  const { t } = tr;
  const relationshipLabel =
    passage.relationship === "supports"
      ? t("findings.supports")
      : passage.relationship === "contradicts"
        ? t("findings.contradicts")
        : passage.relationship === "disagrees"
          ? t("findings.disagrees")
          : t("findings.repeats");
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
        {passage.origin === "model" ? <StatusBadge label={t("findings.basisModel")} tone="inferred" /> : null}
        {passage.origin === "rule" ? <StatusBadge label={t("findings.basisRules")} tone="observed" /> : null}
        <StatusBadge label={t(`findings.independence.${passage.independence}`)} tone="neutral" />
        {passage.source.role !== "other" ? (
          <StatusBadge label={t(`findings.role.${passage.source.role}`)} tone="neutral" />
        ) : null}
        {passage.source.samePublisherAsArticle && passage.source.role !== "submitted" ? (
          <StatusBadge label={t("findings.sameSite")} tone="warn" />
        ) : null}
      </div>
      <p className="text-[13.5px] font-medium text-fg">
        {passage.source.title} <span className="font-normal text-fg-3">· {passage.source.host}</span>
      </p>
      <blockquote lang="" dir="auto" className="dossier-quote-block">“{passage.span.quote}”</blockquote>
      <p className="text-[13.5px] text-fg-2">
        <span className="font-medium text-fg">{t("findings.why")}</span> {backendText(tr, passage.detail)}
      </p>
      {passage.uncertainty ? <p className="field-hint">{t("findings.uncertainty", { detail: backendText(tr, passage.uncertainty) })}</p> : null}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        <ReadButton span={passage.span} label={t("findings.readExact")} host={passage.source.host} onSelectSpan={onSelectSpan} />
        {passage.source.url ? (
          <a
            href={passage.source.url}
            target="_blank"
            rel="noopener noreferrer"
            className="link inline-flex items-center gap-1 text-[13px]"
          >
            {t("findings.original")} <ExternalLink aria-hidden className="size-3" />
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
  const { t } = useI18n();
  return (
    <div className="space-y-1.5">
      <p className="text-[12.5px] font-semibold uppercase tracking-wide text-fg-3">{t("findings.claim")}</p>
      <p className="flex items-start gap-2 font-serif text-[16.5px] leading-relaxed text-fg">
        <Quote aria-hidden className="mt-1 size-4 shrink-0 text-accent-deep" />
        <span lang="" dir="auto">“{claim.claimText}”</span>
      </p>
      {claim.claimSpan ? (
        <ReadButton span={claim.claimSpan} label={t("findings.readArticle")} host={articleHost} onSelectSpan={onSelectSpan} />
      ) : null}
    </div>
  );
}

export function RequestLine({ claim }: { claim: ClaimFinding }) {
  const { t } = useI18n();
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
          {t("findings.request")} <code className="break-all">{request.id}</code>:{" "}
          {t(`findings.gap.${request.gap}`)}
          {request.listed ? "" : t("findings.notListed")}
        </p>
        {received ? (
          <p data-field="candidate-received">
            {t("findings.received", { hosts: hosts.length ? ` (${hosts.join(", ")})` : "" })}
          </p>
        ) : null}
      </div>
      {request.listed && request.gap !== "resolved" ? (
        <a href={`#question-${request.id}`} className="link text-[13.5px] font-medium">
          {t("findings.jump")}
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
  const tr = useI18n();
  const { t } = tr;
  const [expanded, setExpanded] = useState(false);
  const passages = [...claim.conflicting, ...claim.supporting];
  const shown = expanded ? passages : passages.slice(0, 2);
  const basis = basisBadge(tr, claim.basis);
  return (
    <article
      className="space-y-4 rounded-xl border border-line bg-card p-5 shadow-xs"
      data-section="claim-finding"
      data-claim-id={claim.claimId}
      data-stance={claim.stance}
      data-basis={claim.basis ?? undefined}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusBadge label={t(`findings.stance.${claim.stance}`)} tone={STANCE_TONE[claim.stance]} />
        {basis ? <StatusBadge label={basis.label} tone={basis.tone} /> : null}
        <StatusBadge label="Independence not checked" tone="neutral" />
      </div>
      <ClaimQuote claim={claim} articleHost={articleHost} onSelectSpan={onSelectSpan} />
      <p className="max-w-[72ch] text-[14.5px] leading-relaxed text-fg" data-field="interpretation">
        {claim.interpretation}
      </p>
      <ul className="space-y-2.5" aria-label={t("findings.passages")}>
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
          {expanded ? t("findings.fewerPassages") : t("findings.morePassages", { count: passages.length })}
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
  const tr = useI18n();
  const { t } = tr;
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
        <StatusBadge label={t(`findings.stance.${claim.stance}`)} tone={STANCE_TONE[claim.stance]} />
        {claim.request ? <StatusBadge label={t("findings.requestBadge")} tone="warn" /> : null}
      </div>
      <ClaimQuote claim={claim} articleHost={articleHost} onSelectSpan={onSelectSpan} />
      <p className="text-[14px] leading-relaxed text-fg-2" data-field="interpretation">
        {claim.interpretation}
      </p>
      {weighed.length > 0 ? (
        <ul className="space-y-2.5" aria-label={t("findings.weighed")} data-field="weighed-passages">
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
            {tr.plural(open ? "findings.hideRelated" : "findings.showRelated", claim.repeated.length)}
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
  focused,
  access,
  onSelectSpan,
  onContributeRequest,
  onOpenTab,
}: {
  findings: CitizenFindings;
  questions: OpenQuestionsModel;
  questionContext: ReactNode;
  focused: boolean;
  access: ContributionAccess;
  onSelectSpan: (span: EvidenceSpan) => void;
  onContributeRequest: (requestId: string) => void;
  onOpenTab: (tab: InvestigationTabId) => void;
}) {
  const tr = useI18n();
  const { t } = tr;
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
          <h2 id="findings-summary-heading" className="text-[22px] font-semibold leading-tight text-fg">
            {focused ? t("questionFindings.claimComparisons") : t("findings.summary")}
          </h2>
          <p className="max-w-[75ch] text-[15.5px] leading-relaxed text-fg" data-field="findings-headline">
            {findings.headline}
          </p>
        </div>

        {findings.counts.compared > 0 ? (
          <dl className="grid gap-3 sm:grid-cols-3" data-section="findings-counts">
            <div className="rounded-lg border border-line bg-surface/60 p-3">
              <dt className="text-[13px] text-fg-3">{t("findings.conflicting")}</dt>
              <dd className="mt-1 text-[24px] font-semibold tabular-nums text-fg">{counts.conflicting + counts.mixed}</dd>
              <dd className="text-[12.5px] text-fg-3">
                {counts.mixed > 0 ? t("findings.mixedCount", { count: counts.mixed }) : t("findings.countConflicting")}
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-surface/60 p-3">
              <dt className="text-[13px] text-fg-3">{t("findings.supporting")}</dt>
              <dd className="mt-1 text-[24px] font-semibold tabular-nums text-fg">{counts.supporting}</dd>
              <dd className="text-[12.5px] text-fg-3">
                {counts.modelOnly > 0 ? t("findings.modelCount", { count: counts.modelOnly }) : t("findings.countSupporting")}
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-surface/60 p-3">
              <dt className="text-[13px] text-fg-3">{t("findings.unsettled")}</dt>
              <dd className="mt-1 text-[24px] font-semibold tabular-nums text-fg">
                {counts.unresolved + counts.repeatedOnly}
              </dd>
              <dd className="text-[12.5px] text-fg-3">
                {counts.repeatedOnly > 0 ? t("findings.repeatedCount", { count: counts.repeatedOnly }) : t("findings.countUnsettled")}
              </dd>
            </div>
          </dl>
        ) : null}

        <p className="flex items-start gap-2 rounded-lg bg-muted/60 px-3.5 py-2.5 text-[13.5px] leading-relaxed text-fg-2">
          <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-accent-deep" />
          <span>
            {t("findings.notice")}
          </span>
        </p>

        {findings.caveats.length > 0 ? (
          <div className="space-y-1.5" data-section="findings-caveats">
            <p className="text-[13.5px] font-semibold text-fg">{t("findings.limits")}</p>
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
              {t("findings.method")}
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
            {t("findings.empty")}
          </h3>
          <p className="max-w-[72ch] text-[14.5px] leading-relaxed text-fg-2">
            {findings.state === "unavailable"
              ? t("findings.unavailable")
              : t("findings.notCompared")}{" "}
            {!focused && questions.total > 0 ? t("findings.openBelow") : ""}
          </p>
          <button type="button" className="link text-[14px] font-medium" onClick={() => onOpenTab("sources")}>
            {t("findings.readSaved")}
          </button>
        </section>
      ) : null}

      {conflicting.length > 0 ? (
        <FindingGroup
          id="findings-conflicting"
          title={t("findings.conflictingGroup")}
          description={t("findings.conflictingDescription")}
          claims={conflicting}
          articleHost={findings.article.host}
          onSelectSpan={onSelectSpan}
        />
      ) : null}

      {supporting.length > 0 ? (
        <FindingGroup
          id="findings-supporting"
          title={t("findings.supportingGroup")}
          description={t("findings.supportingDescription")}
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
          {t("findings.insufficient")}
        </p>
      ) : null}

      {!focused ? (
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
              {t("findings.unsettledTitle", { count: unsettled.length })}
            </h3>
            <p className="max-w-[72ch] text-[14px] leading-relaxed text-fg-2">
              {t("findings.unsettledDescription")}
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
                ? t("findings.fewerClaims")
                : tr.plural("findings.moreClaims", unsettledOrdered.length - UNSETTLED_PREVIEW)}
            </button>
          ) : null}
        </section>
      ) : null}

    </div>
  );
}
