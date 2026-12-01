import { ArrowUpRight, ChevronRight } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";
import { Unavailable } from "../../../../../../../components/states";
import { versionHref } from "../../../../../../../lib/catalog";
import { excerptAnchor, formatDay, formatStated, hostOf } from "../../../../../../../lib/case-view";
import { hasLegacyDroughtLicence } from "../../../../../../../lib/legacy-drought-licence";
import { findCase } from "../../../../../../../lib/pages";

export const dynamic = "force-dynamic";
export const metadata = { title: "Saved page" };

const SOURCE_KIND: Record<string, string> = {
  institutional: "Institution", journalistic: "News site", scientific: "Research", open_data: "Open data",
  civil_society: "Civil society", legal_record: "Legal record", other: "Other",
};

export default async function EvidencePage({ params }: {
  params: Promise<{ slug: string; version: string; source: string }>;
}) {
  const { slug, version, source } = await params;
  const found = await findCase(slug, version);
  if (!found) return <Unavailable />;
  const { investigation } = found;
  const fictional = investigation.material === "fictional";
  const artifact = found.version.sources.find(({ id }) => id === source);
  if (!artifact) notFound();
  const legacyLicence = hasLegacyDroughtLicence(investigation, found.version, artifact);
  const lang = artifact.jurisdiction === "FR" ? "fr" : undefined;
  const citations = new Map(found.version.relationships.flatMap(({ citations }) =>
    citations.filter((citation) => citation.source === source).map((citation) =>
      [excerptAnchor(citation.start, citation.end), citation] as const)
  ));
  const back = versionHref(slug, found.version.number);
  const facts = [
    ["Date the page states", artifact.declared_at ? formatStated(artifact.declared_at) : "No date stated"],
    ["Saved by Civiscope", formatDay(artifact.collected_at)],
    ["Kind of source", artifact.source_type ? SOURCE_KIND[artifact.source_type] : "Not recorded"],
    ...(artifact.jurisdiction ? [["Jurisdiction", artifact.jurisdiction]] : []),
  ];

  return (
    <main id="main" tabIndex={-1} className="pb-24">
      <header className="border-b border-line">
        <div className="frame pb-12 pt-8 md:pt-10">
          <nav aria-label="Breadcrumb" className="text-sm text-fg-3">
            <ol className="flex flex-wrap items-center gap-2">
              <li><Link href="/cases" className="inline-flex min-h-11 items-center transition-colors hover:text-fg md:min-h-0">Investigations</Link></li>
              <li aria-hidden>/</li>
              <li><Link href={back} className="inline-flex min-h-11 items-center transition-colors hover:text-fg md:min-h-0">{investigation.title}, V{found.version.number}</Link></li>
              <li aria-hidden>/</li>
              <li><span aria-current="page" className="text-fg-2">{artifact.publisher}</span></li>
            </ol>
          </nav>
          <div className="mt-8 flex flex-wrap gap-2">
            <Badge variant="secondary">Saved copy</Badge>
            {fictional ? <Badge variant="outline">Fictional site</Badge> : null}
          </div>
          <h1 lang={lang} className="mt-5 max-w-[30ch] text-h2">{artifact.title}</h1>
          <p className="mt-4 text-lead text-fg-2">{artifact.publisher} · {hostOf(artifact.url)}</p>
          {fictional ? (
            <p className="mt-3 text-[15px] text-fg-3">Fictional source address {artifact.url}. It does not exist on the web.</p>
          ) : (
            <a href={artifact.url} rel="noreferrer" className="link mt-4 inline-flex items-center gap-1 text-[15px] font-medium">
              Read the original at {artifact.publisher} <ArrowUpRight aria-hidden className="size-4" />
            </a>
          )}
          <dl className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {facts.map(([label, value]) => (
              <Card key={label} className="gap-1.5 px-5 py-4">
                <dt className="text-[13px] font-medium text-muted-foreground">{label}</dt>
                <dd className="text-[17px] font-medium">{value}</dd>
              </Card>
            ))}
          </dl>
        </div>
      </header>

      <section aria-labelledby="published-excerpts" className="frame pt-14 md:pt-16">
        <p className="eyebrow">What does the saved copy say?</p>
        <h2 id="published-excerpts" className="mt-2 text-h3">Quoted passages</h2>
        <p className="mt-3 max-w-[75ch] text-[15px] leading-relaxed text-fg-2">
          {artifact.redistribution === "link_only"
            ? `Link-only reference: this source allows links only, so its words are not reproduced here. Read the original at ${artifact.publisher}.`
            : "Each passage is quoted exactly from the copy saved on the date above, and checked against it before publication."}
        </p>
        {citations.size === 0 && artifact.redistribution !== "link_only" ? (
          <Card className="mt-7 px-6 py-6"><p className="text-[15px] text-fg-2">No passage from this page is quoted in the case.</p></Card>
        ) : (
          <ol className="mt-7 grid gap-4">
            {[...citations].map(([anchor, citation]) => (
              <li key={anchor}>
                <figure id={anchor} tabIndex={-1} className="scroll-mt-28 rounded-xl border bg-card px-6 py-6 outline-none target:border-accent-strong target:ring-4 target:ring-accent/25">
                  <blockquote lang={lang} className="font-serif text-[18px] leading-[1.65] text-fg">
                    <mark className="rounded-sm bg-mark/70 px-0.5 text-fg">{citation.quote}</mark>
                  </blockquote>
                  <figcaption className="mt-4 text-[13px] text-fg-3">
                    {artifact.publisher}, characters {citation.start} to {citation.end} of the saved text
                  </figcaption>
                </figure>
              </li>
            ))}
          </ol>
        )}

        <div className="mt-10 grid gap-4 text-[15px] text-fg-2">
          {legacyLicence ? (
            <p>Source text from {artifact.publisher} via GOV.UK, under the{" "}
              <a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/" rel="noreferrer" className="link">Open Government Licence v3.0</a>.</p>
          ) : fictional ? null : (
            <p>
              Source attribution: {artifact.publisher}
              {artifact.license_name ? (
                artifact.license_url
                  ? <> — <a href={artifact.license_url} rel="noreferrer" className="link">{artifact.license_name}</a>.</>
                  : <> — {artifact.license_name}.</>
              ) : "."}
            </p>
          )}
          <details className="disclosure group">
            <summary className="inline-flex items-center gap-1.5 font-medium text-fg">
              <ChevronRight aria-hidden className="chev size-4" /> Technical record
            </summary>
            <dl className="mt-3 grid gap-2 text-[14px]">
              <div><dt className="inline text-fg-3">Collection rule: </dt><dd className="inline break-all">{artifact.policy}</dd></div>
              <div><dt className="inline text-fg-3">Fingerprint of the saved text: </dt><dd className="inline break-all">{artifact.text_digest}</dd></div>
            </dl>
          </details>
        </div>
      </section>
    </main>
  );
}
