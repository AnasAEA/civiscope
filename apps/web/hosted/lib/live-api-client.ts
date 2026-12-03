import {
  parseMyContributionsResponse,
  parseMyInvestigationsResponse,
  parsePublicInvestigationsResponse,
  type LiveVisibility,
  type MyLiveContribution,
  type MyLiveInvestigation,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";

const API_BASE = "/api/investigations";

export type LivePublishedVersion = {
  version: number;
  version_record_id: string;
  machine_version_id: string;
  evidence_request_id?: string | null;
  submitted_url?: string | null;
  contributed_by?: string | null;
  created_at?: number | null;
};

export type LiveJobSummary = {
  id: string;
  mode: "live" | "replay" | "contribute";
  state: "running" | "cancelling" | "complete" | "partial" | "failed" | "cancelled";
  phase: "queued" | "collecting" | "analyzing" | "finished";
  progress: number;
  elapsed_seconds: number;
  timings?: Record<string, number>;
  has_result: boolean;
  error: string | null;
  slot_held: boolean;
  visibility?: LiveVisibility;
  can_manage_access?: boolean;
  can_manage_visibility?: boolean;
  can_contribute?: boolean;
  can_cancel?: boolean;
  max_versions?: number;
  question_context?: { question: string; question_ref: string | null } | null;
  directory?: {
    title?: string;
    question?: string | null;
    publisher?: string;
    open_request_count?: number;
  };
  latest_version?: number | null;
  versions?: LivePublishedVersion[];
};

export class LiveApiError extends Error {
  code: string | null;
  status: number;
  retryAfter: string | null;

  constructor(message: string, code: string | null, status: number, retryAfter: string | null = null) {
    super(message);
    this.name = "LiveApiError";
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export function liveApiErrorMessage(code: string | null | undefined, retryAfter?: string | null): string {
  const retryHint = retryAfter && /^\d+$/.test(retryAfter) ? ` Retry after ${retryAfter} s.` : "";
  const labels: Record<string, string> = {
    actor_rate_limit: `Rate limit reached for your session.${retryHint || " Wait before trying again."}`,
    sign_in_required: "Sign in with Google to continue.",
    live_window_closed: "The hosted live investigation window has closed.",
    run_budget_exhausted: "The live investigation run quota has been reached for this window.",
    request_budget_exhausted: "The live reader has reached its request quota for this window.",
    download_budget_exhausted: "The live reader has reached its evidence download quota for this window.",
    stale_version: "A newer version was published by another citizen. Reload the latest version before contributing.",
    source_already_present: "That URL is already stored in this investigation.",
    owner_required: "Only the investigation owner can change visibility.",
    cannot_cancel: "Only the investigation owner or active contributor can cancel this job.",
    state_busy: "The investigation state store is busy. Try again in a moment.",
    live_backend_unavailable: "The investigation backend is temporarily unavailable. Try again shortly.",
    invalid_public_url: "Enter a canonical public HTTPS article URL without a query or fragment.",
    seed_unavailable: "The requested article could not be collected. Any previously published versions remain intact.",
    collecting_timeout: "Collection exceeded its watchdog limit.",
    analyzing_timeout: "Analysis exceeded its watchdog limit.",
    collecting_failed: "The collector could not complete its run. Any previously published versions remain intact.",
    analyzing_failed: "The analyzer could not complete its run. Any previously published versions remain intact.",
    unknown_job: "This investigation was not found or is private.",
    unknown_version: "That published version is not available for this investigation.",
    unknown_evidence_request: "That evidence request was not found on the current version.",
    evidence_request_not_open: "That evidence request is no longer open for contributions.",
    contributions_closed: "This public investigation is currently read-only.",
    invalid_visibility: "Choose Private, Public — read only, or Public — open to contributions.",
    job_not_ready: "Wait for the active run to finish before submitting a source or changing visibility.",
    no_published_version: "No published version is available to contribute against.",
  };
  return (code && labels[code]) || "The investigation service could not complete the request.";
}

function requestSignal(signal?: AbortSignal): AbortSignal {
  const timeout = AbortSignal.timeout(20_000);
  if (!signal) return timeout;
  return typeof AbortSignal.any === "function" ? AbortSignal.any([signal, timeout]) : signal;
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

async function liveRequest<T>(
  path: string,
  options: {
    method?: "GET" | "POST" | "DELETE";
    token?: string | null;
    body?: unknown;
    signal?: AbortSignal;
  } = {}
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method ?? "GET",
    headers,
    credentials: "same-origin",
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    cache: "no-store",
    signal: requestSignal(options.signal),
  });
  const payload = (await response.json().catch(() => ({}))) as { detail?: string };
  if (!response.ok) {
    const code = typeof payload.detail === "string" ? payload.detail : null;
    const retryAfter = response.headers.get("retry-after");
    throw new LiveApiError(liveApiErrorMessage(code, retryAfter), code, response.status, retryAfter);
  }
  return payload as T;
}

export async function fetchPublicInvestigations(): Promise<PublicLiveInvestigation[]> {
  const data = await liveRequest<unknown>("/v1/demo/public/investigations");
  return parsePublicInvestigationsResponse(data);
}

export async function fetchMyInvestigations(token: string, signal?: AbortSignal): Promise<MyLiveInvestigation[]> {
  const data = await liveRequest<unknown>("/v1/demo/me/investigations", { token, signal });
  return parseMyInvestigationsResponse(data);
}

export async function fetchMyContributions(token: string): Promise<MyLiveContribution[]> {
  const data = await liveRequest<unknown>("/v1/demo/me/contributions", { token });
  return parseMyContributionsResponse(data);
}

export async function fetchLiveJob(jobId: string, token?: string | null): Promise<LiveJobSummary> {
  return liveRequest<LiveJobSummary>(`/v1/demo/jobs/${jobId}`, { token });
}

export async function fetchLiveJobResult(
  jobId: string,
  version: number | null,
  token?: string | null,
  signal?: AbortSignal
): Promise<unknown> {
  const suffix = version ? `/versions/${version}` : "/result";
  return liveRequest<unknown>(`/v1/demo/jobs/${jobId}${suffix}`, { token, signal });
}

export async function startLiveInvestigation(
  input: { url: string; visibility: LiveVisibility; title?: string; question?: string },
  token: string
): Promise<LiveJobSummary> {
  return liveRequest<LiveJobSummary>("/v1/demo/jobs", {
    method: "POST",
    token,
    body: {
      mode: "live",
      url: input.url,
      visibility: input.visibility,
      ...(input.title ? { title: input.title } : {}),
      ...(input.question ? { question: input.question } : {}),
    },
  });
}

export async function submitLiveContribution(
  jobId: string,
  input: { evidence_request_id: string; url: string; version_record_id: string },
  token: string
): Promise<LiveJobSummary> {
  return liveRequest<LiveJobSummary>(`/v1/demo/jobs/${jobId}/contribute`, {
    method: "POST",
    token,
    body: input,
  });
}

export async function updateLiveVisibility(
  jobId: string,
  visibility: LiveVisibility,
  token: string
): Promise<LiveJobSummary> {
  return liveRequest<LiveJobSummary>(`/v1/demo/jobs/${jobId}/visibility`, {
    method: "POST",
    token,
    body: { visibility },
  });
}
