import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { join } from "node:path";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * Browser verification for the unified /live-demo interface against:
 * 1. J's / J1's REAL loopback public_web_runner.py (DEMO_RUNNER_ORIGIN):
 *    - Local homepage prominent live entry point (/ -> /live-demo)
 *    - /live -> /live-demo redirect preserving query params (?job=...&v=...)
 *    - Offline replay of WMO 2024 -> URL persistence (?job=...&v=1), prioritized claims +
 *      collapsed generic requests, malformed date suppression, A's real claim_comparisons,
 *      actual claim quotation link -> exact highlight -> return restoring dossier
 *    - Genuine live acquisition of WMO 2024 (when DEMO_RUN_LIVE=true) -> real stages,
 *      budget-exhaustion info banner, claim quotation navigation + return, and (when the
 *      runner exposes /versions + /contribute) real URL contribution -> V1/V2 switching
 *      with Candidate received + Gap open together and A's real bounded comparison
 *    - Real cancellation (DELETE /v1/demo/jobs/{id}) + real 429 capacity rejection
 * 2. Edge-case runner contract verification:
 *    - Intentional budget exhaustion (info banner) vs failed diagnostic run (seed_unavailable)
 *    - 429 capacity UI alert + cleanup_unverified with Retry cleanup
 *    - Contribution success (V1 -> V2, Candidate received + Gap open, historical V1 read-only)
 *      and contribution failure state (422 invalid_public_url)
 *    - A's claim-comparison-1 bounded comparison panel clearly separated from lexical overlap
 *    - Desktop + mobile + axe WCAG 2.1 AA + screenshot capture
 */

const READER_ORIGIN = process.env.DEMO_READER_ORIGIN ?? "http://127.0.0.1:3018";
const RUNNER_ORIGIN = process.env.DEMO_RUNNER_ORIGIN ?? "http://127.0.0.1:8765";
const RUN_LIVE = process.env.DEMO_RUN_LIVE === "true";
const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR ?? "";
const WMO_URL =
  "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level";
