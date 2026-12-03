// Pure, deterministic view-model builders for the redesigned Civiscope investigation experience.
// Zero value imports from React or Next.js so Node's native test runner can test this directly.

import type { ClaimComparisonEntry, ClaimComparisonSidecar } from "@/lib/claim-comparison";
import type {
  EvidenceRequestView,
  EvidenceRequestsView,
} from "@/lib/evidence-requests";
import type { LiveAcquisitionItem, ParsedLiveBundle } from "@/lib/live-bundle";

export type InvestigationOverviewStats = {
  storedPages: number;
  publishers: string[];
  publisherCount: number;
  singlePublisherConcentration: boolean;
  observedHyperlinkCount: number;
  observedSharedTextCount: number;
  observedConnectionCount: number;
  modelSuggestionCount: number;
  openRequestCount: number;
  resolvedRequestCount: number;
  totalRequestCount: number;
  failedAcquisitionCount: number;
  seedUrl: string;
  seedTitle: string;
  seedPublisher: string;
  seedVersionId: string | null;
};

export type EvidenceRequestCategoryId =
  | "claim_primary_evidence"
  | "unreachable_sources"
  | "timeline_gaps"
  | "other_gaps";

export type PrioritizedEvidenceRequest = {
  request: EvidenceRequestView;
  isLikelyLegalReferenceFigure: boolean;
  primarySourceId: string | null;
  primarySourceLabel: string | null;
  priorityScore: number;
};

export type EvidenceRequestGroup = {
  id: EvidenceRequestCategoryId;
  title: string;
  guidance: string;
  openCount: number;
  resolvedCount: number;
  legalRefCount: number;
  featured: PrioritizedEvidenceRequest[];
  additional: PrioritizedEvidenceRequest[];
  all: PrioritizedEvidenceRequest[];
};

export type GroupedEvidenceRequests = {
  available: boolean;
  totalOpen: number;
  totalResolved: number;
  totalLegalRefFlagged: number;
  groups: EvidenceRequestGroup[];
};

export type GraphNodeKind = "seed" | "source" | "unreachable" | "gap";

export type GraphNode = {
  id: string;
  kind: GraphNodeKind;
  label: string;
  sublabel: string;
  publisher: string | null;
  versionId: string | null;
  requestId: string | null;
  url: string | null;
  x: number;
  y: number;
  column: 0 | 1 | 2;
  discoveryMethod: string | null;
  fetchStatus: string | null;
  isLikelyLegalRef?: boolean;
};

export type GraphEdgeKind =
  | "observed_hyperlink"
  | "observed_shared_text"
  | "model_suggestion"
  | "evidence_gap";

export type GraphEdge = {
  id: string;
  kind: GraphEdgeKind;
  from: string;
  to: string;
  label: string;
  detail: string;
};

export type EvidenceGraphModel = {
  width: number;
  height: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
  countsByEdgeKind: Record<GraphEdgeKind, number>;
  singlePublisherConcentration: boolean;
};

// A numbered legal provision: "article 82", "articles 82 et 84", "Articles 82 and 84", "art. 5",
// "arts. 4-6", "sections 4 and 5", "§ 12", "loi n° 2020-1234", "décret n°", "regulation no. 1".
// The number must follow the word directly, so "the article was shared 84,000 times" or
// "82 articles" stay plain figures.
const LEGAL_ARTICLE_NUMBER_RE =
  /(?:\b(?:articles?|arts?\.|sections?|règlement\s+n[°o]|loi\s*n[°o]?|décret\s*n[°o]?|regulation\s*(?:no\.?)?)\s*\d+|§\s*\d+)/iu;

function safeHost(rawUrl: string): string {
  try {
    return new URL(rawUrl).hostname.toLowerCase();
  } catch {
    return rawUrl;
  }
}

// Graph labels stay whole: the graph shortens them with CSS, so the accessible name always
// contains the visible text (axe label-content-name-mismatch).
function cleanLabel(value: string): string {
  return value.trim().replace(/\s+/g, " ");
}

export function mentionsNumberedLegalProvision(text: string): boolean {
  return LEGAL_ARTICLE_NUMBER_RE.test(text);
}

export function isLikelyLegalReferenceFigure(request: EvidenceRequestView): boolean {
  if (request.kind !== "claim_primary_evidence") return false;
  const haystacks = [
    request.title,
    request.reason,
    ...request.sources.map((s) => s.quote ?? ""),
  ];
  return haystacks.some((text) => LEGAL_ARTICLE_NUMBER_RE.test(text));
}

