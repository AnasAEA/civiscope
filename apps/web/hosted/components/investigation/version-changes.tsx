"use client";

import { ChevronDown, GitCompareArrows } from "lucide-react";

import { StatusBadge } from "@/components/ui/status-badge";
import { backendText } from "@/lib/i18n/backend";
import { useI18n } from "@/lib/i18n/react";
import type { Translator } from "@/lib/i18n/translator";
import {
  type ClaimStance,
  type RequestChange,
  type VersionChanges,
} from "../../lib/citizen-findings";

const COUNTED_CHANGES = ["opened", "resolved", "reopened", "withdrawn", "evidence_changed", "state_changed"] as const satisfies readonly RequestChange[];

function originNote(tr: Translator, items: ReadonlyArray<{ origin: "rule" | "model" | null }>): string {
  if (items.length === 0) return "";
  if (items.every((item) => item.origin === "model")) return tr.t("versionChanges.allModel");
  if (items.some((item) => item.origin === "model")) return tr.t("versionChanges.someModel");
  return tr.t("versionChanges.rules");
}

function stanceLabel(tr: Translator, stance: ClaimStance | "not_compared"): string {
  return tr.t(stance === "not_compared" ? "versionChanges.notCompared" : `findings.stance.${stance}`);
}

function ClaimChangeList({ changes }: { changes: VersionChanges["claimChanges"] }) {
  const tr = useI18n();
  return (
    <ul className="mt-1 list-none space-y-1 pl-0">
      {changes.map((change) => (
        <li key={change.claimId} className="text-[13.5px]" data-claim-id={change.claimId}>
          “{change.claimText}”: {stanceLabel(tr, change.before)} → <strong>{stanceLabel(tr, change.after)}</strong>
        </li>
      ))}
    </ul>
  );
}

