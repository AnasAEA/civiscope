import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { join } from "node:path";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * Browser verification for #153's semantic comparison profile presentation:
 * 1. Semantic profile active: profile-aware wording (no "Explicit rule-based comparison"),
 *    pinned model provenance disclosure, visual distinction between rule-derived findings,
 *    model-assisted findings (dashed border + non-probability disclaimer), and abstentions.
 * 2. Deterministic fallback: explicit fallback notice with fallback reason when semantic
 *    comparison was requested but fell back to deterministic rules.
 * 3. Desktop + mobile (0 overflow) + axe WCAG 2.1 AA (0 violations) + screenshots.
 */

const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR ?? "";
const WMO_URL =
  "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level";
const RECORD_ID = "c535f5ce-1088-588b-92cd-da047fc7781a";
const TEXT =
  "All six datasets place 2024 as the warmest year on record. But not all show the temperature anomaly above 1.5 °C due to differing methodologies.";
const SENT1 = "All six datasets place 2024 as the warmest year on record.";
const SENT2 = "But not all show the temperature anomaly above 1.5 °C due to differing methodologies.";
const SENT2_START = Array.from(`${SENT1} `).length;

async function freePort() {
  const s = createServer();
  await new Promise((r) => s.listen(0, "127.0.0.1", r));
  const p = s.address().port;
  await new Promise((r) => s.close(r));
  return p;
}

async function runAxe(page, label) {
  await page.addScriptTag({ content: axe.source });
  const r = await page.evaluate(async () => {
    return await window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    });
  });
  assert.equal(
    r.violations.length,
    0,
    `Axe violations on ${label}: ${JSON.stringify(r.violations.map((v) => ({ id: v.id, nodes: v.nodes.length })))}`
  );
}

async function assertNoOverflow(page, label) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth
  );
  assert(overflow <= 1, `Horizontal overflow on ${label}: ${overflow}px`);
}

