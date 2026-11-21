// Ensures Next.js never bundles this file (or API_BASE_URL) into browser JavaScript.
import "server-only";

import { readServerEnv } from "./env";
import { IDENTIFIER_RE, TOKEN_RE, UUID_RE } from "./ids";
import { parseArtifact, parseReceipt } from "./receipt-parse";
import type {
  ArtifactTextLookup,
  ArtifactVersion,
  JobStatus,
  MachineInvestigationVersion,
  Receipt,
  ReportAccepted,
  ReportSubmission,
} from "./receipt-types";

export type {
  ArtifactRef,
  ArtifactTextLookup,
  ArtifactVersion,
  ChronologyEntry,
  CoverageCode,
  CoverageLimitation,
  DeclaredDate,
  DeclaredField,
  DiscoveryMethod,
  DroppedCounts,
  EvidenceSpan,
  InferredRelationship,
  InvestigationState,
  JobStatus,
  MachineInvestigationVersion,
  MachineSummary,
  MethodRef,
  ObservedRelationship,
  Open,
  Passage,
  Receipt,
  Relationship,
  ReportAccepted,
  ReportSubmission,
  RunStatus,
  ScoreSemantics,
  StopReason,
  StoredPage,
} from "./receipt-types";

const REQUEST_TIMEOUT_MS = 5000;
const SAFE_FIELD_RE = /^[a-z][a-z0-9_]*$/i;

// Keep in sync with FIXTURE_FAMILIES in apps/api/src/civiscope_api/checkpoint_corpus.py.
export const FIXTURE_SEEDS = [
  {
    id: "boue_bleue_toxique",
    title: "Boue bleue toxique",
    lang: "fr",
    url: "http://eco-lanceur.example/scandale_boue_bleue.html",
    summary: "French & English synthetic family (6 reachable pages).",
  },
  {
    id: "town_a_water",
    title: "Town A water notice",
    lang: "en",
    url: "http://checkpoint.example/news/water-notice",
    summary: "Internal development fixture (4 reachable pages).",
  },
] as const;

// Only these statuses stop polling; retried jobs can move from "running" back to "queued".
export const TERMINAL_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>([
  "succeeded",
  "partial",
  "blocked",
  "failed",
]);

export function isTerminalStatus(status: JobStatus): boolean {
  return TERMINAL_STATUSES.has(status);
}

export type InvalidField = "submitted_url" | "note";

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; error: string; invalidField?: InvalidField };

const FIELD_LABELS: Record<string, string> = {
  submitted_url: "seed URL",
  note: "contributor note",
  contributor: "contributor details",
  collection_id: "collection",
  idempotency_key: "submission key",
  session_ref: "session reference",
};

// Never pass raw FastAPI error text to the UI: 422 responses can echo submitted user input.
const ERROR_MESSAGES = {
  unregisteredSeed:
    "That URL is not one of the registered fixture seeds. Choose one of the two seeds above.",
  conflict:
    "This form was already sent with different content. Submit again to create a new report.",
  checkpointDisabled:
    "Report intake is turned off on this server (CHECKPOINT_ENABLED).",
  unavailable: "The service could not complete your request. Please try again in a moment.",
  submitTimeout:
    "The API did not answer, so your report may or may not have been saved. Submitting again with the same content is safe and will not create a duplicate.",
  missingToken:
    "This browser has no access key for this receipt. A receipt can only be opened in the browser that submitted it.",
  receiptNotFound:
    "Receipt not found, or this browser's access key does not match it.",
  artifactNotFound:
    "This page version was not collected in this receipt, or this browser's access key does not match it.",
  artifactUnreadable:
    "The stored page could not be displayed.",
} as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

