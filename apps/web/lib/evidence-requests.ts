// Pure tolerant parser and view projection for evidence-request-1 responses.
// Zero value imports so Node's native test runner can execute this file with type stripping.

import type { Translator } from "./i18n/translator";
import type { MachineInvestigationVersion } from "./receipt-types";

export type EvidenceSourceView = {
  label: string;
  recordId: string;
  versionId: string;
  span?: { start: number; end: number };
  role?: string;
  quote?: string;
  connections?: string[];
};

export type EvidenceRequestView = {
  id: string;
  kind: string;
  typeLabel: string;
  title: string;
  reason: string;
  action: string;
  sources: EvidenceSourceView[];
  limitations?: string[];
  candidate?: { sources: EvidenceSourceView[]; notCollectedCount: number };
  gap: "open" | "resolved" | "unknown";
  statusDetail?: string;
};

export const EVIDENCE_REQUEST_LABELS = {
  missing_primary_source: "Original document needed",
  inaccessible_document: "Document could not be retrieved",
  conflicting_publication_date: "Publication dates need review",
  insufficient_independent_corroboration: "Independent evidence needed",
  claim_primary_evidence: "Primary evidence for a claim",
} as const;

/** The request label in the reader's language. EVIDENCE_REQUEST_LABELS stays the English reference. */
export const evidenceRequestLabel = (tr: Translator, kind: keyof typeof EVIDENCE_REQUEST_LABELS) =>
  tr.t(`request.kind.${kind}` as const);

/** The change label in the reader's language. EVIDENCE_CHANGE_LABELS stays the English reference. */
export const evidenceChangeLabel = (tr: Translator, change: keyof typeof EVIDENCE_CHANGE_LABELS) =>
  tr.t(`request.change.${change}` as const);

export const EVIDENCE_CHANGE_LABELS = {
  opened: "New request",
  unchanged: "Unchanged",
  evidence_changed: "Supporting evidence changed",
  candidate_received: "Candidate received",
  resolved: "Gap resolved",
  reopened: "Gap reopened",
  state_changed: "Gap state changed",
  withdrawn: "Request withdrawn",
  not_comparable: "Request could not be compared",
} as const;

type EvidenceRequestTransition = {
  id: string;
  kind: keyof typeof EVIDENCE_REQUEST_LABELS;
  change: keyof typeof EVIDENCE_CHANGE_LABELS;
  detail: string;
};

type EvidenceRequestComparison = {
  comparable: boolean;
  transitions: EvidenceRequestTransition[];
};

export type EvidenceRequestsView =
  | { kind: "unavailable"; reason?: string; appliedRevision?: number }
  | {
      kind: "available";
      recordId: string;
      machineVersionId: string;
      rulesVersion?: string;
      appliedRevision: number | null;
      incomplete: string[];
      comparison: EvidenceRequestComparison | null;
      requests: EvidenceRequestView[];
    };

const REQUEST_ID_RE = /^erq_[0-9a-f]{32}$/;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const GAP_STATES = new Set(["open", "resolved", "unknown"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown, maxLength = 600): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= maxLength;
}

