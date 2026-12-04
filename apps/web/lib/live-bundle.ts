// Pure parser and validator for J's format-1 public-web live investigation analysis bundles.
// Zero value imports so Node's native test runner can execute this file with type stripping.

import type {
  ClaimComparisonSidecar,
  ComparisonProfile,
  parseClaimComparisonSidecar as ParseClaimComparisonFn,
  parseComparisonProfile as ParseComparisonProfileFn,
} from "./claim-comparison";
import type { EvidenceRequestsView, parseEvidenceRequests as ParseEvidenceRequestsFn } from "./evidence-requests";
import type { parseArtifact as ParseArtifactFn, parseInvestigation as ParseInvestigationFn } from "./receipt-parse";
import type {
  ArtifactTextLookup,
  ArtifactVersion,
  DiscoveryMethod,
  DroppedCounts,
  EvidenceSpan,
  MachineInvestigationVersion,
} from "./receipt-types";

export type LiveBundleParsers = {
  parseArtifact: typeof ParseArtifactFn;
  parseInvestigation: typeof ParseInvestigationFn;
  parseEvidenceRequests: typeof ParseEvidenceRequestsFn;
  parseClaimComparisonSidecar?: typeof ParseClaimComparisonFn;
  parseComparisonProfile?: typeof ParseComparisonProfileFn;
};

export const MAX_LIVE_BUNDLE_BYTES = 8_000_000;

export type LiveSeedPreset = {
  id: string;
  label: string;
  publisher: string;
  url: string;
  summary: string;
};

export const LIVE_SEED_PRESETS: readonly LiveSeedPreset[] = [
  {
    id: "wmo-2024",
    label: "WMO 2024 temperature report",
    publisher: "public.wmo.int",
    url: "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level",
    summary: "Links to Copernicus and UK Met Office; tests multi-publisher discovery, robots refusal, and dataset scope.",
  },
  {
    id: "mdn-hsts",
    label: "MDN HSTS specification guide",
    publisher: "developer.mozilla.org",
    url: "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Strict-Transport-Security",
    summary: "Follows technical links to Chromium docs, standards author blog, and Wikipedia.",
  },
  {
    id: "nasa-dart",
    label: "NASA DART mission impact",
    publisher: "www.nasa.gov",
    url: "https://www.nasa.gov/news-release/nasa-confirms-dart-mission-impact-changed-asteroids-motion-in-space/",
    summary: "Verifies exact 32-minute orbital period passage and redirect boundary handling.",
  },
  {
    id: "ec-charger",
    label: "EU common charger rules",
    publisher: "commission.europa.eu",
    url: "https://commission.europa.eu/news-and-media/news/eu-common-charger-rules-power-all-your-devices-single-charger-2024-12-28_en",
    summary: "Demonstrates honest refusal handling when a publisher returns HTTP 429.",
  },
] as const;

export type LiveAcquisitionItem = {
  requestedUrl: string;
  finalUrl: string | null;
  fetchStatus: string;
  discoveryMethod: DiscoveryMethod | null;
  discoveryParentUrl: string | null;
  artifactVersionId: string | null;
  outgoingLinkUrls: string[];
  publisher: string;
  errorCode: string | null;
};

export type LiveOverlapItem = {
  kind: string;
  versionIds: string[];
  url: string | null;
};

export type LiveReviewSpan = {
  sourceUrl: string;
  span: EvidenceSpan;
};

export type LiveRunBudget = {
  pageFetches: number;
  maxPageFetches: number;
  elapsedSeconds: number;
  maxElapsedSeconds: number;
};

export type QuestionFindingsStatus = "sufficient" | "partial" | "conflicting" | "insufficient";
export type QuestionFindingsReason =
  | "direct_passages"
  | "scope_incomplete"
  | "incompatible_passages"
  | "no_direct_passage"
  | "retrieval_unavailable";

export type QuestionFindings = {
  contract: "question-findings-1";
  method: { name: "civiscope-question-findings"; version: "1" };
  version_record_id: string;
  machine_version_id: string;
  question_ref: string;
  status: QuestionFindingsStatus;
  reason: QuestionFindingsReason;
  passages: { role: "answer" | "context"; span: EvidenceSpan }[];
  actionable_request_ids: string[];
};

