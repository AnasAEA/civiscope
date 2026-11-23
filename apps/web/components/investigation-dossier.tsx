import Link from "next/link";
import { Fragment } from "react";

import type {
  ArtifactTextLookup,
  DroppedCounts,
  EvidenceSpan,
  MachineInvestigationVersion,
  MachineSummary,
  RunStatus,
  ScoreSemantics,
  StopReason,
} from "@/lib/api";
import {
  buildPageLookup,
  cardLimitations,
  formatUtc,
  hostAndPath,
  partitionChronology,
  partitionRelationships,
  placeLimitations,
  resolvePage,
  sourceFieldLabel,
  verifyDossierEvidence,
  verifyEvidenceSpan,
  type ResolvedPage,
} from "@/lib/investigation";
import { PageLabel } from "./page-label";

type InvestigationDossierProps = {
  readerBaseHref: string;
  version: MachineInvestigationVersion;
  dropped: DroppedCounts;
  machineVersion: MachineSummary | null;
  artifactTexts: ArtifactTextLookup;
  historyAvailable?: boolean;
};

const RUN_STATUS_LABELS: Record<string, string> = {
  complete: "Complete",
  partial: "Partial",
  blocked: "Blocked",
  failed: "Failed",
};

const STOP_REASON_LABELS: Record<string, string> = {
  frontier_exhausted: "all reachable in-scope pages checked",
  page_budget_exhausted: "page fetch budget reached",
  time_budget_exhausted: "time budget reached",
  seed_not_permitted: "seed not permitted by source policy",
  unknown_source_policy: "unknown source policy",
  seed_unavailable: "submitted page unavailable",
  cancelled: "run cancelled",
};

function formatRunStatus(status: RunStatus): string {
  return RUN_STATUS_LABELS[status] ?? status;
}

function formatStopReason(reason: StopReason): string {
  return STOP_REASON_LABELS[reason] ?? reason;
}

function formatDroppedWarnings(dropped: DroppedCounts): string[] {
  const warnings: string[] = [];
  if (dropped.artifacts > 0) {
    warnings.push(
      `${dropped.artifacts} ${dropped.artifacts === 1 ? "artifact" : "artifacts"} could not be displayed.`
    );
  }
  if (dropped.relationships > 0) {
    warnings.push(
      `${dropped.relationships} ${dropped.relationships === 1 ? "relationship" : "relationships"} could not be displayed.`
    );
  }
  if (dropped.chronology > 0) {
    warnings.push(
      `${dropped.chronology} chronology ${dropped.chronology === 1 ? "entry" : "entries"} could not be displayed.`
    );
  }
  if (dropped.coverageLimitations > 0) {
    warnings.push(
      `${dropped.coverageLimitations} coverage ${dropped.coverageLimitations === 1 ? "limitation" : "limitations"} could not be displayed.`
    );
  }
  if (dropped.analysisLimitations > 0) {
    warnings.push(
      `${dropped.analysisLimitations} analysis ${dropped.analysisLimitations === 1 ? "limitation" : "limitations"} could not be displayed.`
    );
  }
  if (dropped.pages > 0) {
    warnings.push(
      `${dropped.pages} page provenance ${dropped.pages === 1 ? "entry" : "entries"} could not be displayed.`
    );
  }
  if (dropped.other > 0) {
    warnings.push(
      `${dropped.other} metadata ${dropped.other === 1 ? "item" : "items"} could not be displayed.`
    );
  }
  return warnings;
}

function formatSuggestionHeading(relationshipType: string, methodName: string): string {
  if (relationshipType === "topical_similarity") {
    return `Topical similarity (machine suggestion · ${methodName})`;
  }
  if (relationshipType === "same_assertion") {
    return `Possible same assertion (machine suggestion · ${methodName})`;
  }
  if (relationshipType === "opposing_stance") {
    return `Possible opposing stance (machine suggestion · ${methodName})`;
  }
  return `Suggested relationship: ${relationshipType} (machine suggestion · ${methodName})`;
}

function formatScoreBasis(semantics: ScoreSemantics): string {
  if (semantics === "lexical_bm25") {
    return "by shared words with the submitted page";
  }
  if (semantics === "cosine_similarity") {
    return "by text-embedding similarity";
  }
  return `by ${semantics}`;
}

function readerSpanHref(
  readerBaseHref: string,
  versionId: string,
  span: Pick<EvidenceSpan, "start" | "end">
): string {
  return `${readerBaseHref}/${encodeURIComponent(versionId)}?start=${span.start}&end=${span.end}#evidence-highlight`;
}

