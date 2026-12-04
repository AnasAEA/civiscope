"use client";

import { FileSearch, HelpCircle, Quote } from "lucide-react";

import { StatusBadge } from "@/components/ui/status-badge";
import { backendText } from "@/lib/i18n/backend";
import { useI18n } from "@/lib/i18n/react";
import type { Translator } from "@/lib/i18n/translator";
import type { EvidenceSpan } from "@/lib/receipt-types";
import type { OpenQuestion, OpenQuestions as OpenQuestionsModel } from "../../lib/investigation-view-model";
import type { InvestigationTabId } from "./dossier-workspace";

/**
 * Whether this reader may submit sources from the version on screen. The live gateway accepts a
 * contribution only against the latest version and only for a request whose gap is open.
 */
export type ContributionAccess = {
  allowed: boolean;
  reason: "closed" | "historical" | "version_limit" | null;
  latestVersion: number | null;
};

export function contributionAccessNote(access: ContributionAccess, tr: Translator): string | null {
  if (access.allowed) return null;
  if (access.reason === "historical") {
    return access.latestVersion
      ? tr.t("questions.access.historicalVersion", { version: access.latestVersion })
      : tr.t("questions.access.historical");
  }
  return tr.t(access.reason === "version_limit" ? "questions.access.versionLimit" : "questions.access.closed");
}

function claimSpanOf(question: OpenQuestion): EvidenceSpan | null {
  const source = question.item.request.sources.find((item) => item.role === "claim_passage" && item.quote && item.span);
  if (!source?.span || !source.quote) return null;
  return { artifact_version_id: source.versionId, start: source.span.start, end: source.span.end, quote: source.quote };
}