async function readJsonSafely(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

// FastAPI returns 404 "Checkpoint disabled" on every route when CHECKPOINT_ENABLED is false;
// keep it separate from "Receipt not found" so users see the server config issue instead.
function isCheckpointDisabled(status: number, body: unknown): boolean {
  return status === 404 && isRecord(body) && body.detail === "Checkpoint disabled";
}

// Read only field names from FastAPI's `loc` array; never read `msg` or `input` which echo values.
function parsePydanticFields(body: unknown): { labels: string[]; invalidField?: InvalidField } {
  if (!isRecord(body) || !Array.isArray(body.detail)) {
    return { labels: [] };
  }

  const labels: string[] = [];
  let invalidField: InvalidField | undefined;

  for (const item of body.detail) {
    if (!isRecord(item) || !Array.isArray(item.loc)) {
      continue;
    }
    const parts = item.loc.filter(
      (part): part is string => typeof part === "string" && part !== "body"
    );
    const leaf = parts[parts.length - 1];
    if (!leaf) {
      continue;
    }
    if ((leaf === "submitted_url" || leaf === "note") && !invalidField) {
      invalidField = leaf;
    }
    const label = FIELD_LABELS[leaf] ?? (SAFE_FIELD_RE.test(leaf) ? leaf : null);
    if (label && !labels.includes(label)) {
      labels.push(label);
    }
  }

  return { labels, invalidField };
}

type CallOutcome =
  | { kind: "response"; response: Response }
  | { kind: "misconfigured" }
  | { kind: "network_error" };

// Users only see the generic message; the reason goes to the server log for whoever runs it.
// Log the route shape only: NEVER headers (the bearer token) or receipt and version IDs.
function logApiProblem(method: string, path: string, problem: string): void {
  const route = path
    .replace(/\/receipts\/[^/?]+/, "/receipts/:receipt")
    .replace(/\/artifacts\/[^/?]+/, "/artifacts/:version");
  console.error(`[civiscope-web] ${method} ${route}: ${problem}`);
}

// Single HTTP entry point: guarantees no-store caching and a 5s timeout across all calls.
async function callApi(path: string, init: RequestInit): Promise<CallOutcome> {
  const method = init.method ?? "GET";
  const env = readServerEnv();
  if (!env.ok) {
    logApiProblem(method, path, env.error);
    return { kind: "misconfigured" };
  }

  try {
    const response = await fetch(`${env.apiBaseUrl}${path}`, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    if (response.status >= 500) {
      logApiProblem(method, path, `API answered ${response.status}`);
    }
    return { kind: "response", response };
  } catch (error) {
    logApiProblem(method, path, `no answer (${error instanceof Error ? error.name : "unknown error"})`);
    return { kind: "network_error" };
  }
}

function mapSubmitError(status: number, body: unknown): ApiResult<never> {
  if (isCheckpointDisabled(status, body)) {
    return { ok: false, status: 404, error: ERROR_MESSAGES.checkpointDisabled };
  }
  if (status === 409) {
    return { ok: false, status, error: ERROR_MESSAGES.conflict };
  }
  if (status === 422) {
    // A plain string detail comes from main.py's collection/seed check; array detail comes from Pydantic.
    if (isRecord(body) && typeof body.detail === "string") {
      return {
        ok: false,
        status,
        error: ERROR_MESSAGES.unregisteredSeed,
        invalidField: "submitted_url",
      };
    }
    const { labels, invalidField } = parsePydanticFields(body);
    const fieldText = labels.length > 0 ? labels.join(", ") : "submitted data";
    return {
      ok: false,
      status,
      error: `The form has an invalid value in: ${fieldText}.`,
      invalidField,
    };
  }
  return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
}

function mapReceiptError(status: number, body: unknown): ApiResult<never> {
  if (isCheckpointDisabled(status, body)) {
    return { ok: false, status: 404, error: ERROR_MESSAGES.checkpointDisabled };
  }
  if (status === 401) {
    return { ok: false, status, error: ERROR_MESSAGES.missingToken };
  }
  if (status === 404) {
    return { ok: false, status, error: ERROR_MESSAGES.receiptNotFound };
  }
  return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
}

function mapArtifactError(status: number, body: unknown): ApiResult<never> {
  if (isCheckpointDisabled(status, body)) {
    return { ok: false, status: 404, error: ERROR_MESSAGES.checkpointDisabled };
  }
  if (status === 401) {
    return { ok: false, status, error: ERROR_MESSAGES.missingToken };
  }
  if (status === 404) {
    return { ok: false, status, error: ERROR_MESSAGES.artifactNotFound };
  }
  return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
}

export async function submitReport(payload: ReportSubmission): Promise<ApiResult<ReportAccepted>> {
  const outcome = await callApi("/reports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (outcome.kind === "misconfigured") {
    return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
  }
  if (outcome.kind === "network_error") {
    return { ok: false, status: 503, error: ERROR_MESSAGES.submitTimeout };
  }

  const body = await readJsonSafely(outcome.response);
  if (!outcome.response.ok) {
    return mapSubmitError(outcome.response.status, body);
  }

  // Validate the receipt ID and token format at the boundary before storing any cookie.
  if (
    !isRecord(body) ||
    typeof body.receipt_id !== "string" ||
    !UUID_RE.test(body.receipt_id) ||
    typeof body.private_token !== "string" ||
    !TOKEN_RE.test(body.private_token)
  ) {
    return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
  }

  return {
    ok: true,
    data: {
      receipt_id: body.receipt_id,
      private_token: body.private_token,
    },
  };
}

export async function getReceipt(
  receiptId: string,
  token: string | null
): Promise<ApiResult<Receipt>> {
  // Missing cookie or malformed receipt ID fails fast locally without calling FastAPI.
  const trimmedToken = token?.trim() ?? "";
  if (!trimmedToken) {
    return { ok: false, status: 401, error: ERROR_MESSAGES.missingToken };
  }
  if (!UUID_RE.test(receiptId)) {
    return { ok: false, status: 404, error: ERROR_MESSAGES.receiptNotFound };
  }

  const outcome = await callApi(`/receipts/${receiptId}`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${trimmedToken}`,
    },
  });

  if (outcome.kind !== "response") {
    return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
  }

  const body = await readJsonSafely(outcome.response);
  if (!outcome.response.ok) {
    return mapReceiptError(outcome.response.status, body);
  }

  const parsed = parseReceipt(body);
  if (!parsed) {
    return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
  }

  return { ok: true, data: parsed };
}

export async function getReceiptArtifact(
  receiptId: string,
  versionId: string,
  token: string | null
): Promise<ApiResult<ArtifactVersion>> {
  // Missing cookie or malformed parameters fail fast locally without calling FastAPI.
  const trimmedToken = token?.trim() ?? "";
  if (!trimmedToken) {
    return { ok: false, status: 401, error: ERROR_MESSAGES.missingToken };
  }
  if (!UUID_RE.test(receiptId) || !IDENTIFIER_RE.test(versionId)) {
    return { ok: false, status: 404, error: ERROR_MESSAGES.artifactNotFound };
  }

  const outcome = await callApi(
    `/receipts/${receiptId}/artifacts/${encodeURIComponent(versionId)}`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${trimmedToken}`,
      },
    }
  );

  if (outcome.kind !== "response") {
    return { ok: false, status: 503, error: ERROR_MESSAGES.unavailable };
  }

  const body = await readJsonSafely(outcome.response);
  if (!outcome.response.ok) {
    return mapArtifactError(outcome.response.status, body);
  }

  const parsed = parseArtifact(body);
  if (!parsed) {
    return { ok: false, status: 503, error: ERROR_MESSAGES.artifactUnreadable };
  }

  return { ok: true, data: parsed };
}

export async function getDossierArtifactTexts(
  receiptId: string,
  version: MachineInvestigationVersion,
  token: string | null
): Promise<ArtifactTextLookup> {
  const versionIds = new Set<string>();
  for (const rel of version.relationships) {
    for (const span of rel.supporting_spans) {
      versionIds.add(span.artifact_version_id);
    }
  }

  const lookup = new Map<string, string | null>();
  await Promise.all(
    Array.from(versionIds).map(async (versionId) => {
      const result = await getReceiptArtifact(receiptId, versionId, token);
      lookup.set(versionId, result.ok ? result.data.text : null);
    })
  );
  return lookup;
}
