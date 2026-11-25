import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { StatusBadge } from "@/components/ui";
import { getDemoCorrections, getDemoVersion, getDemoVersionEvidenceRequests } from "@/lib/demo-api";
import { demoRole, requireLocalDemo } from "@/lib/demo-session";
import type { EvidenceRequestsView } from "@/lib/evidence-requests";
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
  if (!result.ok && [403, 404].includes(result.status)) notFound();
  const [previous, evidenceRequests, corrections] = result.ok
    ? await Promise.all([
        result.data.previousId ? getDemoVersion(config, token, result.data.previousId) : null,
        getDemoVersionEvidenceRequests(config, token, result.data).then((res): EvidenceRequestsView =>
          res.ok ? res.data : { kind: "unavailable" }
        ),
        result.data.previousId ? getDemoCorrections(config, token) : null,
      ])
    : [null, { kind: "unavailable" } satisfies EvidenceRequestsView, null];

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
              ? <PublicationDiff record={result.data} previous={previous.data}
                corrections={corrections?.ok ? corrections.data : []} />
              : <DemoError {...previous} />
          ) : null}
          <EvidenceNeeded record={result.data} state={evidenceRequests} />
          <PublishedDossier config={config} token={token} record={result.data} />
        </>
      )}
    </>
  );
}
