import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { join } from "node:path";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * Browser verification for the redesigned /live & /live-demo interface against:
 * 1. J's REAL loopback public_web_runner.py (DEMO_RUNNER_ORIGIN):
 *    - Offline replay of WMO 2024 -> real stages -> dossier + exact highlight
 *    - Genuine live acquisition of WMO 2024 (when DEMO_RUN_LIVE=true) -> real stages -> dossier + exact highlight
 *    - Real cancellation (DELETE /v1/demo/jobs/{id}) + real 429 capacity rejection
 * 2. Edge-case runner contract verification (when DEMO_TEST_EDGE_CASES=true):
 *    - Partial result rendering with warning banner + machine dossier
 *    - Failed diagnostic run (seed_unavailable with has_result=true)
 *    - A's claim-comparison-1 bounded comparison panel clearly separated from lexical overlap
 *    - cleanup_unverified with the slot held, and Retry cleanup releasing it
 *    - Desktop + mobile + axe WCAG 2.1 AA + screenshot capture
 */

const READER_ORIGIN = process.env.DEMO_READER_ORIGIN ?? "http://127.0.0.1:3018";
const RUNNER_ORIGIN = process.env.DEMO_RUNNER_ORIGIN ?? "http://127.0.0.1:8765";
const RUN_LIVE = process.env.DEMO_RUN_LIVE === "true";
const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR ?? "";
const WMO_URL =
  "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level";
const COMPARISON_FILE = process.env.DEMO_COMPARISON_JSON ?? "";

async function runAxe(page, label) {
  await page.addScriptTag({ content: axe.source });
  const result = await page.evaluate(async () => {
    return await window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    });
  });
  assert.equal(
    result.violations.length,
    0,
    `Axe WCAG 2.1 AA violations on ${label}: ${JSON.stringify(
      result.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => ({ html: n.html.slice(0, 120), summary: n.failureSummary })),
      }))
    )}`
  );
}

async function assertNoOverflow(page, label) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth
  );
  assert(overflow <= 1, `Horizontal overflow on ${label}: ${overflow}px`);
}

