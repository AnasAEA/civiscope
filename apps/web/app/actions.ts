"use server";

import { randomUUID } from "node:crypto";
import { redirect } from "next/navigation";

import { type InvalidField, submitReport } from "@/lib/api";
import { setReceiptToken } from "@/lib/cookies";

// Matches Identifier in contracts/common.py and idempotency_key in contracts/reports.py.
const SESSION_REF_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const IDEMPOTENCY_KEY_RE = /^[A-Za-z0-9_-]{8,128}$/;
const MAX_NOTE_CODE_POINTS = 2000;
const MAX_URL_LENGTH = 2048;

export type SubmitReportState = {
  error: string | null;
  status: number | null;
  invalidField: InvalidField | null;
  // Rotated locally on 409 conflicts so the user can resubmit safely without auto-retrying.
  nextIdempotencyKey: string | null;
};

function readStringField(formData: FormData, key: string): string {
  const value = formData.get(key);
  return typeof value === "string" ? value : "";
}

function isValidHttpUrl(raw: string): boolean {
  if (raw.length === 0 || raw.length > MAX_URL_LENGTH) {
    return false;
  }
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function errorState(
  error: string,
  status: number,
  invalidField: InvalidField | null = null,
  nextIdempotencyKey: string | null = null
): SubmitReportState {
  return { error, status, invalidField, nextIdempotencyKey };
}

/**
 * Validates the submitted report on the server, forwards it to FastAPI, saves the
 * returned receipt token in an HttpOnly cookie, and redirects to the receipt page.
 * Never returns API response fields, tokens, or echoed user input to the client.
 */
export async function submitReportAction(
  prevState: SubmitReportState,
  formData: FormData
): Promise<SubmitReportState> {
  const submittedUrl = readStringField(formData, "submitted_url").trim();
  // Keep a server-rotated 409 key across subsequent network retries if the user did not edit inputs.
  const rawSubmittedKey = readStringField(formData, "idempotency_key").trim();
  const carriedConflictKey =
    prevState.nextIdempotencyKey && rawSubmittedKey === prevState.nextIdempotencyKey
      ? prevState.nextIdempotencyKey
      : null;

  if (!isValidHttpUrl(submittedUrl)) {
    return errorState(
      "The form has an invalid value in: seed URL.",
      422,
      "submitted_url",
      carriedConflictKey
    );
  }

  // Browsers turn textarea line breaks into CRLF on POST; normalize to LF so length matches Python's len().
  const rawNote = readStringField(formData, "note").replace(/\r\n?/g, "\n");
  if (Array.from(rawNote).length > MAX_NOTE_CODE_POINTS) {
    return errorState(
      "The form has an invalid value in: contributor note.",
      422,
      "note",
      carriedConflictKey
    );
  }
  const note = rawNote.length > 0 ? rawNote : null;

  // Fall back to server-generated UUIDs if submitted before JS loads so the form still works without JS.
  const idempotencyKey = IDEMPOTENCY_KEY_RE.test(rawSubmittedKey) ? rawSubmittedKey : randomUUID();

  const rawSessionRef = readStringField(formData, "session_ref").trim();
  const sessionRef = SESSION_REF_RE.test(rawSessionRef) ? rawSessionRef : randomUUID();

  const result = await submitReport({
    collection_id: "checkpoint-fixture",
    submitted_url: submittedUrl,
    contributor: {
      session_ref: sessionRef,
      note,
    },
    idempotency_key: idempotencyKey,
  });

  if (!result.ok) {
    const rotatedKey = result.status === 409 ? randomUUID() : carriedConflictKey;
    return errorState(result.error, result.status, result.invalidField ?? null, rotatedKey);
  }

  const receiptId = result.data.receipt_id.toLowerCase();
  try {
    await setReceiptToken(receiptId, result.data.private_token);
  } catch {
    return errorState(
      "Could not save the private receipt credential in this browser. Please try again.",
      503
    );
  }

  // Must stay outside try/catch because Next.js implements redirect() by throwing internally.
  redirect(`/receipts/${receiptId}`);
}
