import Link from "next/link";

import {
  indexComparisonsByRequestId,
  type ClaimComparisonEntry,
  type ClaimComparisonSidecar,
  type ComparisonProfile,
} from "@/lib/claim-comparison";
import {
  EVIDENCE_CHANGE_LABELS,
  EVIDENCE_REQUEST_LABELS,
  type EvidenceRequestView,
  type EvidenceRequestsView,
  type EvidenceSourceView,
} from "@/lib/evidence-requests";
import type { EvidenceSpan } from "@/lib/receipt-types";

import { ClaimComparisonPanel } from "./claim-comparison-panel";
import { EvidenceRequestCard } from "./evidence-request-card";
import { StatusBadge } from "./ui/status-badge";

type SourceHref = (source: EvidenceSourceView) => string;

const CONNECTION_LABELS: Record<string, string> = {
  direct_hyperlink: "Direct link",
  shared_passage: "Shared wording",
  same_site: "Same site",
  indirect_shared_wording: "Indirect wording",
};

function formatConnection(code: string): string {
  return CONNECTION_LABELS[code] ?? code.replaceAll("_", " ");
}

function SourceLinkItem({
  source,
  sourceHref,
  onSelectSource,
}: {
  source: EvidenceSourceView;
  sourceHref: SourceHref;
  onSelectSource?: (source: EvidenceSourceView) => void;
}) {
  const href = sourceHref(source);
  return (
    <li className="claim-source-item">
      <div className="claim-source-row">
        {onSelectSource ? (
          <a
            href={href}
            className="claim-source-link"
            onClick={() => onSelectSource(source)}
          >
            {source.label}
          </a>
        ) : (
          <Link href={href} className="claim-source-link">
            {source.label}
          </Link>
        )}
        {source.span ? (
          <span className="field-hint">
            chars {source.span.start}–{source.span.end}
          </span>
        ) : null}
      </div>
      {source.connections && source.connections.length > 0 ? (
        <div className="citizen-hero-badges" aria-label="Observed connections">
          {source.connections.map((conn) => (
            <StatusBadge key={conn} label={formatConnection(conn)} tone="observed" />
          ))}
        </div>
      ) : null}
    </li>
  );
}

function EvidenceLinks({
  sources,
  sourceHref,
  onSelectSource,
}: {
  sources: EvidenceSourceView[];
  sourceHref: SourceHref;
  onSelectSource?: (source: EvidenceSourceView) => void;
}) {
  return (
    <ul className="claim-source-list">
      {sources.map((source) => {
        const key = `${source.recordId}:${source.versionId}:${source.role ?? "ref"}:${source.span?.start ?? ""}:${source.span?.end ?? ""}`;
        return (
          <SourceLinkItem
            key={key}
            source={source}
            sourceHref={sourceHref}
            onSelectSource={onSelectSource}
          />
        );
      })}
    </ul>
  );
}

function deduplicateCandidateSources(sources: EvidenceSourceView[]): EvidenceSourceView[] {
  const seen = new Set<string>();
  const unique: EvidenceSourceView[] = [];
  for (const source of sources) {
    if (seen.has(source.versionId)) continue;
    seen.add(source.versionId);
    unique.push(source);
  }
  return unique;
}

