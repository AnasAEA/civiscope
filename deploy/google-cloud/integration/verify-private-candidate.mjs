import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const origin = "https://private-candidate---civiscope-integration-gafnepduea-od.a.run.app";
const project = "civiscope-adopt-2026-anas";
const [catalog, output] = process.argv.slice(2);
const manual = catalog === "--sign-in";
assert(manual || (catalog && output), "Pass the staging catalog and screenshot directory, or --sign-in.");
const { chromium } = createRequire(join(process.cwd(), "package.json"))("playwright");
const iamToken = execFileSync("gcloud", ["auth", "print-identity-token", "--project", project], {
  encoding: "utf8",
  timeout: 30_000,
}).trim();
const iam = { "X-Serverless-Authorization": "Bearer " + iamToken };

async function check(path, expected, { headers, method = "GET", authenticated = true } = {}) {
  const response = await fetch(origin + path, {
    headers: { ...(authenticated ? iam : {}), ...headers },
    method,
    redirect: "manual",
    signal: AbortSignal.timeout(20_000),
  });
  assert.equal(response.status, expected, method + " " + path);
  return response;
}

async function authorizeBrowser(context) {
  await context.route(origin + "/**", async (route) => {
    try {
      const response = await route.fetch({
        headers: { ...route.request().headers(), ...iam },
        maxRedirects: 0,
      timeout: 8000,
      });
      await route.fulfill({ response });
    } catch {
      // Transport errors can include the request headers.
      await route.abort().catch(() => {});
    }
  });
}

const browser = await chromium.launch({ channel: "chrome", headless: !manual });
try {
  if (manual) {
    const context = await browser.newContext();
    await authorizeBrowser(context);
    const page = await context.newPage();
    await page.goto(origin + "/workspace");
    await page.getByRole("button", { name: "Continue with Google" }).waitFor();
    console.log("Continue with Google using only the authorized, enrolled test account.");
    await page.waitForEvent("close", { timeout: 0 });
  } else {
    const bytes = readFileSync(catalog);
    assert.equal(createHash("sha256").update(bytes).digest("hex"),
      "daa7eaedfbe2140261e9941b0478910075f8df6a9e5cc1311d420db9f4a72011");
    const [investigation] = JSON.parse(bytes).investigations;
    const [version] = investigation.versions;
    for (const path of ["/", "/readyz", "/workspace", "/api/workspace/me"]) {
      await check(path, 403, { authenticated: false });
    }
    assert.deepEqual(await (await check("/readyz", 200)).json(), { status: "ok" });
    await check("/api/workspace/me", 401);
    const invalid = { Authorization: "Bearer abc.def.ghi", Origin: origin };
    assert.deepEqual(await (await check("/api/workspace/me", 401, { headers: invalid })).json(), {
      detail: "Valid sign-in required",
    });
    await check("/api/workspace/reports", 404, { method: "POST", headers: invalid });
    await check("/demo", 404);
    await check("/docs", 404);
    await check("/cases/unlisted", 404);
    console.log("IAM, readiness, private route denials and write refusal passed.");

    mkdirSync(output, { recursive: true });
    for (const [label, viewport] of [
      ["desktop", { width: 1440, height: 900 }],
      ["mobile", { width: 390, height: 844 }],
    ]) {
      const context = await browser.newContext({ viewport });
      await authorizeBrowser(context);
      try {
        const page = await context.newPage();
        const home = await page.goto(origin);
        assert.equal(home.status(), 200);
        await page.getByRole("heading", {
          name: "Go beyond the headline. Follow the evidence.",
        }).waitFor();
        await page.screenshot({ path: join(output, label + "-home.png") });

        await page.goto(origin + "/cases/" + investigation.slug);
        await page.getByRole("heading", { name: investigation.question, exact: true }).waitFor();
        await page.getByRole("heading", { name: "Coverage and open questions" }).waitFor();
        await page.getByRole("heading", { name: "Version history" }).waitFor();
        const links = await page.getByRole("link", { name: "Original source ↗", exact: true })
          .evaluateAll(items => items.map(item => item.href).sort());
        assert.deepEqual(links, version.sources.map(source => source.url).sort());
        await page.screenshot({ path: join(output, label + "-dossier.png") });

        const observed = page.getByRole("region", { name: "Observed connections" });
        await observed.locator("summary").first().click();
        await observed.getByRole("link", { name: "Open highlighted evidence" }).first().click();
        await page.getByRole("link", { name: "Open Government Licence v3.0" }).waitFor();
        const highlighted = page.locator("mark").first();
        await highlighted.waitFor();
        const quote = await highlighted.textContent();
        assert(version.relationships.some(relationship =>
          relationship.citations.some(citation => citation.quote === quote)
        ));
        await page.screenshot({ path: join(output, label + "-evidence.png") });

        await page.goto(origin + "/workspace");
        await page.getByRole("button", { name: "Continue with Google" }).waitFor();
        await page.getByText(/This workspace is read-only\./).waitFor();
        assert.equal(await page.getByRole("button", { name: "Submit evidence" }).count(), 0);
        await page.screenshot({ path: join(output, label + "-workspace.png") });
        console.log(label + " homepage, real dossier, version history and the private sign-in screen passed.");
      } finally {
        await context.unrouteAll({ behavior: "ignoreErrors" });
        await context.close();
      }
    }
  }
} finally {
  await browser.close();
}
