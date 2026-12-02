// Pure tolerant parser for A's optional claim-comparison-1 sidecar.
// Zero value imports so Node's native test runner can execute this file with type stripping.

import type { ArtifactTextLookup, EvidenceSpan } from "./receipt-types";

export type ComparisonStatus = "supports" | "contradicts" | "abstains";
export type EvidenceRelationship = "supports" | "contradicts" | "insufficient" | "repeated";

export type ClaimComparisonEvidence = {
  relationship: EvidenceRelationship;
  reason: string;
  detail: string;
  span: EvidenceSpan;
  uncertainty: string | null;
  sourceIndependence: string;
};

export type ClaimComparisonEntry = {
  claimId: string;
  claimText: string;
  requestId: string | null;
  claimSpan: EvidenceSpan | null;
  status: ComparisonStatus;
  reason: string;
  evidence: ClaimComparisonEvidence[];
};

export type ClaimComparisonSidecar = {
  contract: "claim-comparison-1";
  versionRecordId: string;
  method: { name: string; version: string };
  comparisons: ClaimComparisonEntry[];
};

const VALID_STATUSES = new Set<string>(["supports", "contradicts", "abstains"]);
const VALID_RELATIONSHIPS = new Set<string>(["supports", "contradicts", "insufficient", "repeated"]);
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const IDENTIFIER_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown, maxLength = 2000): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= maxLength;
}

function parseExactSpan(value: unknown, artifactTexts?: ArtifactTextLookup): EvidenceSpan | null {
  if (!isRecord(value)) return null;
  const { artifact_version_id, start, end, quote } = value;
  if (
    typeof artifact_version_id !== "string" ||
    !IDENTIFIER_RE.test(artifact_version_id) ||
    typeof start !== "number" ||
    typeof end !== "number" ||
    !Number.isSafeInteger(start) ||
    !Number.isSafeInteger(end) ||
    start < 0 ||
    start >= end ||
    !isNonEmptyString(quote, 2000)
  ) {
    return null;
  }
  if (Array.from(quote).length !== end - start) {
    return null;
  }
  if (artifactTexts) {
    const text = artifactTexts.get(artifact_version_id);
    if (typeof text === "string" && Array.from(text).slice(start, end).join("") !== quote) {
      return null;
    }
  }
  return { artifact_version_id, start, end, quote };
}

export function parseClaimComparisonSidecar(
  raw: unknown,
  options?: { expectedVersionRecordId?: string; artifactTexts?: ArtifactTextLookup }
): ClaimComparisonSidecar | null {
  if (!isRecord(raw) || raw.contract !== "claim-comparison-1") {
    return null;
  }
  if (
    typeof raw.version_record_id !== "string" ||
    !UUID_RE.test(raw.version_record_id) ||
    !isRecord(raw.method) ||
    !isNonEmptyString(raw.method.name, 128) ||
    !isNonEmptyString(raw.method.version, 64) ||
    !Array.isArray(raw.comparisons)
  ) {
    return null;
  }
  if (
    options?.expectedVersionRecordId &&
    raw.version_record_id.toLowerCase() !== options.expectedVersionRecordId.toLowerCase()
  ) {
    return null;
  }

  const comparisons: ClaimComparisonEntry[] = [];
  for (const item of raw.comparisons) {
    if (
      !isRecord(item) ||
      !isRecord(item.claim) ||
      !isNonEmptyString(item.claim.claim_id, 128) ||
      !isNonEmptyString(item.claim.text, 2000) ||
      typeof item.status !== "string" ||
      !VALID_STATUSES.has(item.status) ||
      !isNonEmptyString(item.reason, 200) ||
      !Array.isArray(item.evidence)
    ) {
      return null;
    }

    const requestId =
      item.claim.request_id === null || item.claim.request_id === undefined
        ? null
        : isNonEmptyString(item.claim.request_id, 128)
          ? item.claim.request_id
          : undefined;
    if (requestId === undefined) return null;

    const claimSpan =
      item.claim.span === null || item.claim.span === undefined
        ? null
        : parseExactSpan(item.claim.span, options?.artifactTexts);
    if (item.claim.span !== null && item.claim.span !== undefined && !claimSpan) {
      return null;
    }

    const evidence: ClaimComparisonEvidence[] = [];
    for (const ev of item.evidence) {
      if (
        !isRecord(ev) ||
        typeof ev.relationship !== "string" ||
        !VALID_RELATIONSHIPS.has(ev.relationship) ||
        !isNonEmptyString(ev.reason, 200) ||
        !isNonEmptyString(ev.detail, 1000) ||
        !isNonEmptyString(ev.source_independence, 128)
      ) {
        return null;
      }
      const span = parseExactSpan(ev.span, options?.artifactTexts);
      if (!span) return null;
      const uncertainty =
        ev.uncertainty === null || ev.uncertainty === undefined
          ? null
          : isNonEmptyString(ev.uncertainty, 400)
            ? ev.uncertainty
            : undefined;
      if (uncertainty === undefined) return null;

      evidence.push({
        relationship: ev.relationship as EvidenceRelationship,
        reason: ev.reason,
        detail: ev.detail,
        span,
        uncertainty,
        sourceIndependence: ev.source_independence,
      });
    }

    comparisons.push({
      claimId: item.claim.claim_id,
      claimText: item.claim.text,
      requestId,
      claimSpan,
      status: item.status as ComparisonStatus,
      reason: item.reason,
      evidence,
    });
  }

  return {
    contract: "claim-comparison-1",
    versionRecordId: raw.version_record_id,
    method: { name: raw.method.name, version: raw.method.version },
    comparisons,
  };
}

export function indexComparisonsByRequestId(
  sidecar: ClaimComparisonSidecar | null | undefined
): ReadonlyMap<string, ClaimComparisonEntry> {
  const map = new Map<string, ClaimComparisonEntry>();
  if (!sidecar) return map;
  for (const entry of sidecar.comparisons) {
    if (entry.requestId) {
      map.set(entry.requestId, entry);
    }
  }
  return map;
}
