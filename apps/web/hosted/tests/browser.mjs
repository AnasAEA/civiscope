import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

const [input, output, image = "civiscope-reader:local", reference] = process.argv.slice(2);
assert(input && output, "Provide a local real publication catalog and a screenshot directory.");
const catalog = JSON.parse(readFileSync(input, "utf8"));
const entry = catalog.investigations[0];
assert(entry?.slug && entry.versions.length === 1);
const version = entry.versions[0];
mkdirSync(output, { recursive: true });
const directory = mkdtempSync(join(tmpdir(), "civiscope-reader-"));
chmodSync(directory, 0o755);
const mounted = join(directory, "catalog.json");
const casePath = `/cases/${entry.slug}`;
let container;
let browser;
const headline = "Go beyond the headline. Follow the evidence.";

function docker(...args) {
  return execFileSync("docker", args, { encoding: "utf8", timeout: 45_000 }).trim();
}

function write(value) {
  const temp = join(directory, "catalog.tmp");
  writeFileSync(temp, JSON.stringify(value));
  renameSync(temp, mounted);
}

async function start(showcase = false) {
  const extra = showcase ? ["-e", "CIVISCOPE_FICTIONAL_SHOWCASE_FILE=/catalog/showcase.json"] : [];
  container = docker("run", "--rm", "-d", "-p", "127.0.0.1::8080",
    "--mount", `type=bind,source=${directory},target=/catalog,readonly`,
    "-e", "CIVISCOPE_PUBLICATION_FILE=/catalog/catalog.json", ...extra, image);
  const origin = `http://${docker("port", container, "8080/tcp")}`;
  for (let count = 0; count < 100; count++) {
    const health = await fetch(origin + "/healthz").catch(() => null);
    if (health?.ok) return origin;
    await delay(100);
  }
  throw new Error("Reader container did not become healthy");
}

function stop() {
  if (container) {
    docker("stop", container);
    container = undefined;
  }
}

async function waitForCatalog(origin, path, status, content = "") {
  for (let attempt = 0; attempt < 50; attempt++) {
    const response = await fetch(origin + path);
    const body = await response.text();
    if (response.status === status && body.includes(content)) return;
    await delay(100);
  }
  throw new Error(`Catalog change did not reach ${path}`);
}

async function editorialLayout(page) {
  await page.getByRole("heading", { name: headline, exact: true }).waitFor();
  await page.locator(".dossier-glimpse").waitFor();
  return page.evaluate(async () => {
    await document.fonts.ready;
    const hero = getComputedStyle(document.querySelector(".hero"));
    const title = getComputedStyle(document.querySelector(".hero-title"));
    const root = getComputedStyle(document.documentElement);
    return {
      columns: hero.gridTemplateColumns,
      gap: hero.columnGap,
      fontSize: title.fontSize,
      fontWeight: title.fontWeight,
      lineHeight: title.lineHeight,
      navy: root.getPropertyValue("--bg-canvas"),
      teal: root.getPropertyValue("--brand-teal"),
      sans: Boolean(root.getPropertyValue("--font-ibm-plex-sans")),
      mono: Boolean(root.getPropertyValue("--font-ibm-plex-mono")),
      noOverflow: document.documentElement.scrollWidth <= window.innerWidth,
    };
  });
}

