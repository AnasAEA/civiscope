import Link from "next/link";
import { Suspense } from "react";
import { formatUtc } from "@/lib/investigation";
import { StatusBadge } from "@/components/ui/status-badge";
import { caseHref, getCatalog } from "../lib/catalog";

export const dynamic = "force-dynamic";

async function Directory() {
  const catalog = await getCatalog();
  if (!catalog) {
    return (
      <section className="hosted-section hosted-panel" role="alert">
        <h2>Publications temporarily unavailable</h2>
        <p>The publication catalog could not be read. Please try again shortly.</p>
      </section>
    );
  }
  return (
      <section className="hosted-section" aria-labelledby="directory-title">
        <header className="hosted-section-heading">
          <h2 id="directory-title">Published investigations</h2>
          <span>{catalog.investigations.length} listed</span>
        </header>
        {catalog.investigations.length === 0 ? (
          <p className="hosted-panel">No investigations have been approved for publication yet.</p>
        ) : (
          <ul className="hosted-directory">
            {catalog.investigations.map((item) => {
              const current = item.versions[item.versions.length - 1];
              return (
                <li className="hosted-panel hosted-case" key={item.slug}>
                  <div>
                    <p className="hosted-kicker">V{current.number} · {current.sources.length} sources</p>
                    <h3><Link href={caseHref(item.slug)}>{item.title}</Link></h3>
                    <p>{item.summary}</p>
                    <time dateTime={current.published_at}>Published {formatUtc(current.published_at)}</time>
                  </div>
                  <StatusBadge label={current.status === "partial" ? "Partial collection" : "Collection complete"}
                    tone={current.status === "partial" ? "warn" : "ok"} />
                </li>
              );
            })}
          </ul>
        )}
      </section>
  );
}

export default function Home() {
  return (
    <main id="main" className="hosted-main">
      <section className="hosted-hero">
        <h1>Follow the evidence.</h1>
        <p>Explore public investigations through the sources they collected, the passages they cite,
          and the questions they leave open.</p>
        <a className="hosted-button" href="#investigations">Browse investigations</a>
      </section>
      <div id="investigations">
        <Suspense fallback={<p className="hosted-section" role="status">Loading published investigations…</p>}>
          <Directory />
        </Suspense>
      </div>
    </main>
  );
}
