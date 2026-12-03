import { ExternalLink, FileSearch } from "lucide-react";

import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import type { EvidenceRequestView } from "@/lib/evidence-requests";
import type { ParsedLiveBundle, QuestionFindingsStatus } from "@/lib/live-bundle";
import type { EvidenceSpan } from "@/lib/receipt-types";
import type { CitizenLocale } from "../../lib/citizen-api";
import type { ContributionAccess } from "./open-questions";

export const QUESTION_FINDINGS_COPY = {
  en: {
    tab: "Findings",
    question: "Citizen’s question",
    results: "Findings for this question",
    claimComparisons: "Claim comparisons",
    states: {
      sufficient: "Direct evidence",
      partial: "Partial evidence",
      conflicting: "Conflicting evidence",
      insufficient: "Insufficient evidence",
    },
    messages: {
      direct_passages: "The saved evidence includes a passage that directly addresses the question.",
      scope_incomplete: "The saved passages address part of the question. Some details are still unresolved.",
      incompatible_passages: "The saved passages give conflicting accounts of the same point. The evidence leaves the question open.",
      no_direct_passage: "The saved evidence does not contain a passage that answers the question.",
      retrieval_unavailable: "The search for passages could not run for this version. The question remains open.",
    },
    unavailable: "The question-focused findings for this version could not be read.",
    answer: "Direct passage",
    context: "Context",
    savedCopy: "Read the saved passage",
    source: "Open the source",
    contribute: "What would help answer this question",
    submit: "Submit a primary source",
    historical: "Sources can be added from the latest version.",
    versionLimit: "This investigation has reached its version limit.",
    closed: "Contributions are closed for this investigation.",
    diagnostics: "Collection diagnostics",
  },
  fr: {
    tab: "Résultats",
    question: "Question soumise",
    results: "Résultats pour cette question",
    claimComparisons: "Comparaison des affirmations",
    states: {
      sufficient: "Éléments directs",
      partial: "Éléments partiels",
      conflicting: "Éléments contradictoires",
      insufficient: "Éléments insuffisants",
    },
    messages: {
      direct_passages: "Les sources conservées contiennent un passage qui répond directement à la question.",
      scope_incomplete: "Les passages conservés répondent à une partie de la question. Certains points restent à éclaircir.",
      incompatible_passages: "Les passages conservés se contredisent sur le même point. La question reste ouverte.",
      no_direct_passage: "Les sources conservées ne contiennent aucun passage qui réponde à la question.",
      retrieval_unavailable: "La recherche de passages n’a pas pu être effectuée pour cette version. La question reste ouverte.",
    },
    unavailable: "Les résultats pour cette question n’ont pas pu être lus dans cette version.",
    answer: "Passage direct",
    context: "Contexte",
    savedCopy: "Lire le passage conservé",
    source: "Ouvrir la source",
    contribute: "Ce qui aiderait à répondre à cette question",
    submit: "Proposer une source primaire",
    historical: "Vous pouvez proposer une source depuis la version la plus récente.",
    versionLimit: "Cette enquête a atteint sa limite de versions.",
    closed: "Les contributions à cette enquête sont closes.",
    diagnostics: "Diagnostic de la collecte",
  },
} as const;

const STATUS_TONE: Record<QuestionFindingsStatus, BadgeTone> = {
  sufficient: "info",
  partial: "warn",
  conflicting: "danger",
  insufficient: "neutral",
};

function publicSourceUrl(value: string): URL | null {
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password ? url : null;
  } catch {
    return null;
  }
}

