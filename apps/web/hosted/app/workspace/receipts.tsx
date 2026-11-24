"use client";

import { useEffect, useState } from "react";

import { formatUtc } from "@/lib/investigation";
import { parseReceipt } from "@/lib/receipt-parse";
import type { JobStatus, Receipt } from "@/lib/receipt-types";
import {
  receiptPageSchema, WorkspaceError, workspaceMessage, type CaseAccess, type ReceiptPage, type WorkspaceRequest,
} from "../../lib/workspace-client";

const STATUS: Record<JobStatus, string> = {
  queued: "Waiting for collection",
  running: "Collecting sources",
  succeeded: "Source collected",
  partial: "Source collection incomplete",
  blocked: "Collection blocked",
  failed: "Collection failed",
};

export function PrivateReceipts({ request, openedId, onOpen, investigations, onInvestigation }: {
  request: WorkspaceRequest;
  openedId: string | null;
  onOpen: (id: string | null) => void;
  investigations: CaseAccess[];
  onInvestigation: (id: string) => void;
}) {
  const [page, setPage] = useState<ReceiptPage | null>(null);
  const [before, setBefore] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const abort = new AbortController();
    const query = before ? `?before=${encodeURIComponent(before)}` : "";
    request(`/me/receipts${query}`, { signal: abort.signal })
      .then((data) => {
        if (!abort.signal.aborted) {
          setPage(receiptPageSchema.parse(data));
          setError("");
        }
      })
      .catch((error: unknown) => {
        if (!abort.signal.aborted) {
          setPage(null);
          setError(workspaceMessage(error));
        }
      });
    return () => abort.abort();
  }, [before, openedId, refresh, request]);

  const selection = page?.items.find(({ receipt_id }) => receipt_id === openedId);
  const investigation = investigations.find(({ investigation_id, actions }) =>
    investigation_id === selection?.investigation_id && actions.includes("read"));
  return (
    <section id="private-receipts" className="hosted-section workspace-card" aria-labelledby="receipt-heading">
      <div className="workspace-toolbar">
        <h2 id="receipt-heading">Private receipts</h2>
        <button className="button-secondary" onClick={() => setRefresh(refresh + 1)}>Refresh receipts</button>
      </div>
      <p>Sign in with the account you used to submit. You can also bookmark an individual receipt.</p>
      {error ? <p role="alert">{error}</p> : page ? (
        <>
          {page.items.length ? (
            <ul className="published-list">
              {page.items.map((item) => (
                <li key={item.receipt_id} className="hosted-panel">
                  <button type="button" className="button-secondary" onClick={() => onOpen(item.receipt_id)}
                    aria-pressed={openedId === item.receipt_id}>
                    Open {item.kind} receipt
                  </button>
                  <p>{STATUS[item.status]} · <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time></p>
                  {item.work === "synthetic" ? <p>Synthetic demonstration</p> : null}
                </li>
              ))}
            </ul>
          ) : <p>No private receipts yet.</p>}
          <div className="workspace-toolbar">
            {before ? <button className="button-secondary" onClick={() => setBefore(null)}>Latest receipts</button> : null}
            {page.next_before ? (
              <button className="button-secondary" onClick={() => setBefore(page.next_before)}>Older receipts</button>
            ) : null}
          </div>
        </>
      ) : <p role="status">Loading your receipts…</p>}
      {openedId ? <ReceiptDetail key={openedId} id={openedId} request={request} onClose={() => onOpen(null)}
        onInvestigation={investigation ? () => onInvestigation(investigation.investigation_id) : undefined} /> : null}
    </section>
  );
}

function ReceiptDetail({ id, request, onClose, onInvestigation }: {
  id: string;
  request: WorkspaceRequest;
  onClose: () => void;
  onInvestigation?: () => void;
}) {
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const value = parseReceipt(await request(`/receipts/${id}`, { signal: abort.signal }));
        if (!value) throw new Error("Invalid receipt");
        if (abort.signal.aborted) return;
        setReceipt(value);
        if (value.status === "queued" || value.status === "running") timer = setTimeout(load, 2500);
      } catch (error) {
        if (abort.signal.aborted) return;
        setReceipt(null);
        setError(error instanceof WorkspaceError && error.status === 404
          ? "This receipt is unavailable. Check the link and the account you signed in with."
          : workspaceMessage(error));
      }
    }
    void load();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [id, request, retry]);

  return (
    <section id="selected-receipt" className="hosted-panel" aria-label="Selected private receipt">
      <h3>Selected receipt</h3>
      <div aria-live="polite">{receipt ? (
        <>
          <strong>{STATUS[receipt.status]}</strong>
          {receipt.status === "failed" || receipt.status === "blocked" ? (
            <p>This submission did not produce a new collection result.</p>
          ) : null}
          {receipt.machineVersion?.pages.length ? <p>{receipt.machineVersion.pages.length} stored sources</p> : null}
          <p>Collection records the source. It does not verify the claim or resolve an evidence request.</p>
        </>
      ) : !error ? <p>Loading receipt…</p> : null}</div>
      {error ? (
        <>
          <p role="alert">{error}</p>
          <button type="button" className="button-secondary" onClick={() => { setError(""); setRetry(retry + 1); }}>
            Check receipt again
          </button>
        </>
      ) : null}
      <div className="workspace-toolbar">
        {receipt ? <a href={`/workspace#receipt=${id}`}>Bookmarkable receipt link</a> : null}
        {receipt && onInvestigation ? (
          <button type="button" className="button-secondary" onClick={onInvestigation}>Open linked investigation</button>
        ) : null}
        <button type="button" className="button-secondary" onClick={onClose}>Close receipt</button>
      </div>
    </section>
  );
}
