import { z } from "zod";

import type {
  AdminAccountItem,
  AdminModerationRequestItem,
  AdminPermission,
  AdminRestrictionItem,
  CitizenApiClient,
  CitizenCorrection,
  FetchLike,
  TokenProvider,
} from "./citizen-api";

if (typeof window !== "undefined") z.config({ jitless: true });

export const ADMIN_SECTION_ORDER = [
  "accounts",
  "moderation",
  "investigations",
  "actions",
  "controls",
  "audit",
] as const;

export type AdminSection = (typeof ADMIN_SECTION_ORDER)[number];

export const ADMIN_REASON_CODES = [
  { value: "spam", label: "Spam or unsolicited content" },
  { value: "abuse", label: "Abuse or harassment" },
  { value: "personal_data", label: "Personal data exposure" },
  { value: "misleading", label: "Misleading or fabricated content" },
  { value: "wrong_correction", label: "Wrong or invalid correction" },
  { value: "other", label: "Other policy or operational reason" },
] as const;

export type AdminReasonCode = (typeof ADMIN_REASON_CODES)[number]["value"];
export type ModerationActionKind = "hide" | "restore" | "lock" | "unlock";
export type ModerationTargetKind = "investigation" | "correction" | "comment";

const versionMachineIdSchema = z.object({
  machine_version_id: z.string().min(1),
});

export function canAccessAdminSection(
  section: AdminSection,
  permissions: readonly AdminPermission[],
): boolean {
  switch (section) {
    case "accounts":
      return permissions.includes("admin:accounts");
    case "moderation":
      return permissions.includes("admin:moderation");
    case "investigations":
      return permissions.includes("admin:investigations") || permissions.includes("admin:moderation");
    case "actions":
      return permissions.includes("admin:moderation");
    case "controls":
      return permissions.includes("admin:config");
    case "audit":
      return permissions.includes("admin:audit");
  }
}

export function defaultAdminSection(permissions: readonly AdminPermission[]): AdminSection {
  for (const section of ADMIN_SECTION_ORDER) {
    if (canAccessAdminSection(section, permissions)) return section;
  }
  return "accounts";
}

export function canApplyModerationAction(
  action: ModerationActionKind,
  targetKind: ModerationTargetKind,
  permissions: readonly AdminPermission[],
): boolean {
  if (action === "lock" || action === "unlock") {
    return targetKind === "investigation" && permissions.includes("admin:investigations");
  }
  return permissions.includes("admin:moderation");
}

export function canWithdrawCorrectionAsModerator(
  correction: Pick<CitizenCorrection, "active" | "action">,
  permissions: readonly AdminPermission[],
): boolean {
  return (
    permissions.includes("admin:moderation")
    && correction.active
    && correction.action !== "withdraw"
  );
}

export function canManageTargetAccount(account: Pick<AdminAccountItem, "account_type">): boolean {
  return account.account_type !== "administrator";
}

export function isRestrictionActive(
  restriction: Pick<AdminRestrictionItem, "lifted_at" | "ends_at">,
  nowMs = Date.now(),
): boolean {
  if (restriction.lifted_at !== null) return false;
  if (restriction.ends_at === null) return true;
  const endsMs = Date.parse(restriction.ends_at);
  return Number.isNaN(endsMs) || endsMs > nowMs;
}

export function partitionRestrictions(
  restrictions: readonly AdminRestrictionItem[],
  nowMs = Date.now(),
): { active: AdminRestrictionItem[]; historical: AdminRestrictionItem[] } {
  const active: AdminRestrictionItem[] = [];
  const historical: AdminRestrictionItem[] = [];
  for (const item of restrictions) {
    if (isRestrictionActive(item, nowMs)) {
      active.push(item);
    } else {
      historical.push(item);
    }
  }
  return { active, historical };
}

export function validateAdminNote(
  rawNote: string,
  maxLen = 1000,
): { ok: true; value: string } | { ok: false; error: string } {
  const value = rawNote.trim();
  if (!value) {
    return { ok: false, error: "Enter a short note explaining this decision." };
  }
  if (value.length > maxLen) {
    return { ok: false, error: `Note must be at most ${maxLen} characters.` };
  }
  return { ok: true, value };
}

export function validateFutureEndsAt(
  rawValue: string,
  nowMs = Date.now(),
): { ok: true; value: string | null } | { ok: false; error: string } {
  const trimmed = rawValue.trim();
  if (!trimmed) return { ok: true, value: null };
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) {
    return { ok: false, error: "Enter a valid end date and time, or leave blank for indefinite." };
  }
  if (parsed.getTime() <= nowMs) {
    return { ok: false, error: "Suspension end time must be in the future." };
  }
  return { ok: true, value: parsed.toISOString() };
}