export function QuestionFindingsView({
  question,
  bundle,
  requests,
  locale,
  access,
  onSelectSpan,
  onContributeRequest,
  onOpenDiagnostics,
}: {
  question: string | null;
  bundle: ParsedLiveBundle;
  requests: EvidenceRequestView[];
  locale: CitizenLocale;
  access: ContributionAccess;
  onSelectSpan: (span: EvidenceSpan) => void;
  onContributeRequest: (requestId: string) => void;
  onOpenDiagnostics: () => void;
}) {
  const { questionFindings: findings } = bundle;
  if (!question?.trim() && findings === undefined) return null;

  const copy = QUESTION_FINDINGS_COPY[locale];
  const diagnostics = findings !== undefined && bundle.acquisitions.some((item) => item.fetchStatus !== "fetched");
  const accessNote = access.reason === "historical"
    ? copy.historical
    : access.reason === "version_limit" ? copy.versionLimit : copy.closed;

  return (
    <section lang={locale} className="space-y-5 rounded-2xl border border-line bg-card p-5 shadow-xs sm:p-6" data-section="question-findings">
      {question?.trim() ? (
        <div className="space-y-1">
          <h2 className="text-[15px] font-semibold text-fg-2">{copy.question}</h2>
          <p lang="" dir="auto" className="whitespace-pre-wrap break-words text-[24px] font-semibold leading-tight text-fg" data-field="citizen-question">
            {question}
          </p>
        </div>
      ) : null}

      {findings ? (
        <div className="space-y-3" data-question-status={findings.status}>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[18px] font-semibold text-fg">{copy.results}</h3>
            <StatusBadge label={copy.states[findings.status]} tone={STATUS_TONE[findings.status]} />
          </div>
          <p className="text-[14px] leading-relaxed text-fg-2">{copy.messages[findings.reason]}</p>
          {findings.passages.length > 0 ? (
            <ul className="space-y-2">
              {findings.passages.map(({ span, role }) => {
                const artifact = bundle.artifactsById[span.artifact_version_id];
                const source = publicSourceUrl(artifact.source_url);
                return (
                  <li key={`${span.artifact_version_id}:${span.start}:${span.end}`} className="space-y-2 rounded-lg border border-line bg-surface/60 p-3.5">
                    <p className="text-[13px] font-semibold text-fg-2">{copy[role]}</p>
                    <blockquote lang={artifact.language ?? ""} dir="auto" className="whitespace-pre-wrap break-words border-l-2 border-accent-strong pl-3 font-serif text-[16px] leading-relaxed text-fg">
                      {span.quote}
                    </blockquote>
                    <div className="flex flex-wrap gap-x-4 gap-y-2 text-[13.5px] font-medium">
                      <button type="button" className="link inline-flex items-center gap-1" onClick={() => onSelectSpan(span)}>
                        <FileSearch aria-hidden className="size-3.5" /> {copy.savedCopy}
                      </button>
                      {source ? (
                        <a className="link inline-flex items-center gap-1 break-all" href={source.href} target="_blank" rel="noreferrer">
                          <ExternalLink aria-hidden className="size-3.5 shrink-0" /> {copy.source} ({source.hostname})
                        </a>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : null}
        </div>
      ) : findings === null ? (
        <p className="text-[14px] text-fg-2">{copy.unavailable}</p>
      ) : null}

      {requests.length > 0 ? (
        <div className="space-y-2 border-t border-line pt-4" data-section="question-contributions">
          <h3 className="text-[17px] font-semibold text-fg">{copy.contribute}</h3>
          {!access.allowed ? <p className="text-[14px] text-fg-2">{accessNote}</p> : null}
          <ul className="space-y-3">
            {requests.map((request) => (
              <li key={request.id} id={`question-${request.id}`} className="scroll-mt-24 space-y-1.5" data-request-id={request.id}>
                <h4 lang="" className="font-medium text-fg">{request.title}</h4>
                <p lang="" className="text-[14px] leading-relaxed text-fg-2">{request.action}</p>
                {access.allowed ? (
                  <button type="button" className="link text-[14px] font-medium" onClick={() => onContributeRequest(request.id)}>
                    {copy.submit}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {diagnostics ? (
        <button type="button" className="link text-[13.5px] font-medium" onClick={onOpenDiagnostics}>
          {copy.diagnostics}
        </button>
      ) : null}
    </section>
  );
}
