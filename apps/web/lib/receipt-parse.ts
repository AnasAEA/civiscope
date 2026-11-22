// Pure tolerant parsers for receipts and stored artifact versions.
// Zero value imports so Node's native test runner can execute this file with type stripping.

import type {
  ArtifactRef,
  ArtifactVersion,
  ChronologyEntry,
  CoverageLimitation,
  DeclaredDate,
  DeclaredField,
  DroppedCounts,
  EvidenceSpan,
  InvestigationState,
  JobStatus,
  MachineSummary,
  MethodRef,
  Passage,
  Receipt,
  Relationship,
  StoredPage,
} from "./receipt-types";

const JOB_STATUSES: ReadonlySet<string> = new Set<JobStatus>([
  "queued",
  "running",
  "succeeded",
  "partial",
  "blocked",
  "failed",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}

function isJobStatus(value: unknown): value is JobStatus {
  return typeof value === "string" && JOB_STATUSES.has(value);
}

function isNonNegativeInt(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function parseMethodRef(value: unknown): MethodRef | null {
  if (!isRecord(value) || !isNonEmptyString(value.name) || !isNonEmptyString(value.version)) {
    return null;
  }
  return { name: value.name, version: value.version };
}

function parseDeclaredDateValue(value: unknown): DeclaredDate | null {
  if (!isRecord(value) || !isNonEmptyString(value.raw) || !isNonEmptyString(value.source_field)) {
    return null;
  }
  if (
    value.parsed !== null &&
    value.parsed !== undefined &&
    !isNonEmptyString(value.parsed)
  ) {
    return null;
  }
  return {
    raw: value.raw,
    parsed: typeof value.parsed === "string" ? value.parsed : null,
    source_field: value.source_field,
  };
}

function parseMachineSummary(raw: unknown): {
  summary: MachineSummary | null;
  droppedPages: number;
} {
  if (!isRecord(raw)) {
    return { summary: null, droppedPages: 0 };
  }
  const fixture = raw.fixture !== false;
  const pages: StoredPage[] = [];
  let droppedPages = 0;

  if (Array.isArray(raw.pages)) {
    for (const item of raw.pages) {
      if (
        isRecord(item) &&
        isNonEmptyString(item.version_id) &&
        isNonEmptyString(item.requested_url) &&
        isNonEmptyString(item.source_url) &&
        isNonEmptyString(item.discovery_method) &&
        isNonEmptyString(item.fetched_at) &&
        (item.discovered_from_url === null ||
          item.discovered_from_url === undefined ||
          isNonEmptyString(item.discovered_from_url)) &&
        isNonNegativeInt(item.depth)
      ) {
        pages.push({
          version_id: item.version_id,
          requested_url: item.requested_url,
          source_url: item.source_url,
          discovered_from_url:
            typeof item.discovered_from_url === "string" ? item.discovered_from_url : null,
          discovery_method: item.discovery_method,
          depth: item.depth,
          fetched_at: item.fetched_at,
        });
      } else {
        droppedPages += 1;
      }
    }
  } else if (raw.pages !== undefined) {
    droppedPages += 1;
  }

  return {
    summary: { fixture, pages },
    droppedPages,
  };
}

function parseEvidenceSpans(
  rawSpans: unknown,
  sourceVersionId: string,
  targetVersionId: string
): EvidenceSpan[] | null {
  if (!Array.isArray(rawSpans) || rawSpans.length === 0) {
    return null;
  }
  const spans: EvidenceSpan[] = [];
  for (const item of rawSpans) {
    if (
      !isRecord(item) ||
      !isNonEmptyString(item.artifact_version_id) ||
      (item.artifact_version_id !== sourceVersionId &&
        item.artifact_version_id !== targetVersionId) ||
      !isNonNegativeInt(item.start) ||
      !isNonNegativeInt(item.end) ||
      item.start >= item.end ||
      !isNonEmptyString(item.quote) ||
      Array.from(item.quote).length !== item.end - item.start
    ) {
      return null;
    }
    spans.push({
      artifact_version_id: item.artifact_version_id,
      start: item.start,
      end: item.end,
      quote: item.quote,
    });
  }
  return spans;
}

function parseStringArrayStrict(raw: unknown): string[] | null {
  if (!Array.isArray(raw)) {
    return null;
  }
  const out: string[] = [];
  for (const item of raw) {
    if (!isNonEmptyString(item)) {
      return null;
    }
    out.push(item);
  }
  return out;
}

function parseRelationship(raw: unknown): Relationship | null {
  if (!isRecord(raw)) {
    return null;
  }
  const basis = raw.basis;
  if (basis !== "observed" && basis !== "machine_inferred") {
    return null;
  }
  if (
    !isNonEmptyString(raw.source_version_id) ||
    !isNonEmptyString(raw.target_version_id) ||
    raw.source_version_id === raw.target_version_id ||
    !isNonEmptyString(raw.relationship_type)
  ) {
    return null;
  }
  const method = parseMethodRef(raw.method);
  if (!method) {
    return null;
  }
  const limitations = parseStringArrayStrict(raw.limitations);
  if (!limitations) {
    return null;
  }
  const supportingSpans = parseEvidenceSpans(
    raw.supporting_spans,
    raw.source_version_id,
    raw.target_version_id
  );
  if (!supportingSpans) {
    return null;
  }

  if (basis === "observed") {
    return {
      basis: "observed",
      source_version_id: raw.source_version_id,
      target_version_id: raw.target_version_id,
      relationship_type: raw.relationship_type,
      supporting_spans: supportingSpans,
      method,
      limitations,
    };
  }

  if (
    typeof raw.score !== "number" ||
    !Number.isFinite(raw.score) ||
    !isNonEmptyString(raw.score_semantics) ||
    limitations.length === 0
  ) {
    return null;
  }

  return {
    basis: "machine_inferred",
    source_version_id: raw.source_version_id,
    target_version_id: raw.target_version_id,
    relationship_type: raw.relationship_type,
    supporting_spans: supportingSpans,
    method,
    limitations,
    score: raw.score,
    score_semantics: raw.score_semantics,
  };
}

export function parseInvestigation(raw: unknown, droppedPages = 0): InvestigationState {
  if (raw === null || raw === undefined) {
    return { kind: "absent" };
  }
  if (
    !isRecord(raw) ||
    raw.generated_by !== "machine" ||
    !isNonEmptyString(raw.machine_version_id) ||
    !isNonEmptyString(raw.investigation_id) ||
    !isNonEmptyString(raw.run_id) ||
    !isNonEmptyString(raw.created_at) ||
    !isNonEmptyString(raw.run_status) ||
    !isNonEmptyString(raw.stop_reason) ||
    !Array.isArray(raw.artifacts) ||
    !Array.isArray(raw.relationships) ||
    !Array.isArray(raw.chronology) ||
    !Array.isArray(raw.methods) ||
    !Array.isArray(raw.coverage_limitations) ||
    !Array.isArray(raw.analysis_limitations) ||
    !Array.isArray(raw.suppressed_by_correction)
  ) {
    return { kind: "unreadable" };
  }

  const artifacts: ArtifactRef[] = [];
  let droppedArtifacts = 0;
  for (const item of raw.artifacts) {
    if (
      isRecord(item) &&
      isNonEmptyString(item.artifact_id) &&
      isNonEmptyString(item.version_id) &&
      isNonEmptyString(item.source_url) &&
      isNonEmptyString(item.text_digest)
    ) {
      artifacts.push({
        artifact_id: item.artifact_id,
        version_id: item.version_id,
        source_url: item.source_url,
        text_digest: item.text_digest,
      });
    } else {
      droppedArtifacts += 1;
    }
  }

  const relationships: Relationship[] = [];
  let droppedRelationships = 0;
  for (const item of raw.relationships) {
    const parsed = parseRelationship(item);
    if (parsed) {
      relationships.push(parsed);
    } else {
      droppedRelationships += 1;
    }
  }

  const chronology: ChronologyEntry[] = [];
  let droppedChronology = 0;
  for (const item of raw.chronology) {
    if (
      !isRecord(item) ||
      !isNonEmptyString(item.version_id) ||
      !isNonEmptyString(item.source_url) ||
      !isNonEmptyString(item.collected_at) ||
      (item.title !== null && item.title !== undefined && !isNonEmptyString(item.title))
    ) {
      droppedChronology += 1;
      continue;
    }

    let declared: DeclaredDate | null = null;
    if (item.declared_published_at !== null && item.declared_published_at !== undefined) {
      declared = parseDeclaredDateValue(item.declared_published_at);
      if (!declared) {
        // Never turn a malformed declared date into "no declared date".
        droppedChronology += 1;
        continue;
      }
    }

    chronology.push({
      version_id: item.version_id,
      source_url: item.source_url,
      title: typeof item.title === "string" ? item.title : null,
      declared_published_at: declared,
      collected_at: item.collected_at,
    });
  }

  const coverageLimitations: CoverageLimitation[] = [];
  let droppedCoverage = 0;
  for (const item of raw.coverage_limitations) {
    if (isRecord(item) && isNonEmptyString(item.code) && isNonEmptyString(item.detail)) {
      coverageLimitations.push({ code: item.code, detail: item.detail });
    } else {
      droppedCoverage += 1;
    }
  }

  const analysisLimitations: string[] = [];
  let droppedAnalysis = 0;
  for (const item of raw.analysis_limitations) {
    if (isNonEmptyString(item)) {
      analysisLimitations.push(item);
    } else {
      droppedAnalysis += 1;
    }
  }

  const methods: MethodRef[] = [];
  let droppedOther = 0;
  for (const item of raw.methods) {
    const method = parseMethodRef(item);
    if (method) {
      methods.push(method);
    } else {
      droppedOther += 1;
    }
  }

  const suppressedByCorrection: string[] = [];
  for (const item of raw.suppressed_by_correction) {
    if (isNonEmptyString(item)) {
      suppressedByCorrection.push(item);
    } else {
      droppedOther += 1;
    }
  }

  const dropped: DroppedCounts = {
    artifacts: droppedArtifacts,
    relationships: droppedRelationships,
    chronology: droppedChronology,
    coverageLimitations: droppedCoverage,
    analysisLimitations: droppedAnalysis,
    pages: droppedPages,
    other: droppedOther,
  };

  return {
    kind: "ok",
    version: {
      machine_version_id: raw.machine_version_id,
      investigation_id: raw.investigation_id,
      run_id: raw.run_id,
      created_at: raw.created_at,
      run_status: raw.run_status,
      stop_reason: raw.stop_reason,
      artifacts,
      relationships,
      chronology,
      methods,
      coverage_limitations: coverageLimitations,
      analysis_limitations: analysisLimitations,
      suppressed_by_correction: suppressedByCorrection,
      hasChanges: raw.changes !== null && raw.changes !== undefined,
    },
    dropped,
  };
}

export function parseReceipt(body: unknown): Receipt | null {
  if (
    !isRecord(body) ||
    !isNonEmptyString(body.receipt_id) ||
    !isJobStatus(body.status) ||
    (body.failure_reason !== null &&
      body.failure_reason !== undefined &&
      typeof body.failure_reason !== "string")
  ) {
    return null;
  }

  const { summary: machineVersion, droppedPages } = parseMachineSummary(body.machine_version);
  const investigation = parseInvestigation(body.investigation, droppedPages);

  return {
    receipt_id: body.receipt_id,
    status: body.status,
    failure_reason: body.failure_reason ?? null,
    machineVersion,
    investigation,
  };
}

function parseDeclaredField(raw: unknown): DeclaredField {
  if (raw === null || raw === undefined) {
    return { kind: "none" };
  }
  const value = parseDeclaredDateValue(raw);
  if (!value) {
    return { kind: "unreadable" };
  }
  return { kind: "declared", value };
}

export function parseArtifact(body: unknown): ArtifactVersion | null {
  if (
    !isRecord(body) ||
    !isNonEmptyString(body.version_id) ||
    !isNonEmptyString(body.source_url) ||
    !isNonEmptyString(body.text)
  ) {
    return null;
  }

  const passages: Passage[] = [];
  if (Array.isArray(body.passages)) {
    for (const item of body.passages) {
      if (
        isRecord(item) &&
        isNonEmptyString(item.passage_id) &&
        typeof item.start === "number" &&
        Number.isInteger(item.start) &&
        typeof item.end === "number" &&
        Number.isInteger(item.end)
      ) {
        passages.push({
          passage_id: item.passage_id,
          start: item.start,
          end: item.end,
        });
      }
    }
  }

  const rawProv = isRecord(body.provenance) ? body.provenance : null;
  const rawPolicy = rawProv && isRecord(rawProv.source_policy) ? rawProv.source_policy : null;
  const sourcePolicy =
    rawPolicy &&
    isNonEmptyString(rawPolicy.policy_id) &&
    isNonEmptyString(rawPolicy.version)
      ? { policy_id: rawPolicy.policy_id, version: rawPolicy.version }
      : null;

  return {
    version_id: body.version_id,
    source_url: body.source_url,
    title: isNonEmptyString(body.title) ? body.title : null,
    language: isNonEmptyString(body.language) ? body.language : null,
    text: body.text,
    passages,
    extraction: parseMethodRef(body.extraction),
    text_digest: isNonEmptyString(body.text_digest) ? body.text_digest : null,
    declared: parseDeclaredField(body.declared_published_at),
    provenance: {
      requested_url: rawProv && isNonEmptyString(rawProv.requested_url) ? rawProv.requested_url : null,
      collected_at: rawProv && isNonEmptyString(rawProv.collected_at) ? rawProv.collected_at : null,
      connector: rawProv && isNonEmptyString(rawProv.connector) ? rawProv.connector : null,
      discovery_method:
        rawProv && isNonEmptyString(rawProv.discovery_method) ? rawProv.discovery_method : null,
      source_policy: sourcePolicy,
    },
  };
}
