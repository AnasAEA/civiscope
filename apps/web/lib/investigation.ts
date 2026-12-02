// Pure data-projection functions for the machine investigation dossier and evidence reader.
// Zero value imports so Node's native test runner can execute this file with type stripping.

import type {
  ArtifactTextLookup,
  ChronologyEntry,
  CoverageCode,
  DeclaredDate,
  DiscoveryMethod,
  EvidenceSpan,
  InferredRelationship,
  MachineInvestigationVersion,
  MachineSummary,
  ObservedRelationship,
  Passage,
  Relationship,
  StoredPage,
} from "./receipt-types";

export type ResolvedDeclaredDate =
  | {
      readonly kind: "exact";
      readonly iso: string;
      readonly ms: number;
      readonly raw: string;
      readonly sourceField: string;
    }
  | {
      readonly kind: "notExact";
      readonly raw: string;
      readonly sourceField: string;
    }
  | { readonly kind: "none" }
  | { readonly kind: "unknown" };

export type ResolvedDiscovery =
  | {
      readonly kind: "known";
      readonly method: DiscoveryMethod;
      readonly depth: number;
      readonly parentUrl: string | null;
    }
  | { readonly kind: "unknown" };

export type ResolvedPage = {
  readonly versionId: string;
  readonly sourceUrl: string | null;
  readonly hostAndPath: string;
  readonly title: string | null;
  readonly declared: ResolvedDeclaredDate;
  readonly discovery: ResolvedDiscovery;
  readonly collectedAt: string | null;
  readonly isSubmitted: boolean;
  readonly isUnknown: boolean;
};

export type ExactChronologyItem = {
  readonly entry: ChronologyEntry;
  readonly declared: Extract<ResolvedDeclaredDate, { readonly kind: "exact" }>;
};

export type NotExactChronologyItem = {
  readonly entry: ChronologyEntry;
  readonly declared: Extract<ResolvedDeclaredDate, { readonly kind: "notExact" }>;
};

export type NoneChronologyItem = {
  readonly entry: ChronologyEntry;
};

export type PartitionedChronology = {
  readonly exact: readonly ExactChronologyItem[];
  readonly notExact: readonly NotExactChronologyItem[];
  readonly none: readonly NoneChronologyItem[];
};

export type ProjectedObservedRelationship =
  | {
      readonly kind: "explicit_hyperlink";
      readonly relationship: ObservedRelationship;
      readonly fromVersionId: string;
      readonly toVersionId: string;
      readonly anchorSpans: readonly EvidenceSpan[];
    }
  | {
      readonly kind: "undirected";
      readonly relationship: ObservedRelationship;
      readonly leftVersionId: string;
      readonly rightVersionId: string;
      readonly leftIsSubmitted: boolean;
      readonly leftSpans: readonly EvidenceSpan[];
      readonly rightSpans: readonly EvidenceSpan[];
    };

export type ProjectedInferredRelationship = {
  readonly relationship: InferredRelationship;
  readonly rank: number;
  readonly of: number;
  readonly leftVersionId: string;
  readonly rightVersionId: string;
  readonly leftIsSubmitted: boolean;
  readonly leftSpans: readonly EvidenceSpan[];
  readonly rightSpans: readonly EvidenceSpan[];
};

export type IndexedCoverageLimitation = {
  readonly key: string;
  readonly code: CoverageCode;
  readonly detail: string;
};

export type PlacedLimitations = {
  readonly sources: readonly IndexedCoverageLimitation[];
  readonly chronology: readonly IndexedCoverageLimitation[];
  readonly suggestionsHeader: readonly string[];
};

export type SpanRange = {
  readonly start: number;
  readonly end: number;
};

export type TextSegment = {
  readonly text: string;
  readonly highlighted: boolean;
  readonly anchor: boolean;
};

export type PassageBlock = {
  readonly passageId: string | null;
  readonly segments: readonly TextSegment[];
};

