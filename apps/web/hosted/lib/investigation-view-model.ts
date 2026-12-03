// Pure, deterministic view-model builders for the redesigned Civiscope investigation experience.
// Zero value imports from React or Next.js so Node's native test runner can test this directly.

import type {
  EvidenceRequestView,
  EvidenceRequestsView,
} from "@/lib/evidence-requests";
import type { ParsedLiveBundle } from "@/lib/live-bundle";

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

const LEGAL_ARTICLE_NUMBER_RE =
  /\b(?:art(?:icle|\.)\s*\d+[a-z0-9-]*|loi\s*n[°o]?\s*\d+|décret\s*n[°o]?\s*\d+|section\s*\d+[a-z0-9-]*|regulation\s*(?:no\.?\s*)?\d+)\b/i;

function safeHost(rawUrl: string): string {
  try {
    return new URL(rawUrl).hostname.toLowerCase();
  } catch {
    return rawUrl;
  }
}

function truncateLabel(value: string, maxLen: number): string {
  const clean = value.trim().replace(/\s+/g, " ");
  if (clean.length <= maxLen) return clean;
  return `${clean.slice(0, maxLen - 1).trimEnd()}…`;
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
      title: "Unreachable or missing linked pages",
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

export function buildInvestigationOverviewStats(
  bundle: ParsedLiveBundle
): InvestigationOverviewStats {
  const artifacts = Object.values(bundle.artifactsById);
  const storedPages = artifacts.length;
  const publisherSet = new Set<string>();
  for (const art of artifacts) {
    publisherSet.add(safeHost(art.source_url));
  }
  const publishers = Array.from(publisherSet).sort();

  const seedArtifact =
    artifacts.find((a) => a.provenance.discovery_method === "seed") ?? artifacts[0] ?? null;

  const relationships = bundle.investigation?.version.relationships ?? [];
  let observedHyperlinkCount = 0;
  let observedSharedTextCount = 0;
  let modelSuggestionCount = 0;
  for (const rel of relationships) {
    if (rel.basis === "observed") {
      if (rel.relationship_type === "explicit_hyperlink") observedHyperlinkCount += 1;
      else observedSharedTextCount += 1;
    } else {
      modelSuggestionCount += 1;
    }
  }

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
    singlePublisherConcentration: storedPages > 1 && publisherCountIsOne(publishers),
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

function publisherCountIsOne(publishers: string[]): boolean {
  return publishers.length === 1;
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
  const stats = buildInvestigationOverviewStats(bundle);
  const seedArtifact =
    artifacts.find((a) => a.provenance.discovery_method === "seed") ?? artifacts[0] ?? null;

  const otherSources = artifacts
    .filter((a) => !seedArtifact || a.version_id !== seedArtifact.version_id)
    .sort((a, b) => {
      const hostCmp = safeHost(a.source_url).localeCompare(safeHost(b.source_url));
      if (hostCmp !== 0) return hostCmp;
      return a.version_id.localeCompare(b.version_id);
    });

  const failedAcquisitions = bundle.acquisitions
    .filter((a) => a.fetchStatus !== "fetched")
    .slice(0, 3);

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
      label: truncateLabel(seedArtifact.title ?? safeHost(seedArtifact.source_url), 34),
      sublabel: safeHost(seedArtifact.source_url),
      publisher: safeHost(seedArtifact.source_url),
      versionId: seedArtifact.version_id,
      requestId: null,
      url: seedArtifact.source_url,
      x: colX[0],
      y: Math.round(height / 2),
      column: 0,
      discoveryMethod: seedArtifact.provenance.discovery_method ?? "seed",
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
        label: truncateLabel(a.title ?? safeHost(a.source_url), 32),
        sublabel: safeHost(a.source_url),
        publisher: safeHost(a.source_url),
        versionId: a.version_id,
        requestId: null,
        url: a.source_url,
        x: colX[1],
        y,
        column: 1,
        discoveryMethod: a.provenance.discovery_method ?? "hyperlink",
        fetchStatus: "fetched",
      });
    } else {
      const acq = entry.acq;
      nodes.push({
        id: `unreachable:${entry.index}`,
        kind: "unreachable",
        label: truncateLabel(acq.publisher || safeHost(acq.requestedUrl), 30),
        sublabel: acq.fetchStatus.replaceAll("_", " "),
        publisher: acq.publisher || safeHost(acq.requestedUrl),
        versionId: null,
        requestId: null,
        url: acq.requestedUrl,
        x: colX[1],
        y,
        column: 1,
        discoveryMethod: "hyperlink",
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
      label: truncateLabel(item.request.title, 32),
      sublabel: item.isLikelyLegalReferenceFigure
        ? "Open gap · statutory ref"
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

  // Link unreachable acquisitions from seed if no explicit relationship exists
  if (seedArtifact) {
    const seedId = `node:${seedArtifact.version_id}`;
    failedAcquisitions.forEach((acq, idx) => {
      addEdge({
        id: `acq-fail:${idx}`,
        kind: "observed_hyperlink",
        from: seedId,
        to: `unreachable:${idx}`,
        label: "Linked (not retrieved)",
        detail: `Referenced link could not be saved (${acq.fetchStatus.replaceAll("_", " ")}).`,
      });
    });
  }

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
    singlePublisherConcentration: stats.singlePublisherConcentration,
  };
}