export type EvidenceRequestGuidance = {
  title: string;
  whatHelps: string | null;
  // The request's own published wording, shown separately when the reader replaces it.
  published: { title: string; action: string | null } | null;
};

export const LEGAL_REFERENCE_TITLE = "Find the cited legal text";
export const LEGAL_REFERENCE_WHAT_HELPS =
  "The published text of the cited articles (the regulation or statute itself), or the official decision, award reasons or formal submission that applies them. Figures or statistics will not settle this passage.";

/**
 * Reader-side wording for one request. The engine words every claim_primary_evidence request as a
 * figure to source; when the figure is an article number, the useful record is the legal text.
 * Request IDs, spans and the published wording are left as published.
 */
export function evidenceRequestGuidance(item: PrioritizedEvidenceRequest): EvidenceRequestGuidance {
  const { request } = item;
  if (!item.isLikelyLegalReferenceFigure) {
    return { title: request.title, whatHelps: request.action, published: null };
  }
  return {
    title: LEGAL_REFERENCE_TITLE,
    whatHelps: LEGAL_REFERENCE_WHAT_HELPS,
    published: { title: request.title, action: request.action },
  };
}

function categoryForRequest(kind: string): {
  id: EvidenceRequestCategoryId;
  title: string;
  guidance: string;
} {
  if (kind === "claim_primary_evidence") {
    return {
      id: "claim_primary_evidence",
      title: "Primary sources for claims",
      guidance:
        "Submit an official document, primary dataset, or independent report that directly addresses the quoted claim. Adding a source never verifies a claim automatically.",
    };
  }
  if (
    kind === "missing_linked_source" ||
    kind === "unreachable_source" ||
    kind === "blocked_source" ||
    kind === "robots_blocked_source"
  ) {
    return {
      id: "unreachable_sources",
      title: "Unavailable or missing sources",
      guidance:
        "The collector could not fetch a referenced page (for example due to robots rules or access controls). Submit an accessible public primary source if one exists.",
    };
  }
  if (
    kind === "missing_publication_date" ||
    kind === "conflicting_dates" ||
    kind === "chronology_gap"
  ) {
    return {
      id: "timeline_gaps",
      title: "Publication date & timeline gaps",
      guidance:
        "Submit a dated official publication or archived record that clarifies when the statement or document was first published.",
    };
  }
  return {
    id: "other_gaps",
    title: "Other open evidence gaps",
    guidance:
      "Review the explanation below and submit a relevant public HTTPS source where primary documentation is missing.",
  };
}

function findSubmittedArtifact(bundle: ParsedLiveBundle) {
  return Object.values(bundle.artifactsById).find((artifact) => {
    const method = artifact.provenance.discovery_method;
    return (method === "seed" || method === null) &&
      (artifact.provenance.requested_url === bundle.seedUrl || artifact.source_url === bundle.seedUrl);
  }) ?? null;
}

function findHyperlinkParent(bundle: ParsedLiveBundle, acquisition: LiveAcquisitionItem) {
  if (acquisition.discoveryMethod !== "hyperlink" || !acquisition.discoveryParentUrl) return null;

  const parentVersions = new Set<string>();
  for (const parent of bundle.acquisitions) {
    if (
      parent.fetchStatus === "fetched" &&
      parent.finalUrl === acquisition.discoveryParentUrl &&
      parent.artifactVersionId &&
      bundle.artifactsById[parent.artifactVersionId]?.source_url === parent.finalUrl &&
      parent.outgoingLinkUrls.includes(acquisition.requestedUrl)
    ) {
      parentVersions.add(parent.artifactVersionId);
    }
  }
  return parentVersions.size === 1 ? [...parentVersions][0] : null;
}

function failedDiscoveryLabel(method: LiveAcquisitionItem["discoveryMethod"], hasHyperlink: boolean) {
  if (method === "search_index") return "found via search";
  if (method === "feed") return "found via feed";
  if (method === "seed") return "submitted URL";
  if (hasHyperlink) return "found via link";
  return "discovery unconfirmed";
}

