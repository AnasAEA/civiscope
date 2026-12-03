import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * Reader regressions from K's #180 review, on archived analyzer output:
 * - every claim-comparison row of the #162 CPI V2 bundle (10 rows, 7 without a request) is reachable,
 *   with semantic and deterministic methods kept apart (frozen production V1 stays rule-only);
 * - the fallback notice shows when the version has no evidence requests at all;
 * - V2 -> V1 -> V2 with a delayed V1 answer never shows V1 data under the V2 selection;
 * - exact-passage clicks bring the saved copy into view;
 * - dossier tabs follow the ARIA tabs keyboard pattern and the graph has no axe violations.
 *
 * Fixtures are derived from the archived bundles (see fixtures/derive-archived-reader-fixture.mjs).
 * Every check runs and reports on its own, so one run lists all failures.
 */

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = join(here, "..", "..");
const hostedRoot = join(webRoot, "hosted");
const standaloneDir = join(hostedRoot, ".next", "standalone");
const shotsDir = process.env.READER_SHOTS_DIR || "";

const JOB_CPI = "1620000000000000000000000000c0a2";
const JOB_FALLBACK = "1620000000000000000000000000fa11";
const JOB_DETERMINISTIC = "1620000000000000000000000000d371";
const JOB_SEARCH = "16200000000000000000000000005ea2";

async function loadFixture(name) {
  const raw = await readFile(join(here, "fixtures", name), "utf8");
  return JSON.parse(raw).bundle;
}

function summaryFor(id, title, bundles) {
  return {
    id,
    mode: "live",
    state: "complete",
    phase: "finished",
    progress: 100,
    elapsed_seconds: 18,
    has_result: true,
    error: null,
    slot_held: false,
    visibility: "public_open",
    can_contribute: true,
    can_manage_visibility: false,
    latest_version: bundles.length,
    directory: { title, question: null, publisher: "abc7.com" },
    versions: bundles.map((bundle, index) => ({
      version: index + 1,
      version_record_id: bundle.version_record_id,
      machine_version_id: bundle.machine_version.machine_version_id,
      evidence_request_id: null,
      submitted_url: index === 0 ? null : "https://www.cbsnews.com/news/october-cpi-report-elevated-inflation/",
      contributed_by: "owner",
      created_at: 1764750000 + index * 600,
    })),
  };
}