const SPAN_PARAM_RE = /^\d{1,7}$/;
const BCP47_RE = /^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$/;

function compareStrings(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

export function hostAndPath(url: string): string {
  try {
    const parsed = new URL(url);
    return `${parsed.host}${parsed.pathname}${parsed.search}`;
  } catch {
    return url;
  }
}

const PLAUSIBLE_YEAR_RE = /\b(?:19|20)\d{2}\b/;
const MALFORMED_RAW_DATE_RE = /[\[\]{}<>]|^P(?:T|\d)|^\s*0000[-/]|(?:invalid|undefined|null|nan)/i;

function isPlausibleDeclaredDateRaw(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > 64) {
    return false;
  }
  if (MALFORMED_RAW_DATE_RE.test(trimmed)) {
    return false;
  }
  // Unparsed ISO-like timestamps (containing 'T' between date and time) that failed Date.parse are malformed.
  if (/\d{4}-\d{2}-\d{2}T/.test(trimmed)) {
    return false;
  }
  return PLAUSIBLE_YEAR_RE.test(trimmed);
}

export function classifyDeclaredDate(
  d: DeclaredDate | null
): Exclude<ResolvedDeclaredDate, { readonly kind: "unknown" }> {
  const ms = d !== null && typeof d.parsed === "string" ? Date.parse(d.parsed) : Number.NaN;
  if (d === null) {
    return { kind: "none" };
  }
  if (Number.isFinite(ms) && typeof d.parsed === "string") {
    return {
      kind: "exact",
      iso: d.parsed,
      ms,
      raw: d.raw,
      sourceField: d.source_field,
    };
  }
  if (!isPlausibleDeclaredDateRaw(d.raw)) {
    return { kind: "none" };
  }
  return {
    kind: "notExact",
    raw: d.raw,
    sourceField: d.source_field,
  };
}

export function buildPageLookup(
  version: MachineInvestigationVersion,
  machineVersion: MachineSummary | null
): {
  readonly pages: ReadonlyMap<string, ResolvedPage>;
  readonly submittedVersionId: string | null;
} {
  const artifactsById = new Map(version.artifacts.map((a) => [a.version_id, a]));
  const chronologyById = new Map(version.chronology.map((c) => [c.version_id, c]));
  const firstPageById = new Map<string, StoredPage>();
  let submittedVersionId: string | null = null;

  if (machineVersion) {
    for (const page of machineVersion.pages) {
      if (!firstPageById.has(page.version_id)) {
        firstPageById.set(page.version_id, page);
      }
      if (submittedVersionId === null && page.discovery_method === "seed") {
        submittedVersionId = page.version_id;
      }
    }
  }

  const orderedIds: string[] = [];
  const seenIds = new Set<string>();
  const addId = (id: string) => {
    if (!seenIds.has(id)) {
      seenIds.add(id);
      orderedIds.push(id);
    }
  };

  for (const artifact of version.artifacts) {
    addId(artifact.version_id);
  }
  for (const entry of version.chronology) {
    addId(entry.version_id);
  }
  if (machineVersion) {
    for (const page of machineVersion.pages) {
      addId(page.version_id);
    }
  }

  const lookup = new Map<string, ResolvedPage>();
  for (const versionId of orderedIds) {
    const artifact = artifactsById.get(versionId);
    const chrono = chronologyById.get(versionId);
    const page = firstPageById.get(versionId);

    const sourceUrl = artifact?.source_url ?? chrono?.source_url ?? page?.source_url ?? null;
    const declared: ResolvedDeclaredDate = chrono
      ? classifyDeclaredDate(chrono.declared_published_at)
      : { kind: "unknown" };
    const discovery: ResolvedDiscovery = page
      ? {
          kind: "known",
          method: page.discovery_method,
          depth: page.depth,
          parentUrl: page.discovered_from_url,
        }
      : { kind: "unknown" };

    lookup.set(versionId, {
      versionId,
      sourceUrl,
      hostAndPath: sourceUrl !== null ? hostAndPath(sourceUrl) : versionId,
      title: chrono?.title ?? null,
      declared,
      discovery,
      collectedAt: chrono?.collected_at ?? page?.fetched_at ?? null,
      isSubmitted: submittedVersionId !== null && versionId === submittedVersionId,
      isUnknown: false,
    });
  }

  return { pages: lookup, submittedVersionId };
}