export function buildInvestigationOverviewStats(
  bundle: ParsedLiveBundle,
  graph: EvidenceGraphModel
): InvestigationOverviewStats {
  const artifacts = Object.values(bundle.artifactsById);
  const storedPages = artifacts.length;
  const publisherSet = new Set<string>();
  for (const art of artifacts) {
    publisherSet.add(safeHost(art.source_url));
  }
  const publishers = Array.from(publisherSet).sort();

  const seedArtifact = findSubmittedArtifact(bundle);
  const {
    observed_hyperlink: observedHyperlinkCount,
    observed_shared_text: observedSharedTextCount,
    model_suggestion: modelSuggestionCount,
  } = graph.countsByEdgeKind;

  const reqs =
    bundle.evidenceRequests?.kind === "available" ? bundle.evidenceRequests.requests : [];
  const openRequestCount = reqs.filter((r) => r.gap !== "resolved").length;
  const resolvedRequestCount = reqs.length - openRequestCount;

  const failedAcquisitionCount = bundle.acquisitions.filter(
    (a) => a.fetchStatus !== "fetched"
  ).length;

  return {
    storedPages,
    publishers,
    publisherCount: publishers.length,
    singlePublisherConcentration: graph.singlePublisherConcentration,
    observedHyperlinkCount,
    observedSharedTextCount,
    observedConnectionCount: observedHyperlinkCount + observedSharedTextCount,
    modelSuggestionCount,
    openRequestCount,
    resolvedRequestCount,
    totalRequestCount: reqs.length,
    failedAcquisitionCount,
    seedUrl: bundle.seedUrl,
    seedTitle: seedArtifact?.title ?? safeHost(bundle.seedUrl),
    seedPublisher: safeHost(seedArtifact?.source_url ?? bundle.seedUrl),
    seedVersionId: seedArtifact?.version_id ?? null,
  };
}

export function groupAndPrioritizeEvidenceRequests(
  state: EvidenceRequestsView | null,
  maxFeaturedPerGroup = 2
): GroupedEvidenceRequests {
  if (!state || state.kind !== "available") {
    return {
      available: false,
      totalOpen: 0,
      totalResolved: 0,
      totalLegalRefFlagged: 0,
      groups: [],
    };
  }

  const buckets = new Map<
    EvidenceRequestCategoryId,
    {
      title: string;
      guidance: string;
      items: PrioritizedEvidenceRequest[];
    }
  >();

  let totalOpen = 0;
  let totalResolved = 0;
  let totalLegalRefFlagged = 0;

  for (const request of state.requests) {
    const cat = categoryForRequest(request.kind);
    const legalRef = isLikelyLegalReferenceFigure(request);
    if (request.gap === "resolved") totalResolved += 1;
    else totalOpen += 1;
    if (legalRef) totalLegalRefFlagged += 1;

    const primarySource = request.sources[0] ?? null;
    // Prioritize open, unaddressed, quote-backed requests without penalizing statutory references
    // (per #178 CAN audit, regulatory article citations can be central to the investigation).
    let priorityScore = 0;
    if (request.gap !== "resolved") priorityScore += 100;
    if (!request.candidate || request.candidate.sources.length === 0) priorityScore += 15;
    if (primarySource?.quote) priorityScore += 10;
    if (request.action) priorityScore += 5;

    const entry: PrioritizedEvidenceRequest = {
      request,
      isLikelyLegalReferenceFigure: legalRef,
      primarySourceId: primarySource?.versionId ?? null,
      primarySourceLabel: primarySource?.label ?? null,
      priorityScore,
    };

    const existing = buckets.get(cat.id);
    if (existing) {
      existing.items.push(entry);
    } else {
      buckets.set(cat.id, {
        title: cat.title,
        guidance: cat.guidance,
        items: [entry],
      });
    }
  }

  const order: EvidenceRequestCategoryId[] = [
    "claim_primary_evidence",
    "unreachable_sources",
    "timeline_gaps",
    "other_gaps",
  ];

  const groups: EvidenceRequestGroup[] = [];
  for (const id of order) {
    const bucket = buckets.get(id);
    if (!bucket || bucket.items.length === 0) continue;

    // Sort deterministically: highest priorityScore first, then open before resolved, then stable ID.
    const sorted = [...bucket.items].sort((a, b) => {
      if (b.priorityScore !== a.priorityScore) return b.priorityScore - a.priorityScore;
      return a.request.id.localeCompare(b.request.id);
    });

    const featured = sorted.slice(0, maxFeaturedPerGroup);
    const additional = sorted.slice(maxFeaturedPerGroup);

    groups.push({
      id,
      title: bucket.title,
      guidance: bucket.guidance,
      openCount: sorted.filter((i) => i.request.gap !== "resolved").length,
      resolvedCount: sorted.filter((i) => i.request.gap === "resolved").length,
      legalRefCount: sorted.filter((i) => i.isLikelyLegalReferenceFigure).length,
      featured,
      additional,
      all: sorted,
    });
  }

  return {
    available: true,
    totalOpen,
    totalResolved,
    totalLegalRefFlagged,
    groups,
  };
}

