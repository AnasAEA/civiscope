import assert from "node:assert/strict";
import { test } from "node:test";

import { parseEvidenceRequests } from "./evidence-requests.ts";
import type { MachineInvestigationVersion } from "./receipt-types.ts";

const RECORD_ID = "3d088655-1f4d-432d-9e91-fde718a14ed2";
const MACHINE_VERSION_ID = "mv_11111111111111111111111111111111";

function makeVersion(
  overrides: Partial<MachineInvestigationVersion> = {}
): MachineInvestigationVersion {
  return {
    machine_version_id: MACHINE_VERSION_ID,
    investigation_id: "53aaf1a2-6b27-4d8c-bcae-da41ae65e3df",
    run_id: "b0f70b82-c457-4436-b0f7-a4beca8676d9",
    created_at: "2026-11-24T08:00:00Z",
    run_status: "complete",
    stop_reason: "frontier_exhausted",
    artifacts: [
      {
        artifact_id: "art_seed",
        version_id: "av_seed",
        source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
        text_digest: "sha256:aaa",
      },
      {
        artifact_id: "art_archive",
        version_id: "av_archive",
        source_url: "http://archives.eco-lanceur.example/date_contradictoire.html",
        text_digest: "sha256:bbb",
      },
      {
        artifact_id: "art_english",
        version_id: "av_english",
        source_url: "http://global-eco.example/english_paraphrase.html",
        text_digest: "sha256:ccc",
      },
    ],
    relationships: [],
    chronology: [
      {
        version_id: "av_seed",
        source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
        title: "URGENT : Scandale de la « Boue Bleue »",
        declared_published_at: null,
        collected_at: "2026-11-24T08:00:00Z",
      },
      {
        version_id: "av_archive",
        source_url: "http://archives.eco-lanceur.example/date_contradictoire.html",
        title: "Archive : L'affaire de la boue bleue",
        declared_published_at: null,
        collected_at: "2026-11-24T08:00:00Z",
      },
      {
        version_id: "av_english",
        source_url: "http://global-eco.example/english_paraphrase.html",
        title: "Ecological Disaster: Toxic Blue Mud",
        declared_published_at: null,
        collected_at: "2026-11-24T08:05:00Z",
      },
    ],
    methods: [],
    coverage_limitations: [
      { code: "missing_dates", detail: "4 stored pages do not declare an exact date." },
      { code: "out_of_policy_links", detail: "1 outgoing link was outside the source policy." },
    ],
    analysis_limitations: [],
    suppressed_by_correction: [],
    hasChanges: false,
    ...overrides,
  };
}

function makeAvailableBody(overrides: Record<string, unknown> = {}) {
  return {
    contract: "evidence-request-1",
    generated_by: "machine",
    rules: { name: "civiscope-evidence-rules", version: "2" },
    investigation_id: "53aaf1a2-6b27-4d8c-bcae-da41ae65e3df",
    machine_version_id: MACHINE_VERSION_ID,
    version_record_id: RECORD_ID,
    applied_revision: 3,
    state: "available",
    unavailable_reason: null,
    incomplete: [],
    requests: [
      {
        request_id: "erq_11111111111111111111111111111111",
        kind: "conflicting_publication_date",
        type_label: "Conflicting publication date",
        title: "Check when this passage was published",
        reason: "The same passage appears in 2 stored pages.",
        action: "Submit a dated source or an archived capture that shows when this passage appeared.",
        target: null,
        references: [
          {
            role: "dated_page",
            artifact_version_id: "av_seed",
            label: "Reported page",
            span: { start: 10, end: 40 },
            declared_published_at: null,
            connections: [],
          },
          {
            role: "dated_page",
            artifact_version_id: "av_archive",
            label: "archives.eco-lanceur.example",
            span: { start: 5, end: 35 },
            declared_published_at: null,
            connections: [],
          },
        ],
        attempts: [],
        limitation_codes: ["missing_dates"],
        gap: {
          state: "open",
          rule: "needs_review",
          detail: "No automatic rule decides which date is right.",
        },
        candidate: {
          state: "received",
          items: [
            {
              basis: "addressed",
              collection: "stored",
              artifact_version_id: "av_english",
              label: "global-eco.example",
            },
            {
              basis: "addressed",
              collection: "not_collected",
              artifact_version_id: null,
              label: null,
            },
          ],
        },
      },
    ],
    ...overrides,
  };
}

