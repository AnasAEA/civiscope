"use client";

import { useEffect, useState } from "react";

import { formatUtc } from "@/lib/investigation";
import { parseReceipt } from "@/lib/receipt-parse";
import type { JobStatus, Receipt } from "@/lib/receipt-types";
import { receiptPageSchema, workspaceMessage, type ReceiptPage, type WorkspaceRequest } from "../../lib/workspace-client";

const STATUS: Record<JobStatus, string> = {
  queued: "Waiting for collection",
  running: "Collecting sources",
  succeeded: "Collection complete",
  partial: "Collection partially complete",
  blocked: "Collection blocked",
  failed: "Collection failed",
};

export function PrivateReceipts({ request, openedId, onOpen }: {
  request: WorkspaceRequest;
  openedId: string | null;
  onOpen: (id: string | null) => void;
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

  return (
    <section id="private-receipts" className="hosted-section workspace-card" aria-labelledby="receipt-heading">
      <div className="workspace-toolbar">
        <h2 id="receipt-heading">Private receipts</h2>
        <button className="button-secondary" onClick={() => setRefresh(refresh + 1)}>Refresh receipts</button>
      </div>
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
      {openedId ? <ReceiptDetail key={openedId} id={openedId} request={request} onClose={() => onOpen(null)} /> : null}
    </section>
  );
}

function ReceiptDetail({ id, request, onClose }: { id: string; request: WorkspaceRequest; onClose: () => void }) {
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState("");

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
        if (!abort.signal.aborted) setError(workspaceMessage(error));
      }
    }
    void load();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [id, request]);

  return (
    <section className="hosted-panel" aria-label="Selected private receipt">
      <h3>Selected receipt</h3>
      <p className="field-hint">Reference {id}</p>
      <div role="status">{receipt ? (
        <>
          <strong>{STATUS[receipt.status]}</strong>
          {receipt.status === "failed" || receipt.status === "blocked" ? (
            <p>This submission did not produce a new collection result.</p>
          ) : null}
          {receipt.machineVersion?.pages.length ? <p>{receipt.machineVersion.pages.length} stored sources</p> : null}
        </>
      ) : !error ? <p>Loading receipt…</p> : null}</div>
      {error ? <p role="alert">{error}</p> : null}
      <button type="button" className="button-secondary" onClick={onClose}>Close receipt</button>
    </section>
  );
}
