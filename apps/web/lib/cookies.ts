// Cookie helpers run only on the Next.js server so tokens never reach browser JavaScript.
import "server-only";

import { cookies, headers } from "next/headers";

// Receipt tokens never expire on the backend, so this 24-hour cookie sets browser access life.
export const RECEIPT_COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24;

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const TOKEN_RE = /^[0-9a-f]{64}$/;

export function receiptCookieName(receiptId: string): string {
  return `civiscope_receipt_${receiptId.toLowerCase()}`;
}

export function receiptCookiePath(receiptId: string): string {
  // Keep #36 evidence endpoints under /receipts/<id>/... so the browser sends this cookie there too.
  return `/receipts/${receiptId.toLowerCase()}`;
}

// Local dev and smoke tests use plain http://127.0.0.1; only set Secure over HTTPS.
async function isHttpsRequest(): Promise<boolean> {
  const headerStore = await headers();
  const origin = headerStore.get("origin");
  if (origin?.startsWith("https://")) {
    return true;
  }
  const forwardedProto = headerStore.get("x-forwarded-proto")?.split(",")[0]?.trim().toLowerCase();
  return forwardedProto === "https";
}

/** Reads the private receipt token for one receipt from the request's HttpOnly cookies. */
export async function getReceiptToken(receiptId: string): Promise<string | null> {
  if (!UUID_RE.test(receiptId)) {
    return null;
  }
  const cookieStore = await cookies();
  const value = cookieStore.get(receiptCookieName(receiptId))?.value?.trim();
  return value && value.length > 0 ? value : null;
}

/** Saves the private receipt token inside a scoped 24-hour HttpOnly cookie. */
export async function setReceiptToken(receiptId: string, token: string): Promise<void> {
  if (!UUID_RE.test(receiptId) || !TOKEN_RE.test(token)) {
    throw new Error("Invalid receipt credential format");
  }
  const [cookieStore, secure] = await Promise.all([cookies(), isHttpsRequest()]);
  cookieStore.set(receiptCookieName(receiptId), token, {
    httpOnly: true,
    sameSite: "lax",
    path: receiptCookiePath(receiptId),
    maxAge: RECEIPT_COOKIE_MAX_AGE_SECONDS,
    secure,
  });
}