function ClaimRequestBody({
  request,
  recordId,
  comparison,
  comparisonMethod,
  comparisonProfile,
  sourceHref,
  onSelectSource,
  contributionHref,
  onContribute,
}: {
  request: EvidenceRequestView;
  recordId: string;
  comparison?: ClaimComparisonEntry;
  comparisonMethod?: { name: string; version: string };
  comparisonProfile?: ComparisonProfile | null;
  sourceHref: SourceHref;
  onSelectSource?: (source: EvidenceSourceView) => void;
  contributionHref?: (requestId: string) => string;
  onContribute?: (requestId: string) => void;
}) {
  const claimSource = request.sources.find((source) => source.role === "claim_passage");
  const relatedSources = request.sources.filter((source) => source.role === "related_passage");
  const repeatedSources = request.sources.filter((source) => source.role === "repeated_claim");
  const otherSources = request.sources.filter(
    (source) =>
      source.role !== "claim_passage" &&
      source.role !== "related_passage" &&
      source.role !== "repeated_claim"
  );
  const candidateSources = request.candidate
    ? deduplicateCandidateSources(request.candidate.sources)
    : [];

  const spanToSource = (span: EvidenceSpan): EvidenceSourceView => ({
    label: span.artifact_version_id,
    recordId,
    versionId: span.artifact_version_id,
    span: { start: span.start, end: span.end },
  });

  return (
    <>
      <div className="claim-kicker-row">
        <StatusBadge label={request.typeLabel} tone="neutral" />
        <span className="field-hint">{request.reason}</span>
      </div>

      {claimSource?.quote ? (
        <figure className="claim-quote-block" data-section="claim-passage">
          <blockquote className="claim-quote">
            {onSelectSource ? (
              <a
                href={sourceHref(claimSource)}
                className="quote-link"
                onClick={() => onSelectSource(claimSource)}
              >
                “{claimSource.quote}”
              </a>
            ) : (
              <Link href={sourceHref(claimSource)} className="quote-link">
                “{claimSource.quote}”
              </Link>
            )}
          </blockquote>
          <figcaption className="claim-quote-attribution">
            <span>Exact sentence from</span>{" "}
            {onSelectSource ? (
              <a
                href={sourceHref(claimSource)}
                className="claim-source-link"
                onClick={() => onSelectSource(claimSource)}
              >
                {claimSource.label}
              </a>
            ) : (
              <Link href={sourceHref(claimSource)} className="claim-source-link">
                {claimSource.label}
              </Link>
            )}
            {claimSource.span ? (
              <span className="field-hint">
                {" "}
                (offset {claimSource.span.start}–{claimSource.span.end})
              </span>
            ) : null}
          </figcaption>
        </figure>
      ) : null}

      <div className="claim-action-box" data-section="primary-evidence-request">
        <h4>Primary evidence request</h4>
        <p>{request.action}</p>
        {request.gap !== "resolved" && onContribute ? (
          <div className="workspace-toolbar">
            <button
              type="button"
              className="button-primary"
              aria-label={`Submit primary source for “${request.title}”`}
              onClick={() => onContribute(request.id)}
            >
              Submit primary source
            </button>
          </div>
        ) : request.gap !== "resolved" && contributionHref ? (
          <Link
            className="quote-link"
            aria-label={`Contribute a source for “${request.title}”`}
            href={contributionHref(request.id)}
          >
            Contribute a source
          </Link>
        ) : null}
      </div>

      <div className="claim-evidence-grid" data-section="supporting-evidence">
        <div className="claim-ref-group" data-section="related-passages">
          <h4>Related passages (lexical overlap)</h4>
          <p className="field-hint">
            Selected by shared wording for reading only. Lexical overlap does not establish factual support or contradiction.
          </p>
          {relatedSources.length > 0 ? (
            <EvidenceLinks
              sources={relatedSources}
              sourceHref={sourceHref}
              onSelectSource={onSelectSource}
            />
          ) : (
            <p className="field-hint">No related passages selected in this version.</p>
          )}
        </div>

        <div className="claim-ref-group" data-section="repeated-claim-wording">
          <h4>Repeated claim wording (observation)</h4>
          <p className="field-hint">
            Same normalized sentence wording observed in another stored page. Origin and independence require human review.
          </p>
          {repeatedSources.length > 0 ? (
            <EvidenceLinks
              sources={repeatedSources}
              sourceHref={sourceHref}
              onSelectSource={onSelectSource}
            />
          ) : (
            <p className="field-hint">No repeated wording observed in other stored pages.</p>
          )}
        </div>
      </div>

      {otherSources.length > 0 ? (
        <div data-section="other-references">
          <h4>Additional references</h4>
          <EvidenceLinks
            sources={otherSources}
            sourceHref={sourceHref}
            onSelectSource={onSelectSource}
          />
        </div>
      ) : null}

      {request.limitations?.map((limitation) => (
        <p key={limitation} className="field-hint">
          {limitation}
        </p>
      ))}

      {comparison && comparisonMethod ? (
        <ClaimComparisonPanel
          comparison={comparison}
          method={comparisonMethod}
          profile={comparisonProfile}
          spanHref={(span) => sourceHref(spanToSource(span))}
          onSelectSpan={onSelectSource ? (span) => onSelectSource(spanToSource(span)) : undefined}
        />
      ) : null}

      {request.candidate ? (
        <div className="claim-candidate-box" data-section="candidate-evidence">
          <h4>Candidate evidence received</h4>
          {candidateSources.length > 0 ? (
            <EvidenceLinks
              sources={candidateSources}
              sourceHref={sourceHref}
              onSelectSource={onSelectSource}
            />
          ) : null}
          {request.candidate.notCollectedCount > 0 ? (
            <p className="field-hint">
              {request.candidate.notCollectedCount === 1
                ? "1 addressed submission could not be collected."
                : `${request.candidate.notCollectedCount} addressed submissions could not be collected.`}
            </p>
          ) : candidateSources.length === 0 ? (
            <p className="field-hint">No stored candidate source is available to open.</p>
          ) : null}
        </div>
      ) : null}

      {request.statusDetail ? <p className="field-hint">{request.statusDetail}</p> : null}
    </>
  );
}

