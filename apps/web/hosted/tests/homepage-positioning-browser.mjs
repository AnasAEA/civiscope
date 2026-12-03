import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * Homepage positioning: a hero for any reader, start-first actions where the form exists, the three stages
 * in order under a plain heading, community organizers as one use case further down, a journey that says it
 * is invented, a hero that fills the first screen, and the same layout rules at 1440, 390 and 320 px.
 * Runs on the standalone reader build (`pnpm build:hosted`), first as the canonical single-origin site,
 * then as a reader-only build that has no /investigations/new.
 *
 * CIVISCOPE_SCREENSHOT_DIR saves screenshots. CIVISCOPE_HOMEPAGE_SHOWCASE_FILE swaps the small inline
 * showcase for a real exported fictional showcase, for screenshots that look like the deployed site.
 */

const standalone = join(import.meta.dirname, "../.next/standalone");
const screenshotDir = process.env.CIVISCOPE_SCREENSHOT_DIR || "";
const fixtureDir = await mkdtemp(join(tmpdir(), "civiscope-homepage-"));
const catalogPath = join(fixtureDir, "catalog.json");
const showcasePath = join(fixtureDir, "showcase.json");

const HEADLINE = "Go beyond the headline. Discover what the evidence says.";
const LEAD = "Investigate news articles, uncover missing context, compare sources and explore what remains uncertain. Help others build a clearer picture by contributing evidence.";
const STAGES = ["understand", "verify", "contribute"];

const stamp = "2026-10-01T09:00:00Z";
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
    title: "The reservoir transfer decision and its published conditions",
    question: "Which river flow conditions apply to the authorized water transfer?",
    summary: "A historical dossier on the water authority's announcement and the missing signed decision.",
    versions: [version],
  }],
};
const inlineShowcase = {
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

async function startServer(extraEnv) {
  const port = await reservePort();
  const origin = `http://127.0.0.1:${port}`;
  const child = spawn(process.execPath, ["hosted/server.js"], {
    cwd: standalone,
    env: {
      ...process.env,
      HOSTNAME: "127.0.0.1",
      PORT: String(port),
      CIVISCOPE_PUBLICATION_FILE: catalogPath,
      CIVISCOPE_FICTIONAL_SHOWCASE_FILE: showcasePath,
      LIVE_CANONICAL_ORIGIN: "",
      ...extraEnv,
    },
    stdio: "inherit",
  });
  let ready = false;
  for (let attempt = 0; attempt < 80 && !ready; attempt++) {
    ready = await fetch(origin + "/healthz").then((response) => response.ok, () => false);
    if (!ready) await delay(100);
  }
  assert(ready, "Hosted server did not start");
  const exited = once(child, "exit");
  return {
    origin,
    stop: async () => {
      if (child.exitCode === null && child.signalCode === null) child.kill("SIGTERM");
      await exited;
    },
  };
}

async function shot(page, name, fullPage = true) {
  if (!screenshotDir) return;
  if (fullPage) {
    // Photos load lazily, so walk down the page once before a full-page capture.
    const scrollY = await page.evaluate(() => window.scrollY);
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    for (let y = 0; y < height; y += 600) {
      await page.evaluate((top) => window.scrollTo(0, top), y);
      await delay(40);
    }
    await page.waitForFunction(() => [...document.images].every((image) => image.complete));
    await page.evaluate((top) => window.scrollTo(0, top), scrollY);
  }
  await page.screenshot({ path: join(screenshotDir, name), fullPage, animations: "disabled" });
}

/** Names what sticks out when the page is wider than the window, so a failure says where to look. */
async function assertNoOverflow(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth ? [] :
    [...document.querySelectorAll("body *")]
      .filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest(".sr-only"))
      .filter((e) => !e.parentElement || e.parentElement.getBoundingClientRect().right <= innerWidth + 1)
      .slice(0, 3).map((e) => `${e.tagName}.${String(e.className?.baseVal ?? e.className).slice(0, 80)}`));
  assert.equal(wide.length, 0, `${label} overflows: ${wide.join(", ")}`);
}

/** The hero starts at the top edge, under the header, and is at least as tall as the window. */
async function assertHeroFillsScreen(page, label) {
  const { top, height, viewport } = await page.locator('section[aria-labelledby="hero-title"]').evaluate((node) =>
    ({ top: node.getBoundingClientRect().top + window.scrollY, height: node.getBoundingClientRect().height, viewport: innerHeight }));
  assert.equal(top, 0, `${label}: the hero must start at the top edge, not ${top} px below it`);
  assert(height >= viewport, `${label}: the hero (${height} px) must fill the ${viewport} px window`);
}

