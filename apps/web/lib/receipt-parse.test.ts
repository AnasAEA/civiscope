import assert from "node:assert/strict";
import { test } from "node:test";

import { parseArtifact, parseReceipt } from "./receipt-parse.ts";
import type { InvestigationState } from "./receipt-types.ts";

function makeValidInvestigation(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    generated_by: "machine",
    machine_version_id: "mv_11111111111111111111111111111111",
    investigation_id: "53aaf1a2-6b27-4d8c-bcae-da41ae65e3df",
    run_id: "b0f70b82-c457-4436-b0f7-a4beca8676d9",
    created_at: "2026-11-16T09:57:52.023051Z",
    run_status: "complete",
    stop_reason: "frontier_exhausted",
    artifacts: [
      {
        artifact_id: "art_seed",
        version_id: "av_seed",
        source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
        text_digest: "sha256:7e37086a7f03adea8241e7871bebe013f67678c7abe78188aeb85b8db9988cf2",
      },
      {
        artifact_id: "art_other",
        version_id: "av_other",
        source_url: "http://archives.eco-lanceur.example/date_contradictoire.html",
        text_digest: "sha256:3eb2b2c52087e1546861d8fedb24a204968f32d316ce2d6dac46f630a378f4aa",
      },
    ],
    relationships: [
      {
        basis: "observed",
        source_version_id: "av_seed",
        target_version_id: "av_other",
        relationship_type: "explicit_hyperlink",
        supporting_spans: [
          {
            artifact_version_id: "av_seed",
            start: 10,
            end: 17,
            quote: "Archive",
          },
        ],
        method: { name: "civiscope-link-extractor", version: "1" },
        limitations: [],
      },
    ],
    chronology: [
      {
        version_id: "av_seed",
        source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
        title: "Seed title",
        declared_published_at: null,
        collected_at: "2026-11-16T09:57:51.900000Z",
      },
    ],
    methods: [{ name: "civiscope-link-extractor", version: "1" }],
    coverage_limitations: [{ code: "bounded_scope", detail: "Bounded to fixture policy." }],
    analysis_limitations: ["Suggested relationships indicate material worth reading together."],
    suppressed_by_correction: [],
    changes: null,
    ...overrides,
  };
}

function expectOkInvestigation(state: InvestigationState) {
  assert.equal(state.kind, "ok");
  return state;
}

test("1. envelope validation and top-level investigation states (absent, unreadable, ok)", () => {
  assert.equal(parseReceipt(null), null);
  assert.equal(parseReceipt({ receipt_id: "", status: "queued" }), null);
  assert.equal(parseReceipt({ receipt_id: "r1", status: "unknown_status" }), null);
  assert.equal(parseReceipt({ receipt_id: "r1", status: "failed", failure_reason: 42 }), null);

  const absent = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "queued",
    failure_reason: null,
    investigation: null,
  });
  assert.notEqual(absent, null);
  assert.equal(absent?.investigation.kind, "absent");

  const unreadableMissingId = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    investigation: makeValidInvestigation({ machine_version_id: "" }),
  });
  assert.equal(unreadableMissingId?.investigation.kind, "unreadable");

  const unreadableWrongGenerator = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    investigation: makeValidInvestigation({ generated_by: "human" }),
  });
  assert.equal(unreadableWrongGenerator?.investigation.kind, "unreadable");
});

test("2. unknown relationship basis is dropped and counted, never rendered as observed", () => {
  const receipt = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    investigation: makeValidInvestigation({
      relationships: [
        {
          basis: "speculative_guess",
          source_version_id: "av_seed",
          target_version_id: "av_other",
          relationship_type: "explicit_hyperlink",
          supporting_spans: [
            { artifact_version_id: "av_seed", start: 0, end: 5, quote: "Hello" },
          ],
          method: { name: "m", version: "1" },
          limitations: ["limit"],
        },
      ],
    }),
  });
  assert.notEqual(receipt, null);
  const ok = expectOkInvestigation(receipt!.investigation);
  assert.equal(ok.version.relationships.length, 0);
  assert.equal(ok.dropped.relationships, 1);
});

test("3. bad span (endpoint, offsets, code-point length) or non-finite score drops the relationship", () => {
  const baseRel = {
    basis: "machine_inferred",
    source_version_id: "av_seed",
    target_version_id: "av_other",
    relationship_type: "topical_similarity",
    method: { name: "bm25s-lucene", version: "1" },
    limitations: ["Lexical overlap only."],
    score: 4.5,
    score_semantics: "lexical_bm25",
  };

  const receipt = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    investigation: makeValidInvestigation({
      relationships: [
        {
          ...baseRel,
          supporting_spans: [
            { artifact_version_id: "av_seed", start: 10, end: 13, quote: "A🌊B" },
          ],
        },
        {
          ...baseRel,
          supporting_spans: [
            { artifact_version_id: "av_stranger", start: 0, end: 4, quote: "Test" },
          ],
        },
        {
          ...baseRel,
          supporting_spans: [
            { artifact_version_id: "av_seed", start: 0, end: 5, quote: "Test" },
          ],
        },
        {
          ...baseRel,
          score: "11.37",
          supporting_spans: [
            { artifact_version_id: "av_seed", start: 0, end: 4, quote: "Test" },
          ],
        },
        {
          ...baseRel,
          limitations: [],
          supporting_spans: [
            { artifact_version_id: "av_seed", start: 0, end: 4, quote: "Test" },
          ],
        },
      ],
    }),
  });

  const ok = expectOkInvestigation(receipt!.investigation);
  assert.equal(ok.version.relationships.length, 1);
  assert.equal(ok.version.relationships[0]?.supporting_spans[0]?.quote, "A🌊B");
  assert.equal(ok.dropped.relationships, 4);
});

