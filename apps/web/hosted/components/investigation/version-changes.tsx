"use client";

import { ChevronDown, GitCompareArrows } from "lucide-react";

import { StatusBadge } from "@/components/ui/status-badge";
import {
  REQUEST_CHANGE_LABELS,
  SOURCE_ROLE_LABELS,
  STANCE_CHANGE_LABELS,
  type RequestChange,
  type VersionChanges,
} from "../../lib/citizen-findings";

function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

const COUNTED_CHANGES: RequestChange[] = ["opened", "resolved", "reopened", "withdrawn", "evidence_changed", "state_changed"];

function originNote(items: ReadonlyArray<{ origin: "rule" | "model" | null }>): string {
  if (items.length === 0) return "";
  if (items.every((item) => item.origin === "model")) return ", found by a language model";
  if (items.some((item) => item.origin === "model")) return ", some found by a language model";
  return ", matched by exact rules";
}

function ClaimChangeList({ changes }: { changes: VersionChanges["claimChanges"] }) {
  return (
    <ul className="mt-1 list-none space-y-1 pl-0">
      {changes.map((change) => (
        <li key={change.claimId} className="text-[13.5px]" data-claim-id={change.claimId}>
          “{change.claimText}”: {STANCE_CHANGE_LABELS[change.before]} → <strong>{STANCE_CHANGE_LABELS[change.after]}</strong>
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
  if (changes.version <= 1 || changes.previousVersion === null) return null;
  const { requests } = changes;
  const counted = COUNTED_CHANGES.filter((change) => (requests.counts[change] ?? 0) > 0);
  // Closed by default so the findings stay near the top on a phone; the summary line keeps the gist.
  const gist = [
    changes.addedSources.length > 0 ? plural(changes.addedSources.length, "new saved page") : "",
    changes.claimChanges.length > 0 ? `${plural(changes.claimChanges.length, "claim")} changed` : "",
    requests.receivedStillOpen.length > 0
      ? `${plural(requests.receivedStillOpen.length, "request")} received a source, still open`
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
        <h2 className="text-[15px] font-semibold text-fg">What changed in Version {changes.version}</h2>
        {gist.length > 0 ? <span className="text-[13px] text-fg-3">{gist.join(" · ")}</span> : null}
        <ChevronDown aria-hidden className="ml-auto size-4 shrink-0 text-fg-3 transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-3 px-4 pb-4">
        <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-relaxed text-fg-2">
          {changes.trigger === "contribution" && changes.submitted ? (
            <li data-field="trigger">
              A source was submitted ({changes.submitted.host})
              {changes.targetRequest ? (
                <>
                  {" "}
                  for request <code className="break-all">{changes.targetRequest.id}</code>
                  {changes.targetRequest.title ? ` (“${changes.targetRequest.title}”)` : ""}
                </>
              ) : null}
              .{" "}
              {changes.submitted.source
                ? "It was saved in this version."
                : "No saved copy of it is in this version."}
            </li>
          ) : (
            <li data-field="trigger">Civiscope published an updated analysis.</li>
          )}
          {changes.addedSources.length > 0 ? (
            <li data-field="added-sources">
              New saved {changes.addedSources.length === 1 ? "page" : "pages"}:{" "}
              {changes.addedSources.map((source) => `${source.host} (${SOURCE_ROLE_LABELS[source.role].toLowerCase()})`).join(", ")}.
            </li>
          ) : null}
          {changes.removedSourceCount > 0 ? (
            <li>{plural(changes.removedSourceCount, "saved page")} from Version {changes.previousVersion} is no longer included.</li>
          ) : null}
          {changes.claimChanges.length > 0 ? (
            <li data-field="claim-changes">
              {plural(changes.claimChanges.length, "claim")} changed:
              <ClaimChangeList changes={changes.claimChanges} />
            </li>
          ) : null}
          {requests.receivedStillOpen.length > 0 ? (
            <li data-field="received-still-open">
              {plural(requests.receivedStillOpen.length, "evidence request")} received a source and{" "}
              {requests.receivedStillOpen.length === 1 ? "remains" : "remain"} open. Receiving a source does not verify a
              claim.
            </li>
          ) : null}
          {requests.comparable === true && counted.length > 0 ? (
            <li data-field="request-changes">
              Open questions: {counted.map((change) => `${requests.counts[change]} ${REQUEST_CHANGE_LABELS[change].toLowerCase()}`).join(", ")}.
            </li>
          ) : null}
          {requests.comparable === false ? (
            <li data-field="requests-not-comparable">
              The open questions could not be matched one by one with Version {changes.previousVersion}
              {requests.notComparableDetail ? `: ${requests.notComparableDetail}` : "."}
            </li>
          ) : null}
          {changes.noSubstantiveChange ? <li>No claim finding or open question changed.</li> : null}
        </ul>
        {!changes.previousCompared ? (
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="button-secondary" disabled={previousLoad === "loading"} onClick={onLoadPrevious}>
              {previousLoad === "loading"
                ? `Loading Version ${changes.previousVersion}…`
                : `Compare claims with Version ${changes.previousVersion}`}
            </button>
            {previousLoad === "error" ? (
              <span role="alert" className="text-[13.5px] text-fg">
                Version {changes.previousVersion} could not be loaded for comparison. Try again later.
              </span>
            ) : (
              <span className="text-[12.5px] text-fg-3">Loads the earlier version once to list claims whose findings changed.</span>
            )}
          </div>
        ) : null}
      </div>
    </details>
  );
}

/** Feedback for the citizen whose source was just incorporated. */
export function ContributionFeedback({ changes }: { changes: VersionChanges }) {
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
          What your source changed
        </h2>
        <StatusBadge label={`Version ${changes.version}`} tone="info" />
      </div>
      <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-relaxed text-fg-2">
        <li data-field="contribution-saved">
          {outcome.source
            ? `Your source (${outcome.host}) was saved as part of Version ${changes.version}.`
            : `Version ${changes.version} has no saved copy of your source (${outcome.host}). It may have been refused by the site or the collection policy.`}
        </li>
        {outcome.source ? (
          <li data-field="contribution-findings">
            {outcome.supports.length + outcome.contradicts.length + outcome.unsettled.length === 0
              ? `The comparison read ${plural(outcome.readWithoutFinding, "passage")} from it but did not cite it as supporting or contradicting any claim.`
              : [
                  outcome.supports.length > 0
                    ? `It is cited as a supporting passage for ${plural(outcome.supports.length, "claim")}${originNote(outcome.supports)}.`
                    : "",
                  outcome.contradicts.length > 0
                    ? `It is cited as a conflicting passage for ${plural(outcome.contradicts.length, "claim")}${originNote(outcome.contradicts)}.`
                    : "",
                  outcome.unsettled.length > 0
                    ? `It is quoted for ${plural(outcome.unsettled.length, "claim")} the comparison left unsettled because the saved passages disagree.`
                    : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
          </li>
        ) : null}
        {changes.previousCompared ? (
          <li data-field="contribution-claim-changes">
            {changes.claimChanges.length === 0 ? (
              `No claim's finding changed compared with Version ${changes.previousVersion}.`
            ) : (
              <>
                {plural(changes.claimChanges.length, "claim")} changed compared with Version {changes.previousVersion}:
                <ClaimChangeList changes={changes.claimChanges} />
              </>
            )}
          </li>
        ) : null}
        {target ? (
          <li data-field="contribution-request">
            Request <code className="break-all">{target.id}</code> is{" "}
            {target.gap === "open" ? "still open" : target.gap === "resolved" ? "now closed" : "not listed in this version"}.
            {" "}Receiving a source does not verify the claim: the Findings tab shows what the saved pages say about it.
          </li>
        ) : null}
        <li>Earlier versions stay readable from the version history.</li>
      </ul>
    </section>
  );
}
