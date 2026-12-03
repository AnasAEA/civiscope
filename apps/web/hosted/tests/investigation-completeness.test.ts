import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  classifyEvidenceFinding,
  parseClaimComparisonSidecar,
  parseComparisonProfile,
  type ClaimComparisonEntry,
  type ClaimComparisonEvidence,
} from "../../lib/claim-comparison.ts";
import {
  buildInvestigationCompleteness,
  coverageGapLabel,
  type CompletenessInput,
} from "../lib/investigation-completeness.ts";

// Archived analyzer output (#162 semantic V1/V2 and the production deterministic V1), redacted
// for the repository by fixtures/derive-archived-reader-fixture.mjs.
function fixture(name: string): CompletenessInput {
  const raw = JSON.parse(readFileSync(new URL(`./fixtures/${name}.archived-redacted.json`, import.meta.url), "utf8")).bundle;
  return {
    claimComparisons: parseClaimComparisonSidecar(raw.claim_comparisons),
    comparisonProfile: raw.comparison_profile ? parseComparisonProfile(raw.comparison_profile) : null,
    acquisitions: raw.run_result.acquisitions.map((item: { requested_url: string; fetch_status: string }) => ({
      requestedUrl: item.requested_url,
      finalUrl: null,
      fetchStatus: item.fetch_status,
      discoveryMethod: null,
      discoveryParentUrl: null,
      artifactVersionId: null,
      outgoingLinkUrls: [],
      publisher: "",
      errorCode: null,
    })),
    stopReason: raw.run_result.stop_reason,
  };
}

const SEED_PAGE = "av_seed";
const VERSION_RECORD = "11111111-2222-4333-8444-555555555555";

function finding(overrides: Partial<ClaimComparisonEvidence> & { page: string }): ClaimComparisonEvidence {
  const { page, ...rest } = overrides;
  return {
    relationship: "supports",
    reason: "matching_scope_and_assertion",
    detail: "",
    span: { artifact_version_id: page, start: 0, end: 5 },
    uncertainty: null,
    sourceIndependence: "unknown",
    ...rest,
  };
}

function claim(id: string, status: ClaimComparisonEntry["status"], evidence: ClaimComparisonEvidence[]): ClaimComparisonEntry {
  return {
    claimId: id,
    claimText: `Claim ${id}`,
    requestId: `erq_${id}`,
    claimSpan: { artifact_version_id: SEED_PAGE, start: 0, end: 5 },
    status,
    reason: status === "abstains" ? "insufficient_evidence" : "matching_scope_and_assertion",
    evidence,
  };
}

function bundle(comparisons: ClaimComparisonEntry[], extra: Partial<CompletenessInput> = {}): CompletenessInput {
  return {
    claimComparisons: {
      contract: "claim-comparison-1",
      versionRecordId: VERSION_RECORD,
      method: { name: "civiscope-bounded-claim-comparison", version: "2" },
      comparisons,
    },
    comparisonProfile: null,
    acquisitions: [],
    stopReason: "frontier_exhausted",
    ...extra,
  };
}

test("archived semantic V1: ten claims compared, none settled, collection stopped at its page limit", () => {
  const result = buildInvestigationCompleteness(fixture("cpi-162-v1"));
  assert.equal(result.stage, "examined");
  assert.equal(result.comparedClaims, 10);
  assert.equal(result.settledClaims, 0);
  assert.equal(result.profile, "semantic");
  assert.equal(result.coverage.stoppedEarly, true);
  assert.equal(result.coverage.reached + result.coverage.notReached.reduce((n, gap) => n + gap.count, 0), result.coverage.attempted);
});

test("archived semantic V2: the three model-assisted supports settle three of ten claims", () => {
  const result = buildInvestigationCompleteness(fixture("cpi-162-v2"));
  assert.equal(result.stage, "partly_settled");
  assert.equal(result.comparedClaims, 10);
  assert.equal(result.settledClaims, 3);
  assert.equal(result.settledWithModel, 3);
  assert.equal(result.settledByRules, 0);
  for (const settled of result.claims.filter((item) => item.settled)) {
    assert.equal(settled.status, "supports");
    assert.equal(settled.basis, "model");
    assert.ok(settled.decidingSources >= 1);
  }
});

