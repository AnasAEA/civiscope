import Link from "next/link";

import type { ArtifactVersion, DeclaredField, DiscoveryMethod } from "@/lib/receipt-types";
import {
  buildHighlightedPassages,
  classifyArtifactProvenance,
  classifyDeclaredDate,
  EVIDENCE_PROVENANCE_BADGE,
  formatUtc,
  hostAndPath,
  sourceFieldLabel,
  validLanguage,
  type EvidenceProvenance,
  type SpanRange,
} from "@/lib/investigation";

function isFictionalHost(url: string): boolean {
  try {
    const hostname = new URL(url).hostname.toLowerCase();
    return (
      hostname === "example" ||
      hostname === "test" ||
      hostname.endsWith(".example") ||
      hostname.endsWith(".test")
    );
  } catch {
    return false;
  }
}

function formatDiscoveryMethod(method: DiscoveryMethod | null): string {
  if (method === null) {
    return "unknown";
  }
  if (method === "seed") {
    return "Submitted page (seed)";
  }
  if (method === "hyperlink") {
    return "Found via link";
  }
  if (method === "feed") {
    return "Found via feed";
  }
  if (method === "search_index") {
    return "Found via search index";
  }
  return method;
}

function truncateCodePoints(text: string, maxCodePoints: number): string {
  const cps = Array.from(text);
  if (cps.length <= maxCodePoints) {
    return text;
  }
  return `${cps.slice(0, maxCodePoints).join("")}…`;
}

function renderDeclaredDate(declared: DeclaredField) {
  if (declared.kind === "none") {
    return "No declared date in metadata";
  }
  if (declared.kind === "unreadable") {
    return "The declared date could not be read.";
  }
  const classified = classifyDeclaredDate(declared.value);
  if (classified.kind === "exact") {
    return (
      <>
        <time dateTime={classified.iso}>{formatUtc(classified.iso)}</time>{" "}
        <span className="chronology-raw">
          (“{classified.raw}” from {sourceFieldLabel(classified.sourceField)})
        </span>
      </>
    );
  }
  if (classified.kind === "notExact") {
    return (
      <>
        “{classified.raw}” (no exact time, from {sourceFieldLabel(classified.sourceField)})
      </>
    );
  }
  return "No declared date in metadata";
}

export function EvidenceReaderContent({
  artifact,
  baseReaderHref,
  span,
  requested,
  provenance,
}: {
  artifact: ArtifactVersion;
  baseReaderHref: string;
  span: SpanRange | null;
  requested: boolean;
  provenance?: EvidenceProvenance;
}) {
  const { blocks, highlightApplied, highlightedText } = buildHighlightedPassages(
    artifact.text,
    artifact.passages,
    span
  );
  const resolvedProvenance = classifyArtifactProvenance(artifact.provenance.connector, provenance);
  const provenanceBadge = EVIDENCE_PROVENANCE_BADGE[resolvedProvenance];
  const fictionalAddress = isFictionalHost(artifact.source_url);
  const displayTitle = artifact.title ?? hostAndPath(artifact.source_url);
  const langAttr = validLanguage(artifact.language);

  return (
    <article data-section="evidence-reader" className="reader-article">
      <div className="reader-header-card">
        <p className="dossier-trust-badges">
          <span
            className={provenanceBadge.className}
            data-evidence-provenance={resolvedProvenance}
          >
            {provenanceBadge.label}
          </span>
          <span className="meta-badge">Stored text, shown as plain text</span>
        </p>

        <h1>{displayTitle}</h1>

        <p className="reader-source-url">
          <code>{artifact.source_url}</code>
        </p>

        {fictionalAddress ? (
          <p className="reader-fictional-note">
            Fictional address: it exists only inside the collector&apos;s test server.
          </p>
        ) : null}

        <dl className="reader-provenance-grid">
          <div className="provenance-item">
            <dt>Declared publication date</dt>
            <dd>{renderDeclaredDate(artifact.declared)}</dd>
          </div>

          <div className="provenance-item">
            <dt>Collected (UTC)</dt>
            <dd>
              {artifact.provenance.collected_at !== null
                ? formatUtc(artifact.provenance.collected_at)
                : "unknown"}
            </dd>
          </div>
        </dl>

        <details className="metadata-disclosure">
          <summary>More about this stored page</summary>
          <dl className="reader-provenance-grid">
            <div className="provenance-item">
              <dt>Discovery method</dt>
              <dd>{formatDiscoveryMethod(artifact.provenance.discovery_method)}</dd>
            </div>

            <div className="provenance-item provenance-item-wide">
              <dt>Requested URL</dt>
              <dd>
                {artifact.provenance.requested_url !== null ? (
                  <code>{artifact.provenance.requested_url}</code>
                ) : (
                  "unknown"
                )}
              </dd>
            </div>

            <div className="provenance-item">
              <dt>Source policy</dt>
              <dd>
                {artifact.provenance.source_policy !== null
                  ? `${artifact.provenance.source_policy.policy_id} (${artifact.provenance.source_policy.version})`
                  : "unknown"}
              </dd>
            </div>

            <div className="provenance-item">
              <dt>Extraction method</dt>
              <dd>
                {artifact.extraction !== null
                  ? `${artifact.extraction.name} (${artifact.extraction.version})`
                  : "unknown"}
              </dd>
            </div>

            <div className="provenance-item provenance-item-wide">
              <dt>Text digest</dt>
              <dd className="dossier-small-print">
                {artifact.text_digest !== null ? <code>{artifact.text_digest}</code> : "unknown"}
              </dd>
            </div>
          </dl>
        </details>
      </div>

      {highlightApplied && span !== null && highlightedText !== null ? (
        <section className="highlight-banner" aria-label="Highlighted passage">
          <p className="highlight-banner-text">
            <strong>
              Highlighted passage (characters {span.start}–{span.end}):
            </strong>{" "}
            «{truncateCodePoints(highlightedText, 200)}»
          </p>
          <p className="highlight-banner-actions">
            <a href="#evidence-highlight" className="quote-link">
              Jump to highlighted passage
            </a>
            <span aria-hidden="true"> · </span>
            <Link href={baseReaderHref} className="quote-link">
              Clear highlight
            </Link>
          </p>
        </section>
      ) : requested ? (
        <section className="highlight-banner highlight-banner-warning" role="status">
          <p className="highlight-banner-text">
            The requested highlight range is not valid for this page, so nothing is highlighted.
          </p>
        </section>
      ) : null}

      <section className="reader-body-card" aria-label="Extracted page text">
        <div className="evidence-text" lang={langAttr}>
          {blocks.map((block, blockIdx) => (
            <p
              key={`${block.passageId ?? "gap"}-${blockIdx}`}
              className="evidence-passage"
            >
              {block.passageId !== null ? (
                <span className="passage-id" aria-hidden="true">
                  {block.passageId}
                </span>
              ) : null}
              {block.segments.map((seg, segIdx) =>
                seg.highlighted ? (
                  <mark
                    key={`seg-${segIdx}`}
                    className="evidence-highlight"
                    id={seg.anchor ? "evidence-highlight" : undefined}
                  >
                    {seg.text}
                  </mark>
                ) : (
                  <span key={`seg-${segIdx}`}>{seg.text}</span>
                )
              )}
            </p>
          ))}
        </div>
      </section>
    </article>
  );
}
