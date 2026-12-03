"use client";

import { FileSearch, HelpCircle, Quote } from "lucide-react";

import { StatusBadge } from "@/components/ui/status-badge";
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

const KIND_LABELS: Record<OpenQuestion["kind"], string> = {
  claim: "Claim needs a primary source",
  date: "Publication date",
  corroboration: "Independent account",
  document: "Linked page",
  other: "Evidence request",
};

export function contributionAccessNote(access: ContributionAccess): string | null {
  if (access.allowed) return null;
  if (access.reason === "historical") {
    return `You are reading an earlier version. Sources can only be added to the latest version${
      access.latestVersion ? ` (Version ${access.latestVersion})` : ""
    }.`;
  }
  if (access.reason === "version_limit") {
    return "This investigation has reached its version limit, so no more sources can be added.";
  }
  return "This investigation is not open to contributions. You can still read every question and its evidence.";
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
        <StatusBadge label={KIND_LABELS[question.kind]} tone="warn" />
        {question.candidateReceived ? <StatusBadge label="Source received, still open" tone="info" /> : null}
        {isLikelyLegalReferenceFigure ? <StatusBadge label="Legal reference" tone="neutral" /> : null}
        {request.gap === "unknown" ? <StatusBadge label="Status unknown" tone="neutral" /> : null}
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
            aria-label={`Read it in the article (request ${request.id})`}
            onClick={() => onSelectSpan(span)}
          >
            <FileSearch aria-hidden className="size-3.5" />
            Read it in the article
          </button>
        </div>
      ) : null}
      <p className="text-[14px] leading-relaxed text-fg-2">
        <span className="font-medium text-fg">Why it is open:</span> {request.reason}
      </p>
      {question.guidance.whatHelps ? (
        <p className="text-[14px] leading-relaxed text-fg-2" data-field="what-helps">
          <span className="font-medium text-fg">What would help:</span> {question.guidance.whatHelps}
        </p>
      ) : null}
      {question.candidateReceived ? (
        <p className="rounded-lg bg-band/50 px-3 py-2 text-[13.5px] text-fg-2" data-field="candidate-received">
          A source was already received{candidateHosts.length > 0 ? ` (${candidateHosts.join(", ")})` : ""}. It was saved
          and compared, but receiving a source does not answer the question or verify the claim. Another primary source can
          still help.
        </p>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <span className="text-[12.5px] text-fg-3">
          Request <code className="break-all">{request.id}</code>
        </span>
        {canSubmit ? (
          <button
            type="button"
            className="button-primary"
            aria-label={`Submit primary source for ${question.guidance.title} (request ${request.id})`}
            onClick={() => onContributeRequest(request.id)}
          >
            Submit primary source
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
  const note = contributionAccessNote(access);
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
          Open questions you can help answer ({questions.total})
        </h3>
        <p className="max-w-[72ch] text-[14px] leading-relaxed text-fg-2">
          Each question is an evidence request Civiscope could not settle from the pages it saved. The most useful answer
          is a primary source: the official report, dataset, ruling or original statement. A submitted source is saved and
          compared in a new version. It does not settle a question by itself.
        </p>
        {note ? (
          <p className="text-[13.5px] font-medium text-fg" data-field="contribution-access">
            {note}
          </p>
        ) : null}
      </div>

      {!questions.available ? (
        <p className="text-[14px] text-fg-2">Evidence requests are not available for this version.</p>
      ) : questions.total === 0 ? (
        <p className="text-[14px] text-fg-2">No open evidence requests were generated for this version.</p>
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
            {documents.length} linked {documents.length === 1 ? "page" : "pages"} could not be saved or read
          </p>
          <p className="text-[13.5px] leading-relaxed text-fg-2">
            The saved pages link to {documents.length === 1 ? "a page" : "pages"}
            {questions.documents.hosts.length > 0 ? ` on ${questions.documents.hosts.join(", ")}` : ""} that Civiscope could
            not keep. A readable public copy lets the next version compare the article with what those pages say.
          </p>
          <button type="button" className="link text-[14px] font-medium" onClick={() => onOpenTab("evidence")}>
            See each linked-page request in Help investigate
          </button>
        </div>
      ) : null}
    </section>
  );
}
