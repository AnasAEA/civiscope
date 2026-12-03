import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

const standalone = join(import.meta.dirname, "../.next/standalone");
const screenshotDir = process.env.CIVISCOPE_DIRECTORY_SCREENSHOTS;
const fixtureDir = await mkdtemp(join(tmpdir(), "civiscope-directory-"));
const catalogPath = join(fixtureDir, "catalog.json");
const showcasePath = join(fixtureDir, "showcase.json");
const now = Math.floor(Date.now() / 1000);
const daysAgo = (days) => now - days * 86_400;
const stamp = new Date(daysAgo(65) * 1000).toISOString();
const id = (number) => number.toString(16).padStart(32, "0");
const transitTitle = "Who approved the metropolitan rail extension?";
const multilingualTitle = "Qualité de l’eau après les crues de Valence / 新しい河川調査と住民向けの水質報告 / تقرير جودة المياه بعد الفيضانات";
const duplicateUrl = "https://metrodesk.example.org/transport/rail-extension";
const catalogTitle = "The reservoir transfer decision and its published conditions";

const liveFixtures = [
  {
    id: id(2),
    visibility: "public_read",
    title: transitTitle,
    question: "The approved budget has been published. This dossier records the allocation and tender notice.",
    seed_url: duplicateUrl,
    publisher: "metrodesk.example.org",
    status: "complete",
    latest_version: 1,
    stored_articles: 5,
    open_request_count: 0,
    published_at: daysAgo(5),
    updated_at: daysAgo(5),
  },
  {
    id: id(5),
    visibility: "public_read",
    title: "Flood barrier inspection",
    seed_url: "https://coastdesk.example.org/briefings/flood-barrier",
  },
  {
    id: id(3),
    visibility: "public_open",
    title: multilingualTitle,
    question: "Les analyses d’eau ont-elles été publiées pour les communes en aval du fleuve ?",
    seed_url: "https://cuenca.example.org/agua/valencia",
    publisher: "cuenca.example.org",
    status: "partial",
    latest_version: 1,
    stored_articles: 2,
    open_request_count: 1,
    published_at: daysAgo(9),
  },
  {
    id: id(1),
    visibility: "public_open",
    title: transitTitle,
    question: "The city announced a rail extension in its transport plan. Which funding decision commits the money?",
    seed_url: duplicateUrl,
    publisher: "metrodesk.example.org",
    status: "complete",
    latest_version: 2,
    stored_articles: 8,
    open_request_count: 2,
    claim_request_count: 1,
    published_at: daysAgo(8),
    updated_at: daysAgo(1),
  },
  {
    id: id(4),
    visibility: "public_open",
    title: "Sea wall tender amendments",
    seed_url: "https://coastdesk.example.org/infrastructure/sea-wall",
    publisher: "coastdesk.example.org",
    status: "complete",
    latest_version: 3,
    stored_articles: 11,
    open_request_count: 0,
    published_at: daysAgo(55),
    updated_at: daysAgo(42),
  },
  {
    id: id(6),
    visibility: "private",
    title: "Private port audit",
    status: "complete",
    latest_version: 1,
    open_request_count: 9,
  },
  {
    id: id(7),
    title: "Undisclosed visibility",
    status: "complete",
    latest_version: 1,
  },
];

const sourceId = "av_" + "1".repeat(30);
const source = {
  id: sourceId,
  title: "Reservoir transfer statement",
  url: "https://www.gov.uk/government/publications/reservoir-transfer",
  publisher: "Environment Agency",
  collected_at: stamp,
  declared_at: null,
  policy: "public_web",
  discovery: "seed",
  text_digest: "sha256:" + "a".repeat(64),
};
const version = {
  number: 1,
  published_at: stamp,
  machine_id: "mv_" + "1".repeat(30),
  status: "partial",
  sources: [source],
  relationships: [],
  limitations: ["The signed authorization was unavailable when the source was collected."],
  corrections: [],
  requests: {
    contract: "evidence-request-1",
    items: [{ kind: "missing_primary_source", gap: "open", sources: [sourceId], candidates: [] }],
  },
};
const catalog = {
  contract: "civiscope-publication-1",
  investigations: [{
    slug: "reservoir-transfer",
    title: catalogTitle,
    question: "Which river flow conditions apply to the authorized water transfer?",
    summary: "A historical dossier on the water authority’s announcement and the missing signed decision.",
    versions: [version],
  }],
};
const showcase = {
  contract: "civiscope-fictional-showcase-1",
  material: "fictional",
  investigations: [{
    slug: "estuary-demo",
    title: "Tracking a claim through a fictional estuary",
    question: "How did different fictional publications describe the estuary?",
    summary: "A demonstration with fictional pages showing how coverage can differ between publishers.",
    versions: [{
      ...version,
      status: "complete",
      requests: null,
      sources: [{ ...source, publisher: "Info Région", url: "http://info-region.example/estuary" }],
    }],
  }],
};

async function reservePort() {
  const socket = createServer().listen(0, "127.0.0.1");
  await once(socket, "listening");
  const { port } = socket.address();
  await new Promise((resolve) => socket.close(resolve));
  return port;
}

