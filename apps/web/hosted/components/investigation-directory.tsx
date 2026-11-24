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
        const openRequests = current.requests?.items.filter(({ gap }) => gap === "open").length ?? 0;
        return (
          <li className="sample-sheet published-entry" key={item.slug}>
            <div className="published-entry-meta">
              <span>V{current.number} · {current.sources.length} {current.sources.length === 1 ? "source" : "sources"}</span>
              <StatusBadge label={partial ? "Partial collection" : "Collection complete"} tone={partial ? "warn" : "ok"} />
            </div>
            <Heading><Link href={caseHref(item.slug)}>{item.title}</Link></Heading>
            <p className="section-body">{item.summary}</p>
            {openRequests ? (
              <Link href={`${caseHref(item.slug)}#public-evidence-requests`}>
                {openRequests} open evidence {openRequests === 1 ? "request" : "requests"}
              </Link>
            ) : null}
            <time dateTime={current.published_at}>Published {formatUtc(current.published_at)}</time>
          </li>
        );
      })}
    </ul>
  );
}
