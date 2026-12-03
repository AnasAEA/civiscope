// The EN | FR switch: one click renders the page in French on the server (no English flash), the choice
// survives a reload through the civiscope_locale cookie, and one click brings English back.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

const hostedRoot = join(import.meta.dirname, "..");
const standalone = join(hostedRoot, ".next", "standalone");
const fixtureDir = await mkdtemp(join(tmpdir(), "civiscope-locale-"));
const catalogPath = join(fixtureDir, "catalog.json");

await cp(join(hostedRoot, ".next", "static"), join(standalone, "hosted", ".next", "static"), { recursive: true, force: true });
await cp(join(hostedRoot, "public"), join(standalone, "hosted", "public"), { recursive: true, force: true });
await writeFile(catalogPath, JSON.stringify({ contract: "civiscope-publication-1", investigations: [] }), "utf8");

const port = 38600 + Math.floor(Math.random() * 1000);
const origin = `http://127.0.0.1:${port}`;
const server = spawn("node", ["hosted/server.js"], {
  cwd: standalone,
  env: { ...process.env, PORT: String(port), HOSTNAME: "127.0.0.1", NODE_ENV: "production", CIVISCOPE_PUBLICATION_FILE: catalogPath },
  stdio: ["ignore", "pipe", "pipe"],
});

async function waitForServer() {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      if ((await fetch(`${origin}/healthz`)).ok) return;
    } catch {
      // not up yet
    }
    await delay(250);
  }
  throw new Error("Hosted standalone server did not become ready");
}

const browser = await chromium.launch();
try {
  await waitForServer();

  // The server reads the cookie: a French visitor gets French HTML before any script runs.
  const frenchHtml = await (await fetch(`${origin}/method`, { headers: { Cookie: "civiscope_locale=fr" } })).text();
  assert.match(frenchHtml, /<html lang="fr"/, "French cookie renders html[lang=fr] on the server");
  assert.match(frenchHtml, />Méthode</, "French cookie renders French navigation on the server");
  const englishHtml = await (await fetch(`${origin}/method`)).text();
  assert.match(englishHtml, /<html lang="en"/, "English stays the default");

  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));

  await page.goto(`${origin}/method`, { waitUntil: "load" });
  const switcher = page.getByRole("group", { name: "Language" });
  const nav = page.getByRole("navigation", { name: "Primary" });
  await nav.getByRole("link", { name: "Investigations" }).waitFor();
  assert.equal(await switcher.getByRole("button", { name: "English" }).getAttribute("aria-pressed"), "true");

  // One click: French, in place.
  await switcher.getByRole("button", { name: "Français" }).click();
  await page.getByRole("navigation", { name: "Navigation principale" }).getByRole("link", { name: "Enquêtes" }).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.lang), "fr");
  assert.match(await page.title(), /Méthode/);
  const cookie = (await context.cookies()).find(({ name }) => name === "civiscope_locale");
  assert.equal(cookie?.value, "fr", "the choice is stored in the civiscope_locale cookie");

  // The choice survives a reload.
  await page.reload({ waitUntil: "load" });
  const frenchSwitcher = page.getByRole("group", { name: "Langue" });
  assert.equal(await frenchSwitcher.getByRole("button", { name: "Français" }).getAttribute("aria-pressed"), "true");
  await page.getByRole("heading", { name: "Comment Civiscope construit un dossier" }).waitFor();

  // One click back to English.
  await frenchSwitcher.getByRole("button", { name: "English" }).click();
  await nav.getByRole("link", { name: "Investigations" }).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.lang), "en");
  assert.deepEqual(errors, []);

  console.log("Language switch renders French on the server, persists across reloads and switches back in one click.");
} finally {
  await browser.close();
  server.kill();
  await rm(fixtureDir, { recursive: true, force: true });
}
