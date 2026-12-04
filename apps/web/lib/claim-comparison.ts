// Pure tolerant parser for A's optional claim-comparison-1 sidecar.
// Zero value imports so Node's native test runner can execute this file with type stripping.

import type { ArtifactTextLookup, EvidenceSpan } from "./receipt-types";

export type ComparisonStatus = "supports" | "contradicts" | "abstains";
export type EvidenceRelationship = "supports" | "contradicts" | "insufficient" | "repeated";
export type ComparisonProfileName = "deterministic" | "semantic";
export type EvidenceFindingOrigin = "rule_derived" | "model_assisted" | "abstention" | "repeated";
export type ComparisonOrigin = "rule_derived" | "model_assisted" | "mixed_rule_and_model" | "abstention";

export type ComparisonProfileModel = {
  repository: string;
  revision: string;
  file: string;
};

export type ComparisonProfile = {
  requested: ComparisonProfileName;
  used: ComparisonProfileName | null;
  fallback: string | null;
  models: ComparisonProfileModel[];
};

export const SEMANTIC_COMPARISON_METHOD_NAME = "civiscope-semantic-claim-comparison";
const SEMANTIC_VERIFIER_REASONS = new Set<string>(["semantic_entailment", "semantic_contradiction"]);
const VALID_PROFILE_NAMES = new Set<string>(["deterministic", "semantic"]);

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

export function parseComparisonProfile(raw: unknown): ComparisonProfile | null {
  if (!isRecord(raw)) return null;
  if (typeof raw.requested !== "string" || !VALID_PROFILE_NAMES.has(raw.requested)) {
    return null;
  }
  const used =
    raw.used === null || raw.used === undefined
      ? null
      : typeof raw.used === "string" && VALID_PROFILE_NAMES.has(raw.used)
        ? (raw.used as ComparisonProfileName)
        : undefined;
  if (used === undefined) return null;

  const fallback =
    raw.fallback === null || raw.fallback === undefined
      ? null
      : isNonEmptyString(raw.fallback, 400)
        ? raw.fallback
        : undefined;
  if (fallback === undefined) return null;

  const models: ComparisonProfileModel[] = [];
  if (raw.models !== undefined && raw.models !== null) {
    if (!Array.isArray(raw.models)) return null;
    for (const item of raw.models) {
      if (
        !isRecord(item) ||
        !isNonEmptyString(item.repository, 200) ||
        !isNonEmptyString(item.revision, 128) ||
        !isNonEmptyString(item.file, 200)
      ) {
        return null;
      }
      models.push({
        repository: item.repository,
        revision: item.revision,
        file: item.file,
      });
    }
  }

  return {
    requested: raw.requested as ComparisonProfileName,
    used,
    fallback,
    models,
  };
}

export function isSemanticComparisonMethod(method: { name: string; version: string }): boolean {
  return method.name === SEMANTIC_COMPARISON_METHOD_NAME;
}

export function isSemanticFallback(profile: ComparisonProfile | null | undefined): boolean {
  return Boolean(profile && profile.requested === "semantic" && profile.used === "deterministic");
}

export function classifyEvidenceFinding(item: ClaimComparisonEvidence): EvidenceFindingOrigin {
  if (item.relationship === "repeated") return "repeated";
  if (item.relationship === "insufficient") return "abstention";
  if (SEMANTIC_VERIFIER_REASONS.has(item.reason)) return "model_assisted";
  return "rule_derived";
}

export function classifyComparisonOrigin(comparison: ClaimComparisonEntry): ComparisonOrigin {
  if (comparison.status === "abstains") return "abstention";
  let hasRule = false;
  let hasModel = false;
  for (const item of comparison.evidence) {
    const kind = classifyEvidenceFinding(item);
    if (kind === "rule_derived") hasRule = true;
    else if (kind === "model_assisted") hasModel = true;
  }
  if (hasRule && hasModel) return "mixed_rule_and_model";
  if (hasModel) return "model_assisted";
  return "rule_derived";
}

/** Which comparison profile ran, for wording looked up by key (comparison.summary.<kind>). */
export function comparisonProfileKind(
  method: { name: string; version: string },
  profile?: ComparisonProfile | null
): "fallback" | "semantic" | "deterministic" {
  if (isSemanticFallback(profile)) return "fallback";
  if (profile?.used === "semantic" || isSemanticComparisonMethod(method)) return "semantic";
  return "deterministic";
}

/** English summary of the profile, for the local demo app. The hosted site words it per language. */
export function comparisonProfileSummary(
  method: { name: string; version: string },
  profile?: ComparisonProfile | null
): string {
  if (isSemanticFallback(profile)) {
    return "Deterministic rule comparison over stored passages (semantic profile fell back to deterministic rules) — distinct from lexical relevance. Claim gaps stay open for human review.";
  }
  if (profile?.used === "semantic" || isSemanticComparisonMethod(method)) {
    return "Hybrid bounded comparison: deterministic rules check the selected passages first, then a gated semantic verifier reads unaddressed passages — distinct from lexical relevance and never a factual probability. Claim gaps stay open for human review.";
  }
  return "Deterministic rule comparison over stored passages — distinct from lexical relevance. Claim gaps stay open for human review.";
}
