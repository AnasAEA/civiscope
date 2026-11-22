import Link from "next/link";
import { redirect } from "next/navigation";

import { StatusBadge } from "@/components/ui";
import { getDemoVersion } from "@/lib/demo-api";
import { demoRole, requireLocalDemo } from "@/lib/demo-session";
import { formatUtc } from "@/lib/investigation";

import { EvidenceNeeded } from "../../evidence-needed";
import { DemoError, PublicationDiff, PublishedDossier } from "../../presentation";

export default async function PublicationPage({ params }: PageProps<"/demo/version/[recordId]">) {
  const config = await requireLocalDemo();
  const role = await demoRole(config);
  if (!role) {
    redirect("/demo");
  }

  const { recordId } = await params;
  const token = config.bundle.principals[role].credential;
  const result = await getDemoVersion(config, token, recordId);
  const previous = result.ok && result.data.previousId
    ? await getDemoVersion(config, token, result.data.previousId) : null;

  return (
    <>
      <nav className="page-nav" aria-label="Breadcrumb">
        <Link href="/demo#history" className="back-link">Publication history</Link>
      </nav>
      {!result.ok ? <DemoError {...result} /> : (
        <>
          <div className="demo-title">
            <div>
              <h1>Boue bleue toxique · V{result.data.sequence}</h1>
              <p>Published <time dateTime={result.data.publishedAt}>{formatUtc(result.data.publishedAt)}</time></p>
            </div>
            <StatusBadge label="Published snapshot" tone="neutral" />
          </div>
          {previous ? (
            previous.ok
              ? <PublicationDiff record={result.data} previous={previous.data} />
              : <DemoError {...previous} />
          ) : null}
          <EvidenceNeeded record={result.data} />
          <PublishedDossier config={config} token={token} record={result.data} />
        </>
      )}
    </>
  );
}