function QuestionCard({
  question,
  access,
  onSelectSpan,
  onContributeRequest,
}: {
  question: OpenQuestion;
  access: ContributionAccess;
  onSelectSpan: (span: EvidenceSpan) => void;
  onContributeRequest: (requestId: string) => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  const { request, isLikelyLegalReferenceFigure } = question.item;
  const span = claimSpanOf(question);
  const candidateHosts = [
    ...new Set(
      (request.candidate?.sources ?? []).map((source) => {
        const label = source.label;
        const match = label.match(/\(([^()]+)\)$/);
        return match ? match[1] : label;
      })
    ),
  ];
  const canSubmit = access.allowed && question.acceptsSources;
  return (
    <article
      id={`question-${request.id}`}
      className="scroll-mt-24 space-y-3 rounded-xl border border-line bg-card p-4 shadow-xs sm:p-5"
      data-section="open-question"
      data-request-id={request.id}
      data-question-kind={question.kind}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusBadge label={t(`questions.kind.${question.kind}`)} tone="warn" />
        {question.candidateReceived ? <StatusBadge label={t("questions.receivedBadge")} tone="info" /> : null}
        {isLikelyLegalReferenceFigure ? <StatusBadge label={t("dossier.legalReference")} tone="neutral" /> : null}
        {request.gap === "unknown" ? <StatusBadge label={t("questions.unknown")} tone="neutral" /> : null}
      </div>
      <h4 className="text-[17px] font-semibold leading-snug text-fg">{question.question}</h4>
      {span ? (
        <div className="space-y-1.5">
          <p className="flex items-start gap-2 font-serif text-[15.5px] leading-relaxed text-fg">
            <Quote aria-hidden className="mt-1 size-4 shrink-0 text-accent-deep" />
            <span>“{span.quote}”</span>
          </p>
          <button
            type="button"
            className="link inline-flex items-center gap-1 text-[13.5px] font-medium"
            aria-label={t("questions.readArticle", { id: request.id })}
            onClick={() => onSelectSpan(span)}
          >
            <FileSearch aria-hidden className="size-3.5" />
            {t("findings.readArticle")}
          </button>
        </div>
      ) : null}
      <p className="text-[14px] leading-relaxed text-fg-2">
        <span className="font-medium text-fg">{t("questions.why")}</span> {backendText(tr, request.reason)}
      </p>
      {question.guidance.whatHelps ? (
        <p className="text-[14px] leading-relaxed text-fg-2" data-field="what-helps">
          <span className="font-medium text-fg">{t("questions.whatHelps")}</span> {backendText(tr, question.guidance.whatHelps)}
        </p>
      ) : null}
      {question.candidateReceived ? (
        <p className="rounded-lg bg-band/50 px-3 py-2 text-[13.5px] text-fg-2" data-field="candidate-received">
          {t("questions.received", { hosts: candidateHosts.length ? ` (${tr.list(candidateHosts)})` : "" })}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <span className="text-[12.5px] text-fg-3">
          {t("questions.request")} <code className="break-all">{request.id}</code>
        </span>
        {canSubmit ? (
          <button
            type="button"
            className="button-primary"
            aria-label={t("questions.submit", { title: backendText(tr, question.guidance.title), id: request.id })}
            onClick={() => onContributeRequest(request.id)}
          >
            {t("dossier.submitPrimary")}
          </button>
        ) : null}
      </div>
    </article>
  );
}

export function OpenQuestions({
  questions,
  access,
  onSelectSpan,
  onContributeRequest,
  onOpenTab,
}: {
  questions: OpenQuestionsModel;
  access: ContributionAccess;
  onSelectSpan: (span: EvidenceSpan) => void;
  onContributeRequest: (requestId: string) => void;
  onOpenTab: (tab: InvestigationTabId) => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  const note = contributionAccessNote(access, tr);
  const documents = questions.documents.items;
  return (
    <section
      id="open-questions"
      className="space-y-4 rounded-2xl border-2 border-amber-500/40 bg-amber-50/40 p-4 sm:p-6"
      aria-labelledby="open-questions-heading"
      data-section="open-questions"
    >
      <div className="space-y-1.5">
        <h3 id="open-questions-heading" className="flex items-center gap-2 text-[20px] font-semibold text-fg">
          <HelpCircle aria-hidden className="size-5 text-amber-700" />
          {t("questions.title", { count: questions.total })}
        </h3>
        <p className="max-w-[72ch] text-[14px] leading-relaxed text-fg-2">
          {t("questions.intro")}
        </p>
        {note ? (
          <p className="text-[13.5px] font-medium text-fg" data-field="contribution-access">
            {note}
          </p>
        ) : null}
      </div>

      {!questions.available ? (
        <p className="text-[14px] text-fg-2">{t("questions.unavailable")}</p>
      ) : questions.total === 0 ? (
        <p className="text-[14px] text-fg-2">{t("questions.empty")}</p>
      ) : null}

      {[...questions.claim, ...questions.other].length > 0 ? (
        <div className="space-y-3">
          {[...questions.claim, ...questions.other].map((question) => (
            <QuestionCard
              key={question.item.request.id}
              question={question}
              access={access}
              onSelectSpan={onSelectSpan}
              onContributeRequest={onContributeRequest}
            />
          ))}
        </div>
      ) : null}

      {documents.length > 0 ? (
        <div className="space-y-2 rounded-xl border border-line bg-card p-4" data-section="open-questions-documents">
          <p className="text-[15px] font-semibold text-fg">
            {tr.plural("questions.documents", documents.length)}
          </p>
          <p className="text-[13.5px] leading-relaxed text-fg-2">
            {tr.plural("questions.documentNote", documents.length, {
              hosts: questions.documents.hosts.length > 0 ? t("questions.hosts", { hosts: questions.documents.hosts.join(", ") }) : "",
            })}
          </p>
          <button type="button" className="link text-[14px] font-medium" onClick={() => onOpenTab("evidence")}>
            {t("questions.seeEach")}
          </button>
        </div>
      ) : null}
    </section>
  );
}
