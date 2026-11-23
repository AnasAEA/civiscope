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

function docker(...args) {
  return execFileSync("docker", args, { encoding: "utf8", timeout: 45_000 }).trim();
}

function write(value) {
  const temp = join(directory, "catalog.tmp");
  writeFileSync(temp, JSON.stringify(value));
  renameSync(temp, mounted);
}

async function start() {
  container = docker("run", "--rm", "-d", "-p", "127.0.0.1::8080",
    "--mount", `type=bind,source=${directory},target=/catalog,readonly`,
    "-e", "CIVISCOPE_PUBLICATION_FILE=/catalog/catalog.json", image);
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

try {
  write(catalog);
  let origin = await start();
  browser = await chromium.launch({ channel: process.env.CIVISCOPE_BROWSER_CHANNEL ?? "chrome" });
  const context = await browser.newContext({ viewport: { width: 1440, height: 980 } });
  await context.route("**/*", (route) => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const capture = (file) => page.screenshot({ path: resolve(output, file), animations: "disabled" });

  await page.goto(origin);
  await page.getByRole("heading", { name: "Follow the evidence." }).waitFor();
  await page.getByRole("link", { name: entry.title }).waitFor();
  await page.waitForFunction(() => {
    const logo = document.querySelector(".brand-mark");
    return logo?.complete && logo.naturalWidth > 0;
  });
  assert(await page.locator('link[rel="stylesheet"]').count() > 0);
  await capture("01-directory.png");
  await page.getByRole("link", { name: entry.title }).click();
  await page.getByRole("heading", { name: entry.question }).waitFor();
  await page.getByText("Evidence requests are unavailable for this publication.").waitFor();
  await page.getByRole("heading", { name: "Observed connections" }).waitFor();
  await page.getByRole("heading", { name: "Machine suggestions" }).waitFor();
  await page.getByRole("heading", { name: "Version history" }).waitFor();
  await capture("02-dossier.png");
  const observed = page.getByRole("region", { name: "Observed connections" });
  await observed.locator("details summary").first().click();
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
  await capture("03-highlight.png");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(origin + casePath);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await capture("04-mobile.png");

  for (const path of ["/demo", "/receipts/known", "/reports", "/portal/investigations",
    "/investigations/private", "/catalog.json", "/cases/unlisted", `${casePath}/versions/230`,
    `${casePath}/versions/1/evidence/unlisted`]) {
    const result = await fetch(origin + path);
    assert.equal(result.status, 404, path);
    assert(!(await result.text()).includes(entry.question), path);
  }
  assert.equal((await fetch(origin + "/reports", { method: "POST", body: "{}" })).status, 404);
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
  assert.deepEqual(errors, []);
  console.log("Browser acceptance passed: source, quote, mobile, private routes, diff, live catalog update, unlisting, invalid catalog, restart.");
} finally {
  await browser?.close();
  stop();
  rmSync(directory, { recursive: true, force: true });
}