try {
  write(catalog);
  let origin = await start();
  browser = await chromium.launch({ channel: process.env.CIVISCOPE_BROWSER_CHANNEL ?? "chrome" });
  const desktop = { width: 1280, height: 800 };
  const mobile = { width: 390, height: 844 };
  const narrow = { width: 320, height: 568 };
  const context = await browser.newContext({ viewport: desktop, reducedMotion: "reduce" });
  await context.route("**/*", (route) => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const capture = (file) => page.screenshot({ path: resolve(output, file), animations: "disabled" });

  await page.goto(origin);
  const desktopLayout = await editorialLayout(page);
  const preview = page.getByRole("figure", { name: `Preview of ${entry.title}` });
  await preview.getByText("Machine suggestion", { exact: true }).waitFor();
  await preview.getByText("Observed", { exact: true }).waitFor();
  assert.equal(await preview.getByRole("link", { name: "Open the investigation" }).getAttribute("href"), casePath);
  await page.getByRole("link", { name: entry.title, exact: true }).waitFor();
  await page.waitForFunction(() => {
    const logo = document.querySelector(".brand-mark");
    return logo?.complete && logo.naturalWidth > 0;
  });
  assert(await page.locator('link[rel="stylesheet"]').count() > 0);
  assert.equal(await page.locator("form").count(), 0);
  assert.equal(await page.getByText("Fictional case", { exact: true }).count(), 0);
  assert.equal(await page.getByText("Collection complete", { exact: true }).count(), 0);
  assert.equal(await page.getByText("Scoped crawl finished", { exact: true }).count(), 1);
  assert.equal(await page.getByRole("link", { name: "Civiscope", exact: true }).count(), 1);
  const emptyAnchors = await page.evaluate(() =>
    Array.from(document.querySelectorAll("a")).filter((a) =>
      !a.textContent?.trim() && !a.getAttribute("aria-label")
    ).length
  );
  assert.equal(emptyAnchors, 0, "Expected zero empty anchor elements");
  assert.equal(await page.locator('.cs-header a[href=""]').count(), 0);
  await capture("01-home-desktop.png");
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await page.keyboard.press("Tab");
  assert(await skip.evaluate((node) => node === document.activeElement));
  await capture("keyboard-1280.png");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.activeElement === document.getElementById("main"));
  await page.keyboard.press("Tab");
  assert(await page.evaluate(() => document.activeElement?.closest("main") !== null));
  await page.setViewportSize({ width: 1280, height: 800 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await capture("01b-home-1280x800.png");
  await page.setViewportSize(desktop);
  const nav = page.getByRole("navigation", { name: "Primary" });
  assert.equal(await nav.getByRole("link", { name: "Investigations" }).getAttribute("href"), "/cases");
  assert.equal(await nav.getByRole("link", { name: "How it works" }).getAttribute("href"), "/#how-it-works");
  assert.equal(await nav.getByRole("link", { name: "Mission & team" }).getAttribute("href"), "/mission");
  await page.getByRole("heading", { name: "Three kinds of statement, never blurred" }).waitFor();
  await page.getByRole("heading", { name: "What Civiscope can and cannot establish" }).waitFor();
  await page.locator("#evidence-discipline").scrollIntoViewIfNeeded();
  await capture("09-architecture-desktop.png");
  await page.locator("#boundaries").scrollIntoViewIfNeeded();
  await capture("10-boundaries-desktop.png");
  await nav.getByRole("link", { name: "Mission & team" }).click();
  await page.waitForURL("**/mission");
  await page.getByRole("heading", { level: 1, name: "Turning scattered public questions into transparent, evidence-linked dossiers" }).waitFor();
  assert.equal(await page.getByRole("link", { name: "Explore published investigations" }).getAttribute("href"), "/cases");
  await page.getByRole("heading", { name: "Anas Ait El Hadj" }).waitFor();
  await page.getByRole("heading", { name: "Salah Eddine Chahma" }).waitFor();
  await page.getByRole("heading", { name: "Abdel Kader El Houssami" }).waitFor();
  await page.getByRole("heading", { name: "Ilias El Marzouki" }).waitFor();
  await capture("07-mission-desktop.png");
  await page.locator("#team").scrollIntoViewIfNeeded();
  await capture("11-team-desktop.png");
  await page.setViewportSize({ width: 320, height: 844 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await page.setViewportSize(desktop);
  await page.goto(origin);
  await page.getByRole("link", { name: "Explore investigations", exact: true }).click();
  await page.waitForURL("**/#investigations");
  const listing = page.getByRole("region", { name: "Published investigations" });
  await listing.getByRole("heading", { name: entry.title }).waitFor();
  await capture("02-directory.png");
  await page.setViewportSize(narrow);
  const menu = page.getByRole("button", { name: "Menu", exact: true });
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  assert.equal(await nav.count(), 0);
  const header = await page.locator(".cs-header").boundingBox();
  assert(header && header.height <= 72, "Expected a single-row mobile header");
  assert.equal(await page.locator(".cs-header-meta").isVisible(), false);
  assert(await page.locator(".hosted-footer-context").isVisible());
  await menu.press("Enter");
  assert.equal(await menu.getAttribute("aria-expanded"), "true");
  await page.keyboard.press("Tab");
  assert(await nav.getByRole("link", { name: "Investigations" }).evaluate((node) => node === document.activeElement));
  await page.keyboard.press("Escape");
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  assert(await menu.evaluate((node) => node === document.activeElement));
  await menu.click();
  await nav.getByRole("link", { name: "Investigations" }).click();
  await page.waitForURL("**/cases");
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  await page.getByRole("heading", { level: 1, name: "Published investigations" }).waitFor();
  await page.getByRole("link", { name: entry.title, exact: true }).waitFor();
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await page.goto(origin);
  assert((await editorialLayout(page)).noOverflow);
  assert(await page.locator(".comparison-mobile").isVisible());
  assert.equal(await page.locator(".comparison-table-wrap").isVisible(), false);
  await capture("05-home-320.png");
  await page.setViewportSize(mobile);
  const mobileLayout = await editorialLayout(page);
  const previewTitle = await page.locator(".glimpse-link").boundingBox();
  assert(previewTitle && previewTitle.height >= 44, "Expected a 44px homepage preview link");
  assert(await page.locator(".comparison-mobile").isVisible());
  await capture("05-home-mobile.png");
  await menu.click();
  await nav.getByRole("link", { name: "How it works" }).click();
  await page.waitForURL("**/#how-it-works");
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  await page.waitForFunction(() =>
    document.getElementById("how-it-works").getBoundingClientRect().top >=
    document.querySelector(".cs-header").getBoundingClientRect().bottom);
  await menu.click();
  await capture("mobile-menu-390.png");
  await nav.getByRole("link", { name: "Mission & team" }).click();
  await page.waitForURL("**/mission");
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await capture("08-mission-mobile.png");
  await page.goto(origin);
  assert(desktopLayout.noOverflow && mobileLayout.noOverflow);
  assert(desktopLayout.sans && desktopLayout.mono && mobileLayout.sans && mobileLayout.mono);
  assert.equal(desktopLayout.columns.split(" ").length, 2);
  assert.equal(mobileLayout.columns.split(" ").length, 1);

  if (reference) {
    const baseline = new URL(reference);
    assert.equal(baseline.hostname, "127.0.0.1", "Use the local reference homepage");
    const original = await browser.newContext({ reducedMotion: "reduce" });
    await original.route("**/*", (route) => new URL(route.request().url()).origin === baseline.origin
      ? route.continue() : route.abort());
    const originalPage = await original.newPage();
    for (const [name, size, restored] of [["desktop", desktop, desktopLayout], ["mobile", mobile, mobileLayout]]) {
      await originalPage.setViewportSize(size);
      await originalPage.goto(reference);
      assert.deepEqual(restored, await editorialLayout(originalPage), `${name} editorial design`);
      await originalPage.screenshot({ path: resolve(output, `original-home-${name}.png`), animations: "disabled" });
    }
    await original.close();
    writeFileSync(resolve(output, "homepage-layout.json"), JSON.stringify({ desktop: desktopLayout, mobile: mobileLayout }, null, 2) + "\n");
  }

  await page.setViewportSize(desktop);
  await page.getByRole("link", { name: entry.title, exact: true }).click();
  await page.getByRole("heading", { name: entry.question }).waitFor();
  await page.getByText("Evidence requests are unavailable for this publication.").waitFor();
  await page.getByRole("heading", { name: "Observed connections" }).waitFor();
  await page.getByRole("heading", { name: "Machine suggestions" }).waitFor();
  await page.getByRole("heading", { name: "Version history" }).waitFor();
  assert.equal(await page.getByText("Collection complete", { exact: true }).count(), 0);
  await page.getByText("Scoped crawl finished", { exact: true }).waitFor();
  await capture("03-dossier.png");
  await page.getByRole("link", { name: /^Findings/ }).click();
  await page.waitForURL("**#findings");
  const findingsClearOfHeader = await page.evaluate(() => {
    const header = document.querySelector(".cs-header")?.getBoundingClientRect();
    const heading = document.querySelector("#findings")?.getBoundingClientRect();
    return Boolean(header && heading && heading.top >= header.bottom - 1);
  });
  assert(findingsClearOfHeader, "Anchored #findings heading should clear the sticky header");
  await capture("12-findings-desktop.png");
  const suggestions = page.getByRole("region", { name: "Machine suggestions" });
  const firstSuggestion = suggestions.locator("details.hosted-finding").first();
  await firstSuggestion.locator("> summary").click();
  await firstSuggestion.getByText(/Matched on shared terms/).waitFor();
  assert.equal(await firstSuggestion.locator("details.hosted-method-disclosure").getAttribute("open"), null);
  const observed = page.getByRole("region", { name: "Observed connections" });
  await observed.locator("details.hosted-finding > summary").first().click();
  await observed.getByRole("link", { name: "Open highlighted evidence" }).first().click();
  const highlight = page.locator(".hosted-citation:target mark");
  await highlight.waitFor();
  const hash = new URL(page.url()).hash;
  const source = version.sources.find(({ id }) => new URL(page.url()).pathname.endsWith(id));
  assert(source);
  const matching = version.relationships.flatMap(({ citations }) => citations).find((citation) =>
    citation.source === source.id && hash === `#quote-${citation.start}-${citation.end}`
  );
  assert.equal(await highlight.textContent(), matching.quote);
  assert.equal(await page.getByRole("link", { name: "Read the original on GOV.UK", exact: false }).getAttribute("href"), source.url);
  await capture("04-highlight.png");

  for (const evidence of version.sources) {
    await page.goto(`${origin}${casePath}/versions/${version.number}/evidence/${evidence.id}`);
    assert.equal(await page.getByRole("link", { name: /Read the original on GOV.UK/ }).getAttribute("href"), evidence.url);
    const citations = version.relationships.flatMap((relationship) => relationship.citations)
      .filter((citation) => citation.source === evidence.id);
    for (const citation of citations) {
      assert.equal(await page.locator(`#quote-${citation.start}-${citation.end} mark`).textContent(), citation.quote);
    }
  }

  await page.setViewportSize(mobile);
  await page.goto(origin + casePath);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const minTouchHeight = await page.evaluate(() => {
    const targets = document.querySelectorAll(
      ".cs-nav-link, .hosted-breadcrumb a, .hosted-jumps a, .wordmark-link, .hosted-source-card h3 a",
    );
    return Math.min(...Array.from(targets).filter((el) => el.getClientRects().length)
      .map((el) => el.getBoundingClientRect().height));
  });
  assert(minTouchHeight >= 43.5, `Expected mobile primary touch targets >= 44px, got ${minTouchHeight}`);
  await capture("06-dossier-mobile.png");
  await page.setViewportSize(narrow);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await capture("06-dossier-320.png");
  await page.getByRole("link", { name: /^Version history/ }).click();
  await page.waitForFunction(() => {
    const target = document.getElementById("history");
    const header = document.querySelector(".cs-header");
    return target && header && target.getBoundingClientRect().top >= header.getBoundingClientRect().bottom;
  });

  // L3: Missing evidence under a valid case/version shows context-aware 404 recovery.
  const missingEvidenceRes = await page.goto(`${origin}${casePath}/versions/${version.number}/evidence/nonexistent-test`);
  assert.equal(missingEvidenceRes?.status(), 404);
  await page.getByRole("heading", { level: 1, name: "Evidence item not found" }).waitFor();
  assert.equal(
    await page.getByRole("link", { name: `← Back to Version ${version.number} dossier` }).getAttribute("href"),
    `${casePath}/versions/${version.number}`
  );
  assert.equal(await page.getByRole("link", { name: "Browse investigations" }).getAttribute("href"), "/cases");
  await page.setViewportSize(desktop);
  await capture("evidence-404-1280.png");

  const privatePaths = [
    "/demo", "/demo/contribute", "/demo/version/unlisted", "/demo/version/unlisted/artifacts/unlisted",
    "/_rehearsal/identity", "/workspace", "/api/workspace/me", "/api/workspace/me/receipts",
    "/workspace/contribute/prq_aaaaaaaaaaaaaaaaaaaaaaaaaa", "/api/workspace/public-requests/prq_aaaaaaaaaaaaaaaaaaaaaaaaaa",
    "/api", "/api/internal", "/docs", "/redoc", "/openapi.json", "/health", "/ready", "/reports",
    "/receipts/unlisted", "/receipts/unlisted/artifacts/unlisted", "/portal", "/portal/investigations",
    "/investigations", "/investigations/unlisted", "/investigations/unlisted/versions",
    "/investigations/unlisted/versions/unlisted", "/investigations/unlisted/versions/unlisted/artifacts/unlisted",
    "/investigations/unlisted/versions/unlisted/evidence-requests", "/investigations/unlisted/corrections",
    "/investigations/unlisted/corrections/unlisted", "/catalog.json", "/cases/unlisted",
    `${casePath}/versions/230`, `${casePath}/versions/1/evidence/unlisted`,
  ];
  const writes = [
    ["POST", "/reports"], ["POST", "/api/workspace/reports"], ["POST", "/investigations/unlisted/corrections"],
    ["POST", "/investigations/unlisted/invitations"], ["DELETE", "/investigations/unlisted/invitations/unlisted"],
    ["POST", "/investigations/unlisted/contributions"],
  ];
  for (const [method, path] of [...privatePaths.map((path) => ["GET", path]), ...writes]) {
    const result = await fetch(origin + path, { method });
    assert.equal(result.status, 404, `${method} ${path}`);
    assert(!(await result.text()).includes(entry.question), `${method} ${path}`);
  }
  assert(!JSON.stringify(catalog).match(/private_token|contribution_note|assembly_manifest|lease_token|reviewer_reason/));

  // The following releases stay inside this disposable browser test.
  const testV2 = structuredClone(version);
  testV2.number = version.number + 1;
  testV2.status = "partial";
  testV2.limitations.push("Test-only additional coverage limit.");
  const update = structuredClone(catalog);
  update.investigations[0].versions.push(testV2);
  write(update);
  await waitForCatalog(origin, casePath, 200, "Coverage notes changed.");
  await page.goto(origin + casePath);
  await page.getByText("Coverage notes changed.").waitFor();
  await page.getByText("Collection status changed.").waitFor();
  await page.getByText("Evidence requests could not be compared between these publications.").waitFor();
  await page.getByRole("link", { name: /^V1 ·/ }).click();
  await page.waitForURL(`**${casePath}/versions/${version.number}`);
  await page.getByRole("link", { name: /^V1 ·/ }).and(page.locator('[aria-current="page"]')).waitFor();
  assert.equal(await page.getByText("Test-only additional coverage limit.").count(), 0);

  write({ ...catalog, investigations: [] });
  await waitForCatalog(origin, casePath, 404);
  await page.goto(origin);
  await page.getByText("No investigations have been approved for publication yet.").waitFor();
  assert.equal((await fetch(origin + casePath)).status, 404);
  write({ ...catalog, private_token: "private-test-token" });
  await waitForCatalog(origin, "/readyz", 503);
  await page.goto(origin);
  await page.getByRole("heading", { name: "Publications temporarily unavailable" }).waitFor();
  assert(!(await page.content()).includes("private-test-token"));

  write(catalog);
  stop();
  origin = await start();
  await waitForCatalog(origin, "/readyz", 200);
  await page.goto(origin + casePath);
  await page.getByRole("heading", { name: entry.question }).waitFor();
  const showcasePath = process.env.CIVISCOPE_BROWSER_SHOWCASE_FILE;
  if (showcasePath) {
    const raw = readFileSync(showcasePath);
    const showcase = JSON.parse(raw);
    const fictional = showcase.investigations[0];
    assert.equal(showcase.contract, "civiscope-fictional-showcase-1");
    assert.deepEqual(fictional.versions.map(({ number }) => number), [1, 2, 3]);
    writeFileSync(join(directory, "showcase.json"), raw);
    stop();
    origin = await start(true);
    await waitForCatalog(origin, "/readyz", 200);
    for (const size of [desktop, mobile, narrow]) {
      await page.setViewportSize(size);
      await page.goto(origin + "/cases");
      await page.getByRole("link", { name: entry.title, exact: true }).waitFor();
      await page.getByText("Fictional demonstration", { exact: true }).waitFor();
      await page.getByRole("link", { name: fictional.title, exact: true }).click();
      await page.getByRole("heading", { name: fictional.question }).waitFor();
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.getByText("Candidate evidence received", { exact: true }).first().waitFor();
      const note = fictional.versions[2].corrections[0].note;
      await page.getByRole("region", { name: "Version V3 summary" }).getByText(note, { exact: true }).waitFor();
      assert.equal(await page.getByRole("link", { name: "I have an invitation" }).count(), 0);
      await capture(`20-showcase-v3-${size.width}.png`);
      await page.getByRole("link", { name: /^V1 ·/ }).click();
      await page.waitForURL(`**/cases/${fictional.slug}/versions/1`);
      await page.getByRole("link", { name: /^V1 ·/ }).and(page.locator('[aria-current="page"]')).waitFor();
      await page.getByText("Gap open", { exact: true }).first().waitFor();
      assert.equal(await page.getByText("Candidate evidence received", { exact: true }).count(), 0);
      await capture(`21-showcase-v1-${size.width}.png`);
      await page.getByRole("link", { name: /^V2 ·/ }).click();
      await page.waitForURL(`**/cases/${fictional.slug}/versions/2`);
      await page.getByRole("link", { name: /^V2 ·/ }).and(page.locator('[aria-current="page"]')).waitFor();
      await page.getByText("Candidate evidence received", { exact: true }).first().waitFor();
      assert.equal(await page.getByText(note, { exact: true }).count(), 0);
      await capture(`22-showcase-v2-${size.width}.png`);
    }
    stop();
    write(showcase);
    origin = await start();
    await waitForCatalog(origin, "/readyz", 503);
    write(catalog);
    console.log("Generated fictional V1–V3 and GOV.UK passed side by side. The live catalog refused the fictional file.");
  }
  assert.deepEqual(errors, []);
  console.log("Browser acceptance passed: editorial homepage, directory, source, quote, mobile, private routes, diff, live catalog update, unlisting, invalid catalog, restart.");
  console.log(`${privatePaths.length + writes.length} private, unlisted, and write route checks returned 404.`);
} finally {
  await browser?.close();
  stop();
  rmSync(directory, { recursive: true, force: true });
}