async function assertNoOverflow(page) {
  const viewport = page.viewportSize().width;
  assert(await page.locator("main article").evaluateAll((cards, width) => cards.every((card) => {
    const bounds = card.getBoundingClientRect();
    return bounds.left >= 0 && bounds.right <= width && card.scrollWidth <= card.clientWidth;
  }), viewport), `A feed card overflowed the ${viewport}px viewport`);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
}

let child;
let browser;
try {
  await mkdir(join(standalone, "hosted", ".next"), { recursive: true });
  await cp(join(import.meta.dirname, "../.next/static"), join(standalone, "hosted/.next/static"), { recursive: true });
  await cp(join(import.meta.dirname, "../public"), join(standalone, "hosted/public"), { recursive: true });
  await writeFile(catalogPath, JSON.stringify(catalog));
  await writeFile(showcasePath, JSON.stringify(showcase));
  if (screenshotDir) await mkdir(screenshotDir, { recursive: true });

  const port = await reservePort();
  const origin = `http://127.0.0.1:${port}`;
  child = spawn(process.execPath, ["hosted/server.js"], {
    cwd: standalone,
    env: {
      ...process.env,
      HOSTNAME: "127.0.0.1",
      PORT: String(port),
      LIVE_CANONICAL_ORIGIN: "https://civiscope.cloud.run",
      CIVISCOPE_PUBLICATION_FILE: catalogPath,
      CIVISCOPE_FICTIONAL_SHOWCASE_FILE: showcasePath,
    },
    stdio: "inherit",
  });
  let ready = false;
  for (let attempt = 0; attempt < 60 && !ready; attempt++) {
    ready = await fetch(origin + "/healthz").then((response) => response.ok, () => false);
    if (!ready) await delay(100);
  }
  assert(ready, "Hosted server did not start");

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, reducedMotion: "reduce" });
  page.setDefaultTimeout(10_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  let response = { json: { investigations: liveFixtures } };
  let releaseLoading;
  const stalled = new Promise((resolve) => { releaseLoading = resolve; });
  let liveRequests = 0;
  await page.route("**/api/investigations/v1/demo/public/investigations", async (route) => {
    const currentResponse = response;
    liveRequests++;
    if (liveRequests === 1) await stalled;
    await route.fulfill(currentResponse);
  });

  await page.goto(origin + "/cases", { waitUntil: "domcontentloaded" });
  const feed = page.getByRole("region", { name: /^(Investigation feed|Updated in the last 30 days)$/ });
  const cards = feed.getByRole("article");
  await feed.getByText("Loading live investigations…", { exact: true }).waitFor();
  await feed.getByRole("link", { name: catalogTitle }).waitFor();
  assert.equal(await feed.locator('[aria-busy="true"]').count(), 1);
  releaseLoading();

  await feed.getByText("7 investigations", { exact: true }).waitFor();
  const openTransit = cards.nth(0);
  const readOnlyTransit = cards.nth(1);
  assert.equal(await openTransit.getByRole("heading").innerText(), transitTitle);
  assert.equal(await readOnlyTransit.getByRole("heading").innerText(), transitTitle);
  assert.equal(await openTransit.getByText("8 saved pages").count(), 1);
  assert.equal(await openTransit.getByText("2 open evidence requests").count(), 1);
  assert.equal(await openTransit.getByText("Open to contributions").count(), 1);
  assert.equal(await readOnlyTransit.getByText("Read-only").count(), 1);
  assert.equal(await readOnlyTransit.getByRole("link", { name: "Contribute evidence" }).count(), 0);
  assert.equal(await openTransit.getByRole("link", { name: "Read investigation" }).getAttribute("href"), `/investigations/${id(1)}?v=2`);
  assert.equal(await openTransit.getByRole("link", { name: "Contribute evidence" }).getAttribute("href"), `/investigations/${id(1)}?v=2&tab=evidence#evidence-requests`);
  assert.equal(await readOnlyTransit.getByRole("link", { name: "Read investigation" }).getAttribute("href"), `/investigations/${id(2)}?v=1`);
  const finished = cards.filter({ hasText: "Sea wall tender" });
  assert.equal(await finished.getByRole("link", { name: "Contribute evidence" }).count(), 0);
  const sparse = cards.filter({ hasText: "Flood barrier inspection" });
  assert.equal(await sparse.getByText("Date unavailable").count(), 1);
  assert.equal(await sparse.getByText("Collection status unavailable").count(), 1);
  assert.equal(await sparse.getByText(/saved pages|open evidence requests/).count(), 0);
  assert.equal(await page.getByText(/Private port audit|Undisclosed visibility/).count(), 0);
  assert.equal(await page.locator(`[href*="${id(6)}"], [href*="${id(7)}"]`).count(), 0);
  assert.equal(await page.locator('main a[href*="civiscope-live-web"]').count(), 0);
  assert.equal(await page.getByRole("main").getByRole("link", { name: "Start investigation" }).getAttribute("href"), "/investigations/new");

  const axe = createRequire(import.meta.url).resolve("axe-core/axe.min.js");
  for (const viewport of [{ width: 1440, height: 1100 }, { width: 390, height: 1000 }, { width: 320, height: 850 }]) {
    await page.setViewportSize(viewport);
    await assertNoOverflow(page);
    if (viewport.width === 320) continue;
    if (screenshotDir) {
      await page.screenshot({
        path: join(screenshotDir, viewport.width === 1440 ? "directory-desktop.png" : "directory-mobile.png"),
        animations: "disabled",
        fullPage: true,
      });
    }
    await page.addScriptTag({ path: axe });
    const violations = await page.evaluate(async () => (await window.axe.run({
      runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"],
    })).violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target }) => target) })));
    assert.deepEqual(violations, [], `Accessibility violations at ${viewport.width}px`);
  }

  const filters = page.getByRole("navigation", { name: "Filter investigations" });
  const search = page.getByRole("searchbox", { name: "Search investigations" });
  await filters.getByRole("link", { name: "Recent" }).click();
  await page.getByRole("heading", { name: "Updated in the last 30 days" }).waitFor();
  await page.getByText("3 investigations", { exact: true }).waitFor();
  await search.fill("qualite 新しい河川調査");
  await search.press("Enter");
  await page.waitForURL(/material=recent&q=/);
  await page.getByText("1 investigation", { exact: true }).waitFor();
  await page.getByRole("heading", { name: multilingualTitle }).waitFor();
  await filters.getByRole("link", { name: "Needs evidence" }).click();
  await page.waitForURL(/material=needs-evidence&q=/);
  await cards.getByRole("heading", { name: multilingualTitle }).waitFor();
  assert.equal(await cards.count(), 1);
  await page.goBack();
  await page.getByRole("heading", { name: "Updated in the last 30 days" }).waitFor();
  assert.equal(await search.inputValue(), "qualite 新しい河川調査");
  await page.getByRole("link", { name: "Clear search" }).click();
  await page.waitForURL("**/cases?material=recent");

  await page.goto(origin + "/cases?material=needs-evidence");
  await feed.getByText("3 investigations", { exact: true }).waitFor();
  const olderCase = cards.filter({ hasText: catalogTitle });
  assert.equal(await olderCase.getByText("Read-only").count(), 1);
  assert.equal(await olderCase.getByRole("link", { name: "Contribute evidence" }).count(), 0);
  await olderCase.getByRole("link", { name: "Read investigation" }).click();
  await page.waitForURL("**/cases/reservoir-transfer");
  await page.getByRole("heading", { level: 1, name: catalogTitle }).waitFor();
  await page.goto(origin + "/cases?material=fictional");
  await feed.getByText("1 investigation", { exact: true }).waitFor();
  assert.equal(await feed.getByText("Demo case, fictional sites").count(), 1);
  await page.goto(origin + "/cases?material=public&q=environment+agency");
  await feed.getByText("1 investigation", { exact: true }).waitFor();
  assert.equal(await feed.getByRole("heading", { name: catalogTitle }).count(), 1);
  await search.fill("no matching sources");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await feed.getByRole("heading", { name: "No investigations match" }).waitFor();
  await feed.getByRole("link", { name: "Show all investigations" }).click();
  await page.waitForURL("**/cases");
  await feed.getByText("7 investigations", { exact: true }).waitFor();

  response = { status: 503, json: { detail: "live_backend_unavailable" } };
  await page.reload();
  await feed.getByText("The live directory could not be loaded.").waitFor();
  await feed.getByRole("heading", { name: catalogTitle }).waitFor();
  response = { json: {} };
  await Promise.all([
    page.waitForResponse("**/api/investigations/v1/demo/public/investigations"),
    feed.getByRole("button", { name: "Retry live directory" }).click(),
  ]);
  await feed.getByText("The live directory could not be loaded.").waitFor();
  response = { json: { investigations: liveFixtures } };
  await feed.getByRole("button", { name: "Retry live directory" }).click();
  await feed.getByText("7 investigations", { exact: true }).waitFor();

  await writeFile(catalogPath, "{broken");
  await page.reload();
  await feed.getByText("The historical catalog could not be loaded.").waitFor();
  await feed.getByText("5 available investigations", { exact: true }).waitFor();
  await writeFile(catalogPath, JSON.stringify(catalog));
  await feed.getByRole("link", { name: "Reload catalog" }).click();
  await feed.getByText("7 investigations", { exact: true }).waitFor();

  await writeFile(catalogPath, JSON.stringify({ ...catalog, investigations: [] }));
  response = { json: { investigations: [] } };
  await page.goto(origin + "/cases?material=public");
  await feed.getByRole("heading", { name: "No investigations match" }).waitFor();
  assert.equal(await feed.getByText(/could not be loaded/).count(), 0);
  assert.deepEqual(errors, []);
  console.log("Public directory browser checks passed at 1440px, 390px and 320px.");
} finally {
  await browser?.close();
  if (child && child.exitCode === null && child.signalCode === null) {
    child.kill();
    await once(child, "exit");
  }
  await rm(fixtureDir, { force: true, recursive: true });
}
