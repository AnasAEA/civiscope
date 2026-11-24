import Link from "next/link";

import { StatusBadge } from "@/components/ui";
import type { DemoVersion } from "@/lib/demo-api";
import type { EvidenceRequestsView, EvidenceRequestView } from "@/lib/evidence-requests";

import { versionHref } from "./presentation";

const GAP_STATUS = {
  open: { label: "Gap open", tone: "warn" },
  resolved: { label: "Gap resolved", tone: "ok" },
  unknown: { label: "Gap not evaluated", tone: "neutral" },
} as const;

function EvidenceLinks({ sources }: { sources: EvidenceRequestView["sources"] }) {
  return (
    <ul>
      {sources.map(({ label, recordId, versionId, span }) => {
        const href = `${versionHref(recordId)}/artifacts/${encodeURIComponent(versionId)}`;
        const range = span ? `?start=${span.start}&end=${span.end}#evidence-highlight` : "";
        return <li key={href + range}><Link href={href + range} className="quote-link">{label}</Link></li>;
      })}
    </ul>
  );
}

export function EvidenceNeeded({ record, state, canPrepare = false }: {
  record: DemoVersion;
  state: EvidenceRequestsView;
  canPrepare?: boolean;
}) {
  const comparisonUnavailable = record.previousId &&
    (state.kind === "unavailable" || !state.comparisonComparable);

  return (
    <section className="demo-section" aria-labelledby="evidence-needed">
      <h2 id="evidence-needed">Evidence needed</h2>
      {comparisonUnavailable ? (
        <p className="field-hint">A complete evidence request comparison with the previous publication is unavailable.</p>
      ) : null}
      {state.kind === "unavailable" ? (
        <p className="field-hint">Evidence requests are unavailable for V{record.sequence}.</p>
      ) : (
        <>
          {state.incomplete.includes("requests_truncated") ? (
            <p className="field-hint">Some document requests were omitted because this publication reached the request limit.</p>
          ) : null}
          {state.incomplete.some((code) => code !== "requests_truncated") ? (
            <p className="field-hint">The evidence request list may be incomplete.</p>
          ) : null}
          {state.requests.length > 0 ? (
            <ul className="demo-requests">
              {state.requests.map((request) => (
                <li key={request.id}>
                  <article className="demo-request" data-request-id={request.id} data-request-kind={request.kind}>
                    <div className="demo-title">
                      <h3>{request.title}</h3>
                      <StatusBadge {...GAP_STATUS[request.gap]} />
                    </div>
                    <p className="field-hint">{request.typeLabel}</p>
                    <p>{request.reason}</p>
                    <div data-section="supporting-evidence">
                      <h4>Supporting evidence</h4>
                      {request.sources.length > 0 ? <EvidenceLinks sources={request.sources} /> : (
                        <p className="field-hint">No stored source is available for this request.</p>
                      )}
                      {request.limitations?.map((limitation) => <p key={limitation}>{limitation}</p>)}
                    </div>
                    {request.candidate ? (
                      <div data-section="candidate-evidence">
                        <h4>Candidate evidence received</h4>
                        {request.candidate.sources.length > 0 ? <EvidenceLinks sources={request.candidate.sources} /> : null}
                        {request.candidate.notCollectedCount > 0 ? (
                          <p className="field-hint">
                            {request.candidate.notCollectedCount === 1
                              ? "1 addressed submission could not be collected."
                              : `${request.candidate.notCollectedCount} addressed submissions could not be collected.`}
                          </p>
                        ) : request.candidate.sources.length === 0 ? (
                          <p className="field-hint">No stored candidate source is available to open.</p>
                        ) : null}
                      </div>
                    ) : null}
                    {request.statusDetail ? <p>{request.statusDetail}</p> : null}
                    {canPrepare && request.gap !== "resolved" ? (
                      <Link className="quote-link" aria-label={`Contribute a source for “${request.title}”`}
                        href={`/demo/contribute?version=${record.id}&request=${encodeURIComponent(request.id)}`}>
                        Contribute a source
                      </Link>
                    ) : null}
                  </article>
                </li>
              ))}
            </ul>
          ) : state.incomplete.length === 0 ? (
            <p>No evidence requests were reported for V{record.sequence}.</p>
          ) : null}
        </>
      )}
    </section>
  );
}
