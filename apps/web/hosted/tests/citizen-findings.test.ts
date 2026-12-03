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
import { parseEvidenceRequests } from "../../lib/evidence-requests.ts";
import { parseLiveAnalysisBundle, type ParsedLiveBundle } from "../../lib/live-bundle.ts";
import { parseArtifact, parseInvestigation } from "../../lib/receipt-parse.ts";
import {
  buildCitizenFindings as buildCitizenFindingsWithLocale,
  buildFindingsCoverage as buildFindingsCoverageWithLocale,
  buildVersionChanges as buildVersionChangesWithLocale,
  coverageGapLabel as coverageGapLabelWithLocale,
  type CitizenFindings,
} from "../lib/citizen-findings.ts";
import { en } from "../../lib/i18n/en.ts";
import { createTranslator } from "../../lib/i18n/translator.ts";
import { buildOpenQuestions, groupAndPrioritizeEvidenceRequests } from "../lib/investigation-view-model.ts";

const tr = createTranslator("en", en);
const buildCitizenFindings = (bundle: Parameters<typeof buildCitizenFindingsWithLocale>[0]) => buildCitizenFindingsWithLocale(bundle, tr);
const buildFindingsCoverage = (bundle: Parameters<typeof buildFindingsCoverageWithLocale>[0]) => buildFindingsCoverageWithLocale(bundle, tr);
const buildVersionChanges = (input: Parameters<typeof buildVersionChangesWithLocale>[0]) => buildVersionChangesWithLocale(input, tr);
const coverageGapLabel = (gap: Parameters<typeof coverageGapLabelWithLocale>[0]) => coverageGapLabelWithLocale(gap, tr);

const PARSERS = {
  parseArtifact,
  parseInvestigation,
  parseEvidenceRequests,
  parseClaimComparisonSidecar,
  parseComparisonProfile,
};

// Archived analyzer output (#162 semantic V1/V2 and the production deterministic V1), redacted
// for the repository by fixtures/derive-archived-reader-fixture.mjs.
function rawFixture(name: string) {
  return JSON.parse(readFileSync(new URL(`./fixtures/${name}.archived-redacted.json`, import.meta.url), "utf8")).bundle;
}

function fixture(name: string): ParsedLiveBundle {
  const parsed = parseLiveAnalysisBundle(rawFixture(name), PARSERS);
  assert.ok(parsed, `${name} must parse`);
  return parsed;
}

const CBS_URL = "https://www.cbsnews.com/news/october-cpi-report-elevated-inflation/";
const STOCK_URL = "https://stockanalysis.com/news/us-cpi-rises-october-2026/";
const REQ_SLOWED = "erq_476777849b423cb2da3ae3a0e10d21a1";
const REQ_HEADLINE_FIGURE = "erq_d39f798efd822934c94c01525510c758";
const CLAIM_ENERGY = "clm_809427ac7d5a86ba2853931e9555f06b";
const CLAIM_HEADLINE = "clm_df5a8ea0d35d46a60f8206f54db56902";

function stances(findings: CitizenFindings) {
  return Object.fromEntries(findings.claims.map((claim) => [claim.claimId, claim.stance]));
}

test("archived semantic V1: ten claims compared, nothing settled, no verdict", () => {
  const findings = buildCitizenFindings(fixture("cpi-162-v1"));
  assert.equal(findings.state, "insufficient");
  assert.equal(findings.counts.compared, 10);
  assert.equal(findings.counts.supporting + findings.counts.conflicting + findings.counts.mixed, 0);
  assert.equal(findings.counts.repeatedOnly + findings.counts.unresolved, 10);
  assert.equal(findings.profile, "semantic");
  assert.match(findings.headline, /not a sign the article is right or wrong/);
  assert.doesNotMatch(findings.headline, /\b(true|false|accurate|misleading|verified)\b/i);
  assert.equal(findings.coverage.stoppedEarly, true);
  assert.equal(findings.coverage.attempted, 8);
  assert.equal(findings.coverage.reached, 5);
  assert.deepEqual(findings.coverage.notReached.map((gap) => gap.label), ["3 blocked by the site's robots rules"]);
  assert.ok(findings.caveats.some((line) => /page limit/.test(line)));
});