export function moderationActionTargetForRequest(
  req: Pick<AdminModerationRequestItem, "target" | "investigation_id">,
): { kind: ModerationTargetKind; id: string; viaInvestigation: boolean } | null {
  if (
    req.target.kind === "investigation"
    || req.target.kind === "correction"
    || req.target.kind === "comment"
  ) {
    return { kind: req.target.kind, id: req.target.id, viaInvestigation: false };
  }
  if (req.target.kind === "contribution" && req.investigation_id) {
    return { kind: "investigation", id: req.investigation_id, viaInvestigation: true };
  }
  return null;
}

/**
 * Walk the linear successor chain from a correction ID to its head.
 * Mirrors backend `_correction_is_active` traversal on visible corrections.
 */
export function findCorrectionChainHead(
  corrections: readonly CitizenCorrection[],
  startCorrectionId: string,
): CitizenCorrection | null {
  const byId = new Map<string, CitizenCorrection>();
  const byPrior = new Map<string, CitizenCorrection>();
  for (const item of corrections) {
    byId.set(item.correction_id, item);
    if (item.prior_correction_id) {
      byPrior.set(item.prior_correction_id, item);
    }
  }
  const start = byId.get(startCorrectionId);
  if (!start) return null;

  let current: CitizenCorrection = start;
  const visited = new Set<string>([current.correction_id]);
  while (true) {
    const next: CitizenCorrection | undefined =
      (current.successor_id ? byId.get(current.successor_id) : undefined)
      ?? byPrior.get(current.correction_id);
    if (!next || visited.has(next.correction_id)) break;
    visited.add(next.correction_id);
    current = next;
  }
  return current;
}

export type ApiErrorFactory = (status: number, detail: string, retryAfter?: string) => Error;

function defaultApiError(status: number, detail: string): Error {
  const err = new Error(detail) as Error & { status: number; detail: string };
  err.status = status;
  err.detail = detail;
  return err;
}

function generateIdempotencyKey(prefix = "cor"): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${prefix}_${hex}`;
}

export async function fetchInvestigationVersionMachineId(
  getToken: TokenProvider,
  investigationId: string,
  versionRecordId: string,
  fetchImpl: FetchLike = fetch,
  createError: ApiErrorFactory = defaultApiError,
): Promise<string> {
  let token: string;
  try {
    token = await getToken();
  } catch (err) {
    const code = err && typeof err === "object" && "code" in err ? err.code : null;
    if (code === "auth/user-disabled") throw createError(403, "Account suspended");
    if (code === "auth/user-token-expired" || code === "auth/invalid-user-token") {
      throw createError(401, "Valid sign-in required");
    }
    throw createError(503, "Workspace temporarily unavailable");
  }

  let response: Response;
  try {
    response = await fetchImpl(
      `/api/workspace/investigations/${investigationId}/versions/${versionRecordId}`,
      {
        method: "GET",
        headers: new Headers({
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
        }),
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
      },
    );
  } catch {
    throw createError(503, "Workspace temporarily unavailable");
  }

  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload && typeof payload.detail === "string"
        ? payload.detail
        : "Workspace temporarily unavailable";
    throw createError(response.status, detail, response.headers.get("Retry-After") ?? undefined);
  }

  return versionMachineIdSchema.parse(payload).machine_version_id;
}

export async function withdrawCorrectionAsModerator(
  api: Pick<CitizenApiClient, "getInvestigation" | "submitCorrection">,
  getToken: TokenProvider,
  input: {
    investigationId: string;
    correction: Pick<CitizenCorrection, "correction_id" | "target_version_record_id" | "relationship_id">;
    reason: string;
    idempotencyKey?: string;
  },
  fetchImpl: FetchLike = fetch,
  createError: ApiErrorFactory = defaultApiError,
): Promise<unknown> {
  const checked = validateAdminNote(input.reason, 2000);
  if (!checked.ok) {
    throw new Error(checked.error);
  }
  const detail = await api.getInvestigation(input.investigationId);
  if (!detail.current_version) {
    throw createError(409, "Stale investigation version");
  }
  const machineVersionId = await fetchInvestigationVersionMachineId(
    getToken,
    input.investigationId,
    detail.current_version.version_record_id,
    fetchImpl,
    createError,
  );
  return api.submitCorrection(input.investigationId, {
    action: "withdraw",
    target_version_record_id: input.correction.target_version_record_id,
    relationship_id: input.correction.relationship_id,
    prior_correction_id: input.correction.correction_id,
    reason: checked.value,
    expected_machine_version_id: machineVersionId,
    expected_revision: detail.revision,
    idempotency_key: input.idempotencyKey ?? generateIdempotencyKey("cor"),
  });
}
