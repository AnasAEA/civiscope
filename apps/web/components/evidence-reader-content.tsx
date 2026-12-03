import Link from "next/link";

import { english } from "@/lib/i18n/english";
import type { Translator } from "@/lib/i18n/translator";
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

function formatDiscoveryMethod(tr: Translator, method: DiscoveryMethod | null): string {
  if (method === null) return tr.t("reader.unknown");
  if (method === "seed") return tr.t("reader.discovery.seed");
  if (method === "hyperlink") return tr.t("dossier.discovery.hyperlink");
  if (method === "feed") return tr.t("dossier.discovery.feed");
  if (method === "search_index") return tr.t("reader.discovery.search");
  return method;
}

/** Where a declared date was read, in words: "page metadata" / "métadonnées de la page". */
function fieldLabel(tr: Translator, field: string): string {
  const kind = sourceFieldLabel(field);
  return tr.maybe(`reader.field.${kind.replaceAll(" ", "_")}`) ?? kind;
}

function truncateCodePoints(text: string, maxCodePoints: number): string {
  const cps = Array.from(text);
  if (cps.length <= maxCodePoints) {
    return text;
  }
  return `${cps.slice(0, maxCodePoints).join("")}…`;
}

function renderDeclaredDate(tr: Translator, declared: DeclaredField) {
  if (declared.kind === "none") {
    return tr.t("reader.noDeclared");
  }
  if (declared.kind === "unreadable") {
    return tr.t("reader.unreadable");
  }
  const classified = classifyDeclaredDate(declared.value);
  if (classified.kind === "exact") {
    return (
      <>
        <time dateTime={classified.iso}>{formatUtc(classified.iso)}</time>{" "}
        <span className="chronology-raw">
          {tr.t("reader.exactFrom", { raw: classified.raw, field: fieldLabel(tr, classified.sourceField) })}
        </span>
      </>
    );
  }
  if (classified.kind === "notExact") {
    return (
      <>
        {tr.t("reader.notExactFrom", { raw: classified.raw, field: fieldLabel(tr, classified.sourceField) })}
      </>
    );
  }
  return tr.t("reader.noDeclared");
}

export function EvidenceReaderContent({
  artifact,
  baseReaderHref,
  span,
  requested,
  provenance,
  tr = english,
}: {
  artifact: ArtifactVersion;
  baseReaderHref: string;
  span: SpanRange | null;
  requested: boolean;
  provenance?: EvidenceProvenance;
  /** The reader's language. Server pages of the local app omit it and get English. */
  tr?: Translator;
}) {
  const { t } = tr;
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
            {tr.maybe(`provenance.${resolvedProvenance}`) ?? provenanceBadge.label}
          </span>
          <span className="meta-badge">{t("reader.plainText")}</span>
        </p>

        <h1>{displayTitle}</h1>

        <p className="reader-source-url">
          <code>{artifact.source_url}</code>
        </p>

        {fictionalAddress ? (
          <p className="reader-fictional-note">
            {t("reader.fictional")}
          </p>
        ) : null}

        <dl className="reader-provenance-grid">
          <div className="provenance-item">
            <dt>{t("reader.declared")}</dt>
            <dd>{renderDeclaredDate(tr, artifact.declared)}</dd>
          </div>

          <div className="provenance-item">
            <dt>{t("reader.collected")}</dt>
            <dd>
              {artifact.provenance.collected_at !== null
                ? formatUtc(artifact.provenance.collected_at)
                : t("reader.unknown")}
            </dd>
          </div>
        </dl>

        <details className="metadata-disclosure">
          <summary>{t("reader.more")}</summary>
          <dl className="reader-provenance-grid">
            <div className="provenance-item">
              <dt>{t("reader.discoveryMethod")}</dt>
              <dd>{formatDiscoveryMethod(tr, artifact.provenance.discovery_method)}</dd>
            </div>

            <div className="provenance-item provenance-item-wide">
              <dt>{t("reader.requestedUrl")}</dt>
              <dd>
                {artifact.provenance.requested_url !== null ? (
                  <code>{artifact.provenance.requested_url}</code>
                ) : (
                  t("reader.unknown")
                )}
              </dd>
            </div>

            <div className="provenance-item">
              <dt>{t("reader.policy")}</dt>
              <dd>
                {artifact.provenance.source_policy !== null
                  ? `${artifact.provenance.source_policy.policy_id} (${artifact.provenance.source_policy.version})`
                  : t("reader.unknown")}
              </dd>
            </div>

            <div className="provenance-item">
              <dt>{t("reader.extraction")}</dt>
              <dd>
                {artifact.extraction !== null
                  ? `${artifact.extraction.name} (${artifact.extraction.version})`
                  : t("reader.unknown")}
              </dd>
            </div>

            <div className="provenance-item provenance-item-wide">
              <dt>{t("reader.digest")}</dt>
              <dd className="dossier-small-print">
                {artifact.text_digest !== null ? <code>{artifact.text_digest}</code> : t("reader.unknown")}
              </dd>
            </div>
          </dl>
        </details>
      </div>

      {highlightApplied && span !== null && highlightedText !== null ? (
        <section className="highlight-banner" aria-label={t("reader.highlighted")}>
          <p className="highlight-banner-text">
            <strong>
              {t("reader.highlightedRange", { start: span.start, end: span.end })}
            </strong>{" "}
            «{truncateCodePoints(highlightedText, 200)}»
          </p>
          <p className="highlight-banner-actions">
            <a href="#evidence-highlight" className="quote-link">
              {t("reader.jump")}
            </a>
            <span aria-hidden="true"> · </span>
            <Link href={baseReaderHref} className="quote-link">
              {t("reader.clear")}
            </Link>
          </p>
        </section>
      ) : requested ? (
        <section className="highlight-banner highlight-banner-warning" role="status">
          <p className="highlight-banner-text">
            {t("reader.invalidRange")}
          </p>
        </section>
      ) : null}

      <section className="reader-body-card" aria-label={t("reader.body")}>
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