function makeComparison(comparable: boolean) {
  return {
    contract: "evidence-request-1",
    investigation_id: makeVersion().investigation_id,
    current_machine_version_id: MACHINE_VERSION_ID,
    comparable,
    transitions: [],
  };
}

test("1. parseEvidenceRequests maps available requests, chronology titles, spans, limitations, and candidates", () => {
  const version = makeVersion();
  const parsed = parseEvidenceRequests(makeAvailableBody(), {
    recordId: RECORD_ID,
    version,
  });

  assert.notEqual(parsed, null);
  assert.equal(parsed?.kind, "available");
  if (parsed?.kind === "available") {
    assert.equal(parsed.recordId, RECORD_ID);
    assert.equal(parsed.machineVersionId, MACHINE_VERSION_ID);
    assert.equal(parsed.appliedRevision, 3);
    assert.equal(parsed.requests.length, 1);
    const req = parsed.requests[0]!;
    assert.equal(req.id, "erq_11111111111111111111111111111111");
    assert.equal(req.kind, "conflicting_publication_date");
    assert.equal(req.gap, "open");
    assert.deepEqual(req.limitations, ["4 stored pages do not declare an exact date."]);
    assert.deepEqual(req.sources, [
      {
        label: "URGENT : Scandale de la « Boue Bleue » (Reported page)",
        recordId: RECORD_ID,
        versionId: "av_seed",
        span: { start: 10, end: 40 },
        role: "dated_page",
      },
      {
        label: "Archive : L'affaire de la boue bleue (archives.eco-lanceur.example)",
        recordId: RECORD_ID,
        versionId: "av_archive",
        span: { start: 5, end: 35 },
        role: "dated_page",
      },
    ]);
    assert.deepEqual(req.candidate, {
      sources: [
        {
          label: "Ecological Disaster: Toxic Blue Mud (global-eco.example)",
          recordId: RECORD_ID,
          versionId: "av_english",
        },
      ],
      notCollectedCount: 1,
    });
  }
});

test("2. parseEvidenceRequests handles unavailable state and preserves appliedRevision", () => {
  const version = makeVersion();
  const parsed = parseEvidenceRequests(
    {
      contract: "evidence-request-1",
      generated_by: "machine",
      state: "unavailable",
      unavailable_reason: "provenance_missing",
      applied_revision: 1,
      requests: [],
    },
    { recordId: RECORD_ID, version }
  );

  assert.deepEqual(parsed, {
    kind: "unavailable",
    reason: "provenance_missing",
    appliedRevision: 1,
  });
});

test("retains the listed requests when truncation prevents a complete comparison", () => {
  const changed = {
    request_id: "erq_11111111111111111111111111111111",
    kind: "conflicting_publication_date",
    change: "evidence_changed",
    detail: "The supporting evidence changed. The gap state did not.",
  };
  const parsed = parseEvidenceRequests(makeAvailableBody({
    incomplete: ["requests_truncated"],
    comparison: { ...makeComparison(false), transitions: [changed] },
  }), { recordId: RECORD_ID, version: makeVersion() });

  assert.equal(parsed?.kind, "available");
  assert.deepEqual(parsed.incomplete, ["requests_truncated"]);
  assert.deepEqual(parsed.comparison, {
    comparable: false,
    transitions: [{ id: changed.request_id, kind: changed.kind, change: changed.change, detail: changed.detail }],
  });
  assert.equal(parsed.requests[0]?.gap, "open");
});

test("requires a comparable result bound to the current version", () => {
  const comparison = makeComparison(true);
  const expected = { recordId: RECORD_ID, version: makeVersion() };
  for (const [result, comparable] of [
    [comparison, true],
    [makeComparison(false), false],
    [null, undefined],
    [{ ...comparison, current_machine_version_id: "mv_other" }, undefined],
    [{ ...comparison, transitions: [{ change: "withdrawn" }] }, undefined],
  ] as const) {
    const parsed = parseEvidenceRequests(makeAvailableBody({ comparison: result }), expected);
    assert.equal(parsed?.kind, "available");
    assert.equal(parsed.comparison?.comparable, comparable);
  }
});