export function buildEvidenceGraphModel(
  bundle: ParsedLiveBundle,
  grouped: GroupedEvidenceRequests
): EvidenceGraphModel {
  const artifacts = Object.values(bundle.artifactsById);
  const seedArtifact = findSubmittedArtifact(bundle);

  const otherSources = artifacts
    .filter((a) => !seedArtifact || a.version_id !== seedArtifact.version_id)
    .sort((a, b) => {
      const hostCmp = safeHost(a.source_url).localeCompare(safeHost(b.source_url));
      if (hostCmp !== 0) return hostCmp;
      return a.version_id.localeCompare(b.version_id);
    });

  const failedAcquisitions = bundle.acquisitions
    .filter((a) => a.fetchStatus !== "fetched")
    .map((acquisition) => ({ acquisition, parentVersionId: findHyperlinkParent(bundle, acquisition) }));

  const openGapNodes = grouped.groups
    .flatMap((g) => g.featured)
    .filter((item) => item.request.gap !== "resolved")
    .slice(0, 5);

  const centerCount = Math.max(1, otherSources.length + failedAcquisitions.length);
  const rightCount = Math.max(1, openGapNodes.length);
  const maxRows = Math.max(2, centerCount, rightCount);

  const width = 920;
  const rowGap = 96;
  const topPad = 70;
  const height = Math.max(320, topPad * 2 + (maxRows - 1) * rowGap);

  const colX = [130, 460, 790] as const;
  const nodes: GraphNode[] = [];
  const versionToNodeId = new Map<string, string>();

  if (seedArtifact) {
    const seedId = `node:${seedArtifact.version_id}`;
    versionToNodeId.set(seedArtifact.version_id, seedId);
    nodes.push({
      id: seedId,
      kind: "seed",
      label: cleanLabel(seedArtifact.title ?? safeHost(seedArtifact.source_url)),
      sublabel: safeHost(seedArtifact.source_url),
      publisher: safeHost(seedArtifact.source_url),
      versionId: seedArtifact.version_id,
      requestId: null,
      url: seedArtifact.source_url,
      x: colX[0],
      y: Math.round(height / 2),
      column: 0,
      discoveryMethod: seedArtifact.provenance.discovery_method,
      fetchStatus: "fetched",
    });
  }

  const centerItems: Array<
    | { kind: "source"; artifact: (typeof otherSources)[number] }
    | { kind: "unreachable"; acq: (typeof failedAcquisitions)[number]; index: number }
  > = [
    ...otherSources.map((artifact) => ({ kind: "source" as const, artifact })),
    ...failedAcquisitions.map((acq, index) => ({ kind: "unreachable" as const, acq, index })),
  ];

  const centerSpacing =
    centerItems.length > 1 ? (height - topPad * 2) / (centerItems.length - 1) : 0;
  centerItems.forEach((entry, idx) => {
    const y =
      centerItems.length === 1
        ? Math.round(height / 2)
        : Math.round(topPad + idx * centerSpacing);
    if (entry.kind === "source") {
      const a = entry.artifact;
      const id = `node:${a.version_id}`;
      versionToNodeId.set(a.version_id, id);
      nodes.push({
        id,
        kind: "source",
        label: cleanLabel(a.title ?? safeHost(a.source_url)),
        sublabel:
          a.provenance.discovery_method === "search_index"
            ? `${safeHost(a.source_url)} · found via search`
            : safeHost(a.source_url),
        publisher: safeHost(a.source_url),
        versionId: a.version_id,
        requestId: null,
        url: a.source_url,
        x: colX[1],
        y,
        column: 1,
        discoveryMethod: a.provenance.discovery_method,
        fetchStatus: "fetched",
      });
    } else {
      const { acquisition: acq, parentVersionId } = entry.acq;
      const status = acq.fetchStatus.replaceAll("_", " ");
      const discovery = failedDiscoveryLabel(acq.discoveryMethod, parentVersionId !== null);
      nodes.push({
        id: `unreachable:${entry.index}`,
        kind: "unreachable",
        label: cleanLabel(acq.publisher || safeHost(acq.requestedUrl)),
        sublabel: `${discovery} · ${status}`,
        publisher: acq.publisher || safeHost(acq.requestedUrl),
        versionId: null,
        requestId: null,
        url: acq.requestedUrl,
        x: colX[1],
        y,
        column: 1,
        discoveryMethod: acq.discoveryMethod,
        fetchStatus: acq.fetchStatus,
      });
    }
  });

  const rightSpacing =
    openGapNodes.length > 1 ? (height - topPad * 2) / (openGapNodes.length - 1) : 0;
  openGapNodes.forEach((item, idx) => {
    const y =
      openGapNodes.length === 1
        ? Math.round(height / 2)
        : Math.round(topPad + idx * rightSpacing);
    nodes.push({
      id: `gap:${item.request.id}`,
      kind: "gap",
      label: cleanLabel(evidenceRequestGuidance(item).title),
      sublabel: item.isLikelyLegalReferenceFigure
        ? "Open gap · legal reference"
        : "Open evidence gap",
      publisher: null,
      versionId: item.primarySourceId,
      requestId: item.request.id,
      url: null,
      x: colX[2],
      y,
      column: 2,
      discoveryMethod: null,
      fetchStatus: null,
      isLikelyLegalRef: item.isLikelyLegalReferenceFigure,
    });
  });

  const edges: GraphEdge[] = [];
  const seenEdges = new Set<string>();
  const countsByEdgeKind: Record<GraphEdgeKind, number> = {
    observed_hyperlink: 0,
    observed_shared_text: 0,
    model_suggestion: 0,
    evidence_gap: 0,
  };

  function addEdge(edge: GraphEdge) {
    const key = `${edge.kind}:${edge.from}->${edge.to}`;
    if (seenEdges.has(key) || edge.from === edge.to) return;
    seenEdges.add(key);
    edges.push(edge);
    countsByEdgeKind[edge.kind] += 1;
  }

  for (const [idx, rel] of (bundle.investigation?.version.relationships ?? []).entries()) {
    const fromNode = versionToNodeId.get(rel.source_version_id);
    const toNode = versionToNodeId.get(rel.target_version_id);
    if (!fromNode || !toNode) continue;
    const kind: GraphEdgeKind =
      rel.basis === "observed"
        ? rel.relationship_type === "explicit_hyperlink"
          ? "observed_hyperlink"
          : "observed_shared_text"
        : "model_suggestion";
    addEdge({
      id: `rel:${idx}:${rel.relationship_type}:${rel.source_version_id}:${rel.target_version_id}`,
      kind,
      from: fromNode,
      to: toNode,
      label:
        kind === "observed_hyperlink"
          ? "Observed hyperlink"
          : kind === "observed_shared_text"
            ? "Observed shared wording"
            : "Model-suggested reading",
      detail:
        kind === "model_suggestion"
          ? "Suggested by an automated method for reading together — not corroboration or agreement."
          : kind === "observed_hyperlink"
            ? "Direct hyperlink recorded in the collected page HTML."
            : "Exact shared passage observed between stored copies.",
    });
  }

  failedAcquisitions.forEach(({ acquisition, parentVersionId }, idx) => {
    const parentNode = parentVersionId && versionToNodeId.get(parentVersionId);
    if (!parentNode) return;
    addEdge({
      id: `acq-fail:${idx}`,
      kind: "observed_hyperlink",
      from: parentNode,
      to: `unreachable:${idx}`,
      label: "Linked (not retrieved)",
      detail: `The parent page linked to this URL. Fetch outcome was ${acquisition.fetchStatus.replaceAll("_", " ")}.`,
    });
  });

  // Link open evidence gap nodes to their primary source node (or seed)
  const fallbackSourceId = seedArtifact ? `node:${seedArtifact.version_id}` : null;
  for (const item of openGapNodes) {
    const fromId =
      (item.primarySourceId && versionToNodeId.get(item.primarySourceId)) || fallbackSourceId;
    if (!fromId) continue;
    addEdge({
      id: `gap-edge:${item.request.id}`,
      kind: "evidence_gap",
      from: fromId,
      to: `gap:${item.request.id}`,
      label: "Open evidence gap",
      detail: item.request.reason || "Primary source needed for this passage.",
    });
  }

  return {
    width,
    height,
    nodes,
    edges,
    countsByEdgeKind,
    singlePublisherConcentration:
      artifacts.length > 1 && new Set(artifacts.map((a) => safeHost(a.source_url))).size === 1,
  };
}

