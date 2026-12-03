import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildEvidenceGraphModel,
  buildInvestigationOverviewStats,
  groupAndPrioritizeEvidenceRequests,
  isLikelyLegalReferenceFigure,
} from "../lib/investigation-view-model.ts";

function makeCan2025Bundle() {
  const baseUrl = "https://cafonline.example.org/can-2025";
  const artifactsById = Object.fromEntries(
    [1, 2, 3, 4, 5].map((n) => [
      `av_can_${n}`,
      {
        artifact_id: `a_${n}`,
        version_id: `av_can_${n}`,
        source_url: `${baseUrl}/page-${n}`,
        text_digest: "a".repeat(64),
        title: n === 1 ? "CAN 2025 Disciplinary Committee Decision" : `CAF Online related page ${n}`,
        text: "Sample text",
        passages: [],
        provenance: {
          connector: "public",
          collected_at: "2026-12-02T10:00:00Z",
          discovery_method: n === 1 ? "seed" : "hyperlink",
        },
        declared_published_at: { kind: "exact", value: "2026-12-01T12:00:00Z", raw: "2026-12-01T12:00:00Z" },
      },
    ])
  );

  const items = [
    {
      id: "erq_00000000000000000000000000000001",
      kind: "claim_primary_evidence",
      typeLabel: "Claim primary evidence",
      title: "Verify disciplinary fine amount of $50,000",
      reason: "Article cites a $50,000 fine without linking the official disciplinary ruling.",
      action: "Submit the signed CAF disciplinary ruling PDF.",
      limitationCodes: [],
      gap: "open",
      gapDetail: "Awaiting primary source",
      candidateState: "none",
      candidates: [],
      sources: [
        {
          recordId: "vr-1",
          versionId: "av_can_1",
          label: "CAN 2025 Disciplinary Committee Decision",
          role: "claim_passage",
          quote: "The committee imposed a fine of $50,000.",
          span: { start: 0, end: 40 },
        },
      ],
    },
    ...[45, 82, 104, 131].map((articleNum, i) => ({
      id: `erq_0000000000000000000000000000001${i}`,
      kind: "claim_primary_evidence",
      typeLabel: "Claim primary evidence",
      title: `Numeric reference check: Article ${articleNum}`,
      reason: `Automated extractor flagged Article ${articleNum} as a numeric figure.`,
      action: "Submit primary document if applicable.",
      limitationCodes: [],
      gap: "open",
      gapDetail: "Awaiting primary source",
      candidateState: "none",
      candidates: [],
      sources: [
        {
          recordId: "vr-1",
          versionId: "av_can_1",
          label: "CAN 2025 Disciplinary Committee Decision",
          role: "claim_passage",
          quote: `Pursuant to Article ${articleNum} of the CAF Disciplinary Code.`,
          span: { start: 0, end: 52 },
        },
      ],
    })),
  ];

  return {
    format: 1,
    seedUrl: `${baseUrl}/page-1`,
    connector: "public",
    runStatus: "complete",
    stopReason: "frontier_exhausted",
    startedAt: "2026-12-02T10:00:00Z",
    finishedAt: "2026-12-02T10:00:05Z",
    analysisSeconds: 0.4,
    acquisitions: [
      {
        requestedUrl: "https://external-press.example.org/blocked",
        finalUrl: null,
        fetchStatus: "blocked_by_robots",
        discoveryParentUrl: `${baseUrl}/page-1`,
        publisher: "external-press.example.org",
        errorCode: null,
      },
    ],
    publishers: ["cafonline.example.org"],
    budget: null,
    sourceOverlap: [],
    reviewSpans: [],
    artifactsById,
    artifactTexts: new Map(),
    versionRecordId: "vr-1",
    investigation: {
      version: {
        version_record_id: "vr-1",
        machine_version_id: "mv-1",
        investigation_id: "demo-can2025",
        run_id: "run-1",
        created_at: "2026-12-02T10:00:05Z",
        run_status: "complete",
        stop_reason: "frontier_exhausted",
        artifacts: [],
        chronology: [],
        relationships: [
          {
            source_version_id: "av_can_1",
            target_version_id: "av_can_2",
            relationship_type: "explicit_hyperlink",
            basis: "observed",
            supporting_spans: [],
            method: { name: "html-links", version: "1" },
            limitations: [],
          },
          {
            source_version_id: "av_can_1",
            target_version_id: "av_can_3",
            relationship_type: "shared_text",
            basis: "observed",
            supporting_spans: [],
            method: { name: "exact-passage", version: "1" },
            limitations: [],
          },
          {
            source_version_id: "av_can_1",
            target_version_id: "av_can_4",
            relationship_type: "topical_similarity",
            basis: "machine_inferred",
            score: 0.72,
            score_semantics: "ordinal_rank_only",
            supporting_spans: [],
            method: { name: "seed-anchored-bm25", version: "1" },
            limitations: [],
          },
        ],
        methods: [],
        coverage_limitations: [],
        analysis_limitations: [],
        suppressed_by_correction: [],
      },
      dropped: {
        artifacts: 0,
        relationships: 0,
        chronology: 0,
        coverageLimitations: 0,
        analysisLimitations: 0,
      },
    },
    evidenceRequests: {
      kind: "available",
      recordId: "vr-1",
      machineVersionId: "mv-1",
      appliedRevision: null,
      requests: items,
      incomplete: [],
      comparison: null,
    },
    claimComparisons: null,
    comparisonProfile: null,
  };
}

