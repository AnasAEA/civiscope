import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildEvidenceGraphModel,
  buildInvestigationOverviewStats,
  evidenceRequestGuidance,
  groupAndPrioritizeEvidenceRequests,
  isLikelyLegalReferenceFigure,
  LEGAL_REFERENCE_TITLE,
  mentionsNumberedLegalProvision,
  placeClaimComparisons,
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

// The two published CAN V1 passages K checked in the #180 review, word for word.
const CAN_FR_PLURAL_1 =
  "La FRMF a estimé qu’en quittant le terrain momentanément, l’équipe du Sénégal avait violé les articles 82 et 84 des Règlements de la CAN, ce qui aurait dû conduire l’arbitre à arrêter le match de manière anticipée.";
const CAN_FR_PLURAL_2 =
  "Les articles 82 et 84 des Règlements de la CAN étant uniquement destinés à déterminer l’issue d’un match lorsque le comportement d’une équipe conduit l’arbitre à constater l’arrêt définitif de la partie, ils ne sont pas applicables dans cette affaire.";

test("legal matcher accepts French plural and singular article references", () => {
  assert.equal(mentionsNumberedLegalProvision(CAN_FR_PLURAL_1), true);
  assert.equal(mentionsNumberedLegalProvision(CAN_FR_PLURAL_2), true);
  assert.equal(mentionsNumberedLegalProvision("l’article 82 du règlement"), true);
  assert.equal(mentionsNumberedLegalProvision("les articles 82, 83 et 84"), true);
  assert.equal(mentionsNumberedLegalProvision("selon la loi n° 2020-1234"), true);
  assert.equal(mentionsNumberedLegalProvision("décret n°2021-55"), true);
});

test("legal matcher accepts English article, section and paragraph references", () => {
  assert.equal(mentionsNumberedLegalProvision("Articles 82 and 84 of the CAN Regulations"), true);
  assert.equal(mentionsNumberedLegalProvision("Article 45 of the CAF Disciplinary Code"), true);
  assert.equal(mentionsNumberedLegalProvision("under art. 5 of the code"), true);
  assert.equal(mentionsNumberedLegalProvision("Sections 4 and 5 of the Act"), true);
  assert.equal(mentionsNumberedLegalProvision("as required by § 12"), true);
});

test("legal matcher leaves plain figures and the word article alone", () => {
  assert.equal(mentionsNumberedLegalProvision("The article was shared 84,000 times after the final."), false);
  assert.equal(mentionsNumberedLegalProvision("82 articles were published that week."), false);
  assert.equal(mentionsNumberedLegalProvision("In this article, 84% of respondents agreed."), false);
  assert.equal(mentionsNumberedLegalProvision("A particle 5 times smaller"), false);
  assert.equal(mentionsNumberedLegalProvision("artillery 12 batteries"), false);
  assert.equal(mentionsNumberedLegalProvision("Consumer prices rose 3.1 percent in October."), false);
});

function figureRequest(id: string, quote: string) {
  return {
    id,
    kind: "claim_primary_evidence",
    typeLabel: "Primary evidence for a claim",
    title: "Find the source of this figure",
    reason: "The search of stored passages found no distinct related passage for this claim.",
    action: "Submit the original report, dataset or measurement record that gives the figure and its scope.",
    limitationCodes: ["budget_exhausted"],
    gap: "open" as const,
    gapDetail: "Someone needs to check whether a primary record addresses the claim.",
    candidateState: "none" as const,
    candidates: [],
    sources: [
      {
        recordId: "vr-1",
        versionId: "av_ded1ad89bcdccfd97dd4268a88c2b48a",
        label: "Reported page",
        role: "claim_passage",
        quote,
        span: { start: 0, end: Array.from(quote).length },
      },
    ],
  };
}

