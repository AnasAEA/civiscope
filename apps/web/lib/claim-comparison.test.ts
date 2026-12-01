import assert from "node:assert/strict";
import { test } from "node:test";

import {
  indexComparisonsByRequestId,
  parseClaimComparisonSidecar,
} from "./claim-comparison.ts";

const RECORD_ID = "c535f5ce-1088-588b-92cd-da047fc7781a";

test("parseClaimComparisonSidecar parses valid claim-comparison-1 sidecars and indexes request links", () => {
  const quote = "But not all show the temperature anomaly above 1.5 °C.";
  const prefix = "WMO report 🌡️: ";
  const fullText = `${prefix}${quote} More text.`;
  const start = Array.from(prefix).length;
  const end = start + Array.from(quote).length;

  const raw = {
    contract: "claim-comparison-1",
    version_record_id: RECORD_ID,
    method: { name: "civiscope-bounded-claim-comparison", version: "1" },
    comparisons: [
      {
        claim: {
          claim_id: "erq_10343ddd88d807a2c154b3d1d0d52065",
          text: "Every WMO dataset exceeded 1.5°C in 2024.",
          request_id: "erq_10343ddd88d807a2c154b3d1d0d52065",
          span: null,
        },
        status: "contradicts",
        reason: "matching_scope_with_difference",
        evidence: [
          {
            relationship: "contradicts",
            reason: "quantifier_conflict",
            detail: "The claim says 'every' and the source says 'not all'.",
            span: {
              artifact_version_id: "av_wmo",
              start,
              end,
              quote,
            },
            uncertainty: null,
            source_independence: "unknown",
          },
          {
            relationship: "repeated",
            reason: "repeated_passage",
            detail: "This wording repeats the claim or another passage.",
            span: {
              artifact_version_id: "av_wmo_copy",
              start: 0,
              end: Array.from(quote).length,
              quote,
            },
            uncertainty: null,
            source_independence: "shared_wording",
          },
        ],
      },
    ],
  };

  const texts = new Map<string, string | null>([
    ["av_wmo", fullText],
    ["av_wmo_copy", quote],
  ]);
  const parsed = parseClaimComparisonSidecar(raw, {
    expectedVersionRecordId: RECORD_ID,
    artifactTexts: texts,
  });
  assert(parsed);
  assert.equal(parsed.method.name, "civiscope-bounded-claim-comparison");
  assert.equal(parsed.comparisons.length, 1);
  assert.equal(parsed.comparisons[0]?.status, "contradicts");
  assert.equal(parsed.comparisons[0]?.evidence[1]?.sourceIndependence, "shared_wording");
  const byReq = indexComparisonsByRequestId(parsed);
  assert.equal(byReq.get("erq_10343ddd88d807a2c154b3d1d0d52065")?.reason, "matching_scope_with_difference");
});

test("parseClaimComparisonSidecar rejects tampered quotes, missing method, or mismatched version_record_id", () => {
  const raw = {
    contract: "claim-comparison-1",
    version_record_id: RECORD_ID,
    method: { name: "civiscope-bounded-claim-comparison", version: "1" },
    comparisons: [
      {
        claim: { claim_id: "c1", text: "Claim", request_id: null, span: null },
        status: "abstains",
        reason: "insufficient_evidence",
        evidence: [
          {
            relationship: "insufficient",
            reason: "unsupported_claim",
            detail: "Outside rules.",
            span: { artifact_version_id: "av_1", start: 0, end: 5, quote: "Hello" },
            uncertainty: null,
            source_independence: "unknown",
          },
        ],
      },
    ],
  };

  assert.equal(
    parseClaimComparisonSidecar(raw, {
      expectedVersionRecordId: "00000000-0000-0000-0000-000000000001",
    }),
    null
  );
  assert.equal(
    parseClaimComparisonSidecar(raw, {
      artifactTexts: new Map([["av_1", "World"]]),
    }),
    null
  );
  assert.equal(parseClaimComparisonSidecar({ ...raw, method: null }), null);
});
