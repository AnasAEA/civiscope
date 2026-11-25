import Link from "next/link";
import { notFound } from "next/navigation";

import { EVIDENCE_REQUEST_LABELS } from "@/lib/evidence-requests";
import { getCatalog, versionHref } from "../../../../lib/catalog";
import { PUBLIC_REQUEST_REF } from "../../../../lib/catalog-contract";
import { workspaceConfig } from "../../../../lib/workspace-config";
import { Workspace } from "../../workspace";

export const dynamic = "force-dynamic";
export const metadata = { title: "Contribute evidence" };

const guidance = {
  missing_primary_source: "Look for the original document, statement or record behind the saved sources.",
  inaccessible_document: "Look for an accessible copy of the document from its publisher or a trusted archive.",
  conflicting_publication_date: "Look for a source that records when the material was first published.",
  insufficient_independent_corroboration: "Look for a source with independent reporting or primary evidence.",
};

export default async function ContributionPage({ params }: { params: Promise<{ ref: string }> }) {
  const config = workspaceConfig();
  const { ref } = await params;
  if (!config?.publicRequests || !PUBLIC_REQUEST_REF.test(ref)) notFound();
  const catalog = await getCatalog();
  for (const investigation of catalog?.investigations ?? []) {
    if (investigation.material !== "live") continue;
    const version = investigation.versions.at(-1);
    const item = version?.requests?.items.find((request) => request.ref === ref);
    if (!item || !version) continue;
    const caseHref = `${versionHref(investigation.slug, version.number)}#public-evidence-requests`;
    return (
      <main id="main" className="hosted-main">
        <nav className="hosted-breadcrumb" aria-label="Breadcrumb"><Link href={caseHref}>Return to the public dossier</Link></nav>
        <header className="hosted-case-header">
          <p className="hosted-kicker">{investigation.title} · Version {version.number}</p>
          <h1>{EVIDENCE_REQUEST_LABELS[item.kind]}</h1>
          <p>{guidance[item.kind]}</p>
          <p>Contributions are by invitation. Sign in with the account named by the person who invited you.</p>
        </header>
        <Workspace config={config.firebase} writes={config.writes} publicRequest={{ ref, caseHref }} />
      </main>
    );
  }
  notFound();
}