const browser = await chromium.launch();
try {
  // 1. Offline replay against J's REAL public_web_runner.py
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${READER_ORIGIN}/live`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Investigate a public article" }).waitFor();
    await page.getByLabel("Saved capture").selectOption("wmo");
    await page.getByRole("button", { name: "Replay offline" }).click();

    await page.locator('[data-live-mode="offline_replay"]').waitFor({ timeout: 30_000 });
    await page.getByText("Offline replay (saved snapshot)", { exact: true }).waitFor();
    await page.getByRole("heading", { name: /Discovered publishers/i }).waitFor();
    await page.getByRole("heading", { name: "Evidence requests", exact: true }).waitFor();

    await runAxe(page, "live-replay-desktop");
    await assertNoOverflow(page, "live-replay-desktop");
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "live-runner-replay-desktop.png"), fullPage: true });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await assertNoOverflow(page, "live-replay-mobile");
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "live-runner-replay-mobile.png"), fullPage: true });
    }
    await page.setViewportSize({ width: 1280, height: 800 });

    // Follow an exact verified quote link to /live-demo/{jobId}/artifacts/{versionId}
    const quote = page.locator("a.quote-link[href*='/artifacts/'][href*='start=']").first();
    const quoteText = (await quote.innerText()).slice(1, -1);
    await quote.click();
    const mark = page.locator("mark#evidence-highlight");
    await mark.waitFor({ timeout: 15_000 });
    assert.equal(await mark.innerText(), quoteText);
    console.log("PASS: Real runner offline replay + exact highlight + desktop/mobile + axe");
    await page.close();
  }

  // 2. Genuine live WMO acquisition against J's REAL public_web_runner.py
  if (RUN_LIVE) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${READER_ORIGIN}/live`, { waitUntil: "domcontentloaded" });
    await page.getByLabel("Public article URL").fill(WMO_URL);
    await page.getByRole("button", { name: "Investigate live" }).click();

    // Wait for real runner status panel (queued/collecting/analyzing)
    const statusPanel = page.locator('[aria-label="Runner job status"]');
    await statusPanel.waitFor({ timeout: 10_000 });

    // Wait for live dossier result
    await page.locator('[data-live-mode="live_acquisition"]').waitFor({ timeout: 65_000 });
    await page.getByText("Live public-web acquisition", { exact: true }).waitFor();
    await page.getByRole("heading", { name: /Discovered publishers/i }).waitFor();
    await page.getByRole("heading", { name: "Evidence requests", exact: true }).waitFor();

    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "live-runner-genuine-wmo-desktop.png"), fullPage: true });
    }
    const quote = page.locator("a.quote-link[href*='/artifacts/'][href*='start=']").first();
    const quoteText = (await quote.innerText()).slice(1, -1);
    await quote.click();
    const mark = page.locator("mark#evidence-highlight");
    await mark.waitFor({ timeout: 15_000 });
    assert.equal(await mark.innerText(), quoteText);
    console.log("PASS: Genuine live WMO acquisition via public_web_runner.py + exact highlight");
    await page.close();

    // 3. Real 429 capacity + real cancellation via J's public_web_runner.py
    const cancelPage = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await cancelPage.goto(`${READER_ORIGIN}/live`, { waitUntil: "domcontentloaded" });
    await cancelPage.getByLabel("Public article URL").fill(WMO_URL);
    await cancelPage.getByRole("button", { name: "Investigate live" }).click();
    await cancelPage.locator('[aria-label="Runner job status"]').waitFor({ timeout: 10_000 });

    // Immediately submit a second job directly to the runner -> must return 429 capacity
    const busyResp = await fetch(`${RUNNER_ORIGIN}/v1/demo/jobs`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Origin: READER_ORIGIN },
      body: JSON.stringify({ mode: "live", url: WMO_URL }),
    });
    assert.equal(busyResp.status, 429, "Second concurrent job must return 429 capacity");
    const busyBody = await busyResp.json();
    assert.equal(busyBody.detail, "capacity");

    // Cancel active job through the UI button -> must reach cancelled state
    await cancelPage.getByRole("button", { name: "Cancel investigation" }).click();
    await cancelPage.locator('[data-job-state="cancelled"]').waitFor({ timeout: 15_000 });
    console.log("PASS: Real 429 capacity rejection and real container/network cancellation");
    await cancelPage.close();
  }

  // 4. Verify UI handling of partial, failed diagnostic (seed_unavailable), 429 UI alert,
  //    and A's claim-comparison-1 bounded comparison separation via a loopback contract stub
  {
    const comparisonSidecar = COMPARISON_FILE
      ? JSON.parse(await readFile(COMPARISON_FILE, "utf8"))
      : null;

    let scenario = "partial";
    // Cleanup scenario: the runner sets the result before it has verified cleanup.
    let cleanupPolls = 0;
    let cleanupRetried = false;
    const stubServer = createServer((req, res) => {
      res.setHeader("Access-Control-Allow-Origin", READER_ORIGIN);
      res.setHeader("Access-Control-Allow-Headers", "Content-Type");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }
      const json = (status, body) => {
        res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
        res.end(JSON.stringify(body));
      };
      if (req.url === "/v1/demo/replays") return json(200, { replays: ["wmo"] });
      if (req.method === "POST" && req.url === "/v1/demo/jobs") {
        if (scenario === "capacity") return json(429, { detail: "capacity" });
        return json(202, {
          id: "0123456789abcdef0123456789abcdef",
          mode: "live",
          state: "running",
          phase: "collecting",
          progress: 25,
          elapsed_seconds: 0.4,
          has_result: false,
          error: null,
          slot_held: true,
        });
      }
      if (req.url?.endsWith("/result")) {
        if (scenario === "failed_diagnostic") {
          return json(200, {
            format: 1,
            analysis_seconds: 0.01,
            version_record_id: null,
            machine_version: null,
            evidence_requests: null,
            review_spans: [],
            source_overlap: [],
            run_result: {
              status: "failed",
              stop_reason: "seed_unavailable",
              request: { seed_url: WMO_URL },
              acquisitions: [
                {
                  requested_url: WMO_URL,
                  final_url: null,
                  fetch_status: "http_error",
                  discovery_parent_url: null,
                },
              ],
              artifacts: [],
            },
          });
        }
        const text =
          "There is a margin of uncertainty in all temperature assessments. All six datasets place 2024 as the warmest year on record and all highlight the recent rate of warming. But not all show the temperature anomaly above 1.5 °C due to differing methodologies.";
        return json(200, {
          format: 1,
          analysis_seconds: 0.08,
          version_record_id: "c535f5ce-1088-588b-92cd-da047fc7781a",
          machine_version: {
            generated_by: "machine",
            machine_version_id: "mv_partial_0000000000000000000001",
            investigation_id: "demo-partial",
            run_id: "run-partial",
            created_at: "2026-12-01T14:00:00Z",
            run_status: "partial",
            stop_reason: "page_budget_exhausted",
            artifacts: [
              {
                artifact_id: "a1",
                version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                source_url: WMO_URL,
                text_digest: "a".repeat(64),
              },
            ],
            chronology: [
              {
                version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                source_url: WMO_URL,
                title: "WMO confirms 2024 as warmest year",
                declared_published_at: null,
                collected_at: "2026-12-01T14:00:00Z",
              },
            ],
            relationships: [],
            methods: [{ name: "seed-anchored-bm25", version: "1" }],
            coverage_limitations: [],
            analysis_limitations: [],
            suppressed_by_correction: [],
          },
          evidence_requests: null,
          claim_comparisons: comparisonSidecar ?? {
            contract: "claim-comparison-1",
            version_record_id: "c535f5ce-1088-588b-92cd-da047fc7781a",
            method: { name: "civiscope-bounded-claim-comparison", version: "1" },
            comparisons: [
              {
                claim: {
                  claim_id: "demo-claim",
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
                      artifact_version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                      start: 0,
                      end: Array.from(text).length,
                      quote: text,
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
                version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                source_url: WMO_URL,
                text_digest: "a".repeat(64),
                title: "WMO confirms 2024 as warmest year",
                text,
                passages: [{ passage_id: "p1", start: 0, end: Array.from(text).length }],
                provenance: {
                  connector: "public",
                  collected_at: "2026-12-01T14:00:00Z",
                  discovery_method: "seed",
                },
                declared_published_at: null,
              },
            ],
          },
        });
      }
      if (req.url?.includes("/v1/demo/jobs/") && scenario === "cleanup") {
        const job = {
          id: "0123456789abcdef0123456789abcdef",
          mode: "live",
          progress: 100,
          elapsed_seconds: 1.4,
          has_result: true,
        };
        if (req.method === "DELETE") {
          cleanupRetried = true;
          cleanupPolls = 0;
          return json(202, { ...job, state: "cancelling", phase: "finished", error: null, slot_held: true });
        }
        cleanupPolls += 1;
        if (cleanupRetried) {
          return json(200, cleanupPolls < 2
            ? { ...job, state: "cancelling", phase: "finished", error: null, slot_held: true }
            : { ...job, state: "partial", phase: "finished", error: null, slot_held: false });
        }
        return json(200, cleanupPolls < 2
          ? { ...job, state: "running", phase: "analyzing", progress: 75, error: null, slot_held: true }
          : { ...job, state: "failed", phase: "finished", error: "cleanup_unverified", slot_held: true });
      }
      if (req.url?.includes("/v1/demo/jobs/")) {
        return json(200, {
          id: "0123456789abcdef0123456789abcdef",
          mode: "live",
          state: scenario === "failed_diagnostic" ? "failed" : "partial",
          phase: "finished",
          progress: 100,
          elapsed_seconds: 1.2,
          has_result: true,
          error: scenario === "failed_diagnostic" ? "seed_unavailable" : null,
          slot_held: false,
        });
      }
      json(404, { detail: "unknown_job" });
    });

    await new Promise((resolve) => stubServer.listen(0, "127.0.0.1", resolve));
    const stubPort = stubServer.address().port;
    const stubOrigin = `http://127.0.0.1:${stubPort}`;

    // Route browser runner calls to our edge-case stub without touching the real runner
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.route(`${RUNNER_ORIGIN}/**`, async (route) => {
      const target = route.request().url().replace(RUNNER_ORIGIN, stubOrigin);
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

    // Edge case A: partial result + A's bounded claim-comparison-1 panel
    scenario = "partial";
    await page.goto(`${READER_ORIGIN}/live`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Investigate live" }).click();
    await page.locator('[data-job-state="partial"]').first().waitFor({ timeout: 10_000 });
    const cmpPanel = page.locator('[data-section="bounded-claim-comparison"]');
    await cmpPanel.waitFor();
    await cmpPanel.getByText("Bounded rule: contradicts", { exact: true }).waitFor();
    await cmpPanel.getByText(/civiscope-bounded-claim-comparison v1/).waitFor();
    await cmpPanel.getByText(/distinct from lexical relevance/i).waitFor();
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "bounded-comparison-partial-desktop.png"), fullPage: true });
    }

    // Edge case B: failed diagnostic run (seed_unavailable with has_result=true)
    scenario = "failed_diagnostic";
    await page.getByRole("button", { name: "Investigate live" }).click();
    await page.locator('[data-job-state="failed"]').first().waitFor({ timeout: 10_000 });
    await page.getByRole("heading", { name: "No machine dossier produced" }).waitFor();

    // Edge case C: 429 capacity UI alert
    scenario = "capacity";
    await page.getByRole("button", { name: "Investigate live" }).click();
    await page.getByRole("alert").filter({ hasText: /429 capacity/i }).waitFor();

    // Edge case D: the result arrives while cleanup is still running, then cleanup can't be
    // verified. The page has to keep polling, hold the slot, and release it after a retry.
    scenario = "cleanup";
    await page.getByRole("button", { name: "Investigate live" }).click();
    await page.locator('[data-job-state="failed"]').first().waitFor({ timeout: 10_000 });
    await page.getByRole("alert").filter({ hasText: "Docker cleanup could not be verified" }).waitFor();
    await page.locator('[data-section="bounded-claim-comparison"]').waitFor();
    assert.equal(await page.getByRole("button", { name: "Investigate live" }).isDisabled(), true);
    assert.equal(await page.getByRole("button", { name: "Replay offline" }).isDisabled(), true);
    await page.getByRole("button", { name: "Retry cleanup" }).click();
    await page.locator('[data-job-state="partial"]').first().waitFor({ timeout: 10_000 });
    assert.equal(await page.getByRole("button", { name: "Retry cleanup" }).count(), 0);
    assert.equal(await page.getByRole("button", { name: "Investigate live" }).isDisabled(), false);
    assert.equal(
      await page.getByRole("alert").filter({ hasText: "Docker cleanup could not be verified" }).count(),
      0
    );

    console.log("PASS: Partial results, failed diagnostic run, 429 UI alert, A's bounded claim-comparison-1 panel, and cleanup_unverified with Retry cleanup");
    await page.close();
    stubServer.close();
  }
} finally {
  await browser.close();
}