test("both CAN plural passages ask for legal records and keep their published IDs and wording", () => {
  const requests = [
    figureRequest("erq_49280afb077209c5d6f1496b2200a8ba", CAN_FR_PLURAL_1),
    figureRequest("erq_851baf991ed4858d4091219961f359ac", CAN_FR_PLURAL_2),
    figureRequest("erq_00000000000000000000000000000021", "Consumer prices rose 3.1 percent in October."),
  ];
  const grouped = groupAndPrioritizeEvidenceRequests(
    { kind: "available", requests } as unknown as Parameters<typeof groupAndPrioritizeEvidenceRequests>[0],
    5
  );
  const byId = new Map(grouped.groups.flatMap((g) => g.all).map((item) => [item.request.id, item]));
  assert.deepEqual([...byId.keys()].sort(), requests.map((r) => r.id).sort());
  assert.equal(grouped.totalLegalRefFlagged, 2);
  for (const id of ["erq_49280afb077209c5d6f1496b2200a8ba", "erq_851baf991ed4858d4091219961f359ac"]) {
    const item = byId.get(id)!;
    const guidance = evidenceRequestGuidance(item);
    assert.equal(guidance.title, LEGAL_REFERENCE_TITLE);
    assert.match(guidance.whatHelps ?? "", /published text of the cited articles/);
    assert.doesNotMatch(guidance.whatHelps ?? "", /dataset|measurement/i);
    assert.equal(guidance.published?.action, "Submit the original report, dataset or measurement record that gives the figure and its scope.");
    // The request itself is untouched.
    assert.equal(item.request.title, "Find the source of this figure");
    assert.equal(item.request.sources[0].span?.end, Array.from(item.request.sources[0].quote ?? "").length);
  }
  const control = evidenceRequestGuidance(byId.get("erq_00000000000000000000000000000021")!);
  assert.equal(control.title, "Find the source of this figure");
  assert.match(control.whatHelps ?? "", /dataset or measurement record/);
  assert.equal(control.published, null);
});

test("graph labels stay whole so accessible names contain the visible text", () => {
  const bundle = makeCan2025Bundle();
  const grouped = groupAndPrioritizeEvidenceRequests(bundle.evidenceRequests, 2);
  const graph = buildEvidenceGraphModel(bundle, grouped);
  for (const node of graph.nodes) {
    assert.equal(node.label.includes("…"), false, node.label);
  }
});

// K's #180 F4: CPI V2 published 10 rows and the reader reached 3. Rows without a request, or
// with a request that is not in this version's list, must still have a place.
test("placeClaimComparisons keeps every row reachable", () => {
  const bundle = makeCan2025Bundle();
  const grouped = groupAndPrioritizeEvidenceRequests(bundle.evidenceRequests, 2);
  const row = (claimId: string, requestId: string | null) => ({
    claimId,
    claimText: claimId,
    requestId,
    claimSpan: null,
    status: "supports" as const,
    reason: "",
    evidence: [],
  });
  const sidecar = {
    contract: "claim-comparison-1" as const,
    versionRecordId: "118073be-fd2b-5a31-98ca-0cab2dbbe967",
    method: { name: "civiscope-semantic-claim-comparison", version: "4-41e331db858b" },
    comparisons: [
      row("clm_bound_1", "erq_00000000000000000000000000000001"),
      row("clm_bound_2", "erq_00000000000000000000000000000001"),
      row("clm_unbound", null),
      row("clm_unknown_request", "erq_ffffffffffffffffffffffffffffffff"),
    ],
  };
  const placement = placeClaimComparisons(sidecar, grouped);
  assert.equal(placement.total, 4);
  assert.deepEqual(
    placement.byRequestId.get("erq_00000000000000000000000000000001")?.map((r) => r.claimId),
    ["clm_bound_1", "clm_bound_2"]
  );
  assert.deepEqual(placement.standalone.map((r) => r.claimId), ["clm_unbound", "clm_unknown_request"]);
  const placed = [...placement.byRequestId.values()].flat().length + placement.standalone.length;
  assert.equal(placed, placement.total);

  const none = placeClaimComparisons(null, grouped);
  assert.equal(none.total, 0);
  assert.equal(none.standalone.length, 0);
});
