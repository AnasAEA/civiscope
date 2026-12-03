import type { MessageKey } from "@/lib/i18n/en";
import type { Translator } from "@/lib/i18n/translator";
import type { LiveVisibility } from "@/lib/live-participation";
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