function isNonNegativeInt(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function parseSpan(value: unknown): { start: number; end: number } | null | undefined {
  if (value === null || value === undefined) {
    return undefined;
  }
  if (
    !isRecord(value) ||
    !isNonNegativeInt(value.start) ||
    !isNonNegativeInt(value.end) ||
    value.start >= value.end
  ) {
    return null;
  }
  return { start: value.start, end: value.end };
}

function sourceTitleOrLabel(
  version: MachineInvestigationVersion,
  versionId: string,
  fallback: string
): string {
  const title = version.chronology.find((entry) => entry.version_id === versionId)?.title;
  return title ? `${title} (${fallback})` : fallback;
}

function parseComparison(body: unknown, version: MachineInvestigationVersion): EvidenceRequestComparison | null {
  if (
    !isRecord(body) || body.contract !== "evidence-request-1" ||
    body.investigation_id !== version.investigation_id || body.current_machine_version_id !== version.machine_version_id ||
    typeof body.comparable !== "boolean" || !Array.isArray(body.transitions)
  ) {
    return null;
  }

  const transitions: EvidenceRequestTransition[] = [];
  const ids = new Set<string>();
  for (const entry of body.transitions) {
    if (
      !isRecord(entry) || typeof entry.request_id !== "string" || !REQUEST_ID_RE.test(entry.request_id) ||
      ids.has(entry.request_id) || typeof entry.kind !== "string" || !Object.hasOwn(EVIDENCE_REQUEST_LABELS, entry.kind) ||
      typeof entry.change !== "string" || !Object.hasOwn(EVIDENCE_CHANGE_LABELS, entry.change) ||
      !isNonEmptyString(entry.detail) || (body.comparable && entry.change === "not_comparable")
    ) {
      return null;
    }
    ids.add(entry.request_id);
    transitions.push({
      id: entry.request_id,
      kind: entry.kind as EvidenceRequestTransition["kind"],
      change: entry.change as EvidenceRequestTransition["change"],
      detail: entry.detail,
    });
  }
  return { comparable: body.comparable, transitions };
}

export function parseEvidenceRequests(
  body: unknown,
  expected: { recordId: string; version: MachineInvestigationVersion }
): EvidenceRequestsView | null {
  if (
    !isRecord(body) ||
    body.contract !== "evidence-request-1" ||
    body.generated_by !== "machine" ||
    (body.state !== "available" && body.state !== "unavailable")
  ) {
    return null;
  }

  const appliedRevision =
    body.applied_revision === null || body.applied_revision === undefined
      ? null
      : isNonNegativeInt(body.applied_revision)
        ? body.applied_revision
        : undefined;
  if (appliedRevision === undefined) {
    return null;
  }

  if (body.state === "unavailable") {
    const reason = isNonEmptyString(body.unavailable_reason, 128)
      ? body.unavailable_reason
      : undefined;
    return {
      kind: "unavailable",
      reason,
      ...(appliedRevision !== null ? { appliedRevision } : {}),
    };
  }

  const { version } = expected;
  const { comparison, incomplete } = body;
  if (
    !isNonEmptyString(body.version_record_id, 64) ||
    !UUID_RE.test(body.version_record_id) ||
    body.version_record_id.toLowerCase() !== expected.recordId.toLowerCase() ||
    !isNonEmptyString(body.machine_version_id, 128) ||
    body.machine_version_id !== version.machine_version_id ||
    !Array.isArray(incomplete) ||
    incomplete.some((code) => typeof code !== "string") ||
    !Array.isArray(body.requests)
  ) {
    return null;
  }
  const manifestIds = new Set(version.artifacts.map((item) => item.version_id));
  const limitationsByCode = new Map<string, string[]>();
  for (const item of version.coverage_limitations) {
    const list = limitationsByCode.get(item.code) ?? [];
    list.push(item.detail);
    limitationsByCode.set(item.code, list);
  }

  const requests: EvidenceRequestView[] = [];
  for (const raw of body.requests) {
    if (
      !isRecord(raw) ||
      typeof raw.request_id !== "string" ||
      !REQUEST_ID_RE.test(raw.request_id) ||
      !isNonEmptyString(raw.kind, 128) ||
      !isNonEmptyString(raw.type_label, 280) ||
      !isNonEmptyString(raw.title, 600) ||
      !isNonEmptyString(raw.reason, 600) ||
      !isNonEmptyString(raw.action, 600) ||
      !Array.isArray(raw.references) ||
      !Array.isArray(raw.limitation_codes) ||
      !isRecord(raw.gap) ||
      typeof raw.gap.state !== "string" ||
      !GAP_STATES.has(raw.gap.state) ||
      !isNonEmptyString(raw.gap.detail, 600) ||
      !isRecord(raw.candidate) ||
      (raw.candidate.state !== "none" && raw.candidate.state !== "received") ||
      !Array.isArray(raw.candidate.items)
    ) {
      return null;
    }

    const sources: EvidenceSourceView[] = [];
    for (const ref of raw.references) {
      if (
        !isRecord(ref) ||
        typeof ref.artifact_version_id !== "string" ||
        !IDENTIFIER_RE.test(ref.artifact_version_id) ||
        !manifestIds.has(ref.artifact_version_id) ||
        !isNonEmptyString(ref.label, 280)
      ) {
        return null;
      }
      const span = parseSpan(ref.span);
      if (span === null) {
        return null;
      }
      const role = isNonEmptyString(ref.role, 128) ? ref.role : undefined;
      let quote: string | undefined;
      if (ref.quote !== undefined && ref.quote !== null) {
        if (role !== "claim_passage" || !isNonEmptyString(ref.quote, 1200)) {
          return null;
        }
        if (span && Array.from(ref.quote).length !== span.end - span.start) {
          return null;
        }
        quote = ref.quote;
      }
      if (role === "claim_passage" && (!span || !quote)) {
        return null;
      }
      const connections =
        Array.isArray(ref.connections) && ref.connections.every((item) => isNonEmptyString(item, 128))
          ? (ref.connections as string[])
          : undefined;
      sources.push({
        label: sourceTitleOrLabel(version, ref.artifact_version_id, ref.label),
        recordId: expected.recordId,
        versionId: ref.artifact_version_id,
        ...(span ? { span } : {}),
        ...(role ? { role } : {}),
        ...(quote ? { quote } : {}),
        ...(connections && connections.length > 0 ? { connections } : {}),
      });
    }

    const limitations: string[] = [];
    for (const code of raw.limitation_codes) {
      if (typeof code !== "string" || !limitationsByCode.has(code)) {
        return null;
      }
      for (const detail of limitationsByCode.get(code) ?? []) {
        if (!limitations.includes(detail)) {
          limitations.push(detail);
        }
      }
    }

    let candidate: EvidenceRequestView["candidate"];
    if (raw.candidate.state === "received") {
      if (raw.candidate.items.length === 0) {
        return null;
      }
      const candidateSources: EvidenceSourceView[] = [];
      let notCollectedCount = 0;
      for (const item of raw.candidate.items) {
        if (
          !isRecord(item) ||
          (item.collection !== "stored" && item.collection !== "not_collected")
        ) {
          return null;
        }
        if (item.collection === "stored") {
          if (
            typeof item.artifact_version_id !== "string" ||
            !IDENTIFIER_RE.test(item.artifact_version_id) ||
            !manifestIds.has(item.artifact_version_id)
          ) {
            return null;
          }
          const fallback = isNonEmptyString(item.label, 280)
            ? item.label
            : item.artifact_version_id;
          candidateSources.push({
            label: sourceTitleOrLabel(version, item.artifact_version_id, fallback),
            recordId: expected.recordId,
            versionId: item.artifact_version_id,
          });
        } else {
          notCollectedCount += 1;
        }
      }
      candidate = { sources: candidateSources, notCollectedCount };
    }

    requests.push({
      id: raw.request_id,
      kind: raw.kind,
      typeLabel: raw.type_label,
      title: raw.title,
      reason: raw.reason,
      action: raw.action,
      sources,
      ...(limitations.length > 0 ? { limitations } : {}),
      ...(candidate ? { candidate } : {}),
      gap: raw.gap.state as EvidenceRequestView["gap"],
      statusDetail: raw.gap.detail,
    });
  }

  const rulesVersion =
    isRecord(body.rules) && isNonEmptyString(body.rules.version, 32)
      ? body.rules.version
      : undefined;

  return {
    kind: "available",
    recordId: expected.recordId,
    machineVersionId: version.machine_version_id,
    ...(rulesVersion ? { rulesVersion } : {}),
    appliedRevision,
    incomplete,
    comparison: parseComparison(comparison, version),
    requests,
  };
}
