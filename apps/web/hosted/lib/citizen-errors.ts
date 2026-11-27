/**
 * Exact error details from the pinned P0 API contract (9c83e3c, incl. pending amendment 16).
 *
 * The same-origin proxy passes these through unchanged in citizen mode;
 * any unlisted detail falls back to the generic status message.
 */
export const CITIZEN_PASSTHROUGH_ERRORS: Readonly<Record<number, ReadonlySet<string>>> = {
  401: new Set([
    "Valid sign-in required",
  ]),
  403: new Set([
    "Email verification required",
    "Registration required",
    "Registration is closed",
    "Sign-in methods need review",
    "Account suspended",
    "Account closed",
    "Account closure needs the operator",
    "Recent sign-in required",
    "Administrator access required",
    "Administrator accounts are managed by the operator",
    "Paused by administrators",
    "Self-review is not permitted",
    "Affected input attribution is unknown",
    "Correction author or moderator required",
    "Only the comment author can retract a comment",
    "Hosted access is read-only",
    "Participant access required",
  ]),
  404: new Set([
    "Resource not found",
  ]),
  409: new Set([
    "Terms changed",
    "Investigation is locked",
    "Evidence request is not open",
    "Correction is still active",
    "Moderation action was superseded",
    "Moderation request is already resolved",
    "Restriction is already lifted",
    "Idempotency key payload conflict",
    "Stale investigation version",
    "Stale correction target",
    "Relationship already rejected",
  ]),
  422: new Set([
    "Only machine suggestions can be rejected",
    "URL is outside the collection's source profile",
    "Follow limit reached",
    "Moderation request does not match target",
    "Withdrawal corrections cannot be disputed",
  ]),
  429: new Set([
    "Admission limit reached",
  ]),
};

export function resolveCitizenProxyError(
  status: number,
  detail: unknown,
  retryAfter?: string | null,
): { status: number; detail: string; retryAfter?: string | null } {
  if (status >= 500) {
    return { status: 503, detail: "Workspace temporarily unavailable" };
  }
  const text = typeof detail === "string" ? detail : null;
  if (status === 401) {
    return text === "Valid sign-in required"
      ? { status: 401, detail: text }
      : { status: 503, detail: "Workspace temporarily unavailable" };
  }
  if (status === 403 && text === "Workload access required") {
    return { status: 503, detail: "Workspace temporarily unavailable" };
  }

  const allowed = CITIZEN_PASSTHROUGH_ERRORS[status];
  if (text && allowed?.has(text)) {
    return {
      status,
      detail: text,
      retryAfter: status === 429 ? retryAfter : undefined,
    };
  }

  if (status === 403) return { status: 403, detail: "You do not have access to this action" };
  if (status === 404) return { status: 404, detail: "Resource not found" };
  if (status === 409) {
    return { status: 409, detail: "The submission conflicts with saved work. Check the latest information and try again." };
  }
  if (status === 422) return { status: 422, detail: "Check the submitted fields and try again." };
  if (status === 429) return { status: 429, detail: "Submission limit reached", retryAfter };
  return { status: 503, detail: "Workspace temporarily unavailable" };
}
