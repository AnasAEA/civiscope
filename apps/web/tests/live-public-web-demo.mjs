import assert from "node:assert/strict";
import { performance } from "node:perf_hooks";
import { chromium } from "playwright";

const reader = process.env.DEMO_READER_URL ?? "http://127.0.0.1:3018/live-demo";
const live = process.env.DEMO_LIVE_URL;
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.goto(reader);
  const resultResponse = page.waitForResponse(
    (response) => response.ok() && response.url().endsWith("/result"),
    { timeout: 65_000 },
  );
  const started = performance.now();
  if (live) {
    await page.getByLabel("Public article URL").fill(live);
    await page.getByRole("button", { name: "Investigate live" }).click();
  } else {
    await page.getByLabel("Saved capture").selectOption("wmo");
    await page.getByRole("button", { name: "Replay offline" }).click();
  }
  await page.getByRole("heading", { name: "Evidence requests", exact: true }).waitFor({ timeout: 65_000 });
  const bundle = await (await resultResponse).json();
  assert.equal(bundle.evidence_requests.rules.version, "4");
  assert.equal(bundle.machine_version.run_id, bundle.run_result.request.run_id);
  assert.equal(bundle.run_result.request.source_policy.version, "2");
  for (const artifact of bundle.run_result.artifacts) {
    assert.equal(artifact.provenance.run_id, bundle.run_result.request.run_id);
  }
  const quote = page.locator("a.quote-link[href*='/artifacts/'][href*='start=']").first();
  const quoteText = (await quote.innerText()).slice(1, -1);
  const dossierSeconds = (performance.now() - started) / 1000;
  await quote.click();
  const highlight = page.locator("mark#evidence-highlight");
  await highlight.waitFor();
  assert.equal(await highlight.innerText(), quoteText);
  const dns = bundle.run_result.coverage_limitations.find(({ detail }) => detail.includes("DNS-over-HTTPS"));
  assert.ok(dns, "the capture predates DNS-over-HTTPS accounting");
  console.log(JSON.stringify({
    mode: live ? "live" : "replay",
    dossier_seconds: Math.round(dossierSeconds * 100) / 100,
    rules: bundle.evidence_requests.rules.version,
    http_requests: bundle.run_result.budget.http_requests,
    dns: dns?.detail ?? null,
    quote_verified: true,
  }));
} finally {
  await browser.close();
}
