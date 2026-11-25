"use client";

import { useEffect, useRef, useState } from "react";

import { parseEvidenceRequests } from "@/lib/evidence-requests";
import { formatUtc } from "@/lib/investigation";
import { parseReceipt } from "@/lib/receipt-parse";
import type { JobStatus, Receipt } from "@/lib/receipt-types";
import { parseState, parseVersion } from "@/lib/version-record";
import {
  receiptIncorporationSchema, receiptPageSchema, WorkspaceError, workspaceMessage,
  type CaseAccess, type ReceiptIncorporation, type ReceiptPage, type WorkspaceRequest,
} from "../../lib/workspace-client";
import { storedCaseTitle } from "./investigations";

const STATUS: Record<JobStatus, string> = {
  queued: "Waiting for collection",
  running: "Collecting sources",
  succeeded: "Source collected",
  partial: "Source collection incomplete",
  blocked: "Collection blocked",
  failed: "Collection failed",
};

const INCORPORATION_STATUS: Record<ReceiptIncorporation["state"], string> = {
  collecting: "Collection is still in progress.",
  nothing_to_add: "There is no new source from this submission to add.",
  pending: "Waiting to be included in the investigation.",
  included: "Included in the investigation.",
  unknown: "Incorporation status is unavailable.",
};

const UPDATE_STATUS = {
  update_queued: "An investigation update is queued.",
  update_running: "An investigation update is in progress.",
  update_failed: "The last investigation update failed. A later update can still include your source.",
};

const INITIAL_POLL_DELAY = 2500;
const MAX_POLL_DELAY = 20000;
const POLL_WINDOW = 180000;

type ReceiptResult = {
  receipt: Receipt;
  incorporation?: ReceiptIncorporation | null;
};