export function resolvePage(
  lookup: ReadonlyMap<string, ResolvedPage>,
  id: string
): ResolvedPage {
  const found = lookup.get(id);
  if (found) {
    return found;
  }
  return {
    versionId: id,
    sourceUrl: null,
    hostAndPath: id,
    title: "Unknown page",
    declared: { kind: "unknown" },
    discovery: { kind: "unknown" },
    collectedAt: null,
    isSubmitted: false,
    isUnknown: true,
  };
}

export function partitionChronology(
  chronology: readonly ChronologyEntry[]
): PartitionedChronology {
  const exact: ExactChronologyItem[] = [];
  const notExact: NotExactChronologyItem[] = [];
  const none: NoneChronologyItem[] = [];

  for (const entry of chronology) {
    const classified = classifyDeclaredDate(entry.declared_published_at);
    if (classified.kind === "exact") {
      exact.push({ entry, declared: classified });
    } else if (classified.kind === "notExact") {
      notExact.push({ entry, declared: classified });
    } else {
      none.push({ entry });
    }
  }

  const sortedExact = exact.toSorted((a, b) => {
    if (a.declared.ms !== b.declared.ms) {
      return a.declared.ms - b.declared.ms;
    }
    const urlOrder = compareStrings(a.entry.source_url, b.entry.source_url);
    return urlOrder !== 0 ? urlOrder : compareStrings(a.entry.version_id, b.entry.version_id);
  });

  const sortedNotExact = notExact.toSorted((a, b) => {
    const urlOrder = compareStrings(a.entry.source_url, b.entry.source_url);
    return urlOrder !== 0 ? urlOrder : compareStrings(a.entry.version_id, b.entry.version_id);
  });

  const sortedNone = none.toSorted((a, b) => {
    const urlOrder = compareStrings(a.entry.source_url, b.entry.source_url);
    return urlOrder !== 0 ? urlOrder : compareStrings(a.entry.version_id, b.entry.version_id);
  });

  return {
    exact: sortedExact,
    notExact: sortedNotExact,
    none: sortedNone,
  };
}