test("3. parseEvidenceRequests rejects mismatched version_record_id, machine_version_id, or foreign artifact references", () => {
  const version = makeVersion();

  assert.equal(
    parseEvidenceRequests(
      makeAvailableBody({ version_record_id: "00000000-0000-0000-0000-000000000001" }),
      { recordId: RECORD_ID, version }
    ),
    null
  );

  assert.equal(
    parseEvidenceRequests(
      makeAvailableBody({ machine_version_id: "mv_other" }),
      { recordId: RECORD_ID, version }
    ),
    null
  );

  const foreignRefBody = makeAvailableBody();
  (foreignRefBody.requests[0]!.references[0] as Record<string, unknown>).artifact_version_id =
    "av_foreign";
  assert.equal(
    parseEvidenceRequests(foreignRefBody, { recordId: RECORD_ID, version }),
    null
  );

  const badLimitationBody = makeAvailableBody();
  badLimitationBody.requests[0]!.limitation_codes = ["unknown_code"];
  assert.equal(
    parseEvidenceRequests(badLimitationBody, { recordId: RECORD_ID, version }),
    null
  );
});

test("4. parseEvidenceRequests parses v3 claim_primary_evidence references, code-point quotes, and transitions", () => {
  const version = makeVersion();
  const claimQuote = "Depuis 48 heures 🌊, l'usine relâche 5 000 litres.";
  const claimCodePoints = Array.from(claimQuote).length;
  const body = makeAvailableBody({
    rules: { name: "civiscope-evidence-rules", version: "3" },
    requests: [
      {
        request_id: "erq_7573e69a60ee45851f27b7ea2d870d95",
        kind: "claim_primary_evidence",
        type_label: "Primary evidence for a claim",
        title: "Find the source of this figure",
        reason: "The reported page states a quantitative claim.",
        action: "Submit the original report, dataset or measurement record that gives the figure and its scope.",
        target: null,
        references: [
          {
            role: "claim_passage",
            artifact_version_id: "av_seed",
            label: "Reported page",
            span: { start: 10, end: 10 + claimCodePoints },
            quote: claimQuote,
            declared_published_at: null,
            connections: [],
          },
          {
            role: "related_passage",
            artifact_version_id: "av_english",
            label: "global-eco.example",
            span: { start: 20, end: 90 },
            declared_published_at: null,
            connections: ["direct_hyperlink"],
          },
          {
            role: "repeated_claim",
            artifact_version_id: "av_archive",
            label: "archives.eco-lanceur.example",
            span: { start: 5, end: 5 + claimCodePoints },
            declared_published_at: null,
            connections: ["shared_passage"],
          },
        ],
        attempts: [],
        limitation_codes: [],
        gap: {
          state: "open",
          rule: "needs_review",
          detail: "Someone needs to check whether a primary record addresses the claim.",
        },
        candidate: {
          state: "received",
          items: [
            {
              basis: "addressed",
              collection: "stored",
              artifact_version_id: "av_english",
              label: "global-eco.example",
            },
          ],
        },
      },
    ],
    comparison: {
      contract: "evidence-request-1",
      investigation_id: version.investigation_id,
      previous_machine_version_id: "mv_00000000000000000000000000000000",
      current_machine_version_id: version.machine_version_id,
      comparable: true,
      transitions: [
        {
          request_id: "erq_7573e69a60ee45851f27b7ea2d870d95",
          kind: "claim_primary_evidence",
          change: "candidate_received",
          previous_gap: "open",
          current_gap: "open",
          detail: "An addressed candidate arrived; the claim gap remains open for review.",
        },
      ],
    },
  });

  const parsed = parseEvidenceRequests(body, { recordId: RECORD_ID, version });
  assert.equal(parsed?.kind, "available");
  assert.equal(parsed.rulesVersion, "3");
  assert.equal(parsed.requests.length, 1);
  const req = parsed.requests[0]!;
  assert.equal(req.kind, "claim_primary_evidence");
  assert.equal(req.gap, "open");
  assert.equal(req.candidate?.sources.length, 1);
  assert.equal(req.sources[0]?.role, "claim_passage");
  assert.equal(req.sources[0]?.quote, claimQuote);
  assert.deepEqual(req.sources[0]?.span, { start: 10, end: 10 + claimCodePoints });
  assert.equal(req.sources[1]?.role, "related_passage");
  assert.deepEqual(req.sources[1]?.connections, ["direct_hyperlink"]);
  assert.equal(req.sources[2]?.role, "repeated_claim");
  assert.equal(parsed.comparison?.comparable, true);
  assert.equal(parsed.comparison?.transitions[0]?.kind, "claim_primary_evidence");
  assert.equal(parsed.comparison?.transitions[0]?.change, "candidate_received");
});