function makeBundle(mode) {
  const isSemantic = mode === "semantic";
  return {
    format: 1,
    analysis_seconds: 0.42,
    version_record_id: RECORD_ID,
    machine_version: {
      generated_by: "machine",
      machine_version_id: "mv_semantic_00000000000000000001",
      investigation_id: "demo-semantic",
      run_id: "run-semantic",
      created_at: "2026-12-02T08:00:00Z",
      run_status: "partial",
      stop_reason: "page_budget_exhausted",
      artifacts: [
        {
          artifact_id: "a1",
          version_id: "av_wmo_semantic_1",
          source_url: WMO_URL,
          text_digest: "a".repeat(64),
        },
      ],
      chronology: [
        {
          version_id: "av_wmo_semantic_1",
          source_url: WMO_URL,
          title: "WMO confirms 2024 as warmest year",
          declared_published_at: "2025-01-10T10:00:00Z",
          collected_at: "2026-12-02T08:00:00Z",
        },
      ],
      relationships: [],
      methods: [{ name: "seed-anchored-bm25", version: "1" }],
      coverage_limitations: [],
      analysis_limitations: [],
      suppressed_by_correction: [],
    },
    evidence_requests: null,
    comparison_profile: isSemantic
      ? {
          requested: "semantic",
          used: "semantic",
          models: [
            { repository: "intfloat/multilingual-e5-small", revision: "a1b2c3d4e5f60001", file: "model_int8.onnx" },
            { repository: "cross-encoder/ms-marco-MiniLM-L-6-v2", revision: "b2c3d4e5f60002", file: "model_int8.onnx" },
            { repository: "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli", revision: "c3d4e5f60003", file: "model.onnx" },
          ],
        }
      : {
          requested: "semantic",
          used: "deterministic",
          fallback: "FileNotFoundError: missing semantic model directory",
        },
    claim_comparisons: isSemantic
      ? {
          contract: "claim-comparison-1",
          version_record_id: RECORD_ID,
          method: { name: "civiscope-semantic-claim-comparison", version: "3-deadbeef1234" },
          comparisons: [
            {
              claim: {
                claim_id: "claim-model-support",
                text: "All six datasets rank 2024 as the warmest year on record.",
                request_id: null,
                span: null,
              },
              status: "supports",
              reason: "semantic_entailment",
              evidence: [
                {
                  relationship: "supports",
                  reason: "semantic_entailment",
                  detail: "The cited passage states this claim with the same figures, dates and names.",
                  span: {
                    artifact_version_id: "av_wmo_semantic_1",
                    start: 0,
                    end: Array.from(SENT1).length,
                    quote: SENT1,
                  },
                  uncertainty: null,
                  source_independence: "unknown",
                },
                {
                  relationship: "insufficient",
                  reason: "below_support_threshold",
                  detail: "The verifier did not find enough agreement to cite this passage.",
                  span: {
                    artifact_version_id: "av_wmo_semantic_1",
                    start: SENT2_START,
                    end: SENT2_START + Array.from(SENT2).length,
                    quote: SENT2,
                  },
                  uncertainty: null,
                  source_independence: "unknown",
                },
              ],
            },
            {
              claim: {
                claim_id: "claim-rule-contradict",
                text: "Every WMO dataset exceeded 1.5°C in 2024.",
                request_id: null,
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
                    artifact_version_id: "av_wmo_semantic_1",
                    start: SENT2_START,
                    end: SENT2_START + Array.from(SENT2).length,
                    quote: SENT2,
                  },
                  uncertainty: null,
                  source_independence: "unknown",
                },
              ],
            },
            {
              claim: {
                claim_id: "claim-abstain",
                text: "Global sea-level rise doubled in 2024.",
                request_id: null,
                span: null,
              },
              status: "abstains",
              reason: "no_independent_source",
              evidence: [
                {
                  relationship: "insufficient",
                  reason: "reported_speaker",
                  detail: "The passage repeats the reported speaker's claim.",
                  span: {
                    artifact_version_id: "av_wmo_semantic_1",
                    start: 0,
                    end: Array.from(SENT1).length,
                    quote: SENT1,
                  },
                  uncertainty: null,
                  source_independence: "reported_claim",
                },
                {
                  relationship: "repeated",
                  reason: "repeated_story",
                  detail: "The linked page republishes the same story.",
                  span: {
                    artifact_version_id: "av_wmo_semantic_1",
                    start: SENT2_START,
                    end: SENT2_START + Array.from(SENT2).length,
                    quote: SENT2,
                  },
                  uncertainty: null,
                  source_independence: "same_story",
                },
              ],
            },
          ],
        }
      : {
          contract: "claim-comparison-1",
          version_record_id: RECORD_ID,
          method: { name: "civiscope-bounded-claim-comparison", version: "2" },
          comparisons: [
            {
              claim: {
                claim_id: "claim-rule-fallback",
                text: "Every WMO dataset exceeded 1.5°C in 2024.",
                request_id: null,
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
                    artifact_version_id: "av_wmo_semantic_1",
                    start: SENT2_START,
                    end: SENT2_START + Array.from(SENT2).length,
                    quote: SENT2,
                  },
                  uncertainty: null,
                  source_independence: "unknown",
                },
              ],
            },
          ],
        },
    review_spans: [],
    source_overlap: [],
    run_result: {
      status: "partial",
      stop_reason: "page_budget_exhausted",
      request: { seed_url: WMO_URL },
      acquisitions: [
        {
          requested_url: WMO_URL,
          final_url: WMO_URL,
          fetch_status: "fetched",
          discovery_parent_url: null,
        },
      ],
      artifacts: [
        {
          artifact_id: "a1",
          version_id: "av_wmo_semantic_1",
          source_url: WMO_URL,
          text_digest: "a".repeat(64),
          title: "WMO confirms 2024 as warmest year",
          text: TEXT,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(TEXT).length }],
          provenance: {
            connector: "public",
            collected_at: "2026-12-02T08:00:00Z",
            discovery_method: "seed",
          },
          declared_published_at: "2025-01-10T10:00:00Z",
        },
      ],
    },
  };
}

let activeMode = "semantic";
const webPort = await freePort();
const webOrigin = `http://127.0.0.1:${webPort}`;
const runnerOrigin = "http://127.0.0.1:8765";

const stub = createServer((req, res) => {
  res.setHeader("Access-Control-Allow-Origin", webOrigin);
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  res.setHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
  if (req.method === "OPTIONS") {
    res.writeHead(204);
    res.end();
    return;
  }
  const send = (status, body) => {
    res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
    res.end(JSON.stringify(body));
  };
  if (req.url === "/v1/demo/replays") return send(200, { replays: [] });
  if (req.method === "POST" && req.url === "/v1/demo/jobs") {
    return send(202, {
      id: "0123456789abcdef0123456789abcdef",
      mode: "live",
      state: "partial",
      phase: "finished",
      progress: 100,
      elapsed_seconds: 0.42,
      has_result: true,
      error: null,
      slot_held: false,
      latest_version: 1,
      versions: [
        {
          version: 1,
          version_record_id: RECORD_ID,
          machine_version_id: "mv_semantic_00000000000000000001",
          evidence_request_id: null,
          submitted_url: null,
        },
      ],
    });
  }
  if (req.url?.endsWith("/result") || req.url?.endsWith("/versions/1")) {
    return send(200, makeBundle(activeMode));
  }
  if (req.url?.includes("/v1/demo/jobs/")) {
    return send(200, {
      id: "0123456789abcdef0123456789abcdef",
      mode: "live",
      state: "partial",
      phase: "finished",
      progress: 100,
      elapsed_seconds: 0.42,
      has_result: true,
      error: null,
      slot_held: false,
      latest_version: 1,
      versions: [
        {
          version: 1,
          version_record_id: RECORD_ID,
          machine_version_id: "mv_semantic_00000000000000000001",
          evidence_request_id: null,
          submitted_url: null,
        },
      ],
    });
  }
  send(404, { detail: "unknown_job" });
});

