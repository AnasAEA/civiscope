import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright";

const { origin, path, token, artifactCount, status } = JSON.parse(readFileSync(0, "utf8"));
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const output = process.argv[2];
const show = process.argv.includes("--show");
const browser = await chromium.launch({
  channel: process.env.CIVISCOPE_BROWSER_CHANNEL || "chrome",
  headless: !show,
});
const scriptErrors = [];
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  await context.route("**/*", (route) => new URL(route.request().url()).origin === origin
    ? route.continue()
    : route.abort());
  const page = await context.newPage();
  page.on("pageerror", (error) => scriptErrors.push(error.message));

  await page.goto(origin + path);
  await page.getByRole("heading", { name: "Unable to open this receipt" }).waitFor();
  await context.addCookies([{
    name: `civiscope_receipt_${path.split("/").at(-1)}`,
    value: token, domain: "127.0.0.1", path, httpOnly: true, sameSite: "Lax",
  }]);
  await page.reload();
  await page.locator(`[data-receipt-status=${status}]`).waitFor();
  const shot = (name) => page.screenshot({ path: join(output, name), animations: "disabled" });

  let highlighted = false;
  if (artifactCount) {
    await page.getByText("Public web sources", { exact: true }).waitFor();
    await page.locator("[data-section=dossier-summary]").getByRole("link", {
      name: /dry weather and drought in England 2026/i,
    }).waitFor();
    await page.getByText("Submitted page", { exact: true }).first().waitFor();
    await page.getByRole("heading", { name: "Observed connections" }).waitFor();
    await page.getByRole("heading", { name: "Machine suggestions" }).waitFor();
    assert.equal(await page.locator("[data-section=sources] .source-card").count(), artifactCount);
    assert.equal(await page.locator("[data-quote-integrity]").count(), 0);
    assert(!(await page.content()).includes(token));
    await shot("01-dossier.png");
    await page.locator("[data-section=sources]").screenshot({
      path: join(output, "05-sources.png"), animations: "disabled",
    });

    const quote = page.locator('a.quote-link[href*="?start="]').first();
    if (await quote.count()) {
      await quote.scrollIntoViewIfNeeded();
      await shot("02-connection.png");
      const expected = (await quote.innerText()).trim().slice(1, -1);
      await quote.click();
      const passage = page.locator("#evidence-highlight");
      await passage.waitFor();
      assert.equal(await passage.textContent(), expected);
      await page.evaluate(() => window.scrollTo(0, 0));
      await shot("03-stored-evidence.png");
      highlighted = true;
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(origin + path);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await shot("04-mobile.png");
  } else {
    await page.getByText("Nothing was collected, so there is no machine investigation.").waitFor();
    await shot("01-unavailable.png");
  }
  assert.deepEqual(scriptErrors, []);
  console.log(JSON.stringify({ receipt_without_cookie_refused: true,
    rendered_sources: artifactCount, highlighted_exact_quote: highlighted, script_errors: 0 }));
  if (show) {
    await page.setViewportSize({ width: 1280, height: 1000 });
    await page.goto(origin + path);
    await page.waitForEvent("close", { timeout: 0 });
  }
} finally {
  await browser.close();
}
