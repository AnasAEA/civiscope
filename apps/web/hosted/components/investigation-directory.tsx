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
        return (
          <li className="sample-sheet published-entry" key={item.slug}>
            <div className="published-entry-meta">
              <span>V{current.number} · {current.sources.length} {current.sources.length === 1 ? "source" : "sources"}</span>
              <StatusBadge label={partial ? "Partial collection" : "Collection complete"} tone={partial ? "warn" : "ok"} />
            </div>
            <Heading><Link href={caseHref(item.slug)}>{item.title}</Link></Heading>
            <p className="published-entry-question">{item.question}</p>
            <p className="section-body">{item.summary}</p>
            <dl className="published-metrics" aria-label="Dossier evidence summary">
              <div><dt>Observed links</dt><dd>{current.relationships.filter(({basis}) => basis === "observed").length}</dd></div>
              <div><dt>Machine suggestions</dt><dd>{current.relationships.filter(({basis}) => basis === "machine_inferred").length}</dd></div>
              <div><dt>Highlighted quotes</dt><dd>{current.relationships.reduce((sum, relation) => sum + relation.citations.length, 0)}</dd></div>
              <div><dt>Noted limits</dt><dd>{current.limitations.length}</dd></div>
            </dl>
            <div className="published-entry-foot">
              <time dateTime={current.published_at}>Published {formatUtc(current.published_at)}</time>
              <Link href={caseHref(item.slug)} className="published-open-cta">Read the dossier →</Link>
            </div>
          </li>
        );
      })}
    </ul>
  );
}
