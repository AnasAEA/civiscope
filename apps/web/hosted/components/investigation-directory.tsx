import Link from "next/link";

import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import { caseHref, getCatalog } from "../lib/catalog";

export async function InvestigationDirectory({ heading: Heading = "h3" }: { heading?: "h2" | "h3" }) {
  const catalog = await getCatalog();
  if (!catalog) {
    return (
      <StatePanel
        kind="failed"
        title="Publications temporarily unavailable"
        description="The publication catalog could not be read. Please try again shortly."
      />
    );
  }
  if (catalog.investigations.length === 0) {
    return (
      <StatePanel
        kind="empty"
        title="No published investigations"
        description="No investigations have been approved for publication yet."
      />
    );
  }

  return (
    <ul className="published-list">
      {catalog.investigations.map((item) => {
        const current = item.versions[item.versions.length - 1];
        const partial = current.status === "partial";
        const publisherCount = new Set(current.sources.map(({ publisher }) => publisher)).size;
        const openRequests = current.requests?.items.filter(({ gap }) => gap === "open").length ?? 0;
        const observedCount = current.relationships.filter(({ basis }) => basis === "observed").length;
        const inferredCount = current.relationships.filter(({ basis }) => basis === "machine_inferred").length;
        const citationCount = current.relationships.reduce((sum, rel) => sum + rel.citations.length, 0);

        return (
          <li className="sample-sheet published-entry" key={item.slug}>
            <div className="published-entry-meta">
              {item.material === "fictional" ? <StatusBadge label="Fictional demonstration" tone="warn" /> : null}
              <span>
                Version {current.number} · {current.sources.length}{" "}
                {current.sources.length === 1 ? "source" : "sources"} · {publisherCount}{" "}
                {publisherCount === 1 ? "publisher" : "publishers"}
              </span>
              <StatusBadge
                label={partial ? "Partial collection" : "Scoped crawl finished"}
                tone={partial ? "warn" : "neutral"}
              />
            </div>
            <Heading><Link href={caseHref(item.slug)}>{item.title}</Link></Heading>
            <p className="published-entry-question">{item.question}</p>
            <p className="section-body">{item.summary}</p>
            <dl className="published-metrics" aria-label="Dossier evidence summary">
              <div>
                <dt>Observed links</dt>
                <dd>{observedCount}</dd>
              </div>
              <div>
                <dt>Machine suggestions</dt>
                <dd>{inferredCount}</dd>
              </div>
              <div>
                <dt>Highlighted quotes</dt>
                <dd>{citationCount}</dd>
              </div>
              <div>
                <dt>Noted limits</dt>
                <dd>{current.limitations.length}</dd>
              </div>
            </dl>
            {openRequests ? (
              <Link href={`${caseHref(item.slug)}#public-evidence-requests`}>
                {openRequests} open evidence {openRequests === 1 ? "request" : "requests"}
              </Link>
            ) : null}
            <div className="published-entry-foot">
              <time dateTime={current.published_at}>Published {formatUtc(current.published_at)}</time>
              <Link href={caseHref(item.slug)} className="published-open-cta">
                Read the dossier →
              </Link>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