async function runAxe(page, label) {
  await page.addScriptTag({ content: axe.source });
  const results = await page.evaluate(() => window.axe.run(document));
  const bad = results.violations.filter((v) => ["critical", "serious"].includes(v.impact ?? ""));
  assert.equal(bad.length, 0, `axe on ${label}: ${bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`).join("; ")}`);
}

async function heroActions(page) {
  return page.locator('[data-section="hero-actions"] a').evaluateAll((links) =>
    links.map((link) => ({ text: link.textContent?.trim(), href: link.getAttribute("href") })));
}

let server;
let browser;
try {
  await mkdir(join(standalone, "hosted", ".next"), { recursive: true });
  await cp(join(import.meta.dirname, "../.next/static"), join(standalone, "hosted/.next/static"), { recursive: true });
  await cp(join(import.meta.dirname, "../public"), join(standalone, "hosted/public"), { recursive: true });
  const showcaseFile = process.env.CIVISCOPE_HOMEPAGE_SHOWCASE_FILE;
  await writeFile(catalogPath, JSON.stringify(catalog));
  await writeFile(showcasePath, showcaseFile ? await readFile(showcaseFile, "utf8") : JSON.stringify(inlineShowcase));
  if (screenshotDir) await mkdir(screenshotDir, { recursive: true });

  browser = await chromium.launch();

  // 1. The canonical single-origin site, where /investigations/new is served.
  server = await startServer({ LIVE_CANONICAL_ORIGIN: "https://civiscope.cloud.run" });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  page.setDefaultTimeout(10_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/investigations/**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ investigations: [] }) }));

  await page.goto(server.origin + "/", { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { level: 1, name: HEADLINE, exact: true }).waitFor();
  assert.equal(await page.title(), "Civiscope | Go beyond the headline. Discover what the evidence says.");
  assert.equal((await page.locator('[data-section="hero-lead"]').innerText()).replace(/\s+/g, " ").trim(), LEAD);
  // The hero speaks to any reader: it doesn't assume they run or belong to a group.
  const hero = await page.locator('section[aria-labelledby="hero-title"]').innerText();
  assert.doesNotMatch(hero, /\b(group|community|members|organi[sz]er)/i);

  // Starting is the main action, browsing the second one.
  assert.deepEqual(await heroActions(page), [
    { text: "Start an investigation", href: "/investigations/new" },
    { text: "Browse investigations", href: "/cases" },
  ]);
  assert.deepEqual(
    await page.locator('[data-section="closing-actions"] a').evaluateAll((links) => links.map((link) => link.getAttribute("href"))),
    ["/investigations/new", "/cases"],
  );
  await page.getByText("Reading investigations needs no account. You sign in to start one or to add a source.").waitFor();
  // Neither earlier hero is left.
  assert.equal(await page.getByText("Trace a story across the pages that pick it up.").count(), 0);
  assert.equal(await page.getByText("Before your group shares a story, see what it rests on.").count(), 0);

  // Understand, Verify, Contribute, in that order, each with what the reader gets out of it.
  const stages = page.locator('[data-section="home-stages"] ol > li');
  assert.deepEqual(await stages.evaluateAll((items) => items.map((item) => item.dataset.stage)), STAGES);
  for (let index = 0; index < STAGES.length; index++) {
    assert.match(await stages.nth(index).innerText(), /You get: /);
  }
  await page.getByRole("heading", { level: 2, name: "Understand, verify, contribute" }).waitFor();
  // A plain section heading above the cards, not a second photo hero right under the video.
  assert.equal(await page.locator('[data-section="home-stages"] img, [data-section="home-stages"] picture').count(), 0);
  assert(await page.locator("#stages-title").evaluate((title) =>
    Boolean(title.compareDocumentPosition(title.closest("section").querySelector("ol")) & Node.DOCUMENT_POSITION_FOLLOWING)),
  "The stages heading must come before the cards");
  await assertHeroFillsScreen(page, "home 1440x900");
  assert.match(await page.locator('[data-section="home-limits"]').innerText(), /does not decide what is true/);

  // Organizers are one use case further down: after the pillars, the demo material and the general use cases.
  const order = await page.evaluate(() => ["home-stages", "home-use-cases", "home-journey"]
    .map((name) => document.querySelector(`[data-section="${name}"]`)?.getBoundingClientRect().top ?? -1));
  assert(order.every((top) => top >= 0) && order[0] < order[1] && order[1] < order[2], `Unexpected section order: ${order}`);
  const tourTop = await page.locator("#tour-title").evaluate((node) => node.getBoundingClientRect().top);
  assert(tourTop < order[1], "Use cases must come after the product tour");

  // The journey says it is invented before its first step, and follows the three stages.
  const journey = page.locator('[data-section="home-journey"]');
  await journey.getByText("Use case: keeping a community informed", { exact: true }).waitFor();
  await journey.getByText("Illustrative example", { exact: true }).waitFor();
  const disclaimer = journey.locator('[data-section="journey-disclaimer"]');
  assert.match(await disclaimer.innerText(), /invented to show the steps\. This is not a real investigation/);
  const steps = journey.getByRole("list", { name: "Steps in the example" }).locator(":scope > li");
  assert.equal(await steps.count(), 6);
  assert(await disclaimer.evaluate((node, first) => Boolean(node.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING),
    await steps.first().elementHandle()), "The disclaimer must come before the first step");
  assert.deepEqual(
    await journey.locator("[data-stage]").evaluateAll((chips) => [...new Set(chips.map((chip) => chip.dataset.stage))]),
    STAGES,
  );
  await journey.getByRole("heading", { name: "What Nadia gets" }).waitFor();
  await journey.getByRole("heading", { name: "Why Tomás contributes" }).waitFor();

  // No usage figures, partners or percentages in the positioning sections.
  const positioning = await page.locator('#hero-title, [data-section="hero-actions"], [data-section="home-stages"], [data-section="home-journey"], #who-title ~ *')
    .evaluateAll((nodes) => nodes.map((node) => node.textContent ?? "").join(" "));
  assert.doesNotMatch(positioning, /\d+\s*%|\d[\d,.]*\s+(users|citizens|groups|communities|investigations|members|partners)\b/i);
  assert.doesNotMatch(positioning, /partner(ed|ship)|trusted by|used by/i);

  // Use cases for any reader, with community organizers as one of them.
  await page.getByRole("heading", { level: 2, name: "How people use it" }).waitFor();
  assert.deepEqual(
    await page.locator("#who-title ~ dl dt").allInnerTexts(),
    ["Before you share a story.", "When you keep a community informed.", "When you know where the evidence is.", "When you report on or study a story."],
  );
  assert.equal(
    await page.locator('[data-section="home-use-cases"]').getByRole("link", { name: "Find investigations that need evidence" }).getAttribute("href"),
    "/cases",
  );

  // The tour lists what the recording covers, stage by stage.
  const chapters = page.getByRole("list", { name: "In this recording" }).locator("li");
  assert.equal(await chapters.count(), 4);
  assert.match(await chapters.first().textContent(), /Understand/);

  await assertNoOverflow(page, "home 1440");
  await runAxe(page, "home 1440");
  await shot(page, "home-1440.png");
  await page.locator("#stages-title").scrollIntoViewIfNeeded();
  await shot(page, "home-1440-stages.png", false);
  await page.locator("#journey-title").scrollIntoViewIfNeeded();
  await shot(page, "home-1440-journey.png", false);

  for (const [width, height] of [[1920, 1080], [768, 1024], [1024, 768]]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => window.scrollTo(0, 0));
    await assertHeroFillsScreen(page, `home ${width}x${height}`);
    await assertNoOverflow(page, `home ${width}`);
    await shot(page, `home-${width}x${height}-hero.png`, false);
  }

  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.getByRole("heading", { level: 1, name: HEADLINE, exact: true }).waitFor();
    await assertHeroFillsScreen(page, `home ${width}x844`);
    await assertNoOverflow(page, `home ${width}`);
    const boxes = await page.locator('[data-section="hero-actions"] a').evaluateAll((links) =>
      links.map((link) => link.getBoundingClientRect()).map((box) => ({ top: box.top, height: box.height, right: box.right })));
    assert(boxes.every((box) => box.height >= 44), `Hero actions must be at least 44 px tall at ${width} px`);
    assert(boxes.every((box) => box.right <= width), `Hero actions must fit in ${width} px`);
    assert(boxes[0].top <= boxes[1].top, `Start must come first at ${width} px`);
    await shot(page, `home-${width}-hero.png`, false);
    await shot(page, `home-${width}.png`);
  }
  assert.deepEqual(errors, []);
  await page.close();
  await server.stop();

  // 2. A reader-only build has no start form, so it never links to one and reading stays first.
  server = await startServer({});
  const reader = await browser.newPage({ viewport: { width: 1280, height: 800 }, reducedMotion: "reduce" });
  reader.setDefaultTimeout(10_000);
  await reader.goto(server.origin + "/", { waitUntil: "domcontentloaded" });
  await reader.getByRole("heading", { level: 1, name: HEADLINE, exact: true }).waitFor();
  const readerActions = await heroActions(reader);
  assert.deepEqual(readerActions[0], { text: "Browse investigations", href: "/cases" });
  assert.equal(readerActions[1]?.text, "Open the demo case");
  assert.equal(await reader.locator('a[href="/investigations/new"]').count(), 0);
  await reader.getByText("The demo case uses fictional websites, labelled on every page.").waitFor();
  await assertNoOverflow(reader, "reader home 1280");
  await shot(reader, "home-reader-1280-hero.png", false);
  await reader.close();

  console.log("Homepage positioning passed: hero and actions, hero fills the first screen, three stages under a plain heading, labelled journey, audiences, tour chapters, 1920 to 320 px layout, axe, reader-only fallback.");
} finally {
  await browser?.close();
  await server?.stop();
  await rm(fixtureDir, { recursive: true, force: true });
}
