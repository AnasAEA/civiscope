import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { SiteHeader } from "@/components/ui";
import {
  getDossierArtifactTexts,
  getReceipt,
  isTerminalStatus,
  type ArtifactTextLookup,
  type JobStatus,
  type Receipt,
} from "@/lib/api";
import { getReceiptToken } from "@/lib/cookies";
import { UUID_RE } from "@/lib/ids";
import { InvestigationDossier } from "@/components/investigation-dossier";
import { ReceiptPoller } from "./poller";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Private receipt | Civiscope",
};

const STATUS_COPY: Record<JobStatus, { label: string; badge: string; detail: string }> = {
  queued: {
    label: "Queued",
    badge: "In queue",
    detail:
      "Queued: waiting for the collector. (A retried job can move back to this state before running again.)",
  },
  running: {
    label: "Collecting",
    badge: "In progress",
    detail: "Collecting: reading the submitted page and the pages it links to.",
  },
  succeeded: {
    label: "Collection finished",
    badge: "Complete",
    detail:
      "Collection finished within its configured source scope. The evidence below shows what the collector found during this submission’s run.",
  },
  partial: {
    label: "Partially collected",
    badge: "Partial",
    detail: "Collection partly finished: a budget ran out or some pages could not be fetched.",
  },
  blocked: {
    label: "Blocked",
    badge: "Blocked",
    detail: "Blocked by source policy.",
  },
  failed: {
    label: "Failed",
    badge: "Failed",
    detail: "The collector could not complete this run.",
  },
};

export default async function ReceiptPage({
  params,
}: {
  params: Promise<{ receiptId: string }>;
}) {
  const { receiptId } = await params;
  if (!UUID_RE.test(receiptId)) {
    notFound();
  }

  const normalizedId = receiptId.toLowerCase();
  if (receiptId !== normalizedId) {
    redirect(`/receipts/${normalizedId}`);
  }

  const token = await getReceiptToken(normalizedId);
  const result = await getReceipt(normalizedId, token);
  if (!result.ok && [401, 403, 404].includes(result.status)) notFound();
  const artifactTexts: ArtifactTextLookup =
    result.ok && isTerminalStatus(result.data.status) && result.data.investigation.kind === "ok"
      ? await getDossierArtifactTexts(normalizedId, result.data.investigation.version, token)
      : new Map();

  return (
    <div className="page-shell">
      <SiteHeader linkedLogo contextLabel="Private receipt" contextTone="neutral" />
      <main className="receipt-main">
        <nav className="page-nav" aria-label="Breadcrumb">
          <Link href="/" className="back-link">
            ← Submit another report
          </Link>
        </nav>

        <h1>Investigation receipt</h1>
        <p className="receipt-id-line">
          Receipt ID: <code>{normalizedId}</code>
        </p>

        {!result.ok ? (
          <>
            <section className="receipt-error" role="alert" data-error-status={result.status}>
              <h2>Unable to open this receipt</h2>
              <p>{result.error}</p>
            </section>
            {/* 503 means the API gave no usable answer this time (down, 5xx, unreadable body).
                Keep polling, otherwise one blip during a run stops the page for good. 401 and
                404 will not change by waiting. */}
            {result.status === 503 ? <ReceiptPoller status="unavailable" /> : null}
          </>
        ) : (
          <ReceiptContent
            receiptId={normalizedId}
            receipt={result.data}
            artifactTexts={artifactTexts}
          />
        )}
      </main>
    </div>
  );
}

function ReceiptContent({
  receiptId,
  receipt,
  artifactTexts,
}: {
  receiptId: string;
  receipt: Receipt;
  artifactTexts: ArtifactTextLookup;
}) {
  const { status, failure_reason: failureReason, investigation, machineVersion } = receipt;
  const copy = STATUS_COPY[status];
  const terminal = isTerminalStatus(status);
  const showFailureCode = (status === "blocked" || status === "failed") && failureReason;

  return (
    <>
      <section aria-labelledby="receipt-status-heading" className="receipt-status-section">
        <h2 id="receipt-status-heading">Run status</h2>

        <div className="receipt-status-card" data-receipt-status={status}>
          {!terminal ? <span className="spinner" aria-hidden="true" /> : null}

          <div role="status" className="status-body">
            <p className="status-header">
              <strong className="status-title">{copy.label}</strong>
              <span className="status-chip">{copy.badge}</span>
            </p>
            <p className="status-detail">
              {copy.detail}
              {showFailureCode ? (
                <>
                  {" "}
                  Reason: <code>{failureReason}</code>.
                </>
              ) : null}
            </p>
          </div>
        </div>

        {status === "queued" || status === "running" ? <ReceiptPoller status={status} /> : null}

        <p className="note">
          Browser access to this receipt uses a 24-hour HttpOnly cookie stored on this browser. Once
          that cookie expires or is cleared, this URL can no longer open it (backend tokens do not
          expire).
        </p>
      </section>

      {terminal ? (
        <div data-section="dossier">
          {investigation.kind === "ok" ? (
            <InvestigationDossier
              readerBaseHref={`/receipts/${receiptId}/artifacts`}
              version={investigation.version}
              dropped={investigation.dropped}
              machineVersion={machineVersion}
              artifactTexts={artifactTexts}
            />
          ) : investigation.kind === "unreadable" ? (
            <section aria-labelledby="dossier-heading" className="dossier-block">
              <h2 id="dossier-heading">Investigation dossier</h2>
              <p className="empty-state">
                The machine investigation for this receipt could not be displayed.
              </p>
            </section>
          ) : status === "blocked" || status === "failed" ? (
            <section aria-labelledby="dossier-heading" className="dossier-block">
              <h2 id="dossier-heading">Evidence for this submission</h2>
              <p className="empty-state">
                This collection attempt produced no evidence dossier for the submitted source.
              </p>
            </section>
          ) : (
            <section aria-labelledby="dossier-heading" className="dossier-block">
              <h2 id="dossier-heading">Investigation dossier</h2>
              <p className="empty-state">
                No machine investigation is stored for this receipt.
              </p>
            </section>
          )}
        </div>
      ) : null}
    </>
  );
}
