"use client";

import { useEffect, useRef, useState } from "react";

import { StatusBadge } from "@/hosted/components/status-badge";
import { formatUtc } from "@/lib/investigation";
import { parseReceipt } from "@/lib/receipt-parse";
import type { JobStatus, Receipt } from "@/lib/receipt-types";
import { useI18n } from "@/lib/i18n/react";
import { citizenErrorText } from "../../lib/live-i18n";
import {
  citizenReceiptIncorporationSchema,
  type CitizenApiClient,
  type CitizenReceiptIncorporation,
  type CitizenReceiptSummary,
} from "../../lib/citizen-api";

const RECEIPT_STATUS_LABELS = {
  queued: "portal.citizenreceiptspanel.1",
  running: "portal.citizenreceiptspanel.2",
  succeeded: "portal.citizenreceiptspanel.3",
  partial: "portal.citizenreceiptspanel.4",
  blocked: "portal.citizenreceiptspanel.5",
  failed: "portal.citizenreceiptspanel.6",
} as const satisfies Record<JobStatus, string>;

const INCORPORATION_LABELS = {
  collecting: "portal.citizenreceiptspanel.7",
  nothing_to_add: "portal.citizenreceiptspanel.8",
  pending: "portal.citizenreceiptspanel.9",
  included: "portal.citizenreceiptspanel.10",
  unknown: "portal.citizenreceiptspanel.11",
} as const satisfies Record<CitizenReceiptIncorporation["state"], string>;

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
  const tr = useI18n();
  const { t } = tr;
  // Loaders read the language through a ref, so switching language does not refetch receipts.
  const trRef = useRef(tr);
  useEffect(() => {
    trRef.current = tr;
  }, [tr]);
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
        if (!abort.signal.aborted) setListError(citizenErrorText(trRef.current, err));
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
            error: trRef.current.t("portal.citizenreceiptspanel.12"),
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
            error: citizenErrorText(trRef.current, err),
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
        <h2 id="citizen-receipts-heading">{t("portal.citizenreceiptspanel.13")}</h2>
        <StatusBadge label={t("portal.citizenreceiptspanel.14")} tone="observed" />
      </div>
      {listError ? <p role="alert" className="form-alert">{listError}</p> : null}
      {items.length ? (
        <ul className="citizen-activity-list">
          {items.map((item) => (
            <li key={item.receipt_id} className="citizen-activity-item">
              <div className="citizen-activity-meta">
                <StatusBadge label={item.kind} tone="info" />
                <StatusBadge label={t(RECEIPT_STATUS_LABELS[item.status])} tone="neutral" />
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
                  {t("portal.citizenreceiptspanel.15")}
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="hosted-subnote">
          {backendAvailable ? t("portal.citizenreceiptspanel.16") : t("portal.citizenreceiptspanel.17")}
        </p>
      )}
      <div className="workspace-toolbar">
        {before ? (
          <button type="button" className="button-secondary" onClick={() => setBefore(null)}>
            {t("portal.citizenreceiptspanel.18")}
          </button>
        ) : null}
        {nextBefore ? (
          <button type="button" className="button-secondary" onClick={() => setBefore(nextBefore)}>
            {t("portal.citizenreceiptspanel.19")}
          </button>
        ) : null}
      </div>

      {openedReceiptId ? (
        <section className="hosted-panel citizen-card" aria-label={t("portal.citizenreceiptspanel.20")}>
          <div className="citizen-card-head">
            <h3>{t("portal.citizenreceiptspanel.21")} <code>{openedReceiptId.slice(0, 8)}</code></h3>
            <button type="button" className="button-secondary" onClick={() => onOpenReceipt(null)}>
              {t("portal.citizenreceiptspanel.22")}
            </button>
          </div>
          {loadingDetail ? <p role="status" className="hosted-subnote">{t("portal.citizenreceiptspanel.23")}</p> : null}
          {detailError ? <p role="alert" className="form-alert">{detailError}</p> : null}
          {detail ? (
            <dl className="citizen-kv">
              <div>
                <dt>{t("portal.citizenreceiptspanel.24")}</dt>
                <dd>{t(RECEIPT_STATUS_LABELS[detail.receipt.status])}</dd>
              </div>
              {detail.receipt.machineVersion?.pages[0] ? (
                <div>
                  <dt>{t("portal.citizenreceiptspanel.25")}</dt>
                  <dd><code>{detail.receipt.machineVersion.pages[0].source_url}</code></dd>
                </div>
              ) : null}
              {detail.receipt.failure_reason ? (
                <div>
                  <dt>{t("portal.citizenreceiptspanel.26")}</dt>
                  <dd>{detail.receipt.failure_reason}</dd>
                </div>
              ) : null}
              {detail.incorporation ? (
                <div>
                  <dt>{t("portal.citizenreceiptspanel.27")}</dt>
                  <dd>
                    {t(INCORPORATION_LABELS[detail.incorporation.state])}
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