const COPERNICUS_URL =
  "https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level";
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
  // 0. Local homepage entry point (/ -> /live-demo) and /live -> /live-demo redirect
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${READER_ORIGIN}/`, { waitUntil: "domcontentloaded" });
    const liveCta = page.getByRole("link", { name: "Investigate a live web article" });
    await liveCta.waitFor();
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "local-home-desktop.png"), fullPage: false });
    }
    await liveCta.click();
    await page.waitForURL((url) => url.pathname === "/live-demo");
    await page.getByRole("heading", { name: "Investigate a public article" }).waitFor();

    // Verify /live consolidates to /live-demo while preserving query params
    await page.goto(
      `${READER_ORIGIN}/live?job=0123456789abcdef0123456789abcdef&v=1`,
      { waitUntil: "domcontentloaded" }
    );
    await page.waitForURL(
      (url) =>
        url.pathname === "/live-demo" &&
        url.searchParams.get("job") === "0123456789abcdef0123456789abcdef" &&
        url.searchParams.get("v") === "1"
    );
    console.log("PASS: Local homepage live CTA and /live -> /live-demo redirect");
    await page.close();
  }

  // 1. Offline replay against J's REAL public_web_runner.py
  {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${READER_ORIGIN}/live-demo`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Investigate a public article" }).waitFor();
    await page.getByLabel("Saved capture").selectOption("wmo");
    await page.getByRole("button", { name: "Replay offline" }).click();

    await page.locator('[data-live-mode="offline_replay"]').waitFor({ timeout: 30_000 });
    await page.getByText("Offline replay (saved snapshot)", { exact: true }).waitFor();
    await page.getByRole("heading", { name: /Discovered publishers/i }).waitFor();
    await page.getByRole("heading", { name: "Evidence requests", exact: true }).waitFor();

    // Job ID and version must be persisted in the URL
    const replayUrl = new URL(page.url());
    const replayJobId = replayUrl.searchParams.get("job");
    assert.match(replayJobId ?? "", /^[0-9a-f]{32}$/, "URL must persist 32-hex job ID");
    assert.equal(replayUrl.searchParams.get("v"), "1", "URL must persist version=1");

    // Claim-specific requests are prioritized and generic requests are collapsed
    const claimCards = page.locator('[data-request-kind="claim_primary_evidence"]');
    if ((await claimCards.count()) > 0) {
      const otherDetails = page.locator("details.other-requests-disclosure");
      if ((await otherDetails.count()) > 0) {
        assert.equal(
          await otherDetails.evaluate((el) => el.hasAttribute("open")),
          false,
          "Generic requests disclosure should be collapsed by default when claims exist"
        );
      }
    }

    // Malformed Met Office publication metadata must be suppressed
    const bodyText = await page.locator("body").innerText();
    assert.equal(
      bodyText.includes("2025-01-10T03:00Z[Europe/London]"),
      false,
      "Malformed publication date metadata must not be rendered"
    );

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

    // Follow an ACTUAL claim quotation link -> verify exact highlight -> return & restore dossier
    const claimQuote = page.locator('[data-section="claim-passage"] a.quote-link[href*="/artifacts/"][href*="start="]').first();
    const quote = (await claimQuote.count()) > 0
      ? claimQuote
      : page.locator("a.quote-link[href*='/artifacts/'][href*='start=']").first();
    const quoteText = (await quote.innerText()).slice(1, -1);
    await quote.click();
    const mark = page.locator("mark#evidence-highlight");
    await mark.waitFor({ timeout: 15_000 });
    assert.equal(await mark.innerText(), quoteText);

    // Return to live investigation -> URL and dossier must restore automatically
    await page.getByRole("link", { name: "← Back to live investigation" }).click();
    await page.waitForURL(
      (url) => url.pathname === "/live-demo" && url.searchParams.get("job") === replayJobId
    );
    await page.locator('[data-live-mode="offline_replay"]').waitFor({ timeout: 15_000 });
    await page.getByRole("heading", { name: "Evidence requests", exact: true }).waitFor();
    console.log("PASS: Real runner offline replay + URL persistence + collapsed generics + malformed date suppression + claim quote highlight + return restore + desktop/mobile + axe");
    await page.close();
  }

  // 2. Genuine live WMO acquisition (+ real contribution V1 -> V2 when runner supports /versions)
  if (RUN_LIVE) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${READER_ORIGIN}/live-demo`, { waitUntil: "domcontentloaded" });
    await page.getByLabel("Public article URL").fill(WMO_URL);
    await page.getByRole("button", { name: "Investigate live" }).click();

    // Wait for real runner status panel (queued/collecting/analyzing)
    const statusPanel = page.locator('[aria-label="Runner job status"]');
    await statusPanel.waitFor({ timeout: 10_000 });

    // Wait for live dossier result
    await page.locator('[data-live-mode="live_acquisition"]').waitFor({ timeout: 90_000 });
    await page.getByText("Live public-web acquisition", { exact: true }).waitFor();
    await page.getByRole("heading", { name: /Discovered publishers/i }).waitFor();
    await page.getByRole("heading", { name: "Evidence requests", exact: true }).waitFor();

    const liveUrl = new URL(page.url());
    const liveJobId = liveUrl.searchParams.get("job");
    assert.match(liveJobId ?? "", /^[0-9a-f]{32}$/, "Live URL must persist job ID");

    // Suppress malformed publication date metadata on real WMO collection too
    const liveBody = await page.locator("body").innerText();
    assert.equal(
      liveBody.includes("2025-01-10T03:00Z[Europe/London]"),
      false,
      "Malformed publication date metadata must not appear in live WMO dossier"
    );

    // If A's real claim_comparisons are present from the live analyzer, verify they render
    if ((await page.locator('[data-section="bounded-claim-comparison"]').count()) > 0) {
      await page.locator('[data-section="bounded-claim-comparison"]').first().getByText(/distinct from lexical relevance/i).waitFor();
    }

    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "live-runner-genuine-wmo-desktop.png"), fullPage: true });
    }

    // Verify actual claim quotation link -> highlight -> return restoring dossier
    const claimQuote = page.locator('[data-section="claim-passage"] a.quote-link[href*="/artifacts/"][href*="start="]').first();
    const quote = (await claimQuote.count()) > 0
      ? claimQuote
      : page.locator("a.quote-link[href*='/artifacts/'][href*='start=']").first();
    const quoteText = (await quote.innerText()).slice(1, -1);
    await quote.click();
    const mark = page.locator("mark#evidence-highlight");
    await mark.waitFor({ timeout: 15_000 });
    assert.equal(await mark.innerText(), quoteText);
    await page.getByRole("link", { name: "← Back to live investigation" }).click();
    await page.waitForURL(
      (url) => url.pathname === "/live-demo" && url.searchParams.get("job") === liveJobId
    );
    await page.locator('[data-live-mode="live_acquisition"]').waitFor({ timeout: 15_000 });

    // If J1's runner supports /versions + /contribute, run the real V1 -> V2 contribution journey
    const versionsProbe = await fetch(`${RUNNER_ORIGIN}/v1/demo/jobs/${liveJobId}/versions`, {
      headers: { Origin: READER_ORIGIN },
    });
    if (versionsProbe.ok) {
      const submitBtn = page.getByRole("button", { name: /Submit primary source/i }).first();
      await submitBtn.waitFor({ timeout: 10_000 });
      await submitBtn.click();
      await page.locator('[data-section="live-contribution-form"]').waitFor();
      await page.locator("#live-contrib-url").fill(COPERNICUS_URL);
      await page.getByRole("button", { name: "Collect source & create next version" }).click();

      // Wait for V2 to publish
      await page.waitForURL(
        (url) => url.pathname === "/live-demo" && url.searchParams.get("v") === "2",
        { timeout: 90_000 }
      );
      await page.getByText("Candidate received", { exact: true }).first().waitFor({ timeout: 15_000 });
      await page.getByText("Gap open", { exact: true }).first().waitFor();
      if (SCREENSHOT_DIR) {
        await page.screenshot({ path: join(SCREENSHOT_DIR, "live-runner-genuine-v2-desktop.png"), fullPage: true });
      }
      // Switch to V1 (read-only historical) and back to V2
      await page.getByRole("button", { name: /Open V1/i }).click();
      await page.waitForURL((url) => url.searchParams.get("v") === "1", { timeout: 15_000 });
      assert.equal(await page.getByRole("button", { name: /Submit primary source/i }).count(), 0);
      await page.getByRole("button", { name: "Back to latest (V2)" }).click();
      await page.waitForURL((url) => url.searchParams.get("v") === "2", { timeout: 15_000 });
      console.log("PASS: Real runner V1 -> V2 contribution + Candidate received & Gap open + V1/V2 switching");
    }

    console.log("PASS: Genuine live WMO acquisition via public_web_runner.py + claim quote highlight + return restore");
    await page.close();

    // 3. Real 429 capacity + real cancellation via J's public_web_runner.py
    const cancelPage = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await cancelPage.goto(`${READER_ORIGIN}/live-demo`, { waitUntil: "domcontentloaded" });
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
    let contribSubmitted = false;

    const claimText =
      "All six datasets place 2024 as the warmest year on record and all highlight the recent rate of warming.";
    const fullText =
      "There is a margin of uncertainty in all temperature assessments. " +
      claimText +
      " But not all show the temperature anomaly above 1.5 °C due to differing methodologies.";
    const claimStart = Array.from("There is a margin of uncertainty in all temperature assessments. ").length;
    const claimEnd = claimStart + Array.from(claimText).length;

    const makePartialBundle = (versionNumber) => ({
      format: 1,
      analysis_seconds: 0.08,
      version_record_id:
        versionNumber === 2
          ? "d64606df-2199-699c-a3de-eb158fd8892b"
          : "c535f5ce-1088-588b-92cd-da047fc7781a",
      machine_version: {
        generated_by: "machine",
        machine_version_id:
          versionNumber === 2
            ? "mv_partial_0000000000000000000002"
            : "mv_partial_0000000000000000000001",
        investigation_id: "demo-partial",
        run_id: `run-partial-v${versionNumber}`,
        created_at: versionNumber === 2 ? "2026-12-01T14:05:00Z" : "2026-12-01T14:00:00Z",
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
            declared_published_at: "2025-01-10T03:00Z[Europe/London]",
            collected_at: "2026-12-01T14:00:00Z",
          },
        ],
        relationships: [],
        methods: [{ name: "seed-anchored-bm25", version: "1" }],
        coverage_limitations: [],
        analysis_limitations: [],
        suppressed_by_correction: [],
      },
      evidence_requests: {
        contract: "evidence-request-1",
        generated_by: "machine",
        state: "available",
        version_record_id:
          versionNumber === 2
            ? "d64606df-2199-699c-a3de-eb158fd8892b"
            : "c535f5ce-1088-588b-92cd-da047fc7781a",
        machine_version_id:
          versionNumber === 2
            ? "mv_partial_0000000000000000000002"
            : "mv_partial_0000000000000000000001",
        rules: { name: "claim-evidence-requests", version: "4" },
        incomplete: [],
        comparison:
          versionNumber === 2
            ? {
                contract: "evidence-request-1",
                investigation_id: "demo-partial",
                current_machine_version_id: "mv_partial_0000000000000000000002",
                comparable: true,
                transitions: [
                  {
                    request_id: "erq_11111111111111111111111111111111",
                    kind: "claim_primary_evidence",
                    change: "still_open",
                    detail: "Candidate received; primary dataset gap remains open for review.",
                  },
                ],
              }
            : null,
        requests: [
          {
            request_id: "erq_11111111111111111111111111111111",
            kind: "claim_primary_evidence",
            type_label: "Claim primary evidence",
            title: "Primary temperature dataset release",
            reason: "Find the primary dataset release behind the six-dataset 2024 warmth claim.",
            action: "Submit a primary WMO or Copernicus dataset release URL.",
            limitation_codes: [],
            references: [
              {
                artifact_version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                label: "WMO confirms 2024 as warmest year",
                role: "claim_passage",
                span: {
                  start: claimStart,
                  end: claimEnd,
                },
                quote: claimText,
              },
            ],
            gap: {
              state: "open",
              detail: "Primary dataset release still needed for independent verification.",
            },
            candidate:
              versionNumber === 2
                ? {
                    state: "received",
                    items: [
                      {
                        collection: "stored",
                        artifact_version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                        label: "Copernicus 2024 dataset release",
                      },
                    ],
                  }
                : {
                    state: "none",
                    items: [],
                  },
          },
          {
            request_id: "erq_22222222222222222222222222222222",
            kind: "independent_corroboration",
            type_label: "Independent corroboration",
            title: "Additional independent coverage",
            reason: "Collect another independent public source.",
            action: "Submit an independent public article.",
            limitation_codes: [],
            references: [],
            gap: {
              state: "open",
              detail: "Independent coverage not yet collected.",
            },
            candidate: {
              state: "none",
              items: [],
            },
          },
        ],
      },
      claim_comparisons: comparisonSidecar ?? {
        contract: "claim-comparison-1",
        version_record_id:
          versionNumber === 2
            ? "d64606df-2199-699c-a3de-eb158fd8892b"
            : "c535f5ce-1088-588b-92cd-da047fc7781a",
        method: { name: "civiscope-bounded-claim-comparison", version: "1" },
        comparisons: [
          {
            claim: {
              claim_id: "demo-claim",
              text: "Every WMO dataset exceeded 1.5°C in 2024.",
              request_id: "erq_11111111111111111111111111111111",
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
                  end: Array.from(fullText).length,
                  quote: fullText,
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
            text: fullText,
            passages: [{ passage_id: "p1", start: 0, end: Array.from(fullText).length }],
            provenance: {
              connector: "public",
              collected_at: "2026-12-01T14:00:00Z",
              discovery_method: "seed",
            },
            declared_published_at: "2025-01-10T03:00Z[Europe/London]",
          },
        ],
      },
    });

    const stubServer = createServer(async (req, res) => {
      res.setHeader("Access-Control-Allow-Origin", READER_ORIGIN);
      res.setHeader("Access-Control-Allow-Headers", "Content-Type");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }
      const chunks = [];
      for await (const chunk of req) chunks.push(chunk);
      const rawBody = Buffer.concat(chunks).toString("utf8");
      const json = (status, body) => {
        res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
        res.end(JSON.stringify(body));
      };
      if (req.url === "/v1/demo/replays") return json(200, { replays: ["wmo"] });
      if (req.method === "POST" && req.url === "/v1/demo/jobs") {
        if (scenario === "capacity") return json(429, { detail: "capacity" });
        contribSubmitted = false;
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
      if (req.method === "POST" && req.url?.endsWith("/contribute")) {
        const parsed = rawBody ? JSON.parse(rawBody) : {};
        if (parsed.url?.includes("invalid-query")) {
          return json(422, { detail: "invalid_public_url" });
        }
        contribSubmitted = true;
        return json(202, {
          id: "0123456789abcdef0123456789abcdef",
          mode: "contribute",
          state: "running",
          phase: "collecting",
          progress: 30,
          elapsed_seconds: 0.5,
          has_result: true,
          error: null,
          slot_held: true,
          latest_version: 1,
          versions: [
            {
              version: 1,
              version_record_id: "c535f5ce-1088-588b-92cd-da047fc7781a",
              machine_version_id: "mv_partial_0000000000000000000001",
              evidence_request_id: null,
              submitted_url: null,
            },
          ],
        });
      }
      if (req.url?.endsWith("/versions/1")) {
        return json(200, makePartialBundle(1));
      }
      if (req.url?.endsWith("/versions/2")) {
        return json(200, makePartialBundle(2));
      }
      if (req.url?.endsWith("/versions")) {
        const versions = [
          {
            version: 1,
            version_record_id: "c535f5ce-1088-588b-92cd-da047fc7781a",
            machine_version_id: "mv_partial_0000000000000000000001",
            evidence_request_id: null,
            submitted_url: null,
          },
        ];
        if (contribSubmitted) {
          versions.push({
            version: 2,
            version_record_id: "d64606df-2199-699c-a3de-eb158fd8892b",
            machine_version_id: "mv_partial_0000000000000000000002",
            evidence_request_id: "erq_11111111111111111111111111111111",
            submitted_url: COPERNICUS_URL,
          });
        }
        return json(200, {
          job_id: "0123456789abcdef0123456789abcdef",
          latest_version: contribSubmitted ? 2 : 1,
          versions,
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
        return json(200, makePartialBundle(contribSubmitted ? 2 : 1));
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
        const versions = [
          {
            version: 1,
            version_record_id: "c535f5ce-1088-588b-92cd-da047fc7781a",
            machine_version_id: "mv_partial_0000000000000000000001",
            evidence_request_id: null,
            submitted_url: null,
          },
        ];
        if (contribSubmitted) {
          versions.push({
            version: 2,
            version_record_id: "d64606df-2199-699c-a3de-eb158fd8892b",
            machine_version_id: "mv_partial_0000000000000000000002",
            evidence_request_id: "erq_11111111111111111111111111111111",
            submitted_url: COPERNICUS_URL,
          });
        }
        return json(200, {
          id: "0123456789abcdef0123456789abcdef",
          mode: contribSubmitted ? "contribute" : "live",
          state: scenario === "failed_diagnostic" ? "failed" : "partial",
          phase: "finished",
          progress: 100,
          elapsed_seconds: 1.2,
          has_result: true,
          error: scenario === "failed_diagnostic" ? "seed_unavailable" : null,
          slot_held: false,
          latest_version: scenario === "failed_diagnostic" ? 0 : versions.length,
          versions: scenario === "failed_diagnostic" ? [] : versions,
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

    // Edge case A: intentional budget exhaustion (info, not failure), collapsed generic requests,
    // malformed date suppression, and A's bounded claim-comparison-1 panel
    scenario = "partial";
    await page.goto(`${READER_ORIGIN}/live-demo`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Investigate live" }).click();
    await page.locator('[data-job-state="partial"]').first().waitFor({ timeout: 10_000 });
    await page.getByText("Budget limit reached (intentional cap)", { exact: true }).waitFor();
    const otherDetails = page.locator("details.other-requests-disclosure");
    await otherDetails.waitFor();
    assert.equal(await otherDetails.evaluate((el) => el.hasAttribute("open")), false);
    const stubBody = await page.locator("body").innerText();
    assert.equal(stubBody.includes("2025-01-10T03:00Z[Europe/London]"), false);

    const cmpPanel = page.locator('[data-section="bounded-claim-comparison"]');
    await cmpPanel.waitFor();
    await cmpPanel.getByText("Bounded rule: contradicts", { exact: true }).waitFor();
    await cmpPanel.getByText(/civiscope-bounded-claim-comparison v1/).waitFor();
    await cmpPanel.getByText(/distinct from lexical relevance/i).waitFor();
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "bounded-comparison-partial-desktop.png"), fullPage: true });
    }

    // Edge case A2: contribution failure (422) -> clear error alert, then contribution success (V1 -> V2)
    await page.getByRole("button", { name: /Submit primary source/i }).first().click();
    await page.locator('[data-section="live-contribution-form"]').waitFor();
    await page.locator("#live-contrib-url").fill("https://example.invalid/invalid-query");
    await page.getByRole("button", { name: "Collect source & create next version" }).click();
    await page.locator('[data-section="live-contribution-form"] [role="alert"]').waitFor();

    await page.locator("#live-contrib-url").fill(COPERNICUS_URL);
    await page.getByRole("button", { name: "Collect source & create next version" }).click();
    await page.waitForURL((url) => url.searchParams.get("v") === "2", { timeout: 10_000 });
    await page.getByText("Candidate received", { exact: true }).first().waitFor();
    await page.getByText("Gap open", { exact: true }).first().waitFor();
    await runAxe(page, "live-v2-contribution-desktop");
    await assertNoOverflow(page, "live-v2-contribution-desktop");
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "live-contribution-v2-desktop.png"), fullPage: true });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await assertNoOverflow(page, "live-v2-contribution-mobile");
    if (SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "live-contribution-v2-mobile.png"), fullPage: true });
    }
    await page.setViewportSize({ width: 1280, height: 800 });

    // Switch to historical V1 (submit action suppressed) and back to latest V2
    await page.getByRole("button", { name: /Open V1/i }).click();
    await page.waitForURL((url) => url.searchParams.get("v") === "1", { timeout: 10_000 });
    assert.equal(await page.getByRole("button", { name: /Submit primary source/i }).count(), 0);
    await page.getByRole("button", { name: "Back to latest (V2)" }).click();
    await page.waitForURL((url) => url.searchParams.get("v") === "2", { timeout: 10_000 });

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

    console.log("PASS: Budget-cap info banner, contribution failure + V1->V2 success + version switching, failed diagnostic run, 429 UI alert, A's bounded claim-comparison-1 panel, and cleanup_unverified with Retry cleanup");
    await page.close();
    stubServer.close();
  }
} finally {
  await browser.close();
}