export type ParsedLiveBundle = {
  format: 1;
  seedUrl: string;
  connector: string | null;
  runStatus: string;
  stopReason: string;
  startedAt: string | null;
  finishedAt: string | null;
  analysisSeconds: number | null;
  acquisitions: LiveAcquisitionItem[];
  publishers: string[];
  budget: LiveRunBudget | null;
  sourceOverlap: LiveOverlapItem[];
  reviewSpans: LiveReviewSpan[];
  artifactsById: Record<string, ArtifactVersion>;
  artifactTexts: ArtifactTextLookup;
  versionRecordId: string | null;
  investigation: {
    version: MachineInvestigationVersion;
    dropped: DroppedCounts;
  } | null;
  evidenceRequests: EvidenceRequestsView | null;
  claimComparisons: ClaimComparisonSidecar | null;
  comparisonProfile: ComparisonProfile | null;
  // Missing on historical bundles, null when the sidecar could not be validated.
  questionFindings?: QuestionFindings | null;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function parseQuestionFindings(
  raw: unknown,
  versionRecordId: string | null,
  machineVersionId: string | undefined,
  artifactTexts: ArtifactTextLookup
): QuestionFindings | null {
  if (
    !isRecord(raw) || raw.contract !== "question-findings-1" ||
    !isRecord(raw.method) || raw.method.name !== "civiscope-question-findings" || raw.method.version !== "1" ||
    !versionRecordId || raw.version_record_id !== versionRecordId ||
    !machineVersionId || raw.machine_version_id !== machineVersionId ||
    typeof raw.question_ref !== "string" || !raw.question_ref.trim() ||
    !Array.isArray(raw.passages) || raw.passages.length > 3 ||
    !Array.isArray(raw.actionable_request_ids) ||
    !raw.actionable_request_ids.every((id): id is string => typeof id === "string" && id.length > 0)
  ) return null;

  const { status, reason } = raw;
  if (!(
    (status === "sufficient" && reason === "direct_passages") ||
    (status === "partial" && reason === "scope_incomplete") ||
    (status === "conflicting" && reason === "incompatible_passages") ||
    (status === "insufficient" && (reason === "no_direct_passage" || reason === "retrieval_unavailable"))
  )) return null;

  const passages: QuestionFindings["passages"] = [];
  for (const item of raw.passages) {
    if (!isRecord(item) || (item.role !== "answer" && item.role !== "context") || !isRecord(item.span)) return null;
    const { artifact_version_id, start, end, quote } = item.span;
    if (
      typeof artifact_version_id !== "string" || typeof quote !== "string" || !quote.trim() ||
      typeof start !== "number" || typeof end !== "number" ||
      !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end <= start
    ) return null;
    const text = artifactTexts.get(artifact_version_id);
    if (!text || Array.from(quote).length !== end - start || Array.from(text).slice(start, end).join("") !== quote) {
      return null;
    }
    if (passages.some(({ span }) => span.artifact_version_id === artifact_version_id && span.start === start && span.end === end)) {
      return null;
    }
    passages.push({ role: item.role, span: { artifact_version_id, start, end, quote } });
  }

  const answers = passages.filter(({ role }) => role === "answer").length;
  if (
    (status === "sufficient" && answers === 0) ||
    (status === "partial" && passages.length === 0) ||
    (status === "conflicting" && answers < 2) ||
    (status === "insufficient" && answers > 0)
  ) return null;

  return {
    contract: raw.contract,
    method: { name: raw.method.name, version: raw.method.version },
    version_record_id: versionRecordId,
    machine_version_id: machineVersionId,
    question_ref: raw.question_ref,
    status,
    reason,
    passages,
    actionable_request_ids: raw.actionable_request_ids,
  };
}

function hostOf(rawUrl: string): string {
  try {
    return new URL(rawUrl).hostname.toLowerCase();
  } catch {
    return rawUrl;
  }
}

const PRIVATE_HOST_RE =
  /^(localhost|.*\.localhost|.*\.local|.*\.internal|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|169\.254\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|0\.0\.0\.0|\[?::1\]?)$/i;

/**
 * Matches J's public_web_demo.py canonical HTTPS URL constraints before invoking the runner.
 * The Docker egress firewall enforces the authoritative network boundary at collection time.
 */
export function validateLiveSeedUrl(raw: string): { ok: true; url: string } | { ok: false; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { ok: false, error: "Enter a public HTTPS article URL." };
  }
  if (trimmed.length > 2048) {
    return { ok: false, error: "URL is too long." };
  }
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { ok: false, error: "Enter a valid canonical HTTPS URL." };
  }
  if (parsed.protocol !== "https:") {
    return { ok: false, error: "Only canonical HTTPS URLs are accepted." };
  }
  if (parsed.username || parsed.password) {
    return { ok: false, error: "Credentials in URLs are not permitted." };
  }
  if (parsed.search || parsed.hash) {
    return { ok: false, error: "Remove query parameters and fragments from the article URL." };
  }
  if (PRIVATE_HOST_RE.test(parsed.hostname)) {
    return { ok: false, error: "Private or local network addresses are not permitted." };
  }
  return { ok: true, url: trimmed };
}

