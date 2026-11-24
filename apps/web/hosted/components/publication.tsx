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

  return (
    <main id="main" className="hosted-main">
      <nav className="hosted-breadcrumb" aria-label="Breadcrumb"><Link href="/cases">← Investigations</Link></nav>
      <header className="hosted-case-header">
        <div className="hosted-tags">
          <StatusBadge label={partial ? "Partial collection" : "Collection complete"} tone={partial ? "warn" : "ok"} />
          <span>V{version.number}</span>
        </div>
        <p className="hosted-kicker">{investigation.title}</p>
        <h1>{investigation.question}</h1>
        <p>{investigation.summary}</p>
        <time dateTime={version.published_at}>Published {formatUtc(version.published_at)}</time>
      </header>
      <nav className="hosted-jumps" aria-label="On this page">
        <a href="#sources">Sources</a><a href="#findings">Findings</a>
        <a href="#coverage">Coverage</a>
        {version.requests?.items.length ? <a href="#public-evidence-requests">Evidence requests</a> : null}
        <a href="#history">Version history</a>
      </nav>
      <section className="hosted-section" aria-labelledby="sources">
        <header className="hosted-section-heading"><h2 id="sources">Collected sources</h2><span>{version.sources.length} pages</span></header>
        {publisherCount === 1 && (
          <p className="hosted-note">These pages record one publisher’s account. Independent verification needs independently collected evidence.</p>
        )}
        <ul className="hosted-source-list">
          {version.sources.map((source) => (
            <li className="hosted-panel" key={source.id}>
              <p className="hosted-kicker">{source.publisher} · {source.discovery === "seed" ? "Starting page" : `Found via ${source.discovery.replaceAll("_", " ")}`}</p>
              <h3><Link href={path(source.id)}>{source.title}</Link></h3>
              <p>Collected <time dateTime={source.collected_at}>{formatUtc(source.collected_at)}</time></p>
              <a href={source.url} rel="noreferrer">Original source ↗</a>
            </li>
          ))}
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
                <h3>{observed ? "Observed connections" : "Machine suggestions"}</h3>
                <p className="hosted-note">{observed
                  ? "Links and shared wording recorded directly from the retrieved pages."
                  : "Passages flagged for further reading. Similar wording can come from templates or repeated reporting."}</p>
                {relationships.length === 0 && <p>No findings of this kind were published.</p>}
                {relationships.map((item) => (
                  <details className="hosted-finding" key={item.id}>
                    <summary>
                      <strong>{relationshipLabels[item.kind]}</strong>
                      <span>{title.get(item.from)} <span aria-hidden="true">·</span> {title.get(item.to)}</span>
                    </summary>
                    <p className="hosted-note">Method · {item.method}</p>
                    {item.citations.map((cite) => (
                      <div key={`${cite.source}-${cite.start}-${cite.end}`}>
                        <EvidenceExcerpt sourceLabel={title.get(cite.source) ?? "Stored source"} quote={cite.quote} />
                        <a href={`${path(cite.source)}#${excerptAnchor(cite.start, cite.end)}`}>Open highlighted evidence</a>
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
      </section>
      <section className="hosted-section" aria-labelledby="public-evidence-requests">
        <h2 id="public-evidence-requests">Evidence requests</h2>
        {version.requests === null ? (
          <p className="hosted-note">Evidence requests are unavailable for this publication.</p>
        ) : version.requests.items.length === 0 ? (
          <p>No evidence requests were approved for this version.</p>
        ) : (
          <>
            <p>These requests describe gaps in the published evidence. Contributions require a signed-in account and an invitation.</p>
            <ul className="evidence-request-list">
            {version.requests.items.map((request, index) => (
              <li key={`${request.kind}-${index}`}>
                <EvidenceRequestCard title={EVIDENCE_REQUEST_LABELS[request.kind]} gap={request.gap} kind={request.kind} heading="h3">
                  <div>
                    <strong>Supporting evidence</strong>
                    {request.sources.length ? (
                      <ul>{request.sources.map((id) => <li key={id}><Link href={path(id)}>{title.get(id)}</Link></li>)}</ul>
                    ) : <p>No supporting source is stored in this publication.</p>}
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
          </>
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
            {version.corrections.some(({ state }) => state === "included") ? (
              <p className="hosted-note">A reviewer’s correction applies to a specific finding. The dossier remains unendorsed.</p>
            ) : null}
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