test("archived production deterministic V1 stays rule-only with nothing settled", () => {
  const result = buildInvestigationCompleteness(fixture("cpi-prod-deterministic-v1"));
  assert.equal(result.profile, "deterministic");
  assert.equal(result.comparedClaims, 3);
  assert.equal(result.settledClaims, 0);
});

test("the model-assisted test agrees with classifyEvidenceFinding on every archived finding", () => {
  for (const name of ["cpi-162-v1", "cpi-162-v2", "cpi-prod-deterministic-v1"]) {
    for (const entry of fixture(name).claimComparisons?.comparisons ?? []) {
      for (const item of entry.evidence) {
        if (item.relationship !== entry.status) continue;
        const result = buildInvestigationCompleteness(bundle([claim("x", entry.status, [item])]));
        const expected = classifyEvidenceFinding(item) === "model_assisted" ? "model" : "rules";
        if (result.claims[0].settled) assert.equal(result.claims[0].basis, expected);
      }
    }
  }
});

test("copies of the story and the claim's own page never settle a claim", () => {
  const result = buildInvestigationCompleteness(
    bundle([
      claim("same-story", "supports", [finding({ page: "av_copy", sourceIndependence: "same_story" })]),
      claim("shared-wording", "contradicts", [finding({ page: "av_copy", relationship: "contradicts", sourceIndependence: "shared_wording" })]),
      claim("own-page", "supports", [finding({ page: SEED_PAGE })]),
      claim("repeated", "supports", [finding({ page: "av_copy", relationship: "repeated", sourceIndependence: "same_story" })]),
    ])
  );
  assert.equal(result.settledClaims, 0);
  assert.equal(result.stage, "examined");
  assert.deepEqual(result.claims.map((item) => item.copiesOnly), [true, true, true, true]);
});

test("a rule finding decides the basis even when the model also agrees", () => {
  const result = buildInvestigationCompleteness(
    bundle([
      claim("mixed", "supports", [
        finding({ page: "av_a", reason: "semantic_entailment" }),
        finding({ page: "av_b" }),
      ]),
      claim("contradicted", "contradicts", [finding({ page: "av_c", relationship: "contradicts", reason: "figure_mismatch" })]),
    ])
  );
  assert.equal(result.stage, "settled");
  assert.deepEqual(result.claims.map((item) => [item.basis, item.decidingSources]), [["rules", 2], ["rules", 1]]);
  assert.equal(result.settledWithModel, 0);
});

test("only findings that agree with the claim's status decide it", () => {
  const result = buildInvestigationCompleteness(
    bundle([claim("abstains", "abstains", [finding({ page: "av_a" })]), claim("open", "supports", [finding({ page: "av_a", relationship: "insufficient" })])])
  );
  assert.equal(result.settledClaims, 0);
  assert.equal(result.claims[0].copiesOnly, false);
});

test("no compared claims, fallback profile and coverage gaps are reported, not scored", () => {
  const empty = buildInvestigationCompleteness({ ...bundle([]), claimComparisons: null });
  assert.equal(empty.stage, "not_assessed");

  const result = buildInvestigationCompleteness(
    bundle([], {
      comparisonProfile: { requested: "semantic", used: "deterministic", fallback: "models_unavailable", models: [] },
      stopReason: "time_budget_exhausted",
      acquisitions: ["fetched", "blocked_by_robots", "timeout", "blocked_by_robots"].map((fetchStatus, index) => ({
        requestedUrl: `https://example.org/${index}`,
        finalUrl: null,
        fetchStatus,
        discoveryMethod: null,
        discoveryParentUrl: null,
        artifactVersionId: null,
        outgoingLinkUrls: [],
        publisher: "example.org",
        errorCode: null,
      })),
    })
  );
  assert.equal(result.profile, "semantic_fallback");
  assert.equal(result.coverage.reached, 1);
  assert.equal(result.coverage.stoppedEarly, true);
  assert.deepEqual(result.coverage.notReached.map(coverageGapLabel), ["2 blocked by the site's robots rules", "1 timed out"]);
});