export function parseLiveAnalysisBundle(
  raw: unknown,
  parsers: LiveBundleParsers
): ParsedLiveBundle | null {
  const { parseArtifact, parseInvestigation, parseEvidenceRequests } = parsers;
  if (!isRecord(raw) || raw.format !== 1 || !isRecord(raw.run_result)) {
    return null;
  }
  const runResult = raw.run_result;
  if (!isRecord(runResult.request) || typeof runResult.request.seed_url !== "string") {
    return null;
  }

  const rawAcquisitions = Array.isArray(runResult.acquisitions) ? runResult.acquisitions : [];
  const acquisitions: LiveAcquisitionItem[] = [];
  const publisherSet = new Set<string>();
  for (const item of rawAcquisitions) {
    if (!isRecord(item) || typeof item.requested_url !== "string") continue;
    const finalUrl = typeof item.final_url === "string" ? item.final_url : null;
    const publisher = hostOf(finalUrl ?? item.requested_url);
    const outgoingLinks = Array.isArray(item.outgoing_links) ? item.outgoing_links : [];
    publisherSet.add(publisher);
    acquisitions.push({
      requestedUrl: item.requested_url,
      finalUrl,
      fetchStatus: typeof item.fetch_status === "string" ? item.fetch_status : "unknown",
      discoveryMethod:
        typeof item.discovery_method === "string" && item.discovery_method.trim()
          ? item.discovery_method
          : null,
      discoveryParentUrl:
        typeof item.discovery_parent_url === "string" ? item.discovery_parent_url : null,
      artifactVersionId:
        typeof item.artifact_version_id === "string" ? item.artifact_version_id : null,
      outgoingLinkUrls: outgoingLinks.flatMap((link) =>
        isRecord(link) && typeof link.url === "string" ? [link.url] : []
      ),
      publisher,
      errorCode: typeof item.error_code === "string" ? item.error_code : null,
    });
  }

  const rawArtifacts = Array.isArray(runResult.artifacts) ? runResult.artifacts : [];
  const artifactsById: Record<string, ArtifactVersion> = {};
  const artifactTexts = new Map<string, string | null>();
  for (const item of rawArtifacts) {
    const parsed = parseArtifact(item);
    if (parsed) {
      artifactsById[parsed.version_id] = parsed;
      artifactTexts.set(parsed.version_id, parsed.text);
    }
  }

  let investigation: ParsedLiveBundle["investigation"] = null;
  if (raw.machine_version !== null && raw.machine_version !== undefined) {
    const parsedInv = parseInvestigation(raw.machine_version);
    if (parsedInv.kind === "ok") {
      investigation = {
        version: parsedInv.version,
        dropped: parsedInv.dropped,
      };
    }
  }

  const versionRecordId = typeof raw.version_record_id === "string" ? raw.version_record_id : null;
  const evidenceRequests =
    investigation && versionRecordId && raw.evidence_requests
      ? parseEvidenceRequests(raw.evidence_requests, {
          recordId: versionRecordId,
          version: investigation.version,
        })
      : null;

  const rawOverlap = Array.isArray(raw.source_overlap) ? raw.source_overlap : [];
  const sourceOverlap: LiveOverlapItem[] = [];
  for (const item of rawOverlap) {
    if (!isRecord(item) || typeof item.kind !== "string" || !Array.isArray(item.version_ids)) continue;
    const versionIds = item.version_ids.filter((id): id is string => typeof id === "string");
    sourceOverlap.push({
      kind: item.kind,
      versionIds,
      url: typeof item.url === "string" ? item.url : null,
    });
  }

  const rawReviewSpans = Array.isArray(raw.review_spans) ? raw.review_spans : [];
  const reviewSpans: LiveReviewSpan[] = [];
  for (const item of rawReviewSpans) {
    if (!isRecord(item) || typeof item.source_url !== "string" || !isRecord(item.span)) continue;
    const { artifact_version_id, start, end, quote } = item.span;
    if (
      typeof artifact_version_id !== "string" ||
      typeof start !== "number" ||
      typeof end !== "number" ||
      typeof quote !== "string" ||
      !Number.isSafeInteger(start) ||
      !Number.isSafeInteger(end) ||
      start < 0 ||
      start >= end
    ) {
      continue;
    }
    const text = artifactTexts.get(artifact_version_id);
    if (text && Array.from(text).slice(start, end).join("") !== quote) {
      continue;
    }
    reviewSpans.push({
      sourceUrl: item.source_url,
      span: { artifact_version_id, start, end, quote },
    });
  }

  let budget: LiveRunBudget | null = null;
  if (isRecord(runResult.budget)) {
    const b = runResult.budget;
    if (
      typeof b.page_fetches === "number" &&
      typeof b.max_page_fetches === "number" &&
      typeof b.elapsed_seconds === "number" &&
      typeof b.max_elapsed_seconds === "number"
    ) {
      budget = {
        pageFetches: b.page_fetches,
        maxPageFetches: b.max_page_fetches,
        elapsedSeconds: b.elapsed_seconds,
        maxElapsedSeconds: b.max_elapsed_seconds,
      };
    }
  }

  const claimComparisons =
    raw.claim_comparisons && parsers.parseClaimComparisonSidecar
      ? parsers.parseClaimComparisonSidecar(raw.claim_comparisons, {
          expectedVersionRecordId: versionRecordId ?? undefined,
          artifactTexts,
        })
      : null;

  const comparisonProfile =
    raw.comparison_profile && parsers.parseComparisonProfile
      ? parsers.parseComparisonProfile(raw.comparison_profile)
      : null;

  const questionFindings = raw.question_findings === undefined
    ? undefined
    : parseQuestionFindings(raw.question_findings, versionRecordId, investigation?.version.machine_version_id, artifactTexts);

  const runConnector =
    typeof runResult.connector === "string" && runResult.connector.length > 0
      ? runResult.connector
      : Object.values(artifactsById).find((artifact) => artifact.provenance.connector !== null)
          ?.provenance.connector ?? null;

  return {
    format: 1,
    seedUrl: runResult.request.seed_url,
    connector: runConnector,
    runStatus: typeof runResult.status === "string" ? runResult.status : "unknown",
    stopReason: typeof runResult.stop_reason === "string" ? runResult.stop_reason : "unknown",
    startedAt: typeof runResult.started_at === "string" ? runResult.started_at : null,
    finishedAt: typeof runResult.finished_at === "string" ? runResult.finished_at : null,
    analysisSeconds: typeof raw.analysis_seconds === "number" ? raw.analysis_seconds : null,
    acquisitions,
    publishers: Array.from(publisherSet),
    budget,
    sourceOverlap,
    reviewSpans,
    artifactsById,
    artifactTexts,
    versionRecordId,
    investigation,
    evidenceRequests,
    claimComparisons,
    comparisonProfile,
    ...(questionFindings !== undefined ? { questionFindings } : {}),
  };
}
