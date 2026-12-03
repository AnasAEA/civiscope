import type { LiveVisibility, MyLiveInvestigation } from "@/lib/live-participation";
import type { LiveJobSummary } from "./live-api-client";

export const SUBMISSION_DRAFT_STORAGE_KEY = "civiscope:investigation-submission-draft:v1";
export const SUBMISSION_ATTEMPT_STORAGE_KEY = "civiscope:investigation-submission-attempt:v1";
export const MAX_SUBMISSION_URL_LENGTH = 2048;
// The live gateway answers 422 for a focus longer than 280 characters (clean_label in
// apps/api/evaluation/public_web_live.py), so the form must not accept more.
export const MAX_SUBMISSION_QUESTION_LENGTH = 280;
export const MAX_SUBMISSION_TITLE_LENGTH = 160;

export type SubmissionDraft = {
  url: string;
  question: string;
  title: string;
  visibility: LiveVisibility;
};

export const DEFAULT_SUBMISSION_DRAFT: SubmissionDraft = {
  url: "",
  question: "",
  title: "",
  visibility: "private",
};

export type UrlDiagnosticCode =
  | "empty"
  | "too_long"
  | "missing_scheme"
  | "insecure_http"
  | "unsupported_protocol"
  | "credentials_in_url"
  | "query_or_fragment"
  | "private_host"
  | "invalid_format";

export type UrlDiagnostic =
  | { ok: true; url: string }
  | {
      ok: false;
      code: UrlDiagnosticCode;
      message: string;
      howToFix: string;
      suggestedUrl: string | null;
      suggestedLabel: string | null;
    };

export type SubmissionVisibilityOption = {
  value: LiveVisibility;
  label: string;
  badge?: string;
  summary: string;
};

export const SUBMISSION_VISIBILITY_OPTIONS: readonly SubmissionVisibilityOption[] = [
  {
    value: "private",
    label: "Private",
    badge: "Default",
    summary: "Only you can view this investigation. You can publish it later if you choose.",
  },
  {
    value: "public_read",
    label: "Public — read only",
    summary: "Listed in the public directory so anyone can read the saved sources and evidence.",
  },
  {
    value: "public_open",
    label: "Public — open to contributions",
    summary: "Listed publicly, and signed-in citizens can send primary sources for its open evidence requests. Choose this when you want your group's help.",
  },
] as const;

export type SubmissionPhaseId = LiveJobSummary["phase"];

export type SubmissionPhaseStep = {
  id: SubmissionPhaseId;
  label: string;
  description: string;
  state: "pending" | "active" | "done";
};

const PHASE_ORDER: readonly SubmissionPhaseId[] = ["queued", "collecting", "analyzing", "finished"];

const PHASE_COPY: Record<SubmissionPhaseId, { label: string; description: string }> = {
  queued: {
    label: "Queued",
    description: "Waiting for an available investigation slot.",
  },
  collecting: {
    label: "Collecting sources",
    description: "Saving dated copies of accessible public pages.",
  },
  analyzing: {
    label: "Analyzing evidence",
    description: "Comparing the article's claims with the saved pages and listing open evidence requests.",
  },
  finished: {
    label: "Ready",
    description: "Initial dossier and dated evidence record are ready to review.",
  },
};

export type SubmissionErrorKind =
  | "auth"
  | "validation"
  | "rate_limit"
  | "unavailable"
  | "closed"
  | "network"
  | "unconfirmed"
  | "unknown";

export type SubmissionErrorFeedback = {
  kind: SubmissionErrorKind;
  title: string;
  message: string;
  recoveryHint: string;
  canRetry: boolean;
  requiresSignIn: boolean;
  focusUrl: boolean;
};

const PRIVATE_HOST_RE =
  /^(localhost|.*\.localhost|.*\.local|.*\.internal|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|169\.254\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|0\.0\.0\.0|\[?::1\]?)$/i;