/** What the version on screen changed compared with the one before it. */
export function VersionChangesPanel({
  changes,
  previousLoad,
  onLoadPrevious,
}: {
  changes: VersionChanges;
  previousLoad: "idle" | "loading" | "error";
  onLoadPrevious: () => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  if (changes.version <= 1 || changes.previousVersion === null) return null;
  const { requests } = changes;
  const counted = COUNTED_CHANGES.filter((change) => (requests.counts[change] ?? 0) > 0);
  // Closed by default so the findings stay near the top on a phone; the summary line keeps the gist.
  const gist = [
    changes.addedSources.length > 0 ? tr.plural("versionChanges.savedPages", changes.addedSources.length) : "",
    changes.claimChanges.length > 0 ? tr.plural("versionChanges.claimsChanged", changes.claimChanges.length) : "",
    requests.receivedStillOpen.length > 0
      ? tr.plural("versionChanges.stillOpen", requests.receivedStillOpen.length)
      : "",
  ].filter(Boolean);
  return (
    <details
      className="group rounded-xl border border-line bg-card"
      data-section="version-changes"
      data-previous-compared={changes.previousCompared ? "true" : "false"}
    >
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-2 gap-y-1 rounded-xl p-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-strong [&::-webkit-details-marker]:hidden">
        <GitCompareArrows aria-hidden className="size-4 shrink-0 text-accent-deep" />
        <h2 className="text-[15px] font-semibold text-fg">{t("versionChanges.title", { version: changes.version })}</h2>
        {gist.length > 0 ? <span className="text-[13px] text-fg-3">{gist.join(" · ")}</span> : null}
        <ChevronDown aria-hidden className="ml-auto size-4 shrink-0 text-fg-3 transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-3 px-4 pb-4">
        <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-relaxed text-fg-2">
          {changes.trigger === "contribution" && changes.submitted ? (
            <li data-field="trigger">
              {t("versionChanges.submitted", { host: changes.submitted.host })}
              {changes.targetRequest ? (
                <>
                  {" "}
                  {t("versionChanges.forRequest")} <code className="break-all">{changes.targetRequest.id}</code>
                  {changes.targetRequest.title ? ` (“${changes.targetRequest.title}”)` : ""}
                </>
              ) : null}
              .{" "}
              {changes.submitted.source
                ? t("versionChanges.saved")
                : t("versionChanges.notSaved")}
            </li>
          ) : (
            <li data-field="trigger">{t("versionChanges.analysis")}</li>
          )}
          {changes.addedSources.length > 0 ? (
            <li data-field="added-sources">
              {tr.plural("versionChanges.newSaved", changes.addedSources.length)}{" "}
              {changes.addedSources.map((source) => `${source.host} (${t(`findings.role.${source.role}`).toLowerCase()})`).join(", ")}.
            </li>
          ) : null}
          {changes.removedSourceCount > 0 ? (
            <li>{tr.plural("versionChanges.removed", changes.removedSourceCount, { version: changes.previousVersion })}</li>
          ) : null}
          {changes.claimChanges.length > 0 ? (
            <li data-field="claim-changes">
              {tr.plural("versionChanges.claimsChanged", changes.claimChanges.length)}:
              <ClaimChangeList changes={changes.claimChanges} />
            </li>
          ) : null}
          {requests.receivedStillOpen.length > 0 ? (
            <li data-field="received-still-open">
              {tr.plural("versionChanges.receivedFull", requests.receivedStillOpen.length)}
            </li>
          ) : null}
          {requests.comparable === true && counted.length > 0 ? (
            <li data-field="request-changes">
              {t("versionChanges.otherRequests", { changes: counted.map((change) => `${requests.counts[change]} ${t(`versionChanges.request.${change}`)}`).join(", ") })}
            </li>
          ) : null}
          {requests.comparable === false ? (
            <li data-field="requests-not-comparable">
              {t("versionChanges.requestsNotComparable", { version: changes.previousVersion })}
              {requests.notComparableDetail ? `: ${backendText(tr, requests.notComparableDetail)}` : "."}
            </li>
          ) : null}
          {changes.noSubstantiveChange ? <li>{t("versionChanges.noChange")}</li> : null}
        </ul>
        {!changes.previousCompared ? (
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="button-secondary" disabled={previousLoad === "loading"} onClick={onLoadPrevious}>
              {previousLoad === "loading"
                ? t("timeline.loading", { version: changes.previousVersion })
                : t("versionChanges.compare", { version: changes.previousVersion })}
            </button>
            {previousLoad === "error" ? (
              <span role="alert" className="text-[13.5px] text-fg">
                {t("versionChanges.couldNotLoad", { version: changes.previousVersion })}
              </span>
            ) : (
              <span className="text-[12.5px] text-fg-3">{t("versionChanges.compareHint")}</span>
            )}
          </div>
        ) : null}
      </div>
    </details>
  );
}

/** Feedback for the citizen whose source was just incorporated. */
export function ContributionFeedback({ changes }: { changes: VersionChanges }) {
  const tr = useI18n();
  const { t } = tr;
  const outcome = changes.submitted;
  if (!outcome) return null;
  const target = changes.targetRequest;
  return (
    <section
      className="hosted-panel citizen-card space-y-3"
      aria-labelledby="contribution-feedback-heading"
      data-section="contribution-feedback"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="contribution-feedback-heading" className="text-[17px] font-semibold text-fg">
          {t("versionChanges.contributionTitle")}
        </h2>
        <StatusBadge label={t("live.version", { version: changes.version })} tone="info" />
      </div>
      <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-relaxed text-fg-2">
        <li data-field="contribution-saved">
          {outcome.source
            ? t("versionChanges.contributionSaved", { host: outcome.host, version: changes.version })
            : t("versionChanges.contributionNotSaved", { host: outcome.host, version: changes.version })}
        </li>
        {outcome.source ? (
          <li data-field="contribution-findings">
            {outcome.supports.length + outcome.contradicts.length + outcome.unsettled.length === 0
              ? t("versionChanges.contributionRead", { passages: tr.plural("findings.passage", outcome.readWithoutFinding) })
              : [
                  outcome.supports.length > 0
                    ? t("versionChanges.contributionSupports", { claims: tr.plural("findings.claim", outcome.supports.length), origin: originNote(tr, outcome.supports) })
                    : "",
                  outcome.contradicts.length > 0
                    ? t("versionChanges.contributionConflicts", { claims: tr.plural("findings.claim", outcome.contradicts.length), origin: originNote(tr, outcome.contradicts) })
                    : "",
                  outcome.unsettled.length > 0
                    ? t("versionChanges.contributionUnsettled", { claims: tr.plural("findings.claim", outcome.unsettled.length) })
                    : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
          </li>
        ) : null}
        {changes.previousCompared ? (
          <li data-field="contribution-claim-changes">
            {changes.claimChanges.length === 0 ? (
              t("versionChanges.contributionNoChange", { version: changes.previousVersion ?? 1 })
            ) : (
              <>
                {t("versionChanges.contributionCompared", { claims: tr.plural("findings.claim", changes.claimChanges.length), version: changes.previousVersion ?? 1 })}
                <ClaimChangeList changes={changes.claimChanges} />
              </>
            )}
          </li>
        ) : null}
        {target ? (
          <li data-field="contribution-request">
            {t("questions.request")} <code className="break-all">{target.id}</code>{" "}
            {t("versionChanges.requestStatus", { status: t(target.gap === "open" ? "versionChanges.requestOpen" : target.gap === "resolved" ? "versionChanges.requestResolved" : "versionChanges.requestOther") })}
            {" "}{t("versionChanges.receipt")}
          </li>
        ) : null}
        <li>{t("versionChanges.earlier")}</li>
      </ul>
    </section>
  );
}