export function formatUtc(iso: string): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) {
    return iso;
  }
  return `${new Date(ms).toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

export function sourceFieldLabel(field: string): string {
  if (field.startsWith("feed:")) {
    return "feed";
  }
  if (field.startsWith("meta:")) {
    return "page metadata";
  }
  if (field.startsWith("json-ld:")) {
    return "structured data";
  }
  if (field === "html:time" || field.startsWith("html:time:")) {
    return "page time element";
  }
  return field;
}

function pairUndirectedEndpoints(
  relationship: Relationship,
  submittedVersionId: string | null
): {
  readonly leftVersionId: string;
  readonly rightVersionId: string;
  readonly leftIsSubmitted: boolean;
  readonly leftSpans: readonly EvidenceSpan[];
  readonly rightSpans: readonly EvidenceSpan[];
} {
  const targetIsSubmitted =
    submittedVersionId !== null &&
    relationship.target_version_id === submittedVersionId &&
    relationship.source_version_id !== submittedVersionId;

  const leftVersionId = targetIsSubmitted
    ? relationship.target_version_id
    : relationship.source_version_id;
  const rightVersionId = targetIsSubmitted
    ? relationship.source_version_id
    : relationship.target_version_id;
  const leftIsSubmitted = submittedVersionId !== null && leftVersionId === submittedVersionId;

  const leftSpans = relationship.supporting_spans.filter(
    (span) => span.artifact_version_id === leftVersionId
  );
  const rightSpans = relationship.supporting_spans.filter(
    (span) => span.artifact_version_id === rightVersionId
  );

  return {
    leftVersionId,
    rightVersionId,
    leftIsSubmitted,
    leftSpans,
    rightSpans,
  };
}

export function partitionRelationships(
  relationships: readonly Relationship[],
  submittedVersionId: string | null
): {
  readonly observed: readonly ProjectedObservedRelationship[];
  readonly inferred: readonly ProjectedInferredRelationship[];
} {
  const observed: ProjectedObservedRelationship[] = [];
  const inferredGroups = new Map<string, InferredRelationship[]>();

  for (const rel of relationships) {
    if (rel.basis === "observed") {
      if (rel.relationship_type === "explicit_hyperlink") {
        observed.push({
          kind: "explicit_hyperlink",
          relationship: rel,
          fromVersionId: rel.source_version_id,
          toVersionId: rel.target_version_id,
          anchorSpans: rel.supporting_spans.filter(
            (span) => span.artifact_version_id === rel.source_version_id
          ),
        });
      } else {
        const paired = pairUndirectedEndpoints(rel, submittedVersionId);
        observed.push({
          kind: "undirected",
          relationship: rel,
          ...paired,
        });
      }
    } else {
      const groupKey = `${rel.method.name}\0${rel.method.version}\0${rel.score_semantics}`;
      const existing = inferredGroups.get(groupKey);
      if (existing) {
        existing.push(rel);
      } else {
        inferredGroups.set(groupKey, [rel]);
      }
    }
  }

  const inferred: ProjectedInferredRelationship[] = [];
  for (const group of inferredGroups.values()) {
    const sortedGroup = group.toSorted((a, b) => {
      if (b.score !== a.score) {
        return b.score - a.score;
      }
      const sourceOrder = compareStrings(a.source_version_id, b.source_version_id);
      if (sourceOrder !== 0) {
        return sourceOrder;
      }
      const targetOrder = compareStrings(a.target_version_id, b.target_version_id);
      if (targetOrder !== 0) {
        return targetOrder;
      }
      return compareStrings(a.relationship_type, b.relationship_type);
    });

    const total = sortedGroup.length;
    for (let index = 0; index < total; index += 1) {
      const rel = sortedGroup[index]!;
      const paired = pairUndirectedEndpoints(rel, submittedVersionId);
      inferred.push({
        relationship: rel,
        rank: index + 1,
        of: total,
        ...paired,
      });
    }
  }

  return { observed, inferred };
}

export function placeLimitations(
  version: Pick<MachineInvestigationVersion, "coverage_limitations" | "analysis_limitations">
): PlacedLimitations {
  const sources: IndexedCoverageLimitation[] = [];
  const chronology: IndexedCoverageLimitation[] = [];

  for (let index = 0; index < version.coverage_limitations.length; index += 1) {
    const item = version.coverage_limitations[index]!;
    const indexed: IndexedCoverageLimitation = {
      key: `${item.code}-${index}`,
      code: item.code,
      detail: item.detail,
    };
    if (item.code === "missing_dates") {
      chronology.push(indexed);
    } else {
      sources.push(indexed);
    }
  }

  return {
    sources,
    chronology,
    suggestionsHeader: version.analysis_limitations,
  };
}

export function cardLimitations(
  relationship: Pick<Relationship, "limitations">,
  header: readonly string[]
): readonly string[] {
  const headerSet = new Set(header);
  return relationship.limitations.filter((item) => !headerSet.has(item));
}

export type SpanVerification =
  | { readonly kind: "verified" }
  | { readonly kind: "unverified" }
  | { readonly kind: "out_of_range" }
  | { readonly kind: "mismatch"; readonly storedQuote: string };

export function verifyEvidenceSpan(
  span: EvidenceSpan,
  artifactText: string | null | undefined
): SpanVerification {
  if (typeof artifactText !== "string") {
    return { kind: "unverified" };
  }
  const cps = Array.from(artifactText);
  if (
    !Number.isInteger(span.start) ||
    !Number.isInteger(span.end) ||
    span.start < 0 ||
    span.start >= span.end ||
    span.end > cps.length
  ) {
    return { kind: "out_of_range" };
  }
  const storedQuote = cps.slice(span.start, span.end).join("");
  if (storedQuote !== span.quote) {
    return { kind: "mismatch", storedQuote };
  }
  return { kind: "verified" };
}

export function verifyDossierEvidence(
  relationships: readonly Relationship[],
  artifactTexts: ArtifactTextLookup
): {
  readonly mismatchCount: number;
  readonly unverifiedCount: number;
} {
  let mismatchCount = 0;
  let unverifiedCount = 0;
  for (const rel of relationships) {
    for (const span of rel.supporting_spans) {
      const result = verifyEvidenceSpan(
        span,
        artifactTexts.get(span.artifact_version_id)
      );
      if (result.kind === "mismatch" || result.kind === "out_of_range") {
        mismatchCount += 1;
      } else if (result.kind === "unverified") {
        unverifiedCount += 1;
      }
    }
  }
  return { mismatchCount, unverifiedCount };
}

export function parseSpanQuery(
  start: string | string[] | undefined,
  end: string | string[] | undefined
): {
  readonly span: SpanRange | null;
  readonly requested: boolean;
} {
  const requested = start !== undefined || end !== undefined;
  if (
    typeof start !== "string" ||
    typeof end !== "string" ||
    !SPAN_PARAM_RE.test(start) ||
    !SPAN_PARAM_RE.test(end)
  ) {
    return { span: null, requested };
  }
  const startNum = Number(start);
  const endNum = Number(end);
  if (!Number.isSafeInteger(startNum) || !Number.isSafeInteger(endNum) || startNum >= endNum) {
    return { span: null, requested };
  }
  return {
    span: { start: startNum, end: endNum },
    requested,
  };
}

export function buildHighlightedPassages(
  text: string,
  passages: readonly Passage[],
  span: SpanRange | null
): {
  readonly blocks: readonly PassageBlock[];
  readonly highlightApplied: boolean;
  readonly highlightedText: string | null;
} {
  const cps = Array.from(text);
  const n = cps.length;
  const activeSpan =
    span !== null && span.start >= 0 && span.start < span.end && span.end <= n ? span : null;

  type RawBlock = {
    readonly passageId: string | null;
    readonly start: number;
    readonly end: number;
  };

  const overlapsActiveSpan = (start: number, end: number): boolean =>
    activeSpan !== null && Math.max(start, activeSpan.start) < Math.min(end, activeSpan.end);

  const rawBlocks: RawBlock[] = [];
  let cursor = 0;
  let usablePassages = 0;

  for (const passage of passages) {
    if (
      !Number.isInteger(passage.start) ||
      !Number.isInteger(passage.end) ||
      passage.start < 0 ||
      passage.start >= passage.end ||
      passage.end > n ||
      passage.start < cursor
    ) {
      continue;
    }

    if (passage.start > cursor) {
      const gapText = cps.slice(cursor, passage.start).join("");
      if (gapText.trim().length > 0 || overlapsActiveSpan(cursor, passage.start)) {
        rawBlocks.push({ passageId: null, start: cursor, end: passage.start });
      }
    }

    rawBlocks.push({
      passageId: passage.passage_id,
      start: passage.start,
      end: passage.end,
    });
    cursor = passage.end;
    usablePassages += 1;
  }

  if (usablePassages === 0) {
    rawBlocks.push({ passageId: null, start: 0, end: n });
  } else if (cursor < n) {
    const trailingGap = cps.slice(cursor, n).join("");
    if (trailingGap.trim().length > 0 || overlapsActiveSpan(cursor, n)) {
      rawBlocks.push({ passageId: null, start: cursor, end: n });
    }
  }

  let anchorAssigned = false;
  const blocks: PassageBlock[] = rawBlocks.map((block) => {
    if (activeSpan === null) {
      return {
        passageId: block.passageId,
        segments: [
          {
            text: cps.slice(block.start, block.end).join(""),
            highlighted: false,
            anchor: false,
          },
        ],
      };
    }

    const hlStart = Math.max(block.start, activeSpan.start);
    const hlEnd = Math.min(block.end, activeSpan.end);
    if (hlStart >= hlEnd) {
      return {
        passageId: block.passageId,
        segments: [
          {
            text: cps.slice(block.start, block.end).join(""),
            highlighted: false,
            anchor: false,
          },
        ],
      };
    }

    const segments: TextSegment[] = [];
    if (block.start < hlStart) {
      segments.push({
        text: cps.slice(block.start, hlStart).join(""),
        highlighted: false,
        anchor: false,
      });
    }

    const isFirstAnchor = !anchorAssigned;
    anchorAssigned = true;
    segments.push({
      text: cps.slice(hlStart, hlEnd).join(""),
      highlighted: true,
      anchor: isFirstAnchor,
    });

    if (hlEnd < block.end) {
      segments.push({
        text: cps.slice(hlEnd, block.end).join(""),
        highlighted: false,
        anchor: false,
      });
    }

    return {
      passageId: block.passageId,
      segments,
    };
  });

  return {
    blocks,
    highlightApplied: activeSpan !== null && anchorAssigned,
    highlightedText: activeSpan !== null ? cps.slice(activeSpan.start, activeSpan.end).join("") : null,
  };
}

export function validLanguage(lang: string | null | undefined): string | undefined {
  return typeof lang === "string" && BCP47_RE.test(lang) ? lang : undefined;
}

export type EvidenceProvenance = "live" | "cached" | "replay" | "synthetic";

export const EVIDENCE_PROVENANCE_BADGE: Record<
  EvidenceProvenance,
  { readonly label: string; readonly className: string }
> = {
  live: { label: "Live public-web capture", className: "meta-badge meta-badge-live" },
  cached: { label: "Cached public-web capture", className: "meta-badge meta-badge-cached" },
  replay: { label: "Replayed capture", className: "meta-badge meta-badge-replay" },
  synthetic: { label: "Synthetic fixture data", className: "meta-badge meta-badge-fixture" },
};

export function classifyLiveBundleProvenance(options: {
  connector: string | null | undefined;
  artifactConnectors?: readonly (string | null | undefined)[];
  jobMode?: "live" | "replay" | "contribute" | null;
  cached?: boolean;
}): EvidenceProvenance {
  const normalized = options.connector?.toLowerCase() ?? null;
  const artifactNorms = (options.artifactConnectors ?? [])
    .map((c) => c?.toLowerCase() ?? null)
    .filter((c): c is string => c !== null);

  if (normalized === "fixture" || artifactNorms.some((c) => c === "fixture")) {
    return "synthetic";
  }
  if (options.jobMode === "replay" || normalized === "replay" || artifactNorms.some((c) => c === "replay")) {
    return "replay";
  }
  if (
    options.cached === true ||
    normalized === "cache" ||
    normalized === "cached" ||
    artifactNorms.some((c) => c === "cache" || c === "cached")
  ) {
    return "cached";
  }
  if (normalized === "public" || (artifactNorms.length > 0 && artifactNorms.every((c) => c === "public"))) {
    return "live";
  }
  return "synthetic";
}

export function classifyArtifactProvenance(
  connector: string | null | undefined,
  override?: EvidenceProvenance
): EvidenceProvenance {
  const normalized = connector?.toLowerCase() ?? null;
  if (normalized === "fixture") {
    return "synthetic";
  }
  if (override) {
    return override;
  }
  if (normalized === "replay") {
    return "replay";
  }
  if (normalized === "cache" || normalized === "cached") {
    return "cached";
  }
  if (normalized === "public") {
    return "live";
  }
  return "synthetic";
}