test("archived semantic V2: three model-assisted supports, none independently confirmed", () => {
  const findings = buildCitizenFindings(fixture("cpi-162-v2"));
  assert.equal(findings.state, "findings");
  assert.deepEqual(
    { compared: findings.counts.compared, supporting: findings.counts.supporting, modelOnly: findings.counts.modelOnly, conflicting: findings.counts.conflicting },
    { compared: 10, supporting: 3, modelOnly: 3, conflicting: 0 }
  );
  const supporting = findings.claims.filter((claim) => claim.stance === "supporting");
  assert.deepEqual(
    supporting.map((claim) => claim.claimId).sort(),
    [CLAIM_ENERGY, CLAIM_HEADLINE, REQ_SLOWED].sort()
  );
  // Supporting claims come before unsettled ones.
  assert.deepEqual(findings.claims.slice(0, 3).map((claim) => claim.stance), ["supporting", "supporting", "supporting"]);
  for (const claim of supporting) {
    assert.equal(claim.basis, "model");
    assert.match(claim.interpretation, /language model/);
    assert.match(claim.interpretation, /not independent confirmation/);
    for (const passage of claim.supporting) {
      assert.equal(passage.independence, "not_checked");
      assert.equal(passage.origin, "model");
      assert.notEqual(passage.source.role, "submitted");
    }
  }
  // Both supporting pages were contributed after V1.
  const roles = new Set(supporting.flatMap((claim) => claim.supporting.map((p) => `${p.source.host}:${p.source.role}`)));
  assert.deepEqual([...roles].sort(), ["stockanalysis.com:contributed", "www.cbsnews.com:contributed"]);
  // The request that received the CBS page is still open: receipt is not verification.
  const slowed = findings.claims.find((claim) => claim.claimId === REQ_SLOWED);
  assert.equal(slowed?.request?.gap, "open");
  assert.equal(slowed?.request?.listed, true);
  assert.deepEqual(slowed?.request?.candidateSources.map((source) => source.host), ["www.cbsnews.com"]);
  assert.match(findings.headline, /not a verdict on the article/);
  assert.match(findings.headline, /no source's independence has been checked/);
});

test("archived production deterministic V1 stays rule-only and unsettled", () => {
  const findings = buildCitizenFindings(fixture("cpi-prod-deterministic-v1"));
  assert.equal(findings.profile, "deterministic");
  assert.equal(findings.state, "insufficient");
  assert.equal(findings.counts.compared, 3);
  assert.equal(findings.counts.modelOnly, 0);
  const passages = findings.claims.flatMap((claim) => [...claim.supporting, ...claim.conflicting, ...claim.repeated]);
  assert.ok(passages.every((passage) => passage.origin !== "model"));
  assert.ok(passages.some((passage) => passage.independence === "repeated_wording"));
  assert.ok(!findings.caveats.some((line) => /language model/.test(line)));
});

test("the model-assisted origin agrees with classifyEvidenceFinding on every archived finding", () => {
  for (const name of ["cpi-162-v1", "cpi-162-v2", "cpi-prod-deterministic-v1"]) {
    const bundle = fixture(name);
    const findings = buildCitizenFindings(bundle);
    const byClaim = new Map(findings.claims.map((claim) => [claim.claimId, claim]));
    for (const entry of bundle.claimComparisons?.comparisons ?? []) {
      const claim = byClaim.get(entry.claimId);
      assert.ok(claim);
      const decisive = [...claim.supporting, ...claim.conflicting];
      for (const passage of decisive) {
        const original = entry.evidence.find(
          (item) => item.span.start === passage.span.start && item.span.artifact_version_id === passage.span.artifact_version_id && item.reason === passage.reason
        );
        assert.ok(original);
        assert.equal(passage.origin === "model", classifyEvidenceFinding(original) === "model_assisted");
      }
    }
  }
});

// Synthetic edge cases ------------------------------------------------------------------------

const SEED = "av_seed";
const RECORD = "11111111-2222-4333-8444-555555555555";

function finding(page: string, overrides: Partial<ClaimComparisonEvidence> = {}): ClaimComparisonEvidence {
  return {
    relationship: "supports",
    reason: "matching_scope_and_assertion",
    detail: "The passage states the same figure.",
    span: { artifact_version_id: page, start: 0, end: 5, quote: "quote" },
    uncertainty: null,
    sourceIndependence: "unknown",
    ...overrides,
  };
}

function claim(
  id: string,
  status: ClaimComparisonEntry["status"],
  evidence: ClaimComparisonEvidence[],
  reason = status === "abstains" ? "insufficient_evidence" : "matching_scope_and_assertion"
): ClaimComparisonEntry {
  return {
    claimId: id,
    claimText: `Claim ${id}`,
    requestId: null,
    claimSpan: { artifact_version_id: SEED, start: 0, end: 5, quote: "quote" },
    status,
    reason,
    evidence,
  };
}

function artifact(id: string, url: string, method: string | null) {
  return {
    version_id: id,
    source_url: url,
    title: `Page ${id}`,
    language: "en",
    text: "quote and more text",
    passages: [],
    extraction: null,
    text_digest: null,
    declared: { kind: "none" as const },
    provenance: { requested_url: url, collected_at: null, connector: "public", discovery_method: method, source_policy: null },
  };
}

function syntheticBundle(comparisons: ClaimComparisonEntry[], extra: Partial<ParsedLiveBundle> = {}): ParsedLiveBundle {
  const artifacts = [
    artifact(SEED, "https://news.example.org/story", "seed"),
    artifact("av_other", "https://other.example.net/report", "hyperlink"),
    artifact("av_copy", "https://news.example.org/copy", "hyperlink"),
    artifact("av_search", "https://search-found.example.com/a", "search_index"),
  ];
  return {
    format: 1,
    seedUrl: "https://news.example.org/story",
    connector: "public",
    runStatus: "complete",
    stopReason: "frontier_exhausted",
    startedAt: null,
    finishedAt: null,
    analysisSeconds: null,
    acquisitions: [],
    publishers: [],
    budget: null,
    sourceOverlap: [],
    reviewSpans: [],
    artifactsById: Object.fromEntries(artifacts.map((item) => [item.version_id, item])),
    artifactTexts: new Map(artifacts.map((item) => [item.version_id, item.text])),
    versionRecordId: RECORD,
    investigation: {
      version: {
        machine_version_id: "mv_1",
        investigation_id: "inv",
        run_id: "run",
        created_at: "2026-12-03T00:00:00Z",
        run_status: "complete",
        stop_reason: "frontier_exhausted",
        artifacts: [],
        relationships: [],
        chronology: [],
        methods: [],
        coverage_limitations: [],
        analysis_limitations: [],
        suppressed_by_correction: [],
        hasChanges: false,
      },
      dropped: { artifacts: 0, relationships: 0, chronology: 0, coverageLimitations: 0, analysisLimitations: 0, pages: 0, other: 0 },
    },
    evidenceRequests: null,
    claimComparisons: {
      contract: "claim-comparison-1",
      versionRecordId: RECORD,
      method: { name: "civiscope-bounded-claim-comparison", version: "2" },
      comparisons,
    },
    comparisonProfile: null,
    ...extra,
  };
}

test("copies of the story, reports of the claim and the article itself never count as support", () => {
  const findings = buildCitizenFindings(
    syntheticBundle([
      claim("same-story", "supports", [finding("av_copy", { sourceIndependence: "same_story" })]),
      claim("shared-wording", "contradicts", [finding("av_copy", { relationship: "contradicts", sourceIndependence: "shared_wording" })]),
      claim("reported", "supports", [finding("av_other", { sourceIndependence: "reported_claim" })]),
      claim("own-page", "supports", [finding(SEED)]),
      claim("repeated", "abstains", [finding("av_copy", { relationship: "repeated", sourceIndependence: "same_story" })], "repeated_wording_only"),
    ])
  );
  assert.equal(findings.state, "insufficient");
  assert.deepEqual(Object.values(stances(findings)), ["repeated_only", "repeated_only", "repeated_only", "repeated_only", "repeated_only"]);
  const byId = Object.fromEntries(findings.claims.map((item) => [item.claimId, item]));
  assert.equal(byId["own-page"].repeated[0].independence, "from_article");
  assert.equal(byId.reported.repeated[0].independence, "reports_claim");
  assert.match(byId["same-story"].interpretation, /pages that carry the same story/);
  assert.match(byId["same-story"].interpretation, /cannot confirm or contradict/);
});

test("unknown independence supports a claim without ever establishing corroboration", () => {
  // #185 counted this claim as settled. Here it is a supporting passage whose independence is unchecked.
  for (const value of ["unknown", "a_value_this_reader_does_not_know"]) {
    const findings = buildCitizenFindings(syntheticBundle([claim("c", "supports", [finding("av_other", { sourceIndependence: value })])]));
    const [only] = findings.claims;
    assert.equal(only.stance, "supporting");
    assert.equal(only.supporting[0].independence, "not_checked");
    assert.match(only.interpretation, /has not checked whether that page is independent/);
    assert.match(only.interpretation, /not independent confirmation/);
  }
});

test("conflicts come first, an abstained row with both sides is not settled, and a rule finding keeps the model one labelled", () => {
  const findings = buildCitizenFindings(
    syntheticBundle([
      claim("supported", "supports", [finding("av_other"), finding("av_search", { reason: "semantic_entailment" })]),
      claim("contradicted", "contradicts", [finding("av_other", { relationship: "contradicts", reason: "semantic_contradiction" })], "matching_scope_with_difference"),
      claim("disputed", "abstains", [finding("av_other"), finding("av_search", { relationship: "contradicts" })], "conflicting_evidence"),
      claim("unread", "abstains", [finding("av_other", { relationship: "insufficient", reason: "not_addressed" })]),
      // The analyzer abstains on both sides. If a decided row still lists both, it reads as mixed, never one-sided.
      claim("both", "contradicts", [finding("av_other"), finding("av_search", { relationship: "contradicts" })], "matching_scope_with_difference"),
    ])
  );
  assert.deepEqual(findings.claims.map((item) => [item.claimId, item.stance, item.basis]), [
    ["contradicted", "conflicting", "model"],
    ["both", "mixed", "rules"],
    ["supported", "supporting", "rules_and_model"],
    ["disputed", "unresolved", "rules"],
    ["unread", "unresolved", null],
  ]);
  const supported = findings.claims[2];
  assert.deepEqual(supported.supporting.map((p) => [p.origin, p.source.role]), [["rule", "linked"], ["model", "search"]]);
  assert.match(supported.interpretation, /2 other saved pages/);
  assert.match(findings.claims[1].interpretation, /Saved pages disagree/);
  assert.match(findings.claims[0].interpretation, /measure different things/);
  assert.match(findings.claims[0].interpretation, /does not show which one is right/);
  assert.doesNotMatch(findings.claims[0].interpretation, /confirmation/);
  const disputed = findings.claims[3];
  assert.equal(disputed.supporting.length, 1);
  assert.equal(disputed.conflicting.length, 1);
  assert.match(disputed.interpretation, /^Saved passages point in different directions, so the comparison left this claim unsettled/);
  assert.equal(findings.claims[4].passagesReadWithoutFinding, 1);
  assert.equal(findings.counts.conflicting, 1);
  assert.equal(findings.counts.mixed, 1);
  assert.equal(findings.counts.supporting, 1);
  assert.equal(findings.counts.passagesDisagree, 1);
  assert.match(findings.headline, /2 claims with a conflicting passage, 1 claim with a supporting passage and 2 not settled \(1 where the saved passages disagree\)/);
});

test("an abstained row is never a supporting finding, and the passage whose statements disagree stays on the card", () => {
  // K2's derived shape: archived V2, with the energy claim's row abstaining because one of its
  // passages holds statements that disagree. Every span still matches the saved text.
  const raw = structuredClone(rawFixture("cpi-162-v2"));
  const row = raw.claim_comparisons.comparisons.find((item: { claim: { claim_id: string } }) => item.claim.claim_id === CLAIM_ENERGY);
  row.status = "abstains";
  row.reason = "conflicting_evidence";
  const disagreeing = row.evidence.find((item: { relationship: string }) => item.relationship === "insufficient");
  Object.assign(disagreeing, {
    reason: "conflicting_evidence",
    detail: "Statements within this passage disagree.",
    uncertainty: "No finding is drawn from this passage.",
  });
  const current = parseLiveAnalysisBundle(raw, PARSERS);
  assert.ok(current);
  const findings = buildCitizenFindings(current);
  const energy = findings.claims.find((item) => item.claimId === CLAIM_ENERGY);
  assert.ok(energy);
  assert.equal(energy.stance, "unresolved");
  // Both sides stay visible: the model-assisted support and the passage that disagrees with itself.
  assert.deepEqual(energy.supporting.map((p) => [p.origin, p.source.host]), [["model", "www.cbsnews.com"]]);
  assert.deepEqual(
    energy.disagreeing.map((p) => [p.relationship, p.span.quote, p.detail]),
    [["disagrees", disagreeing.span.quote, "Statements within this passage disagree."]]
  );
  assert.match(energy.interpretation, /^A saved passage holds statements that disagree with each other, so the comparison left this claim unsettled\./);
  assert.match(energy.interpretation, /1 passage that states the same thing and the passage whose statements disagree/);
  assert.doesNotMatch(energy.interpretation, /According to a language model|states the same thing\. No exact rule/);
  // It counts nowhere as support: not in the tile, the model-only count or the headline.
  assert.equal(findings.counts.supporting, 2);
  assert.equal(findings.counts.modelOnly, 2);
  assert.equal(findings.counts.unresolved + findings.counts.repeatedOnly, 8);
  assert.equal(findings.counts.passagesDisagree, 1);
  assert.match(findings.headline, /2 claims with a supporting passage and 8 not settled \(1 where the saved passages disagree\)/);
  // The contributor of the CBS page is not told it supports that claim.
  const changes = buildVersionChanges({
    version: 2,
    current,
    previous: fixture("cpi-162-v1"),
    published: { submitted_url: CBS_URL, evidence_request_id: REQ_SLOWED },
  });
  assert.ok(changes.submitted);
  assert.ok(!changes.submitted.supports.some((item) => item.claimId === CLAIM_ENERGY));
  assert.deepEqual(changes.submitted.unsettled.map((item) => item.claimId), [CLAIM_ENERGY]);
  assert.notEqual(changes.claimChanges.find((item) => item.claimId === CLAIM_ENERGY)?.after, "supporting");
});

test("a copy-only support with a contradiction elsewhere abstains and is not shown as a conflict", () => {
  const findings = buildCitizenFindings(
    syntheticBundle([
      claim(
        "c",
        "abstains",
        [
          finding("av_copy", { sourceIndependence: "same_story" }),
          finding("av_other", { relationship: "contradicts", reason: "figure_mismatch" }),
        ],
        "conflicting_evidence"
      ),
    ])
  );
  const [only] = findings.claims;
  assert.equal(only.stance, "unresolved");
  assert.equal(only.conflicting.length, 1);
  assert.equal(only.repeated.length, 1);
  assert.equal(findings.counts.conflicting + findings.counts.mixed + findings.counts.supporting, 0);
  assert.equal(findings.state, "insufficient");
  assert.match(only.interpretation, /^Saved passages point in different directions, so the comparison left this claim unsettled\. The card shows 1 passage that contradicts it\. Read it before relying on this claim\./);
  assert.match(only.interpretation, /pages that carry the same story do not count/);
  assert.match(findings.headline, /for 1 claim they point in different directions, and both sides are shown/);
  assert.doesNotMatch(findings.headline, /None of them is supported or contradicted/);
});

test("same-publisher support says so", () => {
  const findings = buildCitizenFindings(syntheticBundle([claim("c", "supports", [finding("av_copy")])]));
  assert.equal(findings.claims[0].supporting[0].source.samePublisherAsArticle, true);
  assert.match(findings.claims[0].interpretation, /the article's own site/);
});

test("empty and insufficient states never invent a finding", () => {
  const none = buildCitizenFindings(syntheticBundle([], { claimComparisons: null }));
  assert.equal(none.state, "not_compared");
  assert.equal(none.claims.length, 0);
  assert.match(none.headline, /did not compare any of the article's claims/);

  const unavailable = buildCitizenFindings(syntheticBundle([], { investigation: null, claimComparisons: null }));
  assert.equal(unavailable.state, "unavailable");
  assert.match(unavailable.headline, /could not analyse this version/);
});

test("coverage reports reached pages, reasons and fallback, never a score (adapted from #185)", () => {
  const coverage = buildFindingsCoverage({
    ...syntheticBundle([]),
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
  });
  assert.equal(coverage.reached, 1);
  assert.equal(coverage.stoppedEarly, true);
  assert.deepEqual(coverage.notReached.map(coverageGapLabel), ["2 blocked by the site's robots rules", "1 timed out"]);
  assert.equal(coverage.otherSavedPages, 3);

  const fallback = buildCitizenFindings(
    syntheticBundle([claim("c", "abstains", [])], {
      comparisonProfile: { requested: "semantic", used: "deterministic", fallback: "models_unavailable", models: [] },
    })
  );
  assert.equal(fallback.profile, "semantic_fallback");
  assert.ok(fallback.caveats.some((line) => /only exact rules/.test(line)));
});

// Version changes ----------------------------------------------------------------------------

test("V1 to V2: contributed pages, claims that gained support, and requests that stay open", () => {
  const changes = buildVersionChanges({
    version: 2,
    current: fixture("cpi-162-v2"),
    previous: fixture("cpi-162-v1"),
    published: { submitted_url: CBS_URL, evidence_request_id: REQ_SLOWED, contributed_by: "owner" },
  });
  assert.equal(changes.trigger, "contribution");
  assert.equal(changes.previousCompared, true);
  assert.deepEqual(changes.addedSources.map((source) => [source.host, source.role]).sort(), [
    ["stockanalysis.com", "contributed"],
    ["www.cbsnews.com", "contributed"],
  ]);
  assert.equal(changes.removedSourceCount, 0);
  assert.deepEqual(
    changes.claimChanges.map((change) => [change.claimId, change.after]).sort(),
    [[CLAIM_ENERGY, "supporting"], [CLAIM_HEADLINE, "supporting"], [REQ_SLOWED, "supporting"]].sort()
  );
  for (const change of changes.claimChanges) assert.notEqual(change.before, "supporting");

  // The CBS page is cited for two claims, by the model, and the request it answered stays open.
  assert.equal(changes.submitted?.source?.host, "www.cbsnews.com");
  assert.deepEqual(changes.submitted?.supports.map((item) => [item.claimId, item.origin]).sort(), [
    [CLAIM_ENERGY, "model"],
    [REQ_SLOWED, "model"],
  ]);
  assert.ok((changes.submitted?.readWithoutFinding ?? 0) > 0);
  assert.deepEqual(changes.targetRequest, { id: REQ_SLOWED, title: "Find the source of this figure", gap: "open", candidateReceived: true });
  assert.deepEqual(changes.requests.receivedStillOpen.sort(), [REQ_HEADLINE_FIGURE, REQ_SLOWED].sort());

  // The engine could not compare the two request lists (V1 was truncated): say so, invent nothing.
  assert.equal(changes.requests.comparable, false);
  assert.match(changes.requests.notComparableDetail ?? "", /truncated/);
  assert.equal(changes.requests.counts.opened ?? 0, 0);
  assert.equal(changes.noSubstantiveChange, false);
});

test("a source that was never saved is reported as not saved", () => {
  const changes = buildVersionChanges({
    version: 2,
    current: fixture("cpi-162-v2"),
    previous: fixture("cpi-162-v1"),
    published: { submitted_url: "https://unsaved.example.org/report", evidence_request_id: REQ_SLOWED },
  });
  assert.equal(changes.submitted?.source, null);
  assert.deepEqual(changes.submitted?.supports, []);
});

test("without the previous bundle only the current version's own record is used", () => {
  const changes = buildVersionChanges({ version: 2, current: fixture("cpi-162-v2"), previous: null, published: { submitted_url: STOCK_URL, evidence_request_id: REQ_HEADLINE_FIGURE } });
  assert.equal(changes.previousCompared, false);
  assert.deepEqual(changes.claimChanges, []);
  assert.deepEqual(changes.addedSources, []);
  assert.equal(changes.noSubstantiveChange, false);
  assert.deepEqual(changes.submitted?.supports.map((item) => item.claimId), [CLAIM_HEADLINE]);
  assert.equal(changes.submitted?.source?.role, "contributed");

  const initial = buildVersionChanges({ version: 1, current: fixture("cpi-162-v1"), previous: null, published: { contributed_by: "owner" } });
  assert.equal(initial.trigger, "initial");
  assert.equal(initial.previousVersion, null);
  assert.equal(initial.submitted, null);
});

test("comparable transitions are counted and candidate receipt is reported as still open", () => {
  const current = fixture("cpi-162-v2");
  assert.equal(current.evidenceRequests?.kind, "available");
  if (current.evidenceRequests?.kind !== "available") return;
  const transitions = current.evidenceRequests.requests.map((request) => ({
    id: request.id,
    kind: request.kind as "claim_primary_evidence",
    change: request.candidate ? ("candidate_received" as const) : ("unchanged" as const),
    detail: request.candidate ? "A contribution addressed this request." : "No change.",
  }));
  const withComparison: ParsedLiveBundle = {
    ...current,
    evidenceRequests: { ...current.evidenceRequests, comparison: { comparable: true, transitions } },
  };
  const changes = buildVersionChanges({ version: 2, current: withComparison, previous: null, published: null });
  assert.equal(changes.trigger, "update");
  assert.equal(changes.requests.comparable, true);
  assert.equal(changes.requests.counts.candidate_received, 2);
  assert.equal(changes.requests.counts.unchanged, 28);
  assert.deepEqual(changes.requests.notable.map((item) => item.change), ["candidate_received", "candidate_received"]);
  assert.deepEqual(changes.requests.receivedStillOpen.sort(), [REQ_HEADLINE_FIGURE, REQ_SLOWED].sort());
});

// Open questions -----------------------------------------------------------------------------

test("open questions keep request IDs and only open gaps accept sources", () => {
  const bundle = fixture("cpi-162-v2");
  const questions = buildOpenQuestions(groupAndPrioritizeEvidenceRequests(bundle.evidenceRequests, tr, 2), tr);
  assert.equal(questions.total, 30);
  assert.deepEqual(questions.claim.map((item) => item.item.request.id).sort(), [
    "erq_476777849b423cb2da3ae3a0e10d21a1",
    "erq_d39f798efd822934c94c01525510c758",
    "erq_ddfac43c6e2dadfe9eab172a79ce3dc9",
  ]);
  assert.deepEqual(questions.other.map((item) => item.kind), ["corroboration", "date"]);
  assert.equal(questions.documents.items.length, 25);
  assert.ok(questions.documents.hosts.includes("www.bls.gov"));
  assert.ok([...questions.claim, ...questions.other, ...questions.documents.items].every((item) => item.acceptsSources));
  assert.equal(questions.claim.filter((item) => item.candidateReceived).length, 2);

  if (bundle.evidenceRequests?.kind !== "available") return;
  const [first, second, ...rest] = bundle.evidenceRequests.requests;
  const mixed = groupAndPrioritizeEvidenceRequests(
    { ...bundle.evidenceRequests, requests: [{ ...first, gap: "unknown" }, { ...second, gap: "resolved" }, ...rest] },
    tr,
    2
  );
  const mixedQuestions = buildOpenQuestions(mixed, tr);
  assert.equal(mixedQuestions.total, 29, "a resolved request is not an open question");
  const unknown = [...mixedQuestions.claim, ...mixedQuestions.other, ...mixedQuestions.documents.items].find(
    (item) => item.item.request.id === first.id
  );
  assert.equal(unknown?.acceptsSources, false, "the gateway accepts sources only for open gaps");
});