await new Promise((r) => stub.listen(0, "127.0.0.1", r));
const stubOrigin = `http://127.0.0.1:${stub.address().port}`;

const srv = spawn("npx", ["next", "start", "-H", "127.0.0.1", "-p", String(webPort)], {
  stdio: "ignore",
});
for (let i = 0; i < 60; i++) {
  try {
    const r = await fetch(`${webOrigin}/live-demo`);
    if (r.status > 0) break;
  } catch {}
  await new Promise((r) => setTimeout(r, 200));
}

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.route(`${runnerOrigin}/**`, async (route) => {
    const target = route.request().url().replace(runnerOrigin, stubOrigin);
    const resp = await fetch(target, {
      method: route.request().method(),
      headers: { "Content-Type": "application/json" },
      body: route.request().postData() ?? undefined,
    });
    await route.fulfill({
      status: resp.status,
      contentType: "application/json",
      body: await resp.text(),
    });
  });

  // 1. Semantic profile active (live public-web provenance)
  activeMode = "semantic";
  await page.goto(`${webOrigin}/live-demo`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Investigate live" }).click();
  await page.locator('[data-section="comparison-semantic-notice"]').waitFor({ timeout: 10_000 });

  const bodyText = await page.locator("body").innerText();
  assert.equal(bodyText.includes("Explicit rule-based comparison"), false, "Hard-coded wording must be removed");
  assert.equal(bodyText.includes("Synthetic fixture data"), false, "Live public-web investigation must not display Synthetic fixture data");
  assert.match(bodyText, /Deterministic rules check the selected passages first/);
  assert.match(bodyText, /never a factual probability/i);
  await page.locator('[data-section="dossier-summary"] [data-evidence-provenance="live"]').waitFor();
  await page.getByText("Live public-web capture", { exact: true }).waitFor();
  await page.getByText("Model-assisted: supports", { exact: true }).waitFor();
  await page.getByText("Bounded rule: contradicts", { exact: true }).waitFor();
  await page.getByText("Abstained: insufficient evidence", { exact: true }).waitFor();
  await page.locator('[data-finding-origin="model_assisted"]').first().waitFor();
  await page.locator('[data-finding-origin="rule_derived"]').first().waitFor();
  await page.locator('[data-finding-origin="abstention"]').first().waitFor();
  const independent = page.locator('[data-comparison-origin="abstention"]').filter({
    hasText: "Reason: no independent source",
  }).first();
  await independent.locator('[data-finding-origin="abstention"]').getByText("Report of the claim", { exact: true }).waitFor();
  await independent.locator('[data-finding-origin="repeated"]').getByText("Repeated story", { exact: true }).waitFor();
  assert.equal(await independent.locator('[data-finding-origin="model_assisted"]').count(), 0);
  await page.getByText("Pinned semantic models (3)", { exact: true }).click();
  await page.getByText("intfloat/multilingual-e5-small").waitFor();

  await runAxe(page, "semantic-profile-desktop");
  await assertNoOverflow(page, "semantic-profile-desktop");
  if (SCREENSHOT_DIR) {
    await page.screenshot({ path: join(SCREENSHOT_DIR, "semantic-profile-desktop.png"), fullPage: true });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await assertNoOverflow(page, "semantic-profile-mobile");
  if (SCREENSHOT_DIR) {
    await page.screenshot({ path: join(SCREENSHOT_DIR, "semantic-profile-mobile.png"), fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 800 });

  // 2. Deterministic fallback when semantic was requested
  activeMode = "fallback";
  await page.getByRole("button", { name: "Investigate live" }).click();
  await page.locator('[data-section="comparison-fallback-notice"]').waitFor({ timeout: 10_000 });
  await page.getByText("Deterministic fallback active", { exact: true }).waitFor();
  await page.getByText(/FileNotFoundError: missing semantic model directory/).waitFor();
  await runAxe(page, "semantic-fallback-desktop");
  if (SCREENSHOT_DIR) {
    await page.screenshot({ path: join(SCREENSHOT_DIR, "semantic-fallback-desktop.png"), fullPage: true });
  }

  console.log("PASS: Semantic comparison profile (rule-derived, model-assisted, abstention, pinned models), deterministic fallback notice, desktop/mobile + axe");
  await page.close();
} finally {
  await browser.close();
  srv.kill("SIGTERM");
  stub.close();
}
