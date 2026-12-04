import { ExternalLink, FileSearch } from "lucide-react";

import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import type { EvidenceRequestView } from "@/lib/evidence-requests";
import type { ParsedLiveBundle, QuestionFindingsStatus } from "@/lib/live-bundle";
import type { EvidenceSpan } from "@/lib/receipt-types";
import { backendText } from "@/lib/i18n/backend";
import { useI18n } from "@/lib/i18n/react";
import type { ContributionAccess } from "./open-questions";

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
  access,
  onSelectSpan,
  onContributeRequest,
  onOpenDiagnostics,
}: {
  question: string | null;
  bundle: ParsedLiveBundle;
  requests: EvidenceRequestView[];
  access: ContributionAccess;
  onSelectSpan: (span: EvidenceSpan) => void;
  onContributeRequest: (requestId: string) => void;
  onOpenDiagnostics: () => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  const { questionFindings: findings } = bundle;
  if (!question?.trim() && findings === undefined) return null;

  const diagnostics = findings !== undefined && bundle.acquisitions.some((item) => item.fetchStatus !== "fetched");
  const accessNote = access.reason === "historical"
    ? t("questionFindings.historical")
    : access.reason === "version_limit" ? t("questionFindings.versionLimit") : t("questionFindings.closed");

  return (
    <section className="space-y-5 rounded-2xl border border-line bg-card p-5 shadow-xs sm:p-6" data-section="question-findings">
      {question?.trim() ? (
        <div className="space-y-1">
          <h2 className="text-[15px] font-semibold text-fg-2">{t("questionFindings.question")}</h2>
          <p lang="" dir="auto" className="whitespace-pre-wrap break-words text-[24px] font-semibold leading-tight text-fg" data-field="citizen-question">
            {question}
          </p>
        </div>
      ) : null}

      {findings ? (
        <div className="space-y-3" data-question-status={findings.status}>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[18px] font-semibold text-fg">{t("questionFindings.results")}</h3>
            <StatusBadge label={t(`questionFindings.states.${findings.status}`)} tone={STATUS_TONE[findings.status]} />
          </div>
          <p className="text-[14px] leading-relaxed text-fg-2">{t(`questionFindings.messages.${findings.reason}`)}</p>
          {findings.passages.length > 0 ? (
            <ul className="space-y-2">
              {findings.passages.map(({ span, role }) => {
                const artifact = bundle.artifactsById[span.artifact_version_id];
                const source = publicSourceUrl(artifact.source_url);
                return (
                  <li key={`${span.artifact_version_id}:${span.start}:${span.end}`} className="space-y-2 rounded-lg border border-line bg-surface/60 p-3.5">
                    <p className="text-[13px] font-semibold text-fg-2">{t(`questionFindings.${role}`)}</p>
                    {artifact.title ? (
                      <p lang={artifact.language ?? ""} dir="auto" className="break-words text-[13.5px] font-medium text-fg">{artifact.title}</p>
                    ) : null}
                    <blockquote lang={artifact.language ?? ""} dir="auto" className="whitespace-pre-wrap break-words border-l-2 border-accent-strong pl-3 font-serif text-[16px] leading-relaxed text-fg">
                      {span.quote}
                    </blockquote>
                    <div className="flex flex-wrap gap-x-4 gap-y-2 text-[13.5px] font-medium">
                      <button type="button" className="link inline-flex items-center gap-1" onClick={() => onSelectSpan(span)}>
                        <FileSearch aria-hidden className="size-3.5" /> {t("questionFindings.savedCopy")}
                      </button>
                      {source ? (
                        <a className="link inline-flex items-center gap-1 break-all" href={source.href} target="_blank" rel="noreferrer">
                          <ExternalLink aria-hidden className="size-3.5 shrink-0" /> {t("questionFindings.source")} ({source.hostname})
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
        <p className="text-[14px] text-fg-2">{t("questionFindings.unavailable")}</p>
      ) : null}

      {requests.length > 0 ? (
        <div className="space-y-2 border-t border-line pt-4" data-section="question-contributions">
          <h3 className="text-[17px] font-semibold text-fg">{t("questionFindings.contribute")}</h3>
          {!access.allowed ? <p className="text-[14px] text-fg-2">{accessNote}</p> : null}
          <ul className="space-y-3">
            {requests.map((request) => (
              <li key={request.id} id={`question-${request.id}`} className="scroll-mt-24 space-y-1.5" data-request-id={request.id}>
                <h4 className="font-medium text-fg">{backendText(tr, request.title)}</h4>
                <p className="text-[14px] leading-relaxed text-fg-2">{backendText(tr, request.action)}</p>
                {access.allowed ? (
                  <button type="button" className="link text-[14px] font-medium" onClick={() => onContributeRequest(request.id)}>
                    {t("questionFindings.submit")}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {diagnostics ? (
        <button type="button" className="link text-[13.5px] font-medium" onClick={onOpenDiagnostics}>
          {t("questionFindings.diagnostics")}
        </button>
      ) : null}
    </section>
  );
}
