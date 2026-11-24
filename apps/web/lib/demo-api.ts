import "server-only";

import type { ApiResult } from "./api";
import type { demoConfig } from "./demo-session";
import { parseEvidenceRequests } from "./evidence-requests";
import { IDENTIFIER_RE, REQUEST_ID_RE, TOKEN_RE, UUID_RE } from "./ids";
import { parseArtifact, parseInvestigation } from "./receipt-parse";

type Config = NonNullable<Awaited<ReturnType<typeof demoConfig>>>;
type JsonObject = Record<string, unknown>;

export const INVITATION_RE = /^inv_[A-Za-z0-9_-]{43}$/;
export const DEMO_SOURCE_URL = "http://global-eco.example/english_paraphrase.html";

const CHANGE_KEYS = [
  "added_artifact_versions",
  "removed_artifact_versions",
  "added_relationships",
  "removed_relationships",
  "changed_relationships",
  "other_changes",
] as const;

type Changes = Record<(typeof CHANGE_KEYS)[number], string[]>;

function object(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function matches(value: unknown, pattern: RegExp): value is string {
  return typeof value === "string" && pattern.test(value);
}

function sequence(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function timestamp(value: unknown): value is string {
  return typeof value === "string" && Number.isFinite(Date.parse(value));
}

function strings(value: unknown, pattern: RegExp): value is string[] {
  return Array.isArray(value) && value.every((item) => matches(item, pattern));
}

function parseChanges(value: unknown): Changes | null {
  if (
    !object(value) ||
    !matches(value.previous_version_id, IDENTIFIER_RE) ||
    !CHANGE_KEYS.every((key) => strings(value[key], IDENTIFIER_RE))
  ) {
    return null;
  }
  return value as Changes;
}

type ReadableVersion = Extract<ReturnType<typeof parseInvestigation>, { kind: "ok" }>;

export type DemoVersion = {
  id: string;
  sequence: number;
  previousId: string | null;
  revision: number;
  publishedAt: string;
  relationshipIds: string[];
  dossier: ReadableVersion;
  changes: Changes | null;
};

function parseVersion(value: unknown): DemoVersion | null {
  if (
    !object(value) ||
    !matches(value.version_record_id, UUID_RE) ||
    (value.previous_version_record_id !== null &&
      !matches(value.previous_version_record_id, UUID_RE)) ||
    !sequence(value.sequence) || value.sequence === 0 ||
    !sequence(value.input_revision) ||
    !timestamp(value.created_at) ||
    !object(value.version) || !Array.isArray(value.relationship_refs)
  ) {
    return null;
  }

  const dossier = parseInvestigation(value.version);
  if (
    dossier.kind !== "ok" || dossier.dropped.relationships > 0 ||
    dossier.version.machine_version_id !== value.machine_version_id ||
    value.relationship_refs.length !== dossier.version.relationships.length
  ) {
    return null;
  }

  const relationshipIds: string[] = [];
  for (const [index, ref] of value.relationship_refs.entries()) {
    if (!object(ref) || ref.relationship_index !== index || !matches(ref.relationship_id, IDENTIFIER_RE)) {
      return null;
    }
    relationshipIds.push(ref.relationship_id);
  }

  const changes = parseChanges(value.version.changes);
  if ((value.previous_version_record_id !== null || value.version.changes !== null) && !changes) {
    return null;
  }

  return {
    id: value.version_record_id,
    sequence: value.sequence,
    previousId: value.previous_version_record_id,
    revision: value.input_revision,
    publishedAt: value.created_at,
    relationshipIds,
    dossier,
    changes,
  };
}

function parseState(value: unknown) {
  if (
    !object(value) || !sequence(value.revision) || !sequence(value.applied_revision) ||
    typeof value.update_pending !== "boolean" || !strings(value.active_correction_ids, UUID_RE)
  ) {
    return null;
  }
  const record = value.current_version === null ? null : parseVersion(value.current_version);
  if (value.current_version !== null && !record) {
    return null;
  }
  return {
    record,
    revision: value.revision,
    appliedRevision: value.applied_revision,
    pending: value.update_pending,
    activeCorrections: value.active_correction_ids,
  };
}

function parseHistory(value: unknown) {
  if (
    !object(value) || !Array.isArray(value.items) ||
    (value.next_after_sequence !== null && !sequence(value.next_after_sequence))
  ) {
    return null;
  }
  const items = value.items.map(parseVersion);
  if (items.some((record) => record === null)) {
    return null;
  }
  return { items: items.filter((record) => record !== null), next: value.next_after_sequence };
}

function parseCorrection(value: unknown) {
  if (
    !object(value) ||
    !matches(value.correction_id, UUID_RE) || !matches(value.target_version_record_id, UUID_RE) ||
    !matches(value.author_id, UUID_RE) || !matches(value.relationship_id, IDENTIFIER_RE) ||
    (value.action !== "reject" && value.action !== "withdraw" && value.action !== "supersede") ||
    typeof value.reason !== "string" || !timestamp(value.created_at) ||
    !sequence(value.accepted_revision) || typeof value.active !== "boolean"
  ) {
    return null;
  }
  return {
    id: value.correction_id,
    targetId: value.target_version_record_id,
    authorId: value.author_id,
    relationshipId: value.relationship_id,
    action: value.action,
    reason: value.reason,
    createdAt: value.created_at,
    revision: value.accepted_revision,
    active: value.active,
  };
}

export type DemoCorrection = NonNullable<ReturnType<typeof parseCorrection>>;

function parseCorrections(value: unknown) {
  if (!object(value) || !Array.isArray(value.items)) {
    return null;
  }
  const items = value.items.map(parseCorrection);
  return items.some((item) => item === null) ? null : items.filter((item) => item !== null);
}

function parseInvitation(value: unknown) {
  if (
    !object(value) ||
    !matches(value.token, INVITATION_RE) ||
    !timestamp(value.expires_at) ||
    (value.evidence_request_id !== null &&
      value.evidence_request_id !== undefined &&
      !matches(value.evidence_request_id, REQUEST_ID_RE))
  ) {
    return null;
  }
  return {
    token: value.token,
    expiresAt: value.expires_at,
    evidenceRequestId: typeof value.evidence_request_id === "string" ? value.evidence_request_id : null,
  };
}

function parseReceiptAccess(value: unknown) {
  if (!object(value) || !matches(value.receipt_id, UUID_RE) || !matches(value.private_token, TOKEN_RE)) {
    return null;
  }
  return { id: value.receipt_id, token: value.private_token };
}

export function demoError(status: number, error?: string): ApiResult<never> & { ok: false } {
  const messages: Record<number, string> = {
    401: "This access credential is missing, invalid or expired.",
    403: "This local role does not have permission for the action.",
    404: "The investigation, version or evidence is missing or outside your access.",
    409: "The investigation or submission changed. Check the latest state before trying again.",
    422: "Check the form. Only sources registered in this investigation’s synthetic collection are accepted.",
    503: "The local service did not complete the request. Check the API before trying again.",
  };
  return { ok: false, status, error: error ?? messages[status] ?? messages[503] };
}

const SAFE_ERRORS: Record<string, string> = {
  "Valid invitation required": "The invitation is invalid or expired. Ask the manager for a fresh one.",
  "Development identity is disabled": "Development identity is disabled on the API.",
  "Self-review is not permitted": "A contributor to either source cannot review this suggestion.",
  "Affected input attribution is unknown": "Review requires known attribution for both sources.",
  "Contribution attribution is not processed": "Wait for the pending contribution to be processed before reviewing.",
  "Idempotency key payload conflict": "This submission key was already used with different details.",
  "Relationship is not present in target version": "Choose a suggestion from the selected version.",
  "URL is outside the investigation's source policy": "This URL is outside the investigation’s synthetic source collection.",
  "Evidence request is not open in this investigation": "This evidence request is no longer open in the latest publication.",
  "Contribution request does not match invitation": "This invitation does not match the selected evidence request.",
};

async function request<T>(
  config: Config,
  token: string,
  path: string,
  parse: (body: unknown) => T | null,
  payload?: object
): Promise<ApiResult<T>> {
  try {
    const response = await fetch(`${config.apiOrigin}/investigations/${config.bundle.investigation_id}${path}`, {
      method: payload ? "POST" : "GET",
      headers: {
        Authorization: `Bearer ${token}`,
        ...(payload ? { "Content-Type": "application/json" } : {}),
      },
      body: payload ? JSON.stringify(payload) : undefined,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(5000),
    });
    const body: unknown = await response.json();
    if (!response.ok) {
      const status = [401, 403, 404, 409, 422, 503].includes(response.status) ? response.status : 503;
      const detail = object(body) && typeof body.detail === "string" ? body.detail : "";
      return demoError(status, Object.hasOwn(SAFE_ERRORS, detail) ? SAFE_ERRORS[detail] : undefined);
    }
    const data = parse(body);
    if (data !== null) {
      return { ok: true, data };
    }
  } catch {
    // Keep private headers and submitted text out of error output.
  }
  return demoError(503, payload
    ? "The service did not confirm the submission. Check the latest state before retrying."
    : undefined);
}

export const getDemoState = (config: Config, token: string) => request(config, token, "", parseState);

export const getDemoHistory = (config: Config, token: string, after: number) =>
  request(config, token, `/versions?after_sequence=${after}`, parseHistory);

export const getDemoVersion = (config: Config, token: string, recordId: string) =>
  UUID_RE.test(recordId)
    ? request(config, token, `/versions/${recordId}`, parseVersion)
    : demoError(404);

export const getDemoArtifact = (config: Config, token: string, recordId: string, versionId: string) =>
  UUID_RE.test(recordId) && IDENTIFIER_RE.test(versionId)
    ? request(config, token, `/versions/${recordId}/artifacts/${encodeURIComponent(versionId)}`, parseArtifact)
    : demoError(404);

export const getDemoCorrections = (config: Config, token: string) =>
  request(config, token, "/corrections?state=all", parseCorrections);

export const getDemoCurrentEvidenceRequests = (config: Config, token: string, record: DemoVersion) =>
  request(config, token, "/evidence-requests", (body) =>
    parseEvidenceRequests(body, { recordId: record.id, version: record.dossier.version })
  );

export const getDemoVersionEvidenceRequests = async (config: Config, token: string, record: DemoVersion) =>
  UUID_RE.test(record.id)
    ? request(config, token, `/versions/${record.id}/evidence-requests`, (body) =>
        parseEvidenceRequests(body, { recordId: record.id, version: record.dossier.version })
      )
    : demoError(404);

export const issueDemoInvitation = (
  config: Config,
  token: string,
  invitationId: string,
  evidenceRequestId?: string
) =>
  request(config, token, "/invitations", parseInvitation, {
    invitation_id: invitationId,
    recipient_principal_id: config.bundle.principals.contributor.id,
    expires_in_seconds: 1200,
    ...(evidenceRequestId ? { evidence_request_id: evidenceRequestId } : {}),
  });

export const submitDemoContribution = (
  config: Config,
  token: string,
  url: string,
  note: string,
  key: string,
  evidenceRequestId?: string
) => request(config, token, "/contributions", parseReceiptAccess, {
  submitted_url: url,
  note: note || null,
  idempotency_key: key,
  ...(evidenceRequestId ? { evidence_request_id: evidenceRequestId } : {}),
});

export const rejectDemoSuggestion = (config: Config, token: string, target: {
  recordId: string;
  machineVersionId: string;
  relationshipId: string;
  revision: number;
  reason: string;
  key: string;
}) => request(config, token, "/corrections", (body) =>
  object(body) && body.update_pending === true ? parseCorrection(body.correction) : null,
{
  action: "reject",
  target_version_record_id: target.recordId,
  relationship_id: target.relationshipId,
  expected_machine_version_id: target.machineVersionId,
  expected_revision: target.revision,
  reason: target.reason,
  idempotency_key: target.key,
});