test("5. parseEvidenceRequests rejects invalid claim_passage quote length or quote on non-claim roles", () => {
  const version = makeVersion();
  const claimQuote = "Depuis 48 heures 🌊, l'usine relâche 5 000 litres.";
  const utf16Length = claimQuote.length; // longer than code-point length because of surrogate pair

  const wrongLenBody = makeAvailableBody({
    rules: { name: "civiscope-evidence-rules", version: "3" },
    requests: [
      {
        ...makeAvailableBody().requests[0]!,
        kind: "claim_primary_evidence",
        references: [
          {
            role: "claim_passage",
            artifact_version_id: "av_seed",
            label: "Reported page",
            span: { start: 0, end: utf16Length },
            quote: claimQuote,
          },
        ],
      },
    ],
  });
  assert.equal(parseEvidenceRequests(wrongLenBody, { recordId: RECORD_ID, version }), null);

  const quoteOnRelatedBody = makeAvailableBody({
    rules: { name: "civiscope-evidence-rules", version: "3" },
    requests: [
      {
        ...makeAvailableBody().requests[0]!,
        kind: "claim_primary_evidence",
        references: [
          {
            role: "related_passage",
            artifact_version_id: "av_english",
            label: "global-eco.example",
            span: { start: 0, end: 5 },
            quote: "hello",
          },
        ],
      },
    ],
  });
  assert.equal(parseEvidenceRequests(quoteOnRelatedBody, { recordId: RECORD_ID, version }), null);
});

test("6. parseEvidenceRequests supports v4 multi-sentence scope-qualifier claims", () => {
  const version = makeVersion();
  const multiSentenceQuote =
    "All six datasets place 2024 as the warmest year on record. But not all show the temperature anomaly above 1.5 °C.";
  const len = Array.from(multiSentenceQuote).length;
  const body = makeAvailableBody({
    rules: { name: "civiscope-evidence-rules", version: "4" },
    requests: [
      {
        request_id: "erq_7573e69a60ee45851f27b7ea2d870d95",
        kind: "claim_primary_evidence",
        type_label: "Primary evidence for a claim",
        title: "Find the source of this figure",
        reason: "The reported page states a quantitative claim.",
        action: "Submit the original dataset or measurement record.",
        target: null,
        references: [
          {
            role: "claim_passage",
            artifact_version_id: "av_seed",
            label: "Reported page",
            span: { start: 100, end: 100 + len },
            quote: multiSentenceQuote,
            declared_published_at: null,
            connections: [],
          },
          {
            role: "related_passage",
            artifact_version_id: "av_english",
            label: "climate.copernicus.eu",
            span: { start: 10, end: 80 },
            declared_published_at: null,
            connections: ["direct_hyperlink"],
          },
        ],
        attempts: [],
        limitation_codes: [],
        gap: {
          state: "open",
          rule: "needs_review",
          detail: "Someone needs to check whether a primary record addresses the claim.",
        },
        candidate: {
          state: "received",
          items: [
            {
              basis: "addressed",
              collection: "stored",
              artifact_version_id: "av_english",
              label: "climate.copernicus.eu",
            },
          ],
        },
      },
    ],
  });
  const parsed = parseEvidenceRequests(body, { recordId: RECORD_ID, version });
  assert.equal(parsed?.kind, "available");
  assert.equal(parsed.rulesVersion, "4");
  assert.equal(parsed.requests[0]?.sources[0]?.quote, multiSentenceQuote);
});
