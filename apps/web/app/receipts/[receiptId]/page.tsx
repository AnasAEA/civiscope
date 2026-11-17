import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { getReceipt, isTerminalStatus, type JobStatus } from "@/lib/api";
import { getReceiptToken } from "@/lib/cookies";
import { ReceiptPoller } from "./poller";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Private receipt | Civiscope",
};

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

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
      "Collection finished within its configured source scope. This describes the job only; it does not verify or endorse the reported claim.",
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
    detail: "Collection failed after retries.",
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
  const token = await getReceiptToken(normalizedId);
  const result = await getReceipt(normalizedId, token);

  return (
    <main>
      <header className="masthead">
        <p className="wordmark">
          <Link href="/" className="wordmark-link">
            Civi<span>scope</span>
          </Link>
        </p>
        <p className="badge">Private receipt</p>
      </header>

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
        <section className="receipt-error" role="alert" data-error-status={result.status}>
          <h2>Unable to open this receipt</h2>
          <p>{result.error}</p>
        </section>
      ) : (
        <ReceiptContent status={result.data.status} failureReason={result.data.failure_reason} />
      )}
    </main>
  );
}

function ReceiptContent({
  status,
  failureReason,
}: {
  status: JobStatus;
  failureReason: string | null;
}) {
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

      {/* Reserved slot for issue #36: machine investigation dossier and in-app evidence reader. */}
      {terminal ? (
        <section aria-labelledby="dossier-heading" data-slot="issue-36-investigation">
          <h2 id="dossier-heading">Investigation dossier</h2>
          <p className="note">
            Collected sources, relationship links, chronology, and the in-app evidence reader will
            appear here in issue #36.
          </p>
        </section>
      ) : null}
    </>
  );
}
