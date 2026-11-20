import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { SiteHeader } from "@/components/ui";
import {
  getReceiptArtifact,
  type ArtifactVersion,
  type DeclaredField,
  type DiscoveryMethod,
} from "@/lib/api";
import { getReceiptToken } from "@/lib/cookies";
import { IDENTIFIER_RE, UUID_RE } from "@/lib/ids";
import {
  buildHighlightedPassages,
  classifyDeclaredDate,
  formatUtc,
  hostAndPath,
  parseSpanQuery,
  sourceFieldLabel,
  validLanguage,
  type SpanRange,
} from "@/lib/investigation";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Evidence reader | Civiscope",
};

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

export default async function EvidenceReaderPage(
  props: PageProps<"/receipts/[receiptId]/artifacts/[versionId]">
) {
  const [{ receiptId, versionId }, searchParams] = await Promise.all([
    props.params,
    props.searchParams,
  ]);

  if (!UUID_RE.test(receiptId) || !IDENTIFIER_RE.test(versionId)) {
    notFound();
  }

  const { span, requested } = parseSpanQuery(searchParams.start, searchParams.end);
  const normalizedId = receiptId.toLowerCase();
  const baseReaderHref = `/receipts/${normalizedId}/artifacts/${encodeURIComponent(versionId)}`;

  if (receiptId !== normalizedId) {
    const query = span !== null ? `?start=${span.start}&end=${span.end}` : "";
    redirect(`${baseReaderHref}${query}`);
  }

  const token = await getReceiptToken(normalizedId);
  const result = await getReceiptArtifact(normalizedId, versionId, token);

  return (
    <div className="page-shell">
      <SiteHeader linkedLogo contextLabel="Evidence reader" contextTone="neutral" />
      <main className="receipt-main">
        <nav className="page-nav" aria-label="Breadcrumb">
          <Link href={`/receipts/${normalizedId}`} className="back-link">
            ← Back to the receipt
          </Link>
        </nav>

        {!result.ok ? (
          <>
            <h1>Evidence reader</h1>
            <section className="receipt-error" role="alert" data-error-status={result.status}>
              <h2>Unable to open this stored page</h2>
              <p>{result.error}</p>
            </section>
          </>
        ) : (
          <EvidenceReaderContent
            artifact={result.data}
            baseReaderHref={baseReaderHref}
            span={span}
            requested={requested}
          />
        )}
      </main>
    </div>
  );
}

function EvidenceReaderContent({
  artifact,
  baseReaderHref,
  span,
  requested,
}: {
  artifact: ArtifactVersion;
  baseReaderHref: string;
  span: SpanRange | null;
  requested: boolean;
}) {
  const { blocks, highlightApplied, highlightedText } = buildHighlightedPassages(
    artifact.text,
    artifact.passages,
    span
  );
  const isFixture = artifact.provenance.connector !== "public";
  const fictionalAddress = isFictionalHost(artifact.source_url);
  const displayTitle = artifact.title ?? hostAndPath(artifact.source_url);
  const langAttr = validLanguage(artifact.language);

  return (
    <article data-section="evidence-reader" className="reader-article">
      <div className="reader-header-card">
        <p className="dossier-trust-badges">
          {isFixture ? (
            <span className="meta-badge meta-badge-fixture">Synthetic fixture data</span>
          ) : null}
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