function GeneralRequestBody({
  request,
  sourceHref,
  onSelectSource,
  contributionHref,
  onContribute,
}: {
  request: EvidenceRequestView;
  sourceHref: SourceHref;
  onSelectSource?: (source: EvidenceSourceView) => void;
  contributionHref?: (requestId: string) => string;
  onContribute?: (requestId: string) => void;
}) {
  return (
    <>
      <p className="field-hint">{request.typeLabel}</p>
      <p>{request.reason}</p>
      <div data-section="supporting-evidence">
        <h4>Supporting evidence</h4>
        {request.sources.length > 0 ? (
          <EvidenceLinks
            sources={request.sources}
            sourceHref={sourceHref}
            onSelectSource={onSelectSource}
          />
        ) : (
          <p className="field-hint">No stored source is available for this request.</p>
        )}
        {request.limitations?.map((limitation) => (
          <p key={limitation}>{limitation}</p>
        ))}
      </div>
      {request.candidate ? (
        <div data-section="candidate-evidence">
          <h4>Candidate evidence received</h4>
          {request.candidate.sources.length > 0 ? (
            <EvidenceLinks
              sources={request.candidate.sources}
              sourceHref={sourceHref}
              onSelectSource={onSelectSource}
            />
          ) : null}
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
      {request.gap !== "resolved" && onContribute ? (
        <div className="workspace-toolbar">
          <button
            type="button"
            className="button-secondary"
            aria-label={`Contribute a source for “${request.title}”`}
            onClick={() => onContribute(request.id)}
          >
            Contribute a source
          </button>
        </div>
      ) : request.gap !== "resolved" && contributionHref ? (
        <Link
          className="quote-link"
          aria-label={`Contribute a source for “${request.title}”`}
          href={contributionHref(request.id)}
        >
          Contribute a source
        </Link>
      ) : null}
    </>
  );
}

export function EvidenceNeeded({
  sequence,
  hasPreviousVersion,
  state,
  claimComparisons,
  comparisonProfile,
  sourceHref,
  onSelectSource,
  contributionHref,
  onContribute,
}: {
  sequence: number;
  hasPreviousVersion: boolean;
  state: EvidenceRequestsView;
  claimComparisons?: ClaimComparisonSidecar | null;
  comparisonProfile?: ComparisonProfile | null;
  sourceHref: SourceHref;
  onSelectSource?: (source: EvidenceSourceView) => void;
  contributionHref?: (requestId: string) => string;
  onContribute?: (requestId: string) => void;
}) {
  const comparisonsByRequest = indexComparisonsByRequestId(claimComparisons);
  const comparisonUnavailable =
    hasPreviousVersion &&
    (state.kind === "unavailable" ||
      !state.comparison?.comparable ||
      state.incomplete.includes("requests_truncated"));
  const changes =
    state.kind === "available" && hasPreviousVersion
      ? (state.comparison?.transitions.filter(
          ({ change }) => change !== "unchanged" && change !== "not_comparable"
        ) ?? [])
      : [];

  const claimRequests =
    state.kind === "available"
      ? state.requests.filter((request) => request.kind === "claim_primary_evidence")
      : [];
  const otherRequests =
    state.kind === "available"
      ? state.requests.filter((request) => request.kind !== "claim_primary_evidence")
      : [];

  return (
    <section className="demo-section" aria-labelledby="evidence-needed">
      <h2 id="evidence-needed">Evidence needed</h2>
      {comparisonUnavailable ? (
        <p className="field-hint">
          A complete evidence request comparison with the previous publication is unavailable.
        </p>
      ) : null}
      {changes.length > 0 ? (
        <div className="evidence-request-changes">
          <h3>Evidence request changes</h3>
          <ul className="demo-history">
            {changes.map(({ id, kind, change, detail }) => (
              <li key={id} data-request-change={change}>
                <strong>
                  {EVIDENCE_CHANGE_LABELS[change]} · {EVIDENCE_REQUEST_LABELS[kind]}
                </strong>
                <p>{detail}</p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {state.kind === "unavailable" ? (
        <p className="field-hint">Evidence requests are unavailable for V{sequence}.</p>
      ) : (
        <>
          {state.incomplete.includes("requests_truncated") ? (
            <p className="field-hint">
              Some document requests were omitted because this publication reached the request limit.
            </p>
          ) : null}
          {state.incomplete.some((code) => code !== "requests_truncated") ? (
            <p className="field-hint">The evidence request list may be incomplete.</p>
          ) : null}

          {claimRequests.length > 0 ? (
            <div className="claim-intelligence-band" data-section="extracted-claims">
              <div className="claim-band-header">
                <h3>Extracted claims &amp; primary evidence</h3>
                <p className="field-hint">
                  Exact date or quantity sentences extracted from the reported page. Related passages are lexical reading material; every claim gap stays open until a person reviews a primary record.
                </p>
              </div>
              <ul className="evidence-request-list">
                {claimRequests.map((request) => (
                  <li key={request.id}>
                    <EvidenceRequestCard
                      title={request.title}
                      gap={request.gap}
                      kind={request.kind}
                      requestId={request.id}
                      candidateReceived={Boolean(request.candidate)}
                      heading="h4"
                    >
                      <ClaimRequestBody
                        request={request}
                        recordId={state.recordId}
                        comparison={comparisonsByRequest.get(request.id)}
                        comparisonMethod={claimComparisons?.method}
                        comparisonProfile={comparisonProfile}
                        sourceHref={sourceHref}
                        onSelectSource={onSelectSource}
                        contributionHref={contributionHref}
                        onContribute={onContribute}
                      />
                    </EvidenceRequestCard>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {otherRequests.length > 0 ? (
            claimRequests.length > 0 ? (
              <details
                className="other-requests-disclosure"
                data-section="general-evidence-requests"
              >
                <summary className="other-requests-summary">
                  Other evidence requests ({otherRequests.length})
                </summary>
                <ul className="evidence-request-list">
                  {otherRequests.map((request) => (
                    <li key={request.id}>
                      <EvidenceRequestCard
                        title={request.title}
                        gap={request.gap}
                        kind={request.kind}
                        requestId={request.id}
                        candidateReceived={Boolean(request.candidate)}
                        heading="h4"
                      >
                        <GeneralRequestBody
                          request={request}
                          sourceHref={sourceHref}
                          onSelectSource={onSelectSource}
                          contributionHref={contributionHref}
                          onContribute={onContribute}
                        />
                      </EvidenceRequestCard>
                    </li>
                  ))}
                </ul>
              </details>
            ) : (
              <div data-section="general-evidence-requests">
                <ul className="evidence-request-list">
                  {otherRequests.map((request) => (
                    <li key={request.id}>
                      <EvidenceRequestCard
                        title={request.title}
                        gap={request.gap}
                        kind={request.kind}
                        requestId={request.id}
                        candidateReceived={Boolean(request.candidate)}
                        heading="h3"
                      >
                        <GeneralRequestBody
                          request={request}
                          sourceHref={sourceHref}
                          onSelectSource={onSelectSource}
                          contributionHref={contributionHref}
                          onContribute={onContribute}
                        />
                      </EvidenceRequestCard>
                    </li>
                  ))}
                </ul>
              </div>
            )
          ) : null}

          {state.requests.length === 0 && state.incomplete.length === 0 ? (
            <p>No evidence requests were reported for V{sequence}.</p>
          ) : null}
        </>
      )}
    </section>
  );
}
