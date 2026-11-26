import Link from "next/link";
import { EvidenceRequestCard } from "@/components/evidence-request-card";
import { EvidenceExcerpt } from "@/components/ui/evidence-excerpt";
import { StatusBadge } from "@/components/ui/status-badge";
import { VersionDiffCard } from "@/components/ui/version-diff-card";
import { EVIDENCE_REQUEST_LABELS } from "@/lib/evidence-requests";
import { formatUtc } from "@/lib/investigation";
import { evidenceHref, versionHref } from "../lib/catalog";
import type { Investigation, Publication } from "../lib/catalog-contract";
import { workspaceConfig } from "../lib/workspace-config";
import { publicDiff, relationshipLabels } from "../lib/diff";

export function excerptAnchor(start: number, end: number) {
  return `quote-${start}-${end}`;
}

const correctionLabels = {
  reject: "Relationship rejected",
  supersede: "Correction superseded",
  withdraw: "Correction withdrawn",
};

function describeMethod(kind: Publication["relationships"][number]["kind"]): string {
  if (kind === "explicit_hyperlink") {
    return "Direct hyperlink recorded in the collected page’s text.";
  }
  if (kind === "shared_text") {
    return "Identical word-for-word passage found in both saved pages.";
  }
  if (kind === "topical_similarity") {
    return "Matched on shared terms (automated lexical suggestion — not proof of agreement or shared origin).";
  }
  if (kind === "same_assertion") {
    return "Flagged as a possible shared claim by automated comparison (requires human reading).";
  }
  return "Flagged as a possible contrasting passage by automated comparison (requires human reading).";
}

function summarizeSourceScope(sources: Publication["sources"]): {
  hosts: string[];
  policies: string[];
} {
  const hosts = new Set<string>();
  const policies = new Set<string>();
  for (const source of sources) {
    policies.add(source.policy);
    try {
      const parsed = new URL(source.url);
      const segments = parsed.pathname.split("/").filter(Boolean);
      const prefix = segments.length > 0 ? `/${segments[0]}/` : "/";
      hosts.add(`${parsed.hostname}${prefix}`);
    } catch {
      hosts.add(source.url);
    }
  }
  return { hosts: [...hosts], policies: [...policies] };
}

export function PublicDossier({ investigation, version, previous }: {
  investigation: Investigation;
  version: Publication;
  previous?: Publication;
}) {
  const path = (source: string) => evidenceHref(investigation.slug, version.number, source);
  const title = new Map(version.sources.map(({ id, title }) => [id, title]));
  const publisherCount = new Set(version.sources.map(({ publisher }) => publisher)).size;
  const partial = version.status === "partial";
  const fictional = investigation.material === "fictional";
  const publicRequests = !fictional && workspaceConfig()?.publicRequests;
  const requestComparisonUnavailable = !previous?.requests || !version.requests;
  const observedList = version.relationships.filter((entry) => entry.basis === "observed");
  const inferredList = version.relationships.filter((entry) => entry.basis === "machine_inferred");
  const citationCount = version.relationships.reduce((sum, entry) => sum + entry.citations.length, 0);
  const scopeSummary = summarizeSourceScope(version.sources);

  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <nav className="hosted-breadcrumb" aria-label="Breadcrumb"><Link href="/cases">← Investigations</Link></nav>
      <header className="hosted-case-header">
        <div className="hosted-tags">
          {fictional ? <StatusBadge label="Fictional demonstration" tone="warn" /> : null}
          <StatusBadge
            label={partial ? "Partial collection" : "Scoped crawl finished"}
            tone={partial ? "warn" : "neutral"}
          />
          <StatusBadge
            label={`${version.sources.length} ${version.sources.length === 1 ? "page" : "pages"} · ${publisherCount} ${publisherCount === 1 ? "publisher" : "publishers"}`}
            tone={publisherCount === 1 ? "warn" : "info"}
          />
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
        {version.requests?.items.length ? <a href="#public-evidence-requests">Evidence requests</a> : null}
        <a href="#history">Version history (Version {version.number})</a>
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
                  {!fictional ? <a href={source.url} rel="noreferrer">Original source ↗</a> : null}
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
                  ? "Links and shared wording recorded directly from the retrieved pages. Recording a quote or link shows what the document contained, not that its claims are true."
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
                    <p className="hosted-note">{describeMethod(item.kind)}</p>
                    <details className="hosted-method-disclosure">
                      <summary>Technical method details</summary>
                      <p className="hosted-note">Method identifier · <code>{item.method}</code></p>
                    </details>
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
        <div className="hosted-panel hosted-scope-summary">
          <p className="hosted-note">
            <strong>Checked source scope:</strong> {scopeSummary.hosts.join(", ")} ({version.sources.length} collected{" "}
            {version.sources.length === 1 ? "page" : "pages"} from {publisherCount}{" "}
            {publisherCount === 1 ? "publisher" : "publishers"}; policy <code>{scopeSummary.policies.join(", ")}</code>).
            Links outside this approved scope are not fetched during the run.
          </p>
        </div>
        <ul className="hosted-notes">{version.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}</ul>
      </section>
      <section className="hosted-section" aria-labelledby="public-evidence-requests">
        <h2 id="public-evidence-requests">Evidence requests</h2>
        {version.requests === null ? (
          <div className="hosted-panel hosted-request-empty">
            <p className="hosted-note">Evidence requests are unavailable for this publication.</p>
            <p className="hosted-subnote">
              When calls for missing evidence are published with a dossier, specific gaps (such as an unretrieved primary
              document, a date discrepancy, or the need for a source outside the original publisher) appear here.
              Submitting candidate sources requires an authorized invitation in the investigation workspace, and
              collecting a submitted source never validates a claim automatically.
            </p>
          </div>
        ) : version.requests.items.length === 0 ? (
          <p>No evidence requests were approved for this version.</p>
        ) : (
          <>
            <p>{fictional
              ? "These requests and candidate sources come from the fictional demonstration."
              : "These requests describe gaps in the published evidence. Contributions are by invitation."}</p>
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
                      <strong>Candidate evidence received</strong>
                      <ul>{request.candidates.map((id) => <li key={id}><Link href={path(id)}>{title.get(id)}</Link></li>)}</ul>
                    </div>
                  ) : null}
                  {publicRequests && request.ref && request.gap === "open" ? (
                    <Link className="quote-link" href={`/workspace/contribute/${request.ref}`}>I have an invitation</Link>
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
