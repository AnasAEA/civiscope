import type { MessageKey } from "@/lib/i18n/en";
import type { Translator } from "@/lib/i18n/translator";
import type { LiveVisibility } from "@/lib/live-participation";
import { CitizenApiError, mapCitizenApiError } from "./citizen-api";
import { LiveApiError } from "./live-api-client";

const LIVE_ERROR_CODES = new Set([
  "actor_rate_limit", "sign_in_required", "live_window_closed", "run_budget_exhausted", "request_budget_exhausted",
  "download_budget_exhausted", "stale_version", "source_already_present", "owner_required", "cannot_cancel",
  "state_busy", "live_backend_unavailable", "invalid_public_url", "seed_unavailable", "collecting_timeout",
  "analyzing_timeout", "collecting_failed", "analyzing_failed", "unknown_job", "unknown_version",
  "unknown_evidence_request", "evidence_request_not_open", "contributions_closed", "invalid_visibility",
  "job_not_ready", "no_published_version",
]);

/**
 * A gateway error code in the reader's language. liveApiErrorMessage keeps the English for
 * LiveApiError.message; this is what the page shows.
 */
export function liveErrorText(tr: Translator, code: string | null | undefined, retryAfter?: string | null): string {
  if (!code || !LIVE_ERROR_CODES.has(code)) return tr.t("liveError.default");
  if (code === "actor_rate_limit") {
    const retry = retryAfter && /^\d+$/.test(retryAfter)
      ? tr.t("liveError.retryAfter", { seconds: Number(retryAfter) })
      : tr.t("liveError.waitBefore");
    return `${tr.t("liveError.actor_rate_limit")} ${retry}`;
  }
  return tr.t(`liveError.${code}` as MessageKey);
}

/**
 * What to show for a failed call: a gateway error by its code; any other error keeps its own message in
 * English and gets the given fallback in French, since browser and network messages are English.
 */
export function errorText(tr: Translator, err: unknown, fallback: MessageKey): string {
  if (err instanceof LiveApiError) return liveErrorText(tr, err.code, err.retryAfter);
  if (tr.locale === "en" && err instanceof Error && err.message) return err.message;
  return tr.t(fallback);
}

/** Visibility wording in the reader's language. visibilityMeta keeps the tone and the English reference. */
export function visibilityText(tr: Translator, visibility: LiveVisibility) {
  return {
    label: tr.t(`visibility.${visibility}.label`),
    shortLabel: tr.t(`visibility.${visibility}.short`),
    description: tr.t(`visibility.${visibility}.description`),
  };
}

/** Citizen API error details (citizen-errors.ts passthrough set) and their dictionary keys. */
const CITIZEN_ERROR_KEYS: Readonly<Record<string, string>> = {
  "Email verification required": "verify",
  "Registration required": "registration",
  "Registration is closed": "closed",
  "Sign-in methods need review": "methods",
  "Account suspended": "suspended",
  "Account closed": "accountClosed",
  "Account closure needs the operator": "closureOperator",
  "Recent sign-in required": "recent",
  "Administrator access required": "admin",
  "Administrator accounts are managed by the operator": "adminManaged",
  "Paused by administrators": "paused",
  "Self-review is not permitted": "selfReview",
  "Affected input attribution is unknown": "attribution",
  "Correction author or moderator required": "correctionAuthor",
  "Only the comment author can retract a comment": "commentAuthor",
  "Hosted access is read-only": "readOnly",
  "Terms changed": "terms",
  "Investigation is locked": "locked",
  "Evidence request is not open": "requestClosed",
  "Correction is still active": "correctionActive",
  "Moderation action was superseded": "superseded",
  "Moderation request is already resolved": "resolved",
  "Restriction is already lifted": "lifted",
  "Only machine suggestions can be rejected": "machineOnly",
  "URL is outside the collection's source profile": "outsideProfile",
  "Follow limit reached": "followLimit",
  "Moderation request does not match target": "mismatch",
  "Withdrawal corrections cannot be disputed": "withdrawal",
  "Workspace temporarily unavailable": "unavailable",
  "You do not have access to this action": "noAccess",
  "Resource not found": "notFound",
  "The submission conflicts with saved work. Check the latest information and try again.": "conflict",
  "Check the submitted fields and try again.": "fields",
  "Submission limit reached": "submissionLimit",
};

/**
 * A Citizen API failure in the reader's language. mapCitizenApiError stays the English reference (and is
 * what English readers see); French readers get the same message from the dictionaries.
 */
export function citizenErrorText(tr: Translator, error: unknown): string {
  if (tr.locale === "en") return mapCitizenApiError(error);
  if (!(error instanceof CitizenApiError)) return tr.t("citizenError.default");
  if (error.status === 401) return tr.t("citizenError.session");
  if (error.status === 429) {
    return error.retryAfter
      ? tr.t("citizenError.limitRetry", { seconds: error.retryAfter })
      : tr.t("citizenError.limit");
  }
  const key = CITIZEN_ERROR_KEYS[error.detail];
  return key ? tr.t(`citizenError.${key}` as MessageKey) : error.detail;
}
