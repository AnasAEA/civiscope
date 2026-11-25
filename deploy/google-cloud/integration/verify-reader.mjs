import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const [catalogFile, output] = process.argv.slice(2);
assert(catalogFile && output, "Provide the approved catalog and an output directory.");
const { chromium } = createRequire(join(process.cwd(), "package.json"))("playwright");
const project = "civiscope-adopt-2026-anas";
const origin = "https://civiscope-integration-1065915425478.europe-west9.run.app";
const bytes = readFileSync(catalogFile);
const digest = "daa7eaedfbe2140261e9941b0478910075f8df6a9e5cc1311d420db9f4a72011";
assert.equal(createHash("sha256").update(bytes).digest("hex"), digest);
const [entry] = JSON.parse(bytes).investigations;
const [version] = entry.versions;
const token = execFileSync("gcloud", ["auth", "print-identity-token", "--project", project], {
  encoding: "utf8",
  timeout: 30_000,
}).trim();
const headers = { Authorization: "Bearer " + token };
const stages = (path, authenticate, method = "GET") => fetch(origin + path, {
  headers: authenticate ? headers : {},
  method,
  redirect: "manual",
  signal: AbortSignal.timeout(20_000),
});

for (const path of ["/", "/readyz", `/cases/${entry.slug}`]) {
  assert.equal((await stages(path, false)).status, 403, path);
}
const ready = await stages("/readyz", true);
assert.equal(ready.status, 200);
assert.deepEqual(await ready.json(), { status: "ok" });
for (const path of [
  "/demo", "/docs", "/api", "/portal", "/reports", "/receipts/unlisted",
  "/investigations/unlisted", "/cases/unlisted", "/catalog.json",
]) {
  assert.equal((await stages(path, true)).status, 404, path);
}
assert.equal((await stages("/reports", true, "POST")).status, 404);
const bucket = await fetch(`https://storage.googleapis.com/${project}-integration-catalog/catalog.json`);
assert.equal(bucket.status, 403);

mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ channel: "chrome" });
try {
  for (const [label, viewport] of [
    ["desktop", { width: 1440, height: 900 }],
    ["mobile", { width: 390, height: 844 }],
  ]) {
    const context = await browser.newContext({ viewport });
    await context.route("**/*", route => {
      if (new URL(route.request().url()).origin !== origin) return route.abort();
      return route.continue({ headers: { ...route.request().headers(), ...headers } });
    });
    try {
      const page = await context.newPage();
      const response = await page.goto(origin);
      assert.equal(response.status(), 200);
      assert((await response.securityDetails())?.protocol.startsWith("TLS"));
      await page.getByRole("heading", { name: "Go beyond the headline. Follow the evidence." }).waitFor();
      await page.screenshot({ path: join(output, `staging-${label}-home.png`) });
      const listing = page.getByRole("region", { name: "Published investigations" });
      await listing.getByRole("link", { name: entry.title, exact: true }).click();
      await page.getByRole("heading", { name: entry.question, exact: true }).waitFor();
      await page.getByRole("heading", { name: "Coverage and open questions" }).waitFor();
      await page.getByRole("heading", { name: "Version history" }).waitFor();
      const links = await page.getByRole("link", { name: "Original source ↗", exact: true })
        .evaluateAll(items => items.map(item => item.href).sort());
      assert.deepEqual(links, version.sources.map(source => source.url).sort());
      await page.screenshot({ path: join(output, `staging-${label}-dossier.png`) });
      const observed = page.getByRole("region", { name: "Observed connections" });
      await observed.locator("summary").first().click();
      await observed.getByRole("link", { name: "Open highlighted evidence" }).first().click();
      assert.equal(await page.getByRole("link", { name: "Open Government Licence v3.0" }).count(), 1);
      await page.locator("mark").first().waitFor();
      console.log(`IAM-only browser ${label}: TLS, real dossier, sources, history and highlighted evidence passed.`);
    } finally {
      await context.close();
    }
  }
} finally {
  await browser.close();
}
console.log("Anonymous staging and bucket denied; authenticated readiness and ten route denials passed.");