const SCHEME_PREFIX_RE = /^[a-zA-Z][a-zA-Z\d+\-.]*:/;
const LIKELY_HOST_RE = /^[a-zA-Z\d-]+(\.[a-zA-Z\d-]+)+([/:?#].*)?$/;

function isValidCanonicalPublicHttps(candidate: string): boolean {
  if (!candidate || candidate.length > MAX_SUBMISSION_URL_LENGTH) return false;
  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return false;
  }
  if (parsed.protocol !== "https:") return false;
  if (parsed.username || parsed.password) return false;
  if (parsed.search || parsed.hash) return false;
  if (!parsed.hostname || !parsed.hostname.includes(".")) return false;
  if (PRIVATE_HOST_RE.test(parsed.hostname)) return false;
  return true;
}

function buildCleanHttpsUrl(parsed: URL): string | null {
  if (parsed.username || parsed.password) return null;
  if (!parsed.hostname || !parsed.hostname.includes(".")) return null;
  if (PRIVATE_HOST_RE.test(parsed.hostname)) return null;
  const cleaned = new URL(parsed.toString());
  cleaned.protocol = "https:";
  cleaned.search = "";
  cleaned.hash = "";
  const formatted = cleaned.toString();
  return isValidCanonicalPublicHttps(formatted) ? formatted : null;
}

/**
 * Citizen-friendly URL validator aligned with validateLiveSeedUrl.
 * Explains exactly why a URL was rejected and, when safe, offers a canonical HTTPS fix.
 */
export function diagnoseSubmissionUrl(raw: string): UrlDiagnostic {
  const trimmed = raw.trim();
  if (!trimmed) {
    return {
      ok: false,
      code: "empty",
      message: "Paste a public article or report URL to begin.",
      howToFix: "Copy the address from your browser's address bar, starting with https://.",
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  if (trimmed.length > MAX_SUBMISSION_URL_LENGTH) {
    return {
      ok: false,
      code: "too_long",
      message: "This web address is too long.",
      howToFix: `Use a direct article URL under ${MAX_SUBMISSION_URL_LENGTH.toLocaleString("en-US")} characters without tracking parameters.`,
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  if (!SCHEME_PREFIX_RE.test(trimmed)) {
    if (!/\s/.test(trimmed) && LIKELY_HOST_RE.test(trimmed)) {
      try {
        const candidate = new URL(`https://${trimmed}`);
        const cleaned = buildCleanHttpsUrl(candidate);
        if (cleaned) {
          const hadExtras = Boolean(candidate.search || candidate.hash);
          return {
            ok: false,
            code: "missing_scheme",
            message: "This web address is missing https:// at the start.",
            howToFix: hadExtras
              ? "Add https:// at the start and remove any ?query or #section at the end."
              : "Add https:// at the start of the web address.",
            suggestedUrl: cleaned,
            suggestedLabel: hadExtras ? "Add https:// and clean URL" : "Add https://",
          };
        }
      } catch {
        // Fall through to invalid_format below
      }
    }
    return {
      ok: false,
      code: "invalid_format",
      message: "That does not look like a complete web address.",
      howToFix: "Enter a full public address without spaces, such as https://publisher.org/article.",
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return {
      ok: false,
      code: "invalid_format",
      message: "This web address could not be read.",
      howToFix: "Check for typos or spaces. It should look like https://publisher.org/article.",
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  if (parsed.protocol === "http:") {
    const cleaned = buildCleanHttpsUrl(parsed);
    const hadExtras = Boolean(parsed.search || parsed.hash);
    return {
      ok: false,
      code: "insecure_http",
      message: "Only secure https:// web addresses are accepted.",
      howToFix: hadExtras
        ? "Change http:// to https:// and remove any ?query or #section from the end."
        : "Change http:// to https:// at the start of the address.",
      suggestedUrl: cleaned,
      suggestedLabel: hadExtras ? "Switch to https:// and clean URL" : "Switch to https://",
    };
  }

  if (parsed.protocol !== "https:") {
    return {
      ok: false,
      code: "unsupported_protocol",
      message: "Only public web pages starting with https:// can be investigated.",
      howToFix: "Paste a normal https:// link to a public article or report.",
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  if (parsed.username || parsed.password) {
    return {
      ok: false,
      code: "credentials_in_url",
      message: "Web addresses containing a username or password are not allowed.",
      howToFix: "Remove any login credentials before the domain name and try again.",
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  if (PRIVATE_HOST_RE.test(parsed.hostname) || !parsed.hostname.includes(".")) {
    return {
      ok: false,
      code: "private_host",
      message: "Local or private network addresses cannot be investigated.",
      howToFix: "Paste a publicly accessible https:// article or report URL instead.",
      suggestedUrl: null,
      suggestedLabel: null,
    };
  }

  if (parsed.search || parsed.hash) {
    const cleaned = buildCleanHttpsUrl(parsed);
    const hasQuery = Boolean(parsed.search);
    const hasHash = Boolean(parsed.hash);
    const extraLabel =
      hasQuery && hasHash
        ? "query parameters (?…) and section anchor (#…)"
        : hasQuery
          ? "query parameters (?…)"
          : "section anchor (#…)";
    return {
      ok: false,
      code: "query_or_fragment",
      message: `Remove the ${extraLabel} from the end of the URL.`,
      howToFix: "Civiscope archives the clean canonical article address without tracking parameters or page anchors.",
      suggestedUrl: cleaned,
      suggestedLabel: "Remove extra parameters",
    };
  }

  return { ok: true, url: trimmed };
}

export function isValidVisibility(value: unknown): value is LiveVisibility {
  return value === "private" || value === "public_read" || value === "public_open";
}

export function parseSubmissionDraft(raw: string | null): SubmissionDraft | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<SubmissionDraft> | null;
    if (!parsed || typeof parsed !== "object") return null;
    const url = typeof parsed.url === "string" ? parsed.url.slice(0, MAX_SUBMISSION_URL_LENGTH) : "";
    const question =
      typeof parsed.question === "string" ? parsed.question.slice(0, MAX_SUBMISSION_QUESTION_LENGTH) : "";
    const title = typeof parsed.title === "string" ? parsed.title.slice(0, MAX_SUBMISSION_TITLE_LENGTH) : "";
    const visibility = isValidVisibility(parsed.visibility) ? parsed.visibility : "private";
    if (!url && !question && !title && visibility === "private") return null;
    return { url, question, title, visibility };
  } catch {
    return null;
  }
}

export function serializeSubmissionDraft(draft: SubmissionDraft): string {
  return JSON.stringify({
    url: draft.url.slice(0, MAX_SUBMISSION_URL_LENGTH),
    question: draft.question.slice(0, MAX_SUBMISSION_QUESTION_LENGTH),
    title: draft.title.slice(0, MAX_SUBMISSION_TITLE_LENGTH),
    visibility: isValidVisibility(draft.visibility) ? draft.visibility : "private",
  });
}

export function loadSubmissionDraft(): SubmissionDraft | null {
  if (typeof window === "undefined") return null;
  try {
    return parseSubmissionDraft(window.sessionStorage.getItem(SUBMISSION_DRAFT_STORAGE_KEY));
  } catch {
    return null;
  }
}

export function saveSubmissionDraft(draft: SubmissionDraft): void {
  if (typeof window === "undefined") return;
  try {
    if (!draft.url.trim() && !draft.question.trim() && !draft.title.trim() && draft.visibility === "private") {
      window.sessionStorage.removeItem(SUBMISSION_DRAFT_STORAGE_KEY);
      return;
    }
    window.sessionStorage.setItem(SUBMISSION_DRAFT_STORAGE_KEY, serializeSubmissionDraft(draft));
  } catch {
    // Ignore storage quota or private-mode restrictions
  }
}

export function clearSubmissionDraft(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(SUBMISSION_DRAFT_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function buildSubmissionPhases(job: Pick<LiveJobSummary, "phase" | "state">): SubmissionPhaseStep[] {
  const activeIndex = Math.max(0, PHASE_ORDER.indexOf(job.phase));
  const terminalSuccess = job.state === "complete" || job.state === "partial";
  return PHASE_ORDER.map((id, index) => {
    let state: SubmissionPhaseStep["state"];
    if (terminalSuccess || index < activeIndex) {
      state = "done";
    } else if (index === activeIndex) {
      state = "active";
    } else {
      state = "pending";
    }
    return {
      id,
      label: PHASE_COPY[id].label,
      description: PHASE_COPY[id].description,
      state,
    };
  });
}

export function classifySubmissionError(input: {
  status?: number | null;
  code?: string | null;
  message?: string | null;
  retryAfter?: string | null;
}): SubmissionErrorFeedback {
  const status = input.status ?? null;
  const code = input.code ?? null;
  const fallbackMessage = input.message?.trim() || "The investigation could not be started.";
  const retrySeconds = input.retryAfter && /^\d+$/.test(input.retryAfter) ? Number(input.retryAfter) : null;
  const waitPhrase = retrySeconds ? `Wait about ${retrySeconds} seconds before trying again.` : "Wait a moment before trying again.";

  if (status === 401 || code === "sign_in_required") {
    return {
      kind: "auth",
      title: "Sign in required",
      message: "Your session needs a fresh Google sign-in before starting this investigation.",
      recoveryHint: "Your URL and notes are still in the form. Sign in with Google to continue.",
      canRetry: false,
      requiresSignIn: true,
      focusUrl: false,
    };
  }

  if (status === 422 || code === "invalid_public_url" || code === "invalid_visibility") {
    return {
      kind: "validation",
      title: "Check the web address",
      message: fallbackMessage,
      recoveryHint: "Edit the URL above to a clean, publicly accessible https:// article address, then submit again.",
      canRetry: false,
      requiresSignIn: false,
      focusUrl: code !== "invalid_visibility",
    };
  }

  if (code === "live_window_closed") {
    return {
      kind: "closed",
      title: "Live submissions are currently closed",
      message: fallbackMessage,
      recoveryHint: "You can still browse existing public investigations while live submissions are paused.",
      canRetry: false,
      requiresSignIn: false,
      focusUrl: false,
    };
  }

  if (
    status === 429 ||
    code === "actor_rate_limit" ||
    code === "run_budget_exhausted" ||
    code === "request_budget_exhausted" ||
    code === "download_budget_exhausted"
  ) {
    const isQuota =
      code === "run_budget_exhausted" ||
      code === "request_budget_exhausted" ||
      code === "download_budget_exhausted";
    return {
      kind: "rate_limit",
      title: isQuota ? "Investigation quota reached" : "Too many requests right now",
      message: fallbackMessage,
      recoveryHint: isQuota
        ? "Your form input is preserved. Try again later or browse published investigations."
        : `Your form input is preserved. ${waitPhrase}`,
      canRetry: !isQuota,
      requiresSignIn: false,
      focusUrl: false,
    };
  }

  if (status === 503 || status === 502 || status === 504 || code === "live_backend_unavailable" || code === "state_busy") {
    return {
      kind: "unavailable",
      title: "Investigation service temporarily busy",
      message: fallbackMessage,
      recoveryHint: "Your URL and notes are still here. Try submitting again in a few moments.",
      canRetry: true,
      requiresSignIn: false,
      focusUrl: false,
    };
  }

  if (status === null && /fetch|network|timeout|abort/i.test(fallbackMessage)) {
    return {
      kind: "network",
      title: "Connection interrupted",
      message: "Civiscope could not be reached right now.",
      recoveryHint: "Check your internet connection and try again. Your form input is preserved.",
      canRetry: true,
      requiresSignIn: false,
      focusUrl: false,
    };
  }

  return {
    kind: "unknown",
    title: "Could not start the investigation",
    message: fallbackMessage,
    recoveryHint: "Your input is preserved. You can review the URL and try again.",
    canRetry: true,
    requiresSignIn: false,
    focusUrl: false,
  };
}

// ---------------------------------------------------------------------------------------------
// Submission attempts (K's #180 F1)
//
// POST /v1/demo/jobs has no idempotency key: the gateway rejects any field outside mode, url,
// visibility, title and question, and gives every accepted POST a new job ID. So the browser
// keeps its own record of the attempt in sessionStorage (it survives a reload of the same tab):
//   pending  - written before the POST is sent, kept while the outcome is unknown;
//   accepted - written when the 202 arrives, with the job ID.
// After a reload, an accepted attempt is restored instead of the form, and a pending one is
// settled against GET /v1/demo/me/investigations. That works because the gateway commits the job,
// the capacity state and the owner's job index in one Firestore commit. This prevents the
// duplicates K reproduced. It is not exactly-once: a POST still in flight on the server when the
// lookup runs is not listed yet, and only an explicit "Submit again" sends a new POST then.
// ---------------------------------------------------------------------------------------------

export type SubmissionAttemptRequest = {
  url: string;
  visibility: LiveVisibility;
  title: string | null;
  question: string | null;
};

type SubmissionAttemptBase = {
  uid: string;
  request: SubmissionAttemptRequest;
  startedAt: number;
  // The owner's job IDs just before the POST, when they could be read. A job missing from this
  // list is new; without it the lookup falls back to the time window below.
  knownJobIds: string[] | null;
};

export type SubmissionAttempt =
  | (SubmissionAttemptBase & { state: "pending" })
  | (SubmissionAttemptBase & { state: "accepted"; jobId: string });

const ATTEMPT_MAX_AGE_MS = 24 * 60 * 60 * 1000;
// Gateway timestamps come from the server clock; allow for a skewed client clock.
const ATTEMPT_CLOCK_SKEW_SECONDS = 300;
const STORED_JOB_ID_RE = /^[A-Za-z0-9_-]{1,80}$/;

function isRecordLike(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseSubmissionAttempt(raw: string | null, now = Date.now()): SubmissionAttempt | null {
  if (!raw) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isRecordLike(parsed) || !isRecordLike(parsed.request)) return null;
  const { state, uid, startedAt, jobId, knownJobIds } = parsed;
  const request = parsed.request;
  if (state !== "pending" && state !== "accepted") return null;
  if (typeof uid !== "string" || uid.length === 0 || uid.length > 128) return null;
  if (typeof startedAt !== "number" || !Number.isFinite(startedAt)) return null;
  if (startedAt > now + 60_000 || now - startedAt > ATTEMPT_MAX_AGE_MS) return null;
  if (typeof request.url !== "string" || !request.url || request.url.length > MAX_SUBMISSION_URL_LENGTH) return null;
  if (!isValidVisibility(request.visibility)) return null;
  const cleanRequest: SubmissionAttemptRequest = {
    url: request.url,
    visibility: request.visibility,
    title: typeof request.title === "string" ? request.title.slice(0, MAX_SUBMISSION_TITLE_LENGTH) : null,
    question: typeof request.question === "string" ? request.question.slice(0, MAX_SUBMISSION_QUESTION_LENGTH) : null,
  };
  const known =
    Array.isArray(knownJobIds) && knownJobIds.every((id) => typeof id === "string" && STORED_JOB_ID_RE.test(id))
      ? (knownJobIds as string[])
      : null;
  const base = { uid, request: cleanRequest, startedAt, knownJobIds: known };
  if (state === "accepted") {
    if (typeof jobId !== "string" || !STORED_JOB_ID_RE.test(jobId)) return null;
    return { ...base, state, jobId };
  }
  return { ...base, state };
}

export function loadSubmissionAttempt(): SubmissionAttempt | null {
  if (typeof window === "undefined") return null;
  try {
    return parseSubmissionAttempt(window.sessionStorage.getItem(SUBMISSION_ATTEMPT_STORAGE_KEY));
  } catch {
    return null;
  }
}

export function saveSubmissionAttempt(attempt: SubmissionAttempt): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(SUBMISSION_ATTEMPT_STORAGE_KEY, JSON.stringify(attempt));
  } catch {
    // Storage can be full or disabled. The in-memory lock still covers this page.
  }
}

export function clearSubmissionAttempt(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(SUBMISSION_ATTEMPT_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

/**
 * Whether a failed creation POST may still have created a job. 4xx answers come from checks that
 * run before anything is written (proxy origin/auth/size/rate checks, gateway validation and the
 * reserve step), and live_window_closed is raised before the reservation too. A 5xx can come
 * after the reservation (the proxy times out at 16 s, state_busy can follow a committed
 * reservation), and a network error or client timeout says nothing at all.
 */
export function isAmbiguousStartFailure(error: { status: number | null; code: string | null }): boolean {
  if (error.status === null) return true;
  if (error.status >= 400 && error.status < 500) return false;
  if (error.code === "live_window_closed") return false;
  return error.status >= 500;
}

/** The job an attempt created, if the owner's index lists it. Newest match first. */
export function findSubmittedJob(
  attempt: SubmissionAttempt,
  investigations: readonly MyLiveInvestigation[]
): MyLiveInvestigation | null {
  const known = attempt.knownJobIds ? new Set(attempt.knownJobIds) : null;
  const earliest = attempt.startedAt / 1000 - ATTEMPT_CLOCK_SKEW_SECONDS;
  const matches = investigations.filter((item) => {
    if (item.role !== "owner" || item.seedUrl !== attempt.request.url) return false;
    if (known) return !known.has(item.id);
    return (item.updatedAt ?? 0) >= earliest;
  });
  matches.sort((a, b) => (b.updatedAt ?? 0) - (a.updatedAt ?? 0));
  return matches[0] ?? null;
}

export function unconfirmedSubmissionFeedback(reason: "not_listed" | "lookup_failed"): SubmissionErrorFeedback {
  return {
    kind: "unconfirmed",
    title: "Civiscope could not confirm that your investigation started",
    message:
      reason === "not_listed"
        ? "The connection dropped before Civiscope answered, and the investigation is not in your list yet."
        : "The connection dropped before Civiscope answered, and your investigation list could not be checked either.",
    recoveryHint:
      "Check again in a few seconds. Only submit again if it still does not appear: if the first request is still being accepted, submitting again starts a second copy.",
    canRetry: false,
    requiresSignIn: false,
    focusUrl: false,
  };
}