async function startHostedServer() {
  await cp(join(hostedRoot, ".next", "static"), join(standaloneDir, "hosted", ".next", "static"), {
    recursive: true,
    force: true,
  });
  await cp(join(hostedRoot, "public"), join(standaloneDir, "hosted", "public"), {
    recursive: true,
    force: true,
  });
  const catalogFile = join(standaloneDir, "test-reader-regressions-catalog.json");
  await writeFile(catalogFile, JSON.stringify({ contract: "civiscope-publication-1", investigations: [] }), "utf8");
  const port = 37600 + Math.floor(Math.random() * 1000);
  const child = spawn("node", ["hosted/server.js"], {
    cwd: standaloneDir,
    env: {
      ...process.env,
      PORT: String(port),
      HOSTNAME: "127.0.0.1",
      NODE_ENV: "production",
      CIVISCOPE_PUBLICATION_FILE: catalogFile,
      HOSTED_CITIZEN_ENABLED: "true",
      HOSTED_FIREBASE_PROJECT_ID: "demo-civiscope",
      HOSTED_FIREBASE_WEB_API_KEY: "AIzaSyDemoKeyForReaderRegression123",
      HOSTED_FIREBASE_AUTH_DOMAIN: "demo-civiscope.firebaseapp.com",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099",
      HOSTED_LIVE_DEV_GATEWAY_ORIGIN: "http://127.0.0.1:8787",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const origin = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 60; i++) {
    try {
      const response = await fetch(`${origin}/healthz`);
      if (response.ok) return { child, origin };
    } catch {
      // wait for the standalone server
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  child.kill();
  throw new Error("Hosted standalone server did not become ready");
}

const results = [];
async function check(name, fn) {
  try {
    await fn();
    results.push({ name, ok: true });
    console.log(`PASS ${name}`);
  } catch (error) {
    results.push({ name, ok: false, error: error instanceof Error ? error.message : String(error) });
    console.log(`FAIL ${name}: ${error instanceof Error ? error.message.split("\n")[0] : error}`);
  }
}

async function shot(page, name, fullPage = false) {
  if (!shotsDir) return;
  await page.screenshot({ path: join(shotsDir, name), fullPage });
}

async function expandAllGroups(page) {
  const buttons = page.getByRole("button", { name: /Show \d+ more requests? in this group/i });
  for (let guard = 0; guard < 20 && (await buttons.count()) > 0; guard++) {
    await buttons.first().click();
  }
}

async function main() {
  if (shotsDir) await mkdir(shotsDir, { recursive: true });
  const v1 = await loadFixture("cpi-162-v1.archived-redacted.json");
  const v2 = await loadFixture("cpi-162-v2.archived-redacted.json");
  const frozen = await loadFixture("cpi-prod-deterministic-v1.archived-redacted.json");
  const fallback = {
    ...frozen,
    evidence_requests: { ...frozen.evidence_requests, requests: [] },
    claim_comparisons: { ...frozen.claim_comparisons, comparisons: [] },
    comparison_profile: {
      requested: "semantic",
      used: "deterministic",
      fallback: "ModelUnavailable: missing evaluated model bundle",
    },
  };
  assert.equal(v2.claim_comparisons.comparisons.length, 10, "archived #162 CPI V2 must hold ten comparison rows");
  const v2ClaimIds = v2.claim_comparisons.comparisons.map((row) => row.claim.claim_id).sort();
  const v2Unbound = v2.claim_comparisons.comparisons.filter((row) => row.claim.request_id === null);
  assert.equal(v2Unbound.length, 7);
  const unboundSupports = v2Unbound.filter((row) => row.status === "supports").map((row) => row.claim.claim_id);
  assert.equal(unboundSupports.length, 2);

  // Shape of the search-compatible analyzer (G2): same claim-comparison-1 contract, a new method
  // fingerprint, one saved page found by search, and one contradiction. Derived from archived V2
  // so every comparison span still matches its saved text.
  const SEARCH_PAGE = v2.run_result.artifacts.find((a) => a.version_id.startsWith("av_bd5181d")).version_id;
  const CONTRADICTED_CLAIM = "clm_4c887acb33702553b8027d9731193804";
  const searchVariant = structuredClone(v2);
  searchVariant.claim_comparisons.method = { ...v2.claim_comparisons.method, version: "5-0123456789ab" };
  for (const artifact of searchVariant.run_result.artifacts) {
    if (artifact.version_id === SEARCH_PAGE) artifact.provenance.discovery_method = "search_index";
  }
  const contradicted = searchVariant.claim_comparisons.comparisons.find((row) => row.claim.claim_id === CONTRADICTED_CLAIM);
  contradicted.status = "contradicts";
  contradicted.reason = "semantic_contradiction";
  Object.assign(contradicted.evidence[1], { relationship: "contradicts", reason: "semantic_contradiction" });

  // Synthetic fetch attempts for the browser check. The archived bundle is exercised separately.
  const graphAcquisitions = searchVariant.run_result.acquisitions.filter((item) => item.fetch_status === "fetched");
  const parent = graphAcquisitions.find((item) => item.artifact_version_id === SEARCH_PAGE);
  const linkedUrl = "https://linked-fetch.example.org/report";
  parent.outgoing_links = [{ url: linkedUrl }];
  const graphFailures = [
    { requested_url: "https://failed-search.example.org/report", discovery_method: "search_index", discovery_parent_url: "https://index.example.org/search" },
    { requested_url: "https://unknown-discovery.example.org/report", discovery_parent_url: parent.final_url },
    { requested_url: "https://missing-link.example.org/report", discovery_method: "hyperlink", discovery_parent_url: parent.final_url },
    { requested_url: linkedUrl, discovery_method: "hyperlink", discovery_parent_url: parent.final_url },
  ];
  searchVariant.run_result.acquisitions = [
    ...graphAcquisitions,
    ...graphFailures.map((failure) => ({ ...failure, fetch_status: "http_error" })),
  ];

  const summaries = {
    [JOB_CPI]: summaryFor(JOB_CPI, "CPI archived analyzer replay (#162)", [v1, v2]),
    [JOB_SEARCH]: summaryFor(JOB_SEARCH, "CPI search-compatible analyzer shape", [searchVariant]),
    [JOB_FALLBACK]: summaryFor(JOB_FALLBACK, "CPI semantic fallback with no requests", [fallback]),
    [JOB_DETERMINISTIC]: summaryFor(JOB_DETERMINISTIC, "CPI frozen deterministic production V1", [frozen]),
  };
  const versionsByJob = {
    [JOB_CPI]: { 1: v1, 2: v2 },
    [JOB_FALLBACK]: { 1: fallback },
    [JOB_DETERMINISTIC]: { 1: frozen },
    [JOB_SEARCH]: { 1: searchVariant },
  };

  const { child, origin } = await startHostedServer();
  let serverErr = "";
  child.stderr.on("data", (chunk) => {
    serverErr += chunk.toString();
  });
  const browser = await chromium.launch();

  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));

    // Hold one version response until the test releases it (out-of-order delivery).
    let hold = null;
    await page.route(`${origin}/api/investigations/**`, async (route) => {
      const path = new URL(route.request().url()).pathname.replace("/api/investigations/v1/demo", "");
      const match = path.match(/^\/jobs\/([a-f0-9]{32})(?:\/(result|versions\/(\d)))?$/);
      if (!match || !summaries[match[1]]) {
        return route.fulfill({ status: 404, json: { detail: "unknown_job" } });
      }
      const [, jobId, suffix, versionText] = match;
      if (!suffix) return route.fulfill({ json: summaries[jobId] });
      const versions = versionsByJob[jobId];
      const version = suffix === "result" ? Object.keys(versions).length : Number(versionText);
      if (hold && hold.jobId === jobId && hold.version === version) {
        const current = hold;
        current.arrived();
        await current.released;
        // The client may have aborted this request meanwhile.
        return route.fulfill({ json: versions[version] }).catch(() => {});
      }
      return route.fulfill({ json: versions[version] });
    });

    const panels = page.locator('[data-section="bounded-claim-comparison"]');

    // F4: all ten archived rows reachable, two unbound supports labelled as model-assisted.
    await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=evidence`);
    await panels.first().waitFor({ timeout: 20_000 });
    await expandAllGroups(page);

    await check("F4 all ten archived #162 comparison rows are reachable", async () => {
      assert.equal(await panels.count(), 10, `rendered ${await panels.count()} of 10 comparison rows`);
      const shown = (await panels.evaluateAll((nodes) => nodes.map((node) => node.dataset.claimId ?? ""))).sort();
      assert.deepEqual(shown, v2ClaimIds);
    });

    await check("F4 unbound model-assisted supports keep their semantic labels", async () => {
      for (const claimId of unboundSupports) {
        const panel = page.locator(`[data-section="bounded-claim-comparison"][data-claim-id="${claimId}"]`);
        await panel.waitFor({ timeout: 2000 });
        assert.equal(await panel.getAttribute("data-comparison-profile"), "semantic");
        assert.match(await panel.innerText(), /Model-assisted: supports|Rule \+ model: supports/);
        assert.match(await panel.innerText(), /Compared claim:/);
        assert.equal(await panel.locator('[data-finding-origin="model_assisted"]').count() > 0, true);
      }
      assert.equal(await page.locator('[data-section="comparison-semantic-notice"]').count(), 1);
    });

    await check("Exact passage from an unbound model citation opens in view", async () => {
      const panel = page.locator(`[data-section="bounded-claim-comparison"][data-claim-id="${unboundSupports[0]}"]`);
      const finding = panel.locator('[data-finding-origin="model_assisted"]').first();
      const quote = (await finding.locator("blockquote").innerText()).trim().slice(1, -1);
      await finding.getByRole("link", { name: /Inspect exact passage/ }).click();
      const reader = page.locator('[data-section="saved-passage-reader"]');
      await reader.waitFor({ timeout: 3000 });
      assert.equal((await reader.locator("mark").allTextContents()).join(""), quote);
      await page.waitForTimeout(400);
      const mark = await reader.locator("mark").first().boundingBox();
      const viewport = page.viewportSize();
      assert.ok(mark && mark.y >= 0 && mark.y < viewport.height, `highlight at y=${mark?.y}, viewport ${viewport.height}`);
      await shot(page, "cpi-v2-unbound-semantic-reader-1440.png");
    });

    await check("Read exact passage on a request card opens in view", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=evidence`);
      const button = page.getByRole("button", { name: "Read exact passage" }).first();
      await button.waitFor({ timeout: 20_000 });
      await button.click();
      const reader = page.locator('[data-section="saved-passage-reader"]');
      await reader.waitFor({ timeout: 3000 });
      await page.waitForTimeout(400);
      const box = await reader.boundingBox();
      const viewport = page.viewportSize();
      assert.ok(box && box.y < viewport.height, `reader top at y=${box?.y}, viewport ${viewport.height}`);
      const mark = await reader.locator("mark").first().boundingBox();
      assert.ok(mark && mark.y >= 0 && mark.y < viewport.height, `highlight at y=${mark?.y}`);
    });

    await check("Frozen production V1 stays deterministic (three rule rows, no semantic notice)", async () => {
      await page.goto(`${origin}/investigations/${JOB_DETERMINISTIC}?v=1&tab=evidence`);
      await panels.first().waitFor({ timeout: 20_000 });
      await expandAllGroups(page);
      assert.equal(await panels.count(), 3);
      assert.equal(await page.locator('[data-comparison-profile="deterministic"]').count(), 3);
      assert.equal(await page.locator('[data-section="comparison-semantic-notice"]').count(), 0);
      assert.equal(await page.locator('[data-finding-origin="model_assisted"]').count(), 0);
      assert.equal(await page.getByText(/Model-assisted/).count(), 0);
    });

    await check("Completeness: settled claims counted, model assistance labelled, nothing settled without evidence", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
      const panel = page.locator('[data-section="investigation-completeness"]');
      await panel.waitFor();
      assert.equal(await panel.getAttribute("data-stage"), "partly_settled");
      assert.equal(await panel.getAttribute("data-settled"), "3");
      assert.equal(await panel.getAttribute("data-compared"), "10");
      await panel.getByText("3 of them with model assistance", { exact: false }).waitFor();
      await panel.getByRole("button", { name: "Show 6 more claims" }).click();
      const settled = panel.locator('[data-claim-settlement="settled"]');
      assert.equal(await settled.count(), 3);
      assert.equal(await settled.getByText("Model-assisted", { exact: true }).count(), 3);
      assert.equal(await panel.locator('[data-claim-settlement="open"]').count(), 7);

      await page.goto(`${origin}/investigations/${JOB_DETERMINISTIC}?v=1`);
      await panel.waitFor();
      assert.equal(await panel.getAttribute("data-stage"), "examined");
      assert.equal(await panel.getAttribute("data-settled"), "0");
      assert.equal(await panel.getAttribute("data-compared"), "3");
      assert.equal(await panel.getByText("Model-assisted", { exact: true }).count(), 0);

      await page.goto(`${origin}/investigations/${JOB_FALLBACK}?v=1`);
      await panel.waitFor();
      assert.equal(await panel.getAttribute("data-stage"), "not_assessed");
      await panel.getByText("only the rules compared claims", { exact: false }).waitFor();
    });

    await check("Search-shaped analyzer: every status shown, search finds kept apart from support", async () => {
      await page.goto(`${origin}/investigations/${JOB_SEARCH}?v=1&tab=evidence`);
      await panels.first().waitFor({ timeout: 20_000 });
      // No fingerprint check: a new method version still reads as the semantic profile.
      assert.equal(await page.locator('[data-section="comparison-semantic-notice"]').count(), 1);
      assert.equal(await panels.count() >= 7, true);
      // Unbound rows (supports, contradiction, abstentions) are on screen without any expanding.
      for (const row of searchVariant.claim_comparisons.comparisons.filter((r) => r.claim.request_id === null)) {
        const panel = page.locator(`[data-section="bounded-claim-comparison"][data-claim-id="${row.claim.claim_id}"]`);
        assert.equal(await panel.isVisible(), true, `${row.claim.claim_id} (${row.status}) is not displayed`);
      }
      const contradiction = page.locator(`[data-section="bounded-claim-comparison"][data-claim-id="${CONTRADICTED_CLAIM}"]`);
      assert.match(await contradiction.innerText(), /contradicts/i);
      await expandAllGroups(page);
      assert.equal(await panels.count(), 10);

      const searchFinds = page.locator(`li[data-discovery-method="search_index"]`);
      assert.ok((await searchFinds.count()) > 0, "no finding cites the search-found page");
      const searchSupport = page
        .locator('[data-section="bounded-claim-comparison"][data-claim-id="clm_df5a8ea0d35d46a60f8206f54db56902"]')
        .locator('li[data-discovery-method="search_index"][data-finding-origin="model_assisted"]')
        .first();
      assert.match(await searchSupport.innerText(), /Found via search/);
      assert.match(
        await searchSupport.locator('[data-field="search-discovery-note"]').innerText(),
        /not checked whether this source is independent/
      );
      // A support from a page that was not found by search carries no search label.
      const linkedSupport = page
        .locator('[data-section="bounded-claim-comparison"][data-claim-id="clm_809427ac7d5a86ba2853931e9555f06b"]')
        .locator('[data-finding-origin="model_assisted"]')
        .first();
      assert.equal(await linkedSupport.getAttribute("data-discovery-method"), null);
      assert.doesNotMatch(await linkedSupport.innerText(), /Found via search/);
      await searchSupport.scrollIntoViewIfNeeded();
      await shot(page, "search-shaped-found-via-search-1440.png");

      await page.getByRole("tab", { name: /Overview/ }).click();
      const node = page.locator(`[data-node-id="node:${SEARCH_PAGE}"]`);
      await node.waitFor({ timeout: 3000 });
      assert.match((await node.getAttribute("aria-label")) ?? "", /found via search/);
    });

    await check("Failed fetches share the same provenance in the graph and accessible list", async () => {
      await page.goto(`${origin}/investigations/${JOB_SEARCH}?v=1`);
      const graph = page.locator('[data-section="evidence-graph"]');
      const inspector = graph.locator('[data-section="graph-inspector"]');
      const legend = graph.getByRole("button", { name: /^Observed hyperlink/ });
      await legend.waitFor();
      const paths = graph.locator('path[data-edge-kind="observed_hyperlink"]');
      assert.equal(await legend.innerText(), `Observed hyperlink (${await paths.count()})`);
      assert.match(await legend.getAttribute("title"), /recorded in a collected page/);
      const linkedTooltip = paths.locator("title").filter({ hasText: "Linked (not retrieved)" });
      assert.equal(await linkedTooltip.count(), 1);
      const description = (await linkedTooltip.textContent()).split(". The parent page")[0];
      assert.match(description, /Stock Analysis|US consumer prices/i);
      assert.match(description, /→ linked-fetch\.example\.org$/);

      const labels = ["found via search", "discovery unconfirmed", "discovery unconfirmed", "found via link"];
      for (const [index, failure] of graphFailures.entries()) {
        const node = graph.locator(`[data-node-id="unreachable:${index}"]`);
        assert.ok((await node.getAttribute("aria-label")).includes(labels[index]));
        await node.press("Enter");
        const details = await inspector.innerText();
        assert.ok(details.includes(failure.requested_url));
        assert.ok(details.includes(labels[index]));
        if (index === 3) assert.ok(details.includes(description), details);
        else assert.match(details, /connected edges \(0\)/i);
      }
      await shot(page, "graph-recorded-parent.png");

      await graph.getByRole("button", { name: "Accessible list" }).click();
      const list = graph.getByRole("list", { name: "Graph nodes" });
      for (const [index, failure] of graphFailures.entries()) {
        const details = await list.locator(`[data-node-id="unreachable:${index}"]`).innerText();
        assert.ok(details.includes(failure.requested_url));
        assert.ok(details.includes(labels[index]));
        assert.equal(details.includes(description), index === 3);
      }
      assert.match(await list.locator(`[data-node-id="node:${SEARCH_PAGE}"]`).innerText(), /found via search/);
      await shot(page, "graph-accessible-list.png");
      await legend.click();
      assert.equal(await list.getByText(description, { exact: true }).count(), 0);
    });

    await check("Fallback notice shows with zero evidence requests (Evidence Needed and Methodology)", async () => {
      await page.goto(`${origin}/investigations/${JOB_FALLBACK}?v=1&tab=evidence`);
      await page.getByText("No open evidence requests were generated for this version.").waitFor({ timeout: 20_000 });
      await page.locator('[data-section="comparison-fallback-notice"]').first().waitFor({ timeout: 2000 });
      assert.match(
        await page.locator('[data-section="comparison-fallback-notice"]').first().innerText(),
        /ModelUnavailable: missing evaluated model bundle/
      );
      await page.getByRole("tab", { name: /Methodology/ }).click();
      await page.locator('[data-section="comparison-fallback-notice"]').first().waitFor({ timeout: 2000 });
      await shot(page, "fallback-empty-requests-methodology-1440.png");
    });

    // F2: V2 -> V1 -> V2 with V1 delivered last.
    await check("F2 delayed V1 answer cannot replace the selected V2 dossier", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=sources`);
      const heading = (count) => page.getByRole("heading", { name: `Saved public pages (${count})` });
      await heading(7).waitFor({ timeout: 20_000 });
      const timeline = page.locator('[data-section="version-timeline"]');
      const first = timeline.getByRole("button", { name: /^V1\b/ });
      const second = timeline.getByRole("button", { name: /^V2\b/ });

      let release;
      let arrived;
      const v1Arrived = new Promise((resolve) => {
        arrived = resolve;
      });
      hold = {
        jobId: JOB_CPI,
        version: 1,
        arrived,
        released: new Promise((resolve) => {
          release = resolve;
        }),
      };
      const aborted = [];
      const onFailed = (request) => {
        if (request.url().endsWith("/versions/1")) aborted.push(request.failure()?.errorText ?? "failed");
      };
      page.on("requestfailed", onFailed);
      try {
        await first.click();
        await v1Arrived;
        await Promise.all([page.waitForResponse((r) => r.url().endsWith("/versions/2")), second.click()]);
        await heading(7).waitFor();
        release();
        await page.waitForTimeout(600);
        assert.equal(await second.getAttribute("aria-pressed"), "true", "V2 must stay selected");
        assert.equal(await first.getAttribute("aria-pressed"), "false");
        assert.equal(await heading(5).count(), 0, "V1's five saved pages replaced the V2 dossier");
        await heading(7).waitFor({ timeout: 1000 });
        const workspace = page.locator('[data-section="dossier-workspace"]');
        assert.equal(await workspace.getAttribute("data-version-record-id"), v2.version_record_id);
        assert.match(await page.locator('[data-section="investigation-header"]').innerText(), /Version 2/);
        assert.ok(aborted.length > 0, "the superseded V1 request was not cancelled");
        assert.match(new URL(page.url()).searchParams.get("v") ?? "", /^2$/);
      } finally {
        hold = null;
        release?.();
        page.off("requestfailed", onFailed);
      }
      await shot(page, "version-race-v2-kept-1440.png", true);
    });

    await check("F2 citations and comparisons follow the displayed version", async () => {
      await page.getByRole("tab", { name: /Evidence Needed/ }).click();
      await panels.first().waitFor({ timeout: 3000 });
      await expandAllGroups(page);
      const recordIds = await panels.evaluateAll((nodes) => [...new Set(nodes.map((n) => n.dataset.versionRecordId ?? ""))]);
      assert.deepEqual(recordIds, [v2.version_record_id]);
      // The V2 seed artifact set, not V1's, backs every cited span.
      const v2Artifacts = new Set(v2.run_result.artifacts.map((a) => a.version_id));
      const cited = await page.locator('[data-section="bounded-claim-comparison"] code').allTextContents();
      for (const id of cited.filter((text) => text.startsWith("av_"))) {
        assert.ok(v2Artifacts.has(id), `${id} is not a V2 artifact`);
      }
    });

    // Dossier tabs keyboard pattern and graph accessibility.
    await check("Dossier tabs: arrow keys, Home/End and tabpanel", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
      const overview = page.getByRole("tab", { name: /Overview & Graph/ });
      await overview.waitFor({ timeout: 20_000 });
      await overview.focus();
      await page.keyboard.press("ArrowRight");
      const evidence = page.getByRole("tab", { name: /Evidence Needed/ });
      assert.equal(await evidence.getAttribute("aria-selected"), "true");
      assert.equal(await evidence.evaluate((node) => document.activeElement === node), true);
      assert.equal(await overview.getAttribute("tabindex"), "-1");
      await page.keyboard.press("End");
      const methodology = page.getByRole("tab", { name: /Methodology/ });
      assert.equal(await methodology.getAttribute("aria-selected"), "true");
      await page.keyboard.press("ArrowRight");
      assert.equal(await overview.getAttribute("aria-selected"), "true", "ArrowRight on the last tab wraps");
      await page.keyboard.press("Home");
      assert.equal(await overview.getAttribute("aria-selected"), "true");
      const panel = page.getByRole("tabpanel");
      assert.equal(await panel.count(), 1);
      const labelledBy = await panel.getAttribute("aria-labelledby");
      assert.equal(labelledBy, await overview.getAttribute("id"));
      assert.equal(await overview.getAttribute("aria-controls"), await panel.getAttribute("id"));
    });

    await check("Evidence graph has no axe violations (names, nested interactive)", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
      await page.locator('[data-section="evidence-graph"]').waitFor({ timeout: 20_000 });
      await page.addScriptTag({ content: axe.source });
      const violations = await page.evaluate(async () => {
        const result = await window.axe.run(document, {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
        });
        return result.violations.map(({ id, nodes }) => `${id} x${nodes.length}`);
      });
      assert.deepEqual(violations, []);
      const names = await page
        .locator('[data-section="evidence-graph"] [role="button"][data-node-id]')
        .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("aria-label") ?? ""));
      assert.ok(names.length > 0 && names.every((name) => name.length > 0 && !name.includes("…")));
      await shot(page, "cpi-v2-overview-graph-1440.png");
    });

    await check("Mobile 390 px evidence view has no page overflow", async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=evidence`);
      await panels.first().waitFor({ timeout: 20_000 });
      await expandAllGroups(page);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 1, `horizontal overflow ${overflow}px`);
      await shot(page, "cpi-v2-evidence-390.png", true);
      await page.setViewportSize({ width: 1440, height: 900 });
    });

    await check("No uncaught page errors", async () => {
      assert.deepEqual(pageErrors, []);
    });
  } finally {
    await browser.close();
    child.kill();
  }

  const failed = results.filter((item) => !item.ok);
  console.log(`\n${results.length - failed.length}/${results.length} reader regression checks passed`);
  if (failed.length > 0) {
    if (serverErr) console.error(serverErr.slice(-2000));
    for (const item of failed) console.error(`- ${item.name}\n  ${item.error}`);
    process.exit(1);
  }
}

await main();