test("4. unknown relationship_type, discovery_method, code, score_semantics and stop_reason are tolerated", () => {
  const receipt = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    machine_version: {
      fixture: true,
      pages: [
        {
          version_id: "av_seed",
          requested_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
          source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
          discovered_from_url: null,
          discovery_method: "future_sitemap_adapter",
          depth: 0,
          fetched_at: "2026-11-16T09:57:51.900000Z",
        },
      ],
    },
    investigation: makeValidInvestigation({
      stop_reason: "future_stop_reason",
      coverage_limitations: [{ code: "future_coverage_code", detail: "Future coverage note." }],
      relationships: [
        {
          basis: "machine_inferred",
          source_version_id: "av_seed",
          target_version_id: "av_other",
          relationship_type: "future_semantic_relation",
          supporting_spans: [
            { artifact_version_id: "av_seed", start: 0, end: 4, quote: "Note" },
          ],
          method: { name: "future-ranker", version: "2" },
          limitations: ["Future method limit."],
          score: 0.82,
          score_semantics: "future_score_metric",
        },
      ],
    }),
  });

  const ok = expectOkInvestigation(receipt!.investigation);
  assert.equal(ok.version.stop_reason, "future_stop_reason");
  assert.equal(ok.version.coverage_limitations[0]?.code, "future_coverage_code");
  assert.equal(ok.version.relationships[0]?.relationship_type, "future_semantic_relation");
  assert.equal(
    receipt?.machineVersion?.pages[0]?.discovery_method,
    "future_sitemap_adapter"
  );
  assert.equal(ok.dropped.relationships, 0);
});

test("5. malformed declared date drops its chronology entry; drops are counted per kind", () => {
  const receipt = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    machine_version: {
      fixture: true,
      pages: [{ bad_page: true }],
    },
    investigation: makeValidInvestigation({
      artifacts: [{ bad_artifact: true }],
      relationships: [{ bad_relationship: true }],
      chronology: [
        {
          version_id: "av_seed",
          source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
          title: "Seed",
          declared_published_at: { raw: "2026-12-02", parsed: null },
          collected_at: "2026-11-16T09:57:51.900000Z",
        },
      ],
      coverage_limitations: [{ code: "bounded_scope" }],
      analysis_limitations: [123],
      methods: [{ name: "only-name" }],
      suppressed_by_correction: [null],
      changes: { previous_version_id: "mv_000" },
    }),
  });

  const ok = expectOkInvestigation(receipt!.investigation);
  assert.equal(ok.version.chronology.length, 0);
  assert.equal(ok.version.hasChanges, true);
  assert.deepEqual(ok.dropped, {
    artifacts: 1,
    relationships: 1,
    chronology: 1,
    coverageLimitations: 1,
    analysisLimitations: 1,
    pages: 1,
    other: 2,
  });
});

test("6. missing fixture defaults to true and parseArtifact classifies declared dates safely", () => {
  const receipt = parseReceipt({
    receipt_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    status: "succeeded",
    failure_reason: null,
    machine_version: { pages: [] },
    investigation: null,
  });
  assert.equal(receipt?.machineVersion?.fixture, true);

  assert.equal(parseArtifact({ version_id: "av_1", source_url: "http://a.example", text: "" }), null);

  const noneArtifact = parseArtifact({
    version_id: "av_1",
    source_url: "http://a.example/page",
    text: "Bonjour",
    passages: [{ passage_id: "p0000", start: 0, end: 7 }, { bad: true }],
    declared_published_at: null,
  });
  assert.equal(noneArtifact?.declared.kind, "none");
  assert.equal(noneArtifact?.passages.length, 1);

  const unreadableDateArtifact = parseArtifact({
    version_id: "av_1",
    source_url: "http://a.example/page",
    text: "Bonjour",
    declared_published_at: { raw: "" },
  });
  assert.equal(unreadableDateArtifact?.declared.kind, "unreadable");

  const declaredArtifact = parseArtifact({
    version_id: "av_1",
    source_url: "http://a.example/page",
    text: "Bonjour",
    declared_published_at: {
      raw: "2024-12-02T08:00:00Z",
      parsed: "2024-12-02T08:00:00Z",
      source_field: "feed:pubdate",
    },
  });
  assert.equal(declaredArtifact?.declared.kind, "declared");
});
