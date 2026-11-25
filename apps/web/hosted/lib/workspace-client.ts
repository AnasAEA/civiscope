import type { User } from "firebase/auth";
import { z } from "zod";
import { REQUEST_ID_RE } from "@/lib/ids";

// The workspace runs under a script policy that disallows dynamic evaluation.
if (typeof window !== "undefined") z.config({ jitless: true });

const work = z.enum(["real", "synthetic"]);
const action = z.enum(["report", "read", "correct", "endorse", "invite"]);
const uuid = z.uuid();
const jobStatus = z.enum(["queued", "running", "succeeded", "partial", "blocked", "failed"]);

export function collectionLabel(id: string) {
  return id === "govuk-news" ? "GOV.UK news" : id;
}

const collection = z.object({
  collection_id: z.string(),
  work,
  actions: z.array(action),
});

export const workspaceSchema = z.object({
  principal_id: uuid,
  stage: z.enum(["rehearsal", "release"]),
  access_mode: z.enum(["read_only", "read_write"]),
  can_act: z.boolean(),
  collections: z.array(collection),
  investigations: z.array(collection.extend({ investigation_id: uuid })),
  investigations_truncated: z.boolean(),
});

export const receiptPageSchema = z.object({
  items: z.array(z.object({
    receipt_id: uuid,
    investigation_id: uuid,
    kind: z.enum(["report", "contribution"]),
    status: jobStatus,
    work,
    created_at: z.iso.datetime({ offset: true }),
  })),
  next_before: uuid.nullable(),
});

export const receiptIncorporationSchema = z.object({
  investigation_id: uuid,
  state: z.enum(["collecting", "nothing_to_add", "pending", "included", "unknown"]),
  addresses_request: z.boolean(),
  reader: z.object({
    state: z.enum(["collecting", "nothing_to_add", "update_queued", "update_running", "included", "update_failed", "unknown"]),
    version: z.object({ version_record_id: uuid, sequence: z.number().int().positive() }).nullable(),
    evidence_request_id: z.string().regex(REQUEST_ID_RE).nullable(),
  }).nullable(),
});

export const acceptedSchema = z.object({ receipt_id: uuid, investigation_id: uuid });
export const requestResolutionSchema = z.object({
  ref: z.string().regex(/^prq_[a-z2-7]{26}$/),
  investigation_id: uuid,
  evidence_request_id: z.string().regex(REQUEST_ID_RE),
  gap: z.enum(["open", "resolved", "withdrawn", "unknown"]),
  actions: z.array(z.enum(["read", "invite", "contribute"])),
});
export type PublicRequestContext = { ref: string; caseHref: string };

export const recipientsSchema = z.object({
  items: z.array(z.object({ principal_id: uuid, label: z.string().nullable() })),
});
export const invitationSchema = z.object({
  invitation_id: uuid,
  token: z.string().regex(/^inv_[A-Za-z0-9_-]{43}$/),
  expires_at: z.iso.datetime({ offset: true }),
  evidence_request_id: z.string().nullable(),
});

export type WorkspaceData = z.infer<typeof workspaceSchema>;
export type ReceiptPage = z.infer<typeof receiptPageSchema>;
export type ReceiptIncorporation = z.infer<typeof receiptIncorporationSchema>;
export type CaseAccess = WorkspaceData["investigations"][number];
export type WorkspaceRequest = (path: string, init?: RequestInit) => Promise<unknown>;

export class WorkspaceError extends Error {
  constructor(public status: number, message: string, public retryAfter?: string) {
    super(message);
  }
}

export function workspaceMessage(error: unknown): string {
  if (error instanceof WorkspaceError) {
    if (error.status === 401) return "Your session ended. Sign in again.";
    if (error.status === 403 && error.message === "Participant access required") {
      return "This account does not have participant access.";
    }
    if (error.status === 429 && error.retryAfter) {
      return `Submission limit reached. Try again in ${error.retryAfter} seconds.`;
    }
    return error.message;
  }
  return "The workspace could not complete this request. Try again shortly.";
}

export async function requestWorkspace(user: User, path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  let token: string;
  try {
    token = await user.getIdToken();
  } catch (error) {
    const code = error && typeof error === "object" && "code" in error ? error.code : null;
    if (code === "auth/user-disabled") throw new WorkspaceError(403, "Participant access required");
    if (code === "auth/user-token-expired" || code === "auth/invalid-user-token") {
      throw new WorkspaceError(401, "Valid sign-in required");
    }
    throw new WorkspaceError(503, "Workspace temporarily unavailable");
  }
  headers.set("Authorization", `Bearer ${token}`);
  if (init?.body) headers.set("Content-Type", "application/json");
  const response = await fetch(`/api/workspace${path}`, {
    ...init, headers, cache: "no-store", credentials: "omit", redirect: "error",
  });
  if (response.status === 204) return null;
  const payload = await response.json();
  if (!response.ok) {
    const message = typeof payload?.detail === "string" ? payload.detail : "Workspace temporarily unavailable";
    throw new WorkspaceError(response.status, message, response.headers.get("Retry-After") ?? undefined);
  }
  return payload as unknown;
}