function readerPageHref(readerBaseHref: string, versionId: string): string {
  return `${readerBaseHref}/${encodeURIComponent(versionId)}`;
}

function VerifiedQuoteLine({
  readerBaseHref,
  versionId,
  span,
  artifactTexts,
}: {
  readerBaseHref: string;
  versionId: string;
  span: EvidenceSpan;
  artifactTexts: ArtifactTextLookup;
}) {
  const verification = verifyEvidenceSpan(span, artifactTexts.get(versionId));
  if (verification.kind === "verified") {
    return (
      <p className="quote-line">
        <Link href={readerSpanHref(readerBaseHref, versionId, span)} className="quote-link">
          «{span.quote}»
        </Link>
      </p>
    );
  }
  if (verification.kind === "unverified") {
    return (
      <p className="quote-line quote-line-warning" data-quote-integrity="unverified">
        <span className="quote-integrity-badge">Quote could not be verified</span>{" "}
        <span>«{span.quote}»</span>{" "}
        <span className="quote-integrity-detail">
          (stored page text unavailable;{" "}
          <Link href={readerPageHref(readerBaseHref, versionId)} className="quote-link">
            open stored page
          </Link>
          )
        </span>
      </p>
    );
  }
  return (
    <p className="quote-line quote-line-warning" role="alert" data-quote-integrity={verification.kind}>
      <span className="quote-integrity-badge">Evidence quote mismatch</span>{" "}
      <span className="quote-integrity-detail">
        Recorded quote «{span.quote}» does not match stored page characters {span.start}–{span.end}
        {verification.kind === "mismatch"
          ? ` (stored text: «${verification.storedQuote}»)`
          : " (range outside stored text)"}
        . Highlight link suppressed;{" "}
        <Link href={readerPageHref(readerBaseHref, versionId)} className="quote-link">
          open stored page without highlight
        </Link>
        .
      </span>
    </p>
  );
}

