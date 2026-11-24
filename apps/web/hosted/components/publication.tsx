import Link from "next/link";
import { EvidenceRequestCard } from "@/components/evidence-request-card";
import { EvidenceExcerpt } from "@/components/ui/evidence-excerpt";
import { StatusBadge } from "@/components/ui/status-badge";
import { VersionDiffCard } from "@/components/ui/version-diff-card";
import { EVIDENCE_REQUEST_LABELS } from "@/lib/evidence-requests";
import { formatUtc } from "@/lib/investigation";
import { evidenceHref, versionHref } from "../lib/catalog";
import type { Investigation, Publication } from "../lib/catalog-contract";
import { publicDiff, relationshipLabels } from "../lib/diff";

export function excerptAnchor(start: number, end: number) {
  return `quote-${start}-${end}`;
}

const correctionLabels = {
  reject: "Relationship rejected",
  supersede: "Correction superseded",
  withdraw: "Correction withdrawn",
};

export function PublicDossier({ investigation, version, previous }: {
  investigation: Investigation;
  version: Publication;
  previous?: Publication;
}) {
  const path = (source: string) => evidenceHref(investigation.slug, version.number, source);
  const title = new Map(version.sources.map(({ id, title }) => [id, title]));
  const publisherCount = new Set(version.sources.map(({ publisher }) => publisher)).size;
  const partial = version.status === "partial";
  const requestComparisonUnavailable = !previous?.requests || !version.requests;
  const observedList = version.relationships.filter((entry) => entry.basis === "observed");
  const inferredList = version.relationships.filter((entry) => entry.basis === "machine_inferred");
  const citationCount = version.relationships.reduce((sum, entry) => sum + entry.citations.length, 0);

  return (
    <main id="main" className="hosted-main">
      <nav className="hosted-breadcrumb" aria-label="Breadcrumb"><Link href="/cases">← Investigations</Link></nav>
      <header className="hosted-case-header">
        <div className="hosted-tags">
          <StatusBadge label={partial ? "Partial collection" : "Collection complete"} tone={partial ? "warn" : "ok"} />
          <StatusBadge label={`Version ${version.number}`} tone="info" />
        </div>
        <p className="hosted-kicker">{investigation.title}</p>
        <h1>{investigation.question}</h1>
        <p>{investigation.summary}</p>
        <div className="hosted-meta-strip">
          <time dateTime={version.published_at}>Published {formatUtc(version.published_at)}</time>
          <span aria-hidden="true">·</span>
          <span>{version.sources.length} collected {version.sources.length === 1 ? "source" : "sources"}</span>
          <span aria-hidden="true">·</span>
          <span>{observedList.length} observed {observedList.length === 1 ? "link" : "links"}</span>
          <span aria-hidden="true">·</span>
          <span>{inferredList.length} machine {inferredList.length === 1 ? "suggestion" : "suggestions"}</span>
          <span aria-hidden="true">·</span>
          <span>{citationCount} highlighted {citationCount === 1 ? "quote" : "quotes"}</span>
        </div>
      </header>
      <nav className="hosted-jumps" aria-label="On this page">
        <a href="#sources">Sources ({version.sources.length})</a>
        <a href="#findings">Findings ({version.relationships.length})</a>
        <a href="#coverage">Coverage &amp; gaps ({version.limitations.length})</a>
        <a href="#history">Version history (V{version.number})</a>
      </nav>
      <section className="hosted-section" aria-labelledby="sources">
        <header className="hosted-section-heading"><h2 id="sources">Collected sources</h2><span>{version.sources.length} pages</span></header>
        {publisherCount === 1 && (
          <p className="hosted-note hosted-banner-note">
            These pages record one publisher’s account. Independent verification needs independently collected evidence.
          </p>
        )}
        <ul className="hosted-source-list">
          {version.sources.map((source) => {
            const isSeed = source.discovery === "seed";
            return (
              <li className={`hosted-panel hosted-source-card ${isSeed ? "hosted-source-card--seed" : ""}`} key={source.id}>
                <div className="hosted-source-top">
                  <p className="hosted-kicker">
                    {source.publisher} · {isSeed ? "Starting page" : `Found via ${source.discovery.replaceAll("_", " ")}`}
                  </p>
                  <StatusBadge label={isSeed ? "Starting source" : "Linked source"} tone={isSeed ? "info" : "neutral"} />
                </div>
                <h3><Link href={path(source.id)}>{source.title}</Link></h3>
                <p className="hosted-source-dates">
                  <span>Collected <time dateTime={source.collected_at}>{formatUtc(source.collected_at)}</time></span>
                  {source.declared_at ? (
                    <span> · Declared <time dateTime={source.declared_at}>{formatUtc(source.declared_at)}</time></span>
                  ) : null}
                </p>
                <div className="hosted-source-links">
                  <Link href={path(source.id)} className="quote-link">Read saved excerpts</Link>
                  <a href={source.url} rel="noreferrer">Original source ↗</a>
                </div>
              </li>
            );
          })}
        </ul>
      </section>
      <section className="hosted-section" aria-labelledby="findings">
        <h2 id="findings">Findings</h2>
        <div className="hosted-findings">
          {(["observed", "machine_inferred"] as const).map((basis) => {
            const observed = basis === "observed";
            const relationships = version.relationships.filter((entry) => entry.basis === basis);
            return (
              <section key={basis} aria-label={observed ? "Observed connections" : "Machine suggestions"}>
                <div className="hosted-finding-col-head">
                  <h3>{observed ? "Observed connections" : "Machine suggestions"}</h3>
                  <StatusBadge
                    label={observed ? `${relationships.length} observed` : `${relationships.length} suggested`}
                    tone={observed ? "observed" : "inferred"}
                  />
                </div>
                <p className="hosted-note">{observed
                  ? "Links and shared wording recorded directly from the retrieved pages."
                  : "Passages flagged for further reading. Similar wording can come from templates or repeated reporting."}</p>
                {relationships.length === 0 && <p>No findings of this kind were published.</p>}
                {relationships.map((item) => (
                  <details
                    className={`hosted-finding ${observed ? "hosted-finding--observed" : "hosted-finding--inferred"}`}
                    key={item.id}
                  >
                    <summary>
                      <div className="hosted-finding-summary-top">
                        <strong>{relationshipLabels[item.kind]}</strong>
                        <StatusBadge
                          label={observed ? "Observed" : "Machine suggestion"}
                          tone={observed ? "observed" : "inferred"}
                        />
                      </div>
                      <span>{title.get(item.from)} <span aria-hidden="true">→</span> {title.get(item.to)}</span>
                    </summary>
                    <p className="hosted-note">Method · <code>{item.method}</code></p>
                    {item.citations.map((cite) => (
                      <div key={`${cite.source}-${cite.start}-${cite.end}`}>
                        <EvidenceExcerpt
                          sourceLabel={title.get(cite.source) ?? "Stored source"}
                          quote={cite.quote}
                        />
                        <a className="quote-link" href={`${path(cite.source)}#${excerptAnchor(cite.start, cite.end)}`}>
                          Open highlighted evidence
                        </a>
                      </div>
                    ))}
                  </details>
                ))}
              </section>
            );
          })}
        </div>
      </section>
      <section className="hosted-section" aria-labelledby="coverage">
        <h2 id="coverage">Coverage and open questions</h2>
        <ul className="hosted-notes">{version.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}</ul>
        <h3>Evidence requests</h3>
        {version.requests === null ? (
          <div className="hosted-panel hosted-request-empty">
            <p className="hosted-note">Evidence requests are unavailable for this publication.</p>
            <p className="hosted-subnote">
              When calls for missing evidence are published with a dossier, specific gaps (such as a missing primary
              document, a date discrepancy, or the need for an independent source) appear here so contributors know what to
              look for.
            </p>
          </div>
        ) : version.requests.items.length === 0 ? (
          <p>No evidence requests were approved for this version.</p>
        ) : (
          <ul className="evidence-request-list">
            {version.requests.items.map((request, index) => (
              <li key={`${request.kind}-${index}`}>
                <EvidenceRequestCard title={EVIDENCE_REQUEST_LABELS[request.kind]} gap={request.gap} kind={request.kind} heading="h4">
                  <div>
                    <strong>Supporting evidence</strong>
                    <ul>{request.sources.map((id) => <li key={id}><Link href={path(id)}>{title.get(id)}</Link></li>)}</ul>
                  </div>
                  {request.candidates.length > 0 ? (
                    <div>
                      <strong>Candidate evidence</strong>
                      <ul>{request.candidates.map((id) => <li key={id}><Link href={path(id)}>{title.get(id)}</Link></li>)}</ul>
                    </div>
                  ) : null}
                </EvidenceRequestCard>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="hosted-section" aria-labelledby="history">
        <h2 id="history">Version history</h2>
        <ol className="hosted-versions">
          {investigation.versions.map((item) => (
            <li key={item.number}><Link href={versionHref(investigation.slug, item.number)}
              aria-current={item.number === version.number ? "page" : undefined}>
              V{item.number} · {formatUtc(item.published_at)}
            </Link></li>
          ))}
        </ol>
        {previous && (
          <>
            <VersionDiffCard versionLabel={`V${version.number}`} previousLabel={`V${previous.number}`}
              statusLabel="Approved public versions" items={publicDiff(previous, version)}
              emptyMessage="No changes detected in the published material available for comparison." />
            {requestComparisonUnavailable ? (
              <p className="hosted-note">Evidence requests could not be compared between these publications.</p>
            ) : null}
          </>
        )}
        <h3>Corrections</h3>
        {version.corrections.length === 0 ? <p className="hosted-note">No corrections published for this version.</p> : (
          <ul className="hosted-notes">{version.corrections.map((correction, index) => (
            <li key={`${correction.at}-${index}`}>
              {correctionLabels[correction.action]} for V{correction.target} · {correction.state === "included" ? "Applied to this publication" : "Recorded"}
              {correction.note && <p>{correction.note}</p>}
            </li>
          ))}</ul>
        )}
        <p className="hosted-note">Machine version <code>{version.machine_id}</code></p>
      </section>
    </main>
  );
}
