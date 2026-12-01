import assert from "node:assert/strict";
import { performance } from "node:perf_hooks";
import { chromium } from "playwright";

const reader = process.env.DEMO_READER_URL ?? "http://127.0.0.1:3018/live-demo";
const live = process.env.DEMO_LIVE_URL;
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.goto(reader);
  const started = performance.now();
  if (live) {
    await page.getByLabel("Public article URL").fill(live);
    await page.getByRole("button", { name: "Investigate live" }).click();
  } else {
    await page.getByLabel("Saved capture").selectOption("wmo");
    await page.getByRole("button", { name: "Replay offline" }).click();
  }
  await page.getByRole("heading", { name: "Evidence requests" }).waitFor({ timeout: 65_000 });
  const quote = page.locator("a.quote-link[href*='/artifacts/'][href*='start=']").first();
  const quoteText = (await quote.innerText()).slice(1, -1);
  const dossierSeconds = (performance.now() - started) / 1000;
  await quote.click();
  const highlight = page.locator("mark#evidence-highlight");
  await highlight.waitFor();
  assert.equal(await highlight.innerText(), quoteText);
  console.log(`${live ? "live" : "replay"} dossier ${dossierSeconds.toFixed(2)} s; exact highlight verified`);
} finally {
  await browser.close();
}