export function InvestigationDossier({
  readerBaseHref,
  version,
  dropped,
  machineVersion,
  artifactTexts,
  historyAvailable = false,
}: InvestigationDossierProps) {
  const { pages, submittedVersionId } = buildPageLookup(version, machineVersion);
  const pageList = Array.from(pages.values());
  const submittedPage = submittedVersionId === null ? undefined : pages.get(submittedVersionId);

  const pagesBySourceUrl = new Map<string, ResolvedPage>();
  for (const page of pageList) {
    if (page.sourceUrl !== null && !pagesBySourceUrl.has(page.sourceUrl)) {
      pagesBySourceUrl.set(page.sourceUrl, page);
    }
  }

  const { observed, inferred } = partitionRelationships(
    version.relationships,
    submittedVersionId
  );
  const chronology = partitionChronology(version.chronology);
  const limitations = placeLimitations(version);
  const droppedWarnings = formatDroppedWarnings(dropped);
  const { mismatchCount, unverifiedCount } = verifyDossierEvidence(
    version.relationships,
    artifactTexts
  );
  const isFixture = machineVersion?.fixture !== false;
  const showHistoryNotice = version.hasChanges && !historyAvailable;

  return (
    <div className="dossier-stack">
      {/* 1. Header summary */}
      <section aria-labelledby="dossier-heading" data-section="dossier-summary" className="dossier-block">
        <div className="dossier-header-row">
          <h2 id="dossier-heading">Investigation dossier</h2>
          <p className="dossier-trust-badges">
            <span className="meta-badge">Machine-generated</span>
            <span className="meta-badge">
              {historyAvailable ? "No human endorsement" : "Not reviewed or endorsed by a person"}
            </span>
            {isFixture ? (
              <span className="meta-badge meta-badge-fixture">Synthetic fixture data</span>
            ) : (
              <span className="meta-badge">Public web sources</span>
            )}
          </p>
        </div>

        {!isFixture && submittedPage ? (
          <p className="dossier-summary-line">
            Investigated{" "}
            <Link href={readerPageHref(readerBaseHref, submittedPage.versionId)} className="quote-link">
              {submittedPage.title ?? submittedPage.hostAndPath}
            </Link>
          </p>
        ) : null}

        <p className="dossier-summary-line">
          <strong>{formatRunStatus(version.run_status)}</strong> ({formatStopReason(version.stop_reason)})
          {" · "}
          {pageList.length} {pageList.length === 1 ? "page" : "pages"}
          {" · "}
          {observed.length} observed {observed.length === 1 ? "connection" : "connections"}
          {" · "}
          {inferred.length} machine {inferred.length === 1 ? "suggestion" : "suggestions"}
        </p>

        {!isFixture ? (
          <p className="dossier-small-print">
            Links show what one page points to. Text similarity suggests what to read next.
            Pages from the same publisher count as one account. Independent verification
            requires independently collected evidence.
          </p>
        ) : null}

        <p className="dossier-small-print">
          Methods:{" "}
          {version.methods.length > 0
            ? version.methods.map((m) => `${m.name} (${m.version})`).join(", ")
            : "none recorded"}
          {" · "}Version ID: <code>{version.machine_version_id}</code>
        </p>

        {version.suppressed_by_correction.length > 0 ||
        droppedWarnings.length > 0 ||
        mismatchCount > 0 ||
        unverifiedCount > 0 ||
        showHistoryNotice ? (
          <ul className="dossier-warnings" aria-label="Dossier notices">
            {mismatchCount > 0 ? (
              <li>
                {mismatchCount} evidence {mismatchCount === 1 ? "quote does" : "quotes do"} not
                match the stored page text at the recorded character offsets; highlight{" "}
                {mismatchCount === 1 ? "link is" : "links are"} suppressed.
              </li>
            ) : null}
            {unverifiedCount > 0 ? (
              <li>
                {unverifiedCount} evidence {unverifiedCount === 1 ? "quote" : "quotes"} could not
                be verified against stored page text.
              </li>
            ) : null}
            {version.suppressed_by_correction.length > 0 ? (
              <li>
                {version.suppressed_by_correction.length}{" "}
                {version.suppressed_by_correction.length === 1 ? "suggestion" : "suggestions"}{" "}
                hidden by a reviewer correction.
              </li>
            ) : null}
            {droppedWarnings.map((warning, idx) => (
              <li key={`drop-${idx}`}>{warning}</li>
            ))}
            {showHistoryNotice ? (
              <li>This version records changes from an earlier version; history is not shown yet.</li>
            ) : null}
          </ul>
        ) : null}
      </section>

      {/* 2. Collected pages */}
      <section aria-labelledby="sources-heading" data-section="sources" className="dossier-block">
        <h3 id="sources-heading">Collected pages</h3>

        {limitations.sources.length > 0 ? (
          <div className="limitations-box">
            <p className="limitations-title">Collection coverage is incomplete</p>
            <p className="limitations-summary">
              The run searched a limited set of sources. Other relevant pages may be missing.
              Recorded {limitations.sources.length === 1 ? "limit" : "limits"}:{" "}
              {limitations.sources.map((lim, idx) => (
                <Fragment key={lim.key}>
                  {idx > 0 ? ", " : null}
                  <code>{lim.code}</code>
                </Fragment>
              ))}
              .
            </p>
            <details className="metadata-disclosure">
              <summary>Collection limits and URLs</summary>
              <ul className="limitations-list">
                {limitations.sources.map((lim) => (
                  <li key={lim.key}>
                    <code>{lim.code}</code> {lim.detail}
                  </li>
                ))}
              </ul>
            </details>
          </div>
        ) : null}

        {pageList.length === 0 ? (
          <p className="empty-state">No pages were collected in this run.</p>
        ) : (
          <ul className="source-card-list">
            {pageList.map((page) => {
              const parentUrl =
                page.discovery.kind === "known" ? page.discovery.parentUrl : null;
              const parentPage = parentUrl !== null ? pagesBySourceUrl.get(parentUrl) : undefined;
              const isFeedDiscovery =
                page.discovery.kind === "known" && page.discovery.method === "feed";

              return (
                <li key={page.versionId} className="source-card">
                  <PageLabel page={page} readerBaseHref={readerBaseHref} />

                  {parentUrl !== null ? (
                    <div className="source-parent-row">
                      {parentPage ? (
                        <>
                          <span className="source-parent-prefix">Linked from:</span>
                          <PageLabel page={parentPage} readerBaseHref={readerBaseHref} compact />
                        </>
                      ) : isFeedDiscovery ? (
                        <p className="source-parent-inline">
                          Listed in feed <code>{hostAndPath(parentUrl)}</code>
                        </p>
                      ) : (
                        <p className="source-parent-inline">
                          Found on <code>{hostAndPath(parentUrl)}</code>
                        </p>
                      )}
                    </div>
                  ) : null}

                  {page.collectedAt !== null ? (
                    <p className="dossier-small-print">
                      Collected {formatUtc(page.collectedAt)}
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* 3. Observed connections */}
      <section aria-labelledby="observed-heading" data-section="observed" className="dossier-block">
        <h3 id="observed-heading">Observed connections</h3>
        <p className="section-subtitle">
          Recorded by the collector from the pages themselves.
        </p>

        {observed.length === 0 ? (
          <p className="empty-state">
            No links or identical passages were observed between the collected pages.
          </p>
        ) : (
          <ul className="relationship-list">
            {observed.map((item, idx) => {
              const extraLimits = cardLimitations(item.relationship, []);

              if (item.kind === "explicit_hyperlink") {
                const fromPage = resolvePage(pages, item.fromVersionId);
                const toPage = resolvePage(pages, item.toVersionId);

                return (
                  <li
                    key={`obs-${idx}`}
                    className="relationship-card"
                    data-relationship-basis="observed"
                  >
                    <p className="relationship-header">
                      <strong className="relationship-title">Hyperlink between pages</strong>
                      <span className="basis-chip basis-chip-observed">Observed link</span>
                    </p>

                    <div className="hyperlink-endpoints">
                      <div className="endpoint-cell">
                        <span className="endpoint-role">Linking page</span>
                        <PageLabel page={fromPage} readerBaseHref={readerBaseHref} compact />
                      </div>
                      <span className="hyperlink-verb" aria-hidden="true">
                        links to →
                      </span>
                      <div className="endpoint-cell">
                        <span className="endpoint-role">Linked page</span>
                        <PageLabel page={toPage} readerBaseHref={readerBaseHref} compact />
                      </div>
                    </div>

                    {item.anchorSpans.length > 0 ? (
                      <div className="quote-block">
                        <p className="quote-caption">Link text on the linking page:</p>
                        {item.anchorSpans.map((span, spanIdx) => (
                          <VerifiedQuoteLine
                            key={`anchor-${spanIdx}`}
                            readerBaseHref={readerBaseHref}
                            versionId={item.fromVersionId}
                            span={span}
                            artifactTexts={artifactTexts}
                          />
                        ))}
                      </div>
                    ) : null}

                    {extraLimits.length > 0 ? (
                      <ul className="card-limitations">
                        {extraLimits.map((lim, limIdx) => (
                          <li key={`lim-${limIdx}`}>{lim}</li>
                        ))}
                      </ul>
                    ) : null}
                  </li>
                );
              }

              const leftPage = resolvePage(pages, item.leftVersionId);
              const rightPage = resolvePage(pages, item.rightVersionId);
              const isSharedText = item.relationship.relationship_type === "shared_text";
              const leftSpan = item.leftSpans[0];
              const rightSpan = item.rightSpans[0];
              const leftVerification = leftSpan
                ? verifyEvidenceSpan(leftSpan, artifactTexts.get(item.leftVersionId))
                : null;
              const rightVerification = rightSpan
                ? verifyEvidenceSpan(rightSpan, artifactTexts.get(item.rightVersionId))
                : null;
              const sharedVerified =
                leftVerification !== null &&
                rightVerification !== null &&
                leftVerification.kind === "verified" &&
                rightVerification.kind === "verified" &&
                leftSpan?.quote === rightSpan?.quote;
              const sharedQuote =
                leftSpan?.quote ??
                rightSpan?.quote ??
                item.relationship.supporting_spans[0]?.quote ??
                "";

              return (
                <li
                  key={`obs-${idx}`}
                  className="relationship-card"
                  data-relationship-basis="observed"
                >
                  <p className="relationship-header">
                    <strong className="relationship-title">
                      {isSharedText
                        ? "Identical passage in both pages"
                        : `Observed: ${item.relationship.relationship_type}`}
                    </strong>
                    <span className="basis-chip basis-chip-observed">Observed</span>
                  </p>

                  {sharedVerified ? (
                    <>
                      <div className="span-comparison-grid">
                        <div className="comparison-col">
                          <PageLabel page={leftPage} readerBaseHref={readerBaseHref} compact />
                        </div>
                        <div className="comparison-col">
                          <PageLabel page={rightPage} readerBaseHref={readerBaseHref} compact />
                        </div>
                      </div>

                      {sharedQuote ? (
                        <blockquote className="shared-quote">«{sharedQuote}»</blockquote>
                      ) : null}

                      <p className="shared-open-links">
                        {leftSpan ? (
                          <Link
                            href={readerSpanHref(readerBaseHref, item.leftVersionId, leftSpan)}
                            className="quote-link"
                          >
                            Open in {leftPage.hostAndPath}
                          </Link>
                        ) : null}
                        {leftSpan && rightSpan ? <span aria-hidden="true"> · </span> : null}
                        {rightSpan ? (
                          <Link
                            href={readerSpanHref(readerBaseHref, item.rightVersionId, rightSpan)}
                            className="quote-link"
                          >
                            Open in {rightPage.hostAndPath}
                          </Link>
                        ) : null}
                      </p>
                    </>
                  ) : (
                    <div className="span-comparison-grid">
                      <div className="comparison-col">
                        <PageLabel page={leftPage} readerBaseHref={readerBaseHref} compact />
                        {item.leftSpans.map((span, spanIdx) => (
                          <VerifiedQuoteLine
                            key={`obs-left-${spanIdx}`}
                            readerBaseHref={readerBaseHref}
                            versionId={item.leftVersionId}
                            span={span}
                            artifactTexts={artifactTexts}
                          />
                        ))}
                      </div>
                      <div className="comparison-col">
                        <PageLabel page={rightPage} readerBaseHref={readerBaseHref} compact />
                        {item.rightSpans.map((span, spanIdx) => (
                          <VerifiedQuoteLine
                            key={`obs-right-${spanIdx}`}
                            readerBaseHref={readerBaseHref}
                            versionId={item.rightVersionId}
                            span={span}
                            artifactTexts={artifactTexts}
                          />
                        ))}
                      </div>
                    </div>
                  )}

                  {extraLimits.length > 0 ? (
                    <ul className="card-limitations">
                      {extraLimits.map((lim, limIdx) => (
                        <li key={`lim-${limIdx}`}>{lim}</li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* 4. Machine suggestions */}
      <section aria-labelledby="suggestions-heading" data-section="suggestions" className="dossier-block">
        <h3 id="suggestions-heading">Machine suggestions</h3>
        <p className="section-subtitle">
          Material worth reading together, suggested by an automatic method. Not agreement,
          coordination, origin or truth.
        </p>

        {limitations.suggestionsHeader.length > 0 ? (
          <div className="limitations-box">
            <p className="limitations-title">Method &amp; analysis limitations</p>
            <ul className="limitations-list">
              {limitations.suggestionsHeader.map((lim, idx) => (
                <li key={`analysis-lim-${idx}`}>{lim}</li>
              ))}
            </ul>
          </div>
        ) : null}

        {inferred.length === 0 ? (
          <p className="empty-state">No machine suggestions for this run.</p>
        ) : (
          <ul className="relationship-list">
            {inferred.map((item, idx) => {
              const rel = item.relationship;
              const leftPage = resolvePage(pages, item.leftVersionId);
              const rightPage = resolvePage(pages, item.rightVersionId);
              const extraLimits = cardLimitations(rel, limitations.suggestionsHeader);
              const leftHeading = item.leftIsSubmitted ? "Submitted page" : "Page";
              const rightHeading = item.leftIsSubmitted ? "Compared page" : "Page";

              return (
                <li
                  key={`inf-${idx}`}
                  className="relationship-card relationship-card-inferred"
                  data-relationship-basis="machine_inferred"
                >
                  <p className="relationship-header">
                    <strong className="relationship-title">
                      {formatSuggestionHeading(rel.relationship_type, rel.method.name)}
                    </strong>
                    <span className="basis-chip basis-chip-inferred">Machine suggestion</span>
                  </p>

                  <p className="relationship-rank">
                    Rank {item.rank} of {item.of} in this run {formatScoreBasis(rel.score_semantics)}
                  </p>

                  <p className="comparison-label">Best-matching passages</p>
                  <div className="span-comparison-grid">
                    <div className="comparison-col">
                      <p className="comparison-col-heading">{leftHeading}</p>
                      <PageLabel page={leftPage} readerBaseHref={readerBaseHref} compact />
                      {item.leftSpans.map((span, spanIdx) => (
                        <VerifiedQuoteLine
                          key={`left-span-${spanIdx}`}
                          readerBaseHref={readerBaseHref}
                          versionId={item.leftVersionId}
                          span={span}
                          artifactTexts={artifactTexts}
                        />
                      ))}
                    </div>

                    <div className="comparison-col">
                      <p className="comparison-col-heading">{rightHeading}</p>
                      <PageLabel page={rightPage} readerBaseHref={readerBaseHref} compact />
                      {item.rightSpans.map((span, spanIdx) => (
                        <VerifiedQuoteLine
                          key={`right-span-${spanIdx}`}
                          readerBaseHref={readerBaseHref}
                          versionId={item.rightVersionId}
                          span={span}
                          artifactTexts={artifactTexts}
                        />
                      ))}
                    </div>
                  </div>

                  {rel.score_semantics === "lexical_bm25" ? (
                    <p className="finding-note">
                      BM25 compares passages, so the two quotes can come from different paragraphs.
                    </p>
                  ) : null}

                  {extraLimits.length > 0 ? (
                    <ul className="card-limitations">
                      {extraLimits.map((lim, limIdx) => (
                        <li key={`lim-${limIdx}`}>{lim}</li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* 5. Chronology */}
      <section aria-labelledby="chronology-heading" data-section="chronology" className="dossier-block">
        <h3 id="chronology-heading">Chronology</h3>

        {limitations.chronology.length > 0 ? (
          <div className="limitations-box">
            <p className="limitations-title">Date coverage limitations</p>
            <ul className="limitations-list">
              {limitations.chronology.map((lim) => (
                <li key={lim.key}>
                  <code>{lim.code}</code> {lim.detail}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <p className="section-subtitle">
          Publication dates are claims made by each source. Collection times record when the
          collector fetched each page in this run. Neither shows who published first.
        </p>

        <p className="chronology-counts">
          {chronology.exact.length}{" "}
          {chronology.exact.length === 1 ? "page declares" : "pages declare"} an exact publication
          time · {chronology.notExact.length} a date without an exact time · {chronology.none.length}{" "}
          none
        </p>

        {chronology.exact.length > 0 ? (
          <div className="chronology-group">
            <h4>Exact publication time declared</h4>
            <div className="table-scroll">
              <table className="chronology-table">
                <thead>
                  <tr>
                    <th scope="col">Page</th>
                    <th scope="col">Declared publication date (source claim)</th>
                    <th scope="col">Collected (UTC)</th>
                  </tr>
                </thead>
                <tbody>
                  {chronology.exact.map((item) => (
                    <tr key={item.entry.version_id}>
                      <td>
                        <PageLabel
                          page={resolvePage(pages, item.entry.version_id)}
                          readerBaseHref={readerBaseHref}
                          compact
                        />
                      </td>
                      <td>
                        <time dateTime={item.declared.iso}>{formatUtc(item.declared.iso)}</time>
                        <span className="chronology-raw">
                          “{item.declared.raw}” from {sourceFieldLabel(item.declared.sourceField)}
                        </span>
                      </td>
                      <td>{formatUtc(item.entry.collected_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {chronology.notExact.length > 0 ? (
          <div className="chronology-group">
            <h4>Date declared without an exact time</h4>
            <div className="table-scroll">
              <table className="chronology-table">
                <thead>
                  <tr>
                    <th scope="col">Page</th>
                    <th scope="col">Declared publication date (source claim)</th>
                    <th scope="col">Collected (UTC)</th>
                  </tr>
                </thead>
                <tbody>
                  {chronology.notExact.map((item) => (
                    <tr key={item.entry.version_id}>
                      <td>
                        <PageLabel
                          page={resolvePage(pages, item.entry.version_id)}
                          readerBaseHref={readerBaseHref}
                          compact
                        />
                      </td>
                      <td>
                        “{item.declared.raw}” from {sourceFieldLabel(item.declared.sourceField)}
                      </td>
                      <td>{formatUtc(item.entry.collected_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {chronology.none.length > 0 ? (
          <div className="chronology-group">
            <h4>No declared date in metadata</h4>
            <div className="table-scroll">
              <table className="chronology-table">
                <thead>
                  <tr>
                    <th scope="col">Page</th>
                    <th scope="col">Declared publication date (source claim)</th>
                    <th scope="col">Collected (UTC)</th>
                  </tr>
                </thead>
                <tbody>
                  {chronology.none.map((item) => (
                    <tr key={item.entry.version_id}>
                      <td>
                        <PageLabel
                          page={resolvePage(pages, item.entry.version_id)}
                          readerBaseHref={readerBaseHref}
                          compact
                        />
                      </td>
                      <td>No declared date in metadata</td>
                      <td>{formatUtc(item.entry.collected_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </section>
    </div>
  );
}
