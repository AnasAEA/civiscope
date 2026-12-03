import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

const [input, output, image = "civiscope-reader:local"] = process.argv.slice(2);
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
const headline = "Go beyond the headline. Discover what the evidence says.";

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

/** Fails with the elements that stick out when the page is wider than the window. */
async function assertNoOverflow(page, label) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth ? [] :
    [...document.querySelectorAll("body *")]
      .filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest(".sr-only"))
      .filter((e) => !e.parentElement || e.parentElement.getBoundingClientRect().right <= innerWidth + 1)
      .slice(0, 3).map((e) => `${e.tagName}.${String(e.className?.baseVal ?? e.className).slice(0, 80)}`));
  assert.equal(wide.length, 0, `${label} overflows: ${wide.join(", ")}`);
}

async function homeLayout(page) {
  await page.getByRole("heading", { level: 1, name: headline, exact: true }).waitFor();
  return page.evaluate(async () => {
    await document.fonts.ready;
    const root = getComputedStyle(document.documentElement);
    return {
      sans: Boolean(root.getPropertyValue("--font-inter")),
      display: Boolean(root.getPropertyValue("--font-google-sans-flex")),
      noOverflow: document.documentElement.scrollWidth <= window.innerWidth,
      // Names what sticks out when the page is wider than the window, so a failure says where to look.
      wide: [...document.querySelectorAll("body *")]
        .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1)
        .filter((e) => !e.parentElement || e.parentElement.getBoundingClientRect().right <= window.innerWidth + 1)
        .filter((e) => !e.closest(".sr-only"))
        .slice(0, 3).map((e) => `${e.tagName}.${String(e.className?.baseVal ?? e.className).slice(0, 80)}`),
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
  const clearOfHeader = (id) => page.waitForFunction((target) => {
    const node = document.getElementById(target);
    const header = document.querySelector(".cs-header");
    return node && header && node.getBoundingClientRect().top >= header.getBoundingClientRect().bottom - 1;
  }, id);

  // Home: hero, the featured case, published cases; no form in the reader build.
  await page.goto(origin);
  const desktopLayout = await homeLayout(page);
  // The reader build has no start form, so browsing is the first hero action.
  assert.equal(await page.getByRole("link", { name: "Browse investigations" }).first().getAttribute("href"), "/cases");
  assert.equal(await page.locator('main a[href="/investigations/new"]').count(), 0);
  assert.equal(await page.getByRole("link", { name: "Open the demo case" }).first().getAttribute("href"), casePath);
  await page.getByRole("heading", { name: entry.title }).first().waitFor();
  await page.getByRole("link", { name: entry.title, exact: true }).waitFor();
  await page.waitForFunction(() => {
    const logo = document.querySelector('.cs-header img[src="/civiscope-mark.svg"]');
    return logo?.complete && logo.naturalWidth > 0;
  });
  assert(await page.locator('link[rel="stylesheet"]').count() > 0);
  assert.equal(await page.locator("form").count(), 0);
  assert.equal(await page.getByText("Collection complete", { exact: true }).count(), 0);
  assert.equal(await page.locator('.cs-header a[aria-label="Civiscope"]').count(), 1);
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
  assert(desktopLayout.noOverflow && desktopLayout.sans && desktopLayout.display);

  // Primary navigation, the Method page and the About page.
  const nav = page.getByRole("navigation", { name: "Primary" });
  assert.equal(await nav.getByRole("link", { name: "Investigations" }).getAttribute("href"), "/cases");
  assert.equal(await nav.getByRole("link", { name: "Method" }).getAttribute("href"), "/method");
  assert.equal(await nav.getByRole("link", { name: "About" }).getAttribute("href"), "/mission");
  await nav.getByRole("link", { name: "Method" }).click();
  await page.waitForURL("**/method");
  await page.getByRole("heading", { level: 1, name: "How Civiscope builds a case" }).waitFor();
  await page.getByRole("heading", { name: "The three kinds of statement" }).waitFor();
  await page.getByRole("heading", { name: "What Civiscope will not tell you" }).waitFor();
  await capture("09-method-desktop.png");
  await nav.getByRole("link", { name: "About" }).click();
  await page.waitForURL("**/mission");
  await page.getByRole("heading", { level: 1, name: "About Civiscope" }).waitFor();
  for (const name of ["Anas Ait El Hadj", "Salah Eddine Chahma", "Abdel Kader El Houssami", "Ilias El Marzouki"]) {
    await page.getByText(name, { exact: true }).waitFor();
  }
  await capture("07-about-desktop.png");
  await page.locator("#team").scrollIntoViewIfNeeded();
  await capture("11-team-desktop.png");
  await page.setViewportSize({ width: 320, height: 844 });
  await assertNoOverflow(page, page.url());

  // Mobile menu: one-row header, keyboard open and close, navigation closes it.
  await page.setViewportSize(narrow);
  const menu = page.getByRole("button", { name: "Menu", exact: true });
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  assert.equal(await nav.count(), 0);
  const header = await page.locator(".cs-header").boundingBox();
  assert(header && header.height <= 72, "Expected a single-row mobile header");
  await menu.press("Enter");
  assert.equal(await menu.getAttribute("aria-expanded"), "true");
  await page.keyboard.press("Tab");
  assert(await nav.getByRole("link", { name: "Investigations" }).evaluate((node) => node === document.activeElement));
  await page.keyboard.press("Escape");
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  assert(await menu.evaluate((node) => node === document.activeElement));
  await capture("mobile-menu-closed-320.png");
  await menu.click();
  await capture("mobile-menu-320.png");
  await nav.getByRole("link", { name: "Investigations" }).click();
  await page.waitForURL("**/cases");
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  await page.getByRole("heading", { level: 1, name: "Published investigations" }).waitFor();
  await page.getByRole("link", { name: entry.title, exact: true }).waitFor();
  await assertNoOverflow(page, page.url());
  await page.goto(origin);
  { const layout = await homeLayout(page); assert(layout.noOverflow, `Home overflows: ${layout.wide.join(", ")}`); }
  await capture("05-home-320.png");
  await page.setViewportSize(mobile);
  { const layout = await homeLayout(page); assert(layout.noOverflow, `Home overflows: ${layout.wide.join(", ")}`); }
  await capture("05-home-mobile.png");

  // Case page: header, tabs, findings, then the connections tab down to a highlighted passage.
  await page.setViewportSize(desktop);
  await page.goto(origin + "/cases");
  await page.getByRole("link", { name: entry.title, exact: true }).click();
  await page.getByRole("heading", { level: 1, name: entry.title }).waitFor();
  await page.getByText(entry.question).waitFor();
  await page.getByRole("heading", { name: "Version history" }).waitFor();
  assert.equal(await page.getByText("Collection complete", { exact: true }).count(), 0);
  await capture("03-case.png");
  await page.getByRole("link", { name: "See the connections" }).first().click();
  await page.waitForURL("**#connections");
  await clearOfHeader("connections");
  await capture("12-connections-anchor.png");
  await page.goto(origin + casePath + "?tab=evidence");
  await page.getByText("Evidence requests are unavailable for this publication.").waitFor();
  await page.goto(origin + casePath + "?tab=connections");
  await page.getByRole("heading", { name: "Observed connections", exact: true }).waitFor();
  await page.getByRole("heading", { name: "Model suggestions", exact: true }).waitFor();
  const observed = page.getByRole("region", { name: "Observed connections" });
  await observed.locator("details > summary").first().click();
  await observed.getByRole("link", { name: "Open highlighted evidence" }).first().click();
  const highlight = page.locator("figure[id^='quote-']:target mark");
  await highlight.waitFor();
  const hash = new URL(page.url()).hash;
  const source = version.sources.find(({ id }) => new URL(page.url()).pathname.endsWith(id));
  assert(source);
  const matching = version.relationships.flatMap(({ citations }) => citations).find((citation) =>
    citation.source === source.id && hash === `#quote-${citation.start}-${citation.end}`
  );
  assert.equal(await highlight.textContent(), matching.quote);
  assert.equal(await page.getByRole("link", { name: /^Read the original at / }).getAttribute("href"), source.url);
  await capture("04-highlight.png");

  for (const evidence of version.sources) {
    await page.goto(`${origin}${casePath}/versions/${version.number}/evidence/${evidence.id}`);
    assert.equal(await page.getByRole("link", { name: /^Read the original at / }).getAttribute("href"), evidence.url);
    const citations = version.relationships.flatMap((relationship) => relationship.citations)
      .filter((citation) => citation.source === evidence.id);
    for (const citation of citations) {
      assert.equal(await page.locator(`#quote-${citation.start}-${citation.end} mark`).textContent(), citation.quote);
    }
  }

  await page.setViewportSize(mobile);
  await page.goto(origin + casePath);
  await assertNoOverflow(page, page.url());
  const minTouchHeight = await page.evaluate(() => {
    const targets = document.querySelectorAll(
      'nav[aria-label="Breadcrumb"] a, nav[aria-label="Case sections"] a, .cs-header a[aria-label="Civiscope"], .cs-header button',
    );
    return Math.min(...Array.from(targets).filter((el) => el.getClientRects().length)
      .map((el) => el.getBoundingClientRect().height));
  });
  assert(minTouchHeight >= 43.5, `Expected mobile primary touch targets >= 44px, got ${minTouchHeight}`);
  await capture("06-case-mobile.png");
  await page.setViewportSize(narrow);
  await assertNoOverflow(page, page.url());
  await capture("06-case-320.png");

  // A missing saved page under a valid case and version gets a 404 that leads back to that version.
  const missingEvidenceRes = await page.goto(`${origin}${casePath}/versions/${version.number}/evidence/nonexistent-test`);
  assert.equal(missingEvidenceRes?.status(), 404);
  await page.getByRole("heading", { level: 1, name: "This saved page is not part of the case" }).waitFor();
  assert.equal(
    await page.getByRole("link", { name: `Back to version ${version.number}` }).getAttribute("href"),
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
  await page.getByRole("heading", { level: 1, name: entry.title }).waitFor();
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
      await page.getByText("Demo case, fictional sites", { exact: true }).first().waitFor();
      await page.getByRole("link", { name: fictional.title, exact: true }).click();
      await page.getByRole("heading", { level: 1, name: fictional.title }).waitFor();
      await assertNoOverflow(page, page.url());
      await page.goto(page.url() + "?tab=evidence");
      await page.getByText("Candidate evidence received", { exact: true }).first().waitFor();
      await page.goBack();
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
      await page.goto(page.url() + "?tab=evidence");
      await page.getByText("Candidate evidence received", { exact: true }).first().waitFor();
      await page.goBack();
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
