import Link from "next/link";
import { redirect } from "next/navigation";

import { EvidenceReaderContent } from "@/components/evidence-reader-content";
import { getDemoArtifact } from "@/lib/demo-api";
import { demoRole, requireLocalDemo } from "@/lib/demo-session";
import { parseSpanQuery } from "@/lib/investigation";

import { DemoError, versionHref } from "../../../../presentation";

export default async function PublicationEvidencePage(
  props: PageProps<"/demo/version/[recordId]/artifacts/[versionId]">
) {
  const config = await requireLocalDemo();
  const role = await demoRole(config);
  if (!role) {
    redirect("/demo");
  }

  const [{ recordId, versionId }, query] = await Promise.all([props.params, props.searchParams]);
  const result = await getDemoArtifact(config, config.bundle.principals[role].credential, recordId, versionId);
  const { span, requested } = parseSpanQuery(query.start, query.end);

  return (
    <>
      <nav className="page-nav" aria-label="Breadcrumb">
        <Link href={versionHref(recordId)} className="back-link">Back to the publication</Link>
      </nav>
      {result.ok ? (
        <EvidenceReaderContent artifact={result.data}
          baseReaderHref={`${versionHref(recordId)}/artifacts/${encodeURIComponent(versionId)}`}
          span={span} requested={requested} />
      ) : <DemoError {...result} />}
    </>
  );
}