export function PrivateReceipts({ request, openedId, onOpen, investigations, onInvestigation }: {
  request: WorkspaceRequest;
  openedId: string | null;
  onOpen: (id: string | null) => void;
  investigations: CaseAccess[];
  onInvestigation: (id: string) => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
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
  return (
    <section id="private-receipts" className="hosted-section workspace-card" aria-labelledby="receipt-heading">
      <div className="workspace-toolbar">
        <h2 id="receipt-heading" tabIndex={-1} ref={heading}>Private receipts</h2>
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
                    aria-pressed={openedId === item.receipt_id} aria-describedby={`status-${item.receipt_id}`}>
                    Open {item.kind} receipt
                  </button>
                  <p id={`status-${item.receipt_id}`}>{STATUS[item.status]} · <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time></p>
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
      {openedId ? <ReceiptDetail key={openedId} id={openedId} request={request} onClose={() => {
        onOpen(null);
        heading.current?.focus();
      }}
        investigations={investigations} listedInvestigation={selection?.investigation_id}
        onInvestigation={onInvestigation} /> : null}
    </section>
  );
}

function ReceiptDetail({ id, request, onClose, investigations, listedInvestigation, onInvestigation }: {
  id: string;
  request: WorkspaceRequest;
  onClose: () => void;
  investigations: CaseAccess[];
  listedInvestigation?: string;
  onInvestigation: (id: string) => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const [result, setResult] = useState<ReceiptResult | null>(null);
  const [error, setError] = useState("");
  const [paused, setPaused] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    panel.current?.focus();
  }, []);

  useEffect(() => {
    const abort = new AbortController();
    const deadline = performance.now() + POLL_WINDOW;
    let delay = INITIAL_POLL_DELAY;
    let timer: ReturnType<typeof setTimeout>;
    async function load(automatic = false) {
      if (automatic && performance.now() >= deadline) {
        setPaused(true);
        return;
      }
      try {
        const body = await request(`/receipts/${id}`, { signal: abort.signal });
        const receipt = parseReceipt(body);
        if (!receipt || receipt.receipt_id !== id) throw new Error("Invalid receipt");
        if (abort.signal.aborted) return;
        const incorporation = body && typeof body === "object" && "incorporation" in body
          ? receiptIncorporationSchema.safeParse(body.incorporation).data ?? null : undefined;
        setResult({ receipt, incorporation });
        setError("");
        const state = incorporation?.state;
        const pending = incorporation
          ? state === "collecting" || state === "pending"
          : receipt.status === "queued" || receipt.status === "running";
        if (pending) {
          const remaining = deadline - performance.now();
          if (remaining <= 0) setPaused(true);
          else timer = setTimeout(() => void load(true), Math.min(delay, remaining));
          delay = Math.min(delay * 2, MAX_POLL_DELAY);
        }
      } catch (error) {
        if (abort.signal.aborted) return;
        setResult(null);
        setError(error instanceof WorkspaceError && error.status === 404
          ? "This receipt is unavailable. Check the link and the account you signed in with."
          : workspaceMessage(error));
      }
    }
    void load();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [id, request, retry]);

  const { receipt, incorporation } = result ?? {};
  const reader = incorporation?.reader;
  const linkedId = incorporation === undefined ? listedInvestigation : reader ? incorporation?.investigation_id : undefined;
  const canOpen = linkedId && investigations.some(({ investigation_id, actions }) =>
    investigation_id === linkedId && actions.includes("read"));
  const version = incorporation?.state === "included" && reader?.state === "included" ? reader.version : null;
  return (
    <section id={`receipt=${id}`} ref={panel} tabIndex={-1} className="hosted-panel" aria-label="Selected private receipt">
      <h3>Selected receipt</h3>
      <div aria-live="polite">{receipt ? (
        <>
          <strong>{STATUS[receipt.status]}</strong>
          {!incorporation && (receipt.status === "failed" || receipt.status === "blocked") ? (
            <p>This submission did not produce a new collection result.</p>
          ) : null}
          {receipt.machineVersion?.pages.length ? <p>{receipt.machineVersion.pages.length} stored sources</p> : null}
          {incorporation ? (
            <>
              <h4>Investigation incorporation</h4>
              <p>{INCORPORATION_STATUS[incorporation.state]}</p>
              {incorporation.state === "pending" && reader && reader.state in UPDATE_STATUS ? (
                <p>{UPDATE_STATUS[reader.state as keyof typeof UPDATE_STATUS]}</p>
              ) : null}
              {version ? <p>Investigation version V{version.sequence}</p> : null}
              {incorporation.addresses_request ? <p>Submitted for an evidence request.</p> : null}
            </>
          ) : incorporation === null ? <p>Incorporation status is unavailable.</p> : null}
          <p>Collecting or including a source does not verify the claim or resolve an evidence request.</p>
        </>
      ) : !error ? <p>Loading receipt…</p> : null}</div>
      {error ? <p role="alert">{error}</p> : null}
      {paused ? <p role="status">Automatic checks paused. You can refresh this receipt.</p> : null}
      {incorporation && reader ? (
        <ReceiptReaderContext key={`${incorporation.investigation_id}:${reader.evidence_request_id}:${version?.version_record_id}`}
          investigationId={incorporation.investigation_id} requestId={reader.evidence_request_id}
          versionId={version?.version_record_id} request={request} />
      ) : null}
      <div className="workspace-toolbar">
        <button type="button" className="button-secondary"
          onClick={() => { setError(""); setPaused(false); setRetry((value) => value + 1); }}>
          Refresh receipt
        </button>
        {receipt ? <a href={`/workspace#receipt=${id}`}>Bookmarkable receipt link</a> : null}
        {receipt && canOpen ? (
          <button type="button" className="button-secondary" onClick={() => onInvestigation(linkedId)}>Open linked investigation</button>
        ) : null}
        <button type="button" className="button-secondary" onClick={onClose}>Close receipt</button>
      </div>
    </section>
  );
}

function ReceiptReaderContext({ investigationId, requestId, versionId, request }: {
  investigationId: string;
  requestId: string | null;
  versionId?: string;
  request: WorkspaceRequest;
}) {
  const [investigationTitle, setInvestigationTitle] = useState<string | null>(null);
  const [requestTitle, setRequestTitle] = useState<string | null>(null);

  useEffect(() => {
    const abort = new AbortController();
    const options = { signal: abort.signal };
    const base = `/investigations/${investigationId}`;
    const path = versionId ? `${base}/versions/${versionId}` : base;
    async function load() {
      const body = await request(path, options);
      if (abort.signal.aborted) return;
      const record = versionId ? parseVersion(body) : parseState(body)?.record;
      if (!record || (versionId && record.id !== versionId)) return;
      setInvestigationTitle(storedCaseTitle(record));
      if (!requestId) return;
      const requests = await request(`${path}/evidence-requests`, options);
      if (abort.signal.aborted) return;
      const view = parseEvidenceRequests(requests, { recordId: record.id, version: record.dossier.version });
      if (view?.kind === "available") {
        setRequestTitle(view.requests.find(({ id }) => id === requestId)?.title ?? null);
      }
    }
    void load().catch(() => {});
    return () => abort.abort();
  }, [investigationId, requestId, versionId, request]);

  return (
    <>
      {investigationTitle ? <p>Investigation · {investigationTitle}</p> : null}
      {requestTitle ? <p>Evidence request · {requestTitle}</p> : null}
    </>
  );
}