export type ComparisonPlacement = {
  byRequestId: ReadonlyMap<string, ClaimComparisonEntry[]>;
  // Rows with no request, or whose request is not in this version's list. They are shown on
  // their own so every published row stays reachable (K's #180 F4: 7 of 10 CPI V2 rows).
  standalone: ClaimComparisonEntry[];
  total: number;
};

export function placeClaimComparisons(
  sidecar: ClaimComparisonSidecar | null | undefined,
  grouped: GroupedEvidenceRequests
): ComparisonPlacement {
  const requestIds = new Set(grouped.groups.flatMap((group) => group.all.map((item) => item.request.id)));
  const byRequestId = new Map<string, ClaimComparisonEntry[]>();
  const standalone: ClaimComparisonEntry[] = [];
  for (const entry of sidecar?.comparisons ?? []) {
    if (entry.requestId && requestIds.has(entry.requestId)) {
      const rows = byRequestId.get(entry.requestId) ?? [];
      rows.push(entry);
      byRequestId.set(entry.requestId, rows);
    } else {
      standalone.push(entry);
    }
  }
  return { byRequestId, standalone, total: sidecar?.comparisons.length ?? 0 };
}

// ---------------------------------------------------------------------------------------------
// Open questions: the evidence requests a citizen can help answer, worded as questions.

