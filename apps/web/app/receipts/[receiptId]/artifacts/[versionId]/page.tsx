import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { EvidenceReaderContent } from "@/components/evidence-reader-content";
import { SiteHeader } from "@/components/ui";
import { getReceiptArtifact } from "@/lib/api";
import { getReceiptToken } from "@/lib/cookies";
import { IDENTIFIER_RE, UUID_RE } from "@/lib/ids";
import { parseSpanQuery } from "@/lib/investigation";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Evidence reader | Civiscope",
};

export default async function EvidenceReaderPage(
  props: PageProps<"/receipts/[receiptId]/artifacts/[versionId]">
) {
  const [{ receiptId, versionId }, searchParams] = await Promise.all([
    props.params,
    props.searchParams,
  ]);

  if (!UUID_RE.test(receiptId) || !IDENTIFIER_RE.test(versionId)) {
    notFound();
  }

  const { span, requested } = parseSpanQuery(searchParams.start, searchParams.end);
  const normalizedId = receiptId.toLowerCase();
  const baseReaderHref = `/receipts/${normalizedId}/artifacts/${encodeURIComponent(versionId)}`;

  if (receiptId !== normalizedId) {
    const query = span !== null ? `?start=${span.start}&end=${span.end}` : "";
    redirect(`${baseReaderHref}${query}`);
  }

  const token = await getReceiptToken(normalizedId);
  const result = await getReceiptArtifact(normalizedId, versionId, token);

  return (
    <div className="page-shell">
      <SiteHeader linkedLogo contextLabel="Evidence reader" contextTone="neutral" />
      <main className="receipt-main">
        <nav className="page-nav" aria-label="Breadcrumb">
          <Link href={`/receipts/${normalizedId}`} className="back-link">
            ← Back to the receipt
          </Link>
        </nav>

        {!result.ok ? (
          <>
            <h1>Evidence reader</h1>
            <section className="receipt-error" role="alert" data-error-status={result.status}>
              <h2>Unable to open this stored page</h2>
              <p>{result.error}</p>
            </section>
          </>
        ) : (
          <EvidenceReaderContent
            artifact={result.data}
            baseReaderHref={baseReaderHref}
            span={span}
            requested={requested}
          />
        )}
      </main>
    </div>
  );
}
