import Link from "next/link";
import { Suspense } from "react";

import {
  DossierGlimpse,
  EditorialArchitecture,
  EditorialHero,
  EditorialWorkflow,
} from "@/components/ui/editorial-home";
import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import { formatUtc } from "@/lib/investigation";
import { caseHref, evidenceHref, getCatalog } from "../lib/catalog";
import { relationshipLabels } from "../lib/diff";

export const dynamic = "force-dynamic";

const HERO_BADGES = [
  { label: "Quotes linked to saved sources", tone: "observed" as const },
  { label: "Observed evidence separated from machine suggestions", tone: "inferred" as const },
  { label: "Every version kept on record", tone: "info" as const },
] as const;

const STEPS = [
  {
    number: "01",
    status: "Public sources",
    statusTone: "live" as const,
    title: "Open an investigation",
    body: "Start with the question, see which public pages were gathered within the approved scope, and check what lay outside the search.",
  },
  {
    number: "02",
    status: "Saved passages",
    statusTone: "live" as const,
    title: "Check the evidence",
    body: "Follow any highlighted quote to the saved page it came from. Observed links and shared passages stay separate from machine suggestions.",
  },
  {
    number: "03",
    status: "Version history",
    statusTone: "live" as const,
    title: "Compare versions",
    body: "Inspect coverage limits, see what evidence is still missing, and compare released versions when new sources or reviewer corrections are published.",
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
        label: seed ? "Starting source excerpt" : "Collected source excerpt",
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
        const publisherCount = new Set(current.sources.map(({ publisher }) => publisher)).size;
        const observedCount = current.relationships.filter(({ basis }) => basis === "observed").length;
        const inferredCount = current.relationships.filter(({ basis }) => basis === "machine_inferred").length;
        const citationCount = current.relationships.reduce((sum, rel) => sum + rel.citations.length, 0);

        return (
          <li className="sample-sheet published-entry" key={item.slug}>
            <div className="published-entry-meta">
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
            <h3><Link href={caseHref(item.slug)}>{item.title}</Link></h3>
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

export default function Home() {
  return (
    <main id="main" className="home-main">
      <EditorialHero
        kicker="Collective citizen vigilance · Adopt AI Paris 2026"
        lead="You encounter information that raises questions. Civiscope helps you examine the saved sources, see what is directly recorded versus suggested by software, and check what is still missing."
        badges={HERO_BADGES}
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
            <p className="section-kicker">Public dossiers</p>
            <h2 id="directory-title" className="section-heading">Published investigations</h2>
            <p className="section-body">
              Read the dossier, check the quoted passages in each saved source, or compare released versions.
            </p>
          </div>
          <Suspense fallback={<StatePanel kind="loading" title="Loading published investigations" description="Reading the publication catalog." />}>
            <Directory />
          </Suspense>
        </div>
      </section>

      <EditorialWorkflow
        description="Each dossier brings the saved sources, their coverage limits, and their version history together."
        steps={STEPS}
      />

      <EditorialArchitecture missionHref="/mission" />
    </main>
  );
}