test("buildInvestigationOverviewStats surfaces single-publisher concentration and separates observed vs suggested edges", () => {
  const bundle = makeCan2025Bundle();
  const stats = buildInvestigationOverviewStats(bundle);
  assert.equal(stats.storedPages, 5);
  assert.equal(stats.publisherCount, 1);
  assert.equal(stats.singlePublisherConcentration, true);
  assert.equal(stats.observedHyperlinkCount, 1);
  assert.equal(stats.observedSharedTextCount, 1);
  assert.equal(stats.observedConnectionCount, 2);
  assert.equal(stats.modelSuggestionCount, 1);
  assert.equal(stats.openRequestCount, 5);
  assert.equal(stats.failedAcquisitionCount, 1);
});

test("groupAndPrioritizeEvidenceRequests flags legal-article references as a record cue without penalizing relevance", () => {
  const bundle = makeCan2025Bundle();
  const grouped = groupAndPrioritizeEvidenceRequests(bundle.evidenceRequests, 2);
  assert.equal(grouped.available, true);
  assert.equal(grouped.totalOpen, 5);
  assert.equal(grouped.totalLegalRefFlagged, 4);
  assert.equal(grouped.groups.length, 1);
  const [group] = grouped.groups;
  assert.equal(group.featured.length, 2);
  assert.equal(group.additional.length, 3);
  assert.equal(group.featured[0].request.id, "erq_00000000000000000000000000000001");
  assert.equal(isLikelyLegalReferenceFigure(group.featured[0].request), false);
  assert.equal(isLikelyLegalReferenceFigure(group.additional[0].request), true);
  assert.equal(group.featured[0].priorityScore, group.additional[0].priorityScore);
});

test("buildEvidenceGraphModel distinguishes observed hyperlinks, shared wording, model suggestions, and open gaps", () => {
  const bundle = makeCan2025Bundle();
  const grouped = groupAndPrioritizeEvidenceRequests(bundle.evidenceRequests, 2);
  const graph = buildEvidenceGraphModel(bundle, grouped);
  assert.equal(graph.singlePublisherConcentration, true);
  assert.equal(graph.countsByEdgeKind.observed_hyperlink, 2); // 1 stored link + 1 unreachable link
  assert.equal(graph.countsByEdgeKind.observed_shared_text, 1);
  assert.equal(graph.countsByEdgeKind.model_suggestion, 1);
  assert.equal(graph.countsByEdgeKind.evidence_gap, 2);
  assert.ok(graph.nodes.some((n) => n.kind === "seed"));
  assert.ok(graph.nodes.some((n) => n.kind === "unreachable"));
  assert.ok(graph.nodes.some((n) => n.kind === "gap"));
});
