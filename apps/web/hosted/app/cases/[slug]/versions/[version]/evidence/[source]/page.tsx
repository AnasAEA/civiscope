import Link from "next/link";
import { notFound } from "next/navigation";
import { EvidenceExcerpt } from "@/components/ui/evidence-excerpt";
import { formatUtc } from "@/lib/investigation";
import { excerptAnchor } from "../../../../../../../components/publication";
import { Unavailable } from "../../../../../../../components/states";
import { versionHref } from "../../../../../../../lib/catalog";
import { hasLegacyDroughtLicence } from "../../../../../../../lib/legacy-drought-licence";
import { findCase } from "../../../../../../../lib/pages";

export const dynamic = "force-dynamic";
export const metadata = { title: "Stored evidence" };

export default async function EvidencePage({ params }: {
  params: Promise<{ slug: string; version: string; source: string }>;
}) {
  const { slug, version, source } = await params;
  const found = await findCase(slug, version);
  if (!found) return <Unavailable />;
  const fictional = found.investigation.material === "fictional";
  const artifact = found.version.sources.find(({ id }) => id === source);
  if (!artifact) notFound();
  const legacyLicence = hasLegacyDroughtLicence(found.investigation, found.version, artifact);
  const citations = new Map(found.version.relationships.flatMap(({ citations }) =>
    citations.filter((citation) => citation.source === source).map((citation) =>
      [excerptAnchor(citation.start, citation.end), citation] as const)
  ));
  return (
    <main id="main" tabIndex={-1} className="hosted-main hosted-evidence">
      <nav className="hosted-breadcrumb" aria-label="Breadcrumb">
        <Link href={versionHref(slug, found.version.number)}>← Back to V{found.version.number}</Link>
      </nav>
      <header className="hosted-case-header">
        <p className="hosted-kicker">
          {fictional ? "Fictional demonstration · " : null}{artifact.publisher} · Stored excerpts
        </p>
        <h1>{artifact.title}</h1>
        {fictional ? <p>Fictional source address <code>{artifact.url}</code></p>
          : <a href={artifact.url} rel="noreferrer">Read the original at {artifact.publisher} ↗</a>}
      </header>
      <dl className="hosted-provenance hosted-panel">
        <div><dt>Collected</dt><dd>{formatUtc(artifact.collected_at)}</dd></div>
        <div><dt>Publisher’s declared date</dt><dd>{artifact.declared_at ? formatUtc(artifact.declared_at) : "Undated"}</dd></div>
        {artifact.jurisdiction ? <div><dt>Jurisdiction</dt><dd>{artifact.jurisdiction}</dd></div> : null}
        {artifact.source_type ? <div><dt>Source type</dt><dd>{artifact.source_type}</dd></div> : null}
        <div><dt>Source policy</dt><dd><code>{artifact.policy}</code></dd></div>
        <div><dt>Text digest</dt><dd><code>{artifact.text_digest}</code></dd></div>
      </dl>
      <section className="hosted-section" aria-labelledby="published-excerpts">
        <h2 id="published-excerpts">Published excerpts</h2>
        {artifact.redistribution === "link_only" ? (
          <p className="hosted-note">
            Link-only reference: verbatim excerpts from this source are not redistributed in the
            public catalog. Inspect the original document directly at {artifact.publisher}.
          </p>
        ) : (
          <p className="hosted-note">Character ranges refer to the text stored at collection time. The excerpts below were checked against that copy.</p>
        )}
        {citations.size === 0 && artifact.redistribution !== "link_only" && <p>No excerpts were approved for this page.</p>}
        {[...citations].map(([anchor, cite]) => (
          <div id={anchor} tabIndex={-1} className="hosted-citation" key={anchor}>
            <EvidenceExcerpt sourceLabel={artifact.publisher} quote={cite.quote} highlight={cite.quote}
              meta={`Characters ${cite.start}–${cite.end}`} />
          </div>
        ))}
        {legacyLicence ? (
          <p className="hosted-note">Source text from {artifact.publisher} via GOV.UK, under the{" "}
            <a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/" rel="noreferrer">Open Government Licence v3.0</a>.</p>
        ) : fictional ? null : (
          <p className="hosted-note">
            Source attribution: {artifact.publisher}
            {artifact.license_name ? (
              artifact.license_url ? (
                <> — <a href={artifact.license_url} rel="noreferrer">{artifact.license_name}</a>.</>
              ) : (
                <> — {artifact.license_name}.</>
              )
            ) : "."}
          </p>
        )}
      </section>
    </main>
  );
}