export type OpenQuestionKind = "claim" | "date" | "corroboration" | "document" | "other";

export type OpenQuestion = {
  item: PrioritizedEvidenceRequest;
  kind: OpenQuestionKind;
  question: string;
  guidance: EvidenceRequestGuidance;
  /** The live gateway accepts contributions only for requests whose gap is open. */
  acceptsSources: boolean;
  candidateReceived: boolean;
};

export type OpenQuestions = {
  available: boolean;
  total: number;
  claim: OpenQuestion[];
  other: OpenQuestion[];
  documents: { items: OpenQuestion[]; hosts: string[] };
};

const DOCUMENT_REQUEST_KINDS = new Set(["missing_primary_source", "inaccessible_document"]);

function hostFromRequestTitle(request: EvidenceRequestView): string | null {
  const match = request.title.match(/\bon ([a-z0-9.-]+\.[a-z]{2,})\b/i);
  return match ? match[1].toLowerCase() : null;
}

function questionFor(item: PrioritizedEvidenceRequest): { kind: OpenQuestionKind; question: string } {
  const { request } = item;
  if (request.kind === "claim_primary_evidence") {
    return {
      kind: "claim",
      question: item.isLikelyLegalReferenceFigure
        ? "What does the cited legal text actually say?"
        : "Where does this figure or statement come from?",
    };
  }
  if (request.kind === "conflicting_publication_date") {
    return { kind: "date", question: "When was this first published?" };
  }
  if (request.kind === "insufficient_independent_corroboration") {
    return { kind: "corroboration", question: "Is there an independently sourced account?" };
  }
  if (request.kind === "missing_primary_source") {
    return { kind: "document", question: "Can you find this linked page?" };
  }
  if (request.kind === "inaccessible_document") {
    return { kind: "document", question: "Can you find a readable copy of this page?" };
  }
  return { kind: "other", question: request.title };
}

/**
 * Open requests worded as questions, in the dossier's priority order. Request IDs, spans and the
 * published wording are left untouched; resolved requests are not questions.
 */
export function buildOpenQuestions(grouped: GroupedEvidenceRequests): OpenQuestions {
  const claim: OpenQuestion[] = [];
  const other: OpenQuestion[] = [];
  const documents: OpenQuestion[] = [];
  const hosts = new Set<string>();
  for (const group of grouped.groups) {
    for (const item of group.all) {
      if (item.request.gap === "resolved") continue;
      const { kind, question } = questionFor(item);
      const entry: OpenQuestion = {
        item,
        kind,
        question,
        guidance: evidenceRequestGuidance(item),
        acceptsSources: item.request.gap === "open",
        candidateReceived: Boolean(item.request.candidate),
      };
      if (kind === "claim") claim.push(entry);
      else if (kind === "document" && DOCUMENT_REQUEST_KINDS.has(item.request.kind)) {
        documents.push(entry);
        const host = hostFromRequestTitle(item.request);
        if (host) hosts.add(host);
      } else other.push(entry);
    }
  }
  const order: Record<OpenQuestionKind, number> = { claim: 0, corroboration: 1, date: 2, other: 3, document: 4 };
  other.sort((a, b) => order[a.kind] - order[b.kind]);
  return {
    available: grouped.available,
    total: claim.length + other.length + documents.length,
    claim,
    other,
    documents: { items: documents, hosts: [...hosts].sort() },
  };
}
