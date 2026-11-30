"use client";

import { useEffect, useState } from "react";

import { StatusBadge } from "@/hosted/components/status-badge";
import { formatUtc } from "@/lib/investigation";
import { parseReceipt } from "@/lib/receipt-parse";
import type { JobStatus, Receipt } from "@/lib/receipt-types";
import {
  citizenReceiptIncorporationSchema,
  mapCitizenApiError,
  type CitizenApiClient,
  type CitizenReceiptIncorporation,
  type CitizenReceiptSummary,
} from "../../lib/citizen-api";

const RECEIPT_STATUS_LABELS: Record<JobStatus, string> = {
  queued: "Waiting for collection",
  running: "Collecting sources",
  succeeded: "Source collected",
  partial: "Source collection incomplete",
  blocked: "Collection blocked",
  failed: "Collection failed",
};

const INCORPORATION_LABELS: Record<CitizenReceiptIncorporation["state"], string> = {
  collecting: "Collection is still in progress.",
  nothing_to_add: "There is no new source from this submission to add.",
  pending: "Waiting to be included in the investigation.",
  included: "Included in the investigation.",
  unknown: "Incorporation status is unavailable.",
};

export function CitizenReceiptsPanel({
  api,
  backendAvailable,
  openedReceiptId,
  onOpenReceipt,
  onInspectInvestigation,
  refreshToken,
}: {
  api: CitizenApiClient | null;
  backendAvailable: boolean;
  openedReceiptId: string | null;
  onOpenReceipt: (id: string | null) => void;
  onInspectInvestigation: (investigationId: string) => void;
  refreshToken: number;
}) {
  const [items, setItems] = useState<CitizenReceiptSummary[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [before, setBefore] = useState<string | null>(null);
  const [listError, setListError] = useState("");

  const [detailState, setDetailState] = useState<{
    id: string;
    receipt: Receipt | null;
    incorporation: CitizenReceiptIncorporation | null;
    error: string;
  } | null>(null);

  useEffect(() => {
    if (!api || !backendAvailable) return;
    const abort = new AbortController();
    api
      .listMyReceipts({ before: before ?? undefined, limit: 20 }, abort.signal)
      .then((page) => {
        if (abort.signal.aborted) return;
        setItems(page.items);
        setNextBefore(page.next_before);
        setListError("");
      })
      .catch((err) => {
        if (!abort.signal.aborted) setListError(mapCitizenApiError(err));
      });
    return () => abort.abort();
  }, [api, backendAvailable, before, refreshToken]);

  useEffect(() => {
    if (!api || !backendAvailable || !openedReceiptId) return;
    const abort = new AbortController();
    api
      .getReceipt(openedReceiptId, abort.signal)
      .then((body) => {
        if (abort.signal.aborted) return;
        const receipt = parseReceipt(body);
        if (!receipt || receipt.receipt_id !== openedReceiptId) {
          setDetailState({
            id: openedReceiptId,
            receipt: null,
            incorporation: null,
            error: "Receipt payload could not be parsed.",
          });
          return;
        }
        const incorporation =
          body && typeof body === "object" && "incorporation" in body
            ? citizenReceiptIncorporationSchema.safeParse(body.incorporation).data ?? null
            : null;
        setDetailState({ id: openedReceiptId, receipt, incorporation, error: "" });
      })
      .catch((err) => {
        if (!abort.signal.aborted) {
          setDetailState({
            id: openedReceiptId,
            receipt: null,
            incorporation: null,
            error: mapCitizenApiError(err),
          });
        }
      });
    return () => abort.abort();
  }, [api, backendAvailable, openedReceiptId]);

  const matchedDetail = openedReceiptId && detailState?.id === openedReceiptId ? detailState : null;
  const detail = matchedDetail?.receipt
    ? { receipt: matchedDetail.receipt, incorporation: matchedDetail.incorporation }
    : null;
  const detailError = matchedDetail?.error ?? "";
  const loadingDetail = Boolean(openedReceiptId && backendAvailable && !matchedDetail);

  return (
    <section className="hosted-panel citizen-card" aria-labelledby="citizen-receipts-heading">
      <div className="citizen-card-head">
        <h2 id="citizen-receipts-heading">Private receipts (GET /me/receipts)</h2>
        <StatusBadge label="Owner only" tone="observed" />
      </div>
      {listError ? <p role="alert" className="form-alert">{listError}</p> : null}
      {items.length ? (
        <ul className="citizen-activity-list">
          {items.map((item) => (
            <li key={item.receipt_id} className="citizen-activity-item">
              <div className="citizen-activity-meta">
                <StatusBadge label={item.kind} tone="info" />
                <StatusBadge label={RECEIPT_STATUS_LABELS[item.status]} tone="neutral" />
                <time dateTime={item.created_at}>{formatUtc(item.created_at)}</time>
              </div>
              <div className="workspace-toolbar">
                <button
                  type="button"
                  className="button-secondary"
                  aria-pressed={openedReceiptId === item.receipt_id}
                  onClick={() => onOpenReceipt(item.receipt_id)}
                >
                  Open {item.kind} receipt
                </button>
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => onInspectInvestigation(item.investigation_id)}
                >
                  Inspect investigation
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="hosted-subnote">
          {backendAvailable ? "No private receipts yet." : "Unavailable until backend API is connected."}
        </p>
      )}
      <div className="workspace-toolbar">
        {before ? (
          <button type="button" className="button-secondary" onClick={() => setBefore(null)}>
            Latest receipts
          </button>
        ) : null}
        {nextBefore ? (
          <button type="button" className="button-secondary" onClick={() => setBefore(nextBefore)}>
            Older receipts
          </button>
        ) : null}
      </div>

      {openedReceiptId ? (
        <section className="hosted-panel citizen-card" aria-label="Receipt detail">
          <div className="citizen-card-head">
            <h3>Receipt <code>{openedReceiptId.slice(0, 8)}</code></h3>
            <button type="button" className="button-secondary" onClick={() => onOpenReceipt(null)}>
              Close receipt
            </button>
          </div>
          {loadingDetail ? <p role="status" className="hosted-subnote">Loading receipt details...</p> : null}
          {detailError ? <p role="alert" className="form-alert">{detailError}</p> : null}
          {detail ? (
            <dl className="citizen-kv">
              <div>
                <dt>Status</dt>
                <dd>{RECEIPT_STATUS_LABELS[detail.receipt.status]}</dd>
              </div>
              {detail.receipt.machineVersion?.pages[0] ? (
                <div>
                  <dt>Submitted URL</dt>
                  <dd><code>{detail.receipt.machineVersion.pages[0].source_url}</code></dd>
                </div>
              ) : null}
              {detail.receipt.failure_reason ? (
                <div>
                  <dt>Failure reason</dt>
                  <dd>{detail.receipt.failure_reason}</dd>
                </div>
              ) : null}
              {detail.incorporation ? (
                <div>
                  <dt>Incorporation</dt>
                  <dd>
                    {INCORPORATION_LABELS[detail.incorporation.state]}
                    {detail.incorporation.reader?.version
                      ? ` (Version ${detail.incorporation.reader.version.sequence})`
                      : ""}
                  </dd>
                </div>
              ) : null}
            </dl>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}
