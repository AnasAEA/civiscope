import Link from "next/link";
import { Suspense } from "react";

import { DossierGlimpse, EditorialHero, EditorialWorkflow } from "@/components/ui/editorial-home";
import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import { caseHref, evidenceHref, getCatalog } from "../lib/catalog";
import { relationshipLabels } from "../lib/diff";

export const dynamic = "force-dynamic";

const STEPS = [
  {
    number: "01",
    title: "Open an investigation",
    body: "Start with the question and see which sources were collected and what the collection could cover.",
  },
  {
    number: "02",
    title: "Check the evidence",
    body: "Follow highlighted quotations to their source. Observed connections and machine suggestions have separate labels.",
  },
  {
    number: "03",
    title: "Follow changes",
    body: "Read past releases and compare what changed when a new version or a correction is published.",
  },
] as const;

async function Preview() {
  const catalog = await getCatalog();
  const investigation = catalog?.investigations[0];
  if (!investigation) {
    return (
      <StatePanel
        kind={catalog ? "empty" : "failed"}
        title={catalog ? "No investigation preview yet" : "Investigation preview unavailable"}
        description={catalog ? "The first published case will appear here." : "Please try again shortly."}
      />
    );
  }

  const version = investigation.versions[investigation.versions.length - 1];
  const seed = version.sources.find((source) => source.discovery === "seed");
  const source = seed ?? version.sources[0];
  const observed = version.relationships.find(({ basis }) => basis === "observed");
  const inferred = version.relationships.find(({ basis }) => basis === "machine_inferred");
  const limit = new Set(version.sources.map(({ publisher }) => publisher)).size === 1
    ? "These pages represent one publisher’s account."
    : "See the dossier for sources and collection limits.";

  return (
    <DossierGlimpse
      label={`Preview of ${investigation.title}`}
      caption="Published investigation"
      tag={`Version ${version.number}`}
      source={{
        label: seed ? "Starting source" : "Collected source",
        headline: <Link href={evidenceHref(investigation.slug, version.number, source.id)}>{source.title}</Link>,
        meta: source.publisher,
      }}
      findings={[
        ...(inferred ? [{
          tone: "amber" as const,
          title: relationshipLabels[inferred.kind],
          label: "Machine suggestion",
          body: "Civiscope flagged a possible connection for readers to examine in the dossier.",
        }] : []),
        ...(observed ? [{
          tone: "teal" as const,
          title: relationshipLabels[observed.kind],
          label: "Observed",
          body: observed.kind === "explicit_hyperlink"
            ? `A collected page links to ${version.sources.find(({ id }) => id === observed.to)?.title}.`
            : "A passage appears verbatim in more than one collected page.",
        }] : []),
      ]}
      footer={
        <>
          {limit} <Link className="glimpse-link" href={caseHref(investigation.slug)}>Open the investigation</Link>
        </>
      }
    />
  );
}

async function Directory() {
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
            <h3><Link href={caseHref(item.slug)}>{item.title}</Link></h3>
            <p className="section-body">{item.summary}</p>
            <time dateTime={current.published_at}>Published {formatUtc(current.published_at)}</time>
          </li>
        );
      })}
    </ul>
  );
}

export default function Home() {
  return (
    <main id="main" className="home-main">
      <EditorialHero
        lead="Explore published investigations. Compare collected sources, see observed connections and machine suggestions, and check the limits of the evidence."
        primary={{ href: "#investigations", label: "Explore investigations" }}
        preview={
          <Suspense fallback={<StatePanel kind="loading" title="Loading investigation preview" description="Reading the latest publication." />}>
            <Preview />
          </Suspense>
        }
      />

      <section id="investigations" className="editorial-section" aria-labelledby="directory-title">
        <div className="editorial-split">
          <div className="editorial-intro">
            <h2 id="directory-title" className="section-heading">Published investigations</h2>
            <p className="section-body">Read the dossier, check the original sources, or revisit an earlier release.</p>
          </div>
          <Suspense fallback={<StatePanel kind="loading" title="Loading published investigations" description="Reading the publication catalog." />}>
            <Directory />
          </Suspense>
        </div>
      </section>

      <EditorialWorkflow
        description="Each dossier brings the evidence, its limits, and its history together."
        steps={STEPS}
      />
    </main>
  );
}
