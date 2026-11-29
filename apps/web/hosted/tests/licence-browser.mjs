import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

const approvedCatalog = process.argv[2];
const approvedHash = "daa7eaedfbe2140261e9941b0478910075f8df6a9e5cc1311d420db9f4a72011";
const ogl = "Open Government Licence v3.0";
const oglUrl = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/";
const syntheticDir = mkdtempSync(join(tmpdir(), "civiscope-licence-"));
const digest = (value) => createHash("sha256").update(value).digest("hex");

async function withReader(catalog, showcase, check) {
  const socket = createServer().listen(0, "127.0.0.1");
  await once(socket, "listening");
  const { port } = socket.address();
  socket.close();
  await once(socket, "close");
  const origin = `http://127.0.0.1:${port}`;
  const web = spawn(process.execPath, [
    "node_modules/next/dist/bin/next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(port),
  ], {
    env: {
      ...process.env,
      CIVISCOPE_PUBLICATION_FILE: catalog,
      CIVISCOPE_FICTIONAL_SHOWCASE_FILE: showcase ?? "",
      HOSTED_WORKSPACE_ENABLED: "false",
      HOSTED_CITIZEN_ENABLED: "false",
      HOSTED_SYNTHETIC_ORIGIN: undefined,
      HOSTED_READ_ONLY_ORIGIN: undefined,
      HOSTED_SYNTHETIC_AUTH_ORIGINS: undefined,
      NEXT_TELEMETRY_DISABLED: "1",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const stopped = once(web, "exit");
  let logs = "";
  web.stdout.on("data", (chunk) => { logs += chunk; });
  web.stderr.on("data", (chunk) => { logs += chunk; });
  try {
    for (let attempt = 0; attempt < 100 && web.exitCode === null; attempt++) {
      const response = await fetch(origin + "/readyz").catch(() => null);
      if (response?.ok) {
        const context = await browser.newContext();
        await context.route("**/*", (route) => new URL(route.request().url()).origin === origin
          ? route.continue() : route.abort());
        try {
          await check(await context.newPage(), origin);
        } finally {
          await context.close();
        }
        return;
      }
      await delay(100);
    }
    assert.fail(`Hosted reader did not become ready.\n${logs}`);
  } finally {
    web.kill();
    await stopped;
  }
}

async function evidence(page, origin, investigation, version, source) {
  const path = `/cases/${investigation.slug}/versions/${version.number}/evidence/${source.id}`;
  assert.equal((await page.goto(origin + path))?.status(), 200, path);
  const main = page.getByRole("main");
  await main.getByRole("heading", { name: source.title, exact: true }).waitFor();
  assert.equal(await main.getByText(source.text_digest, { exact: true }).count(), 1, path);
  assert.equal(await main.getByRole("link", { name: /^Read the original/ }).getAttribute("href"), source.url, path);
  const cites = new Map(version.relationships.flatMap(({ citations }) => citations
    .filter((cite) => cite.source === source.id)
    .map((cite) => [`${cite.start}:${cite.end}`, cite.quote])));
  const excerpts = await main.locator("mark").allTextContents();
  assert.deepEqual(excerpts, [...cites.values()], path);
  const attribution = main.getByText(/^Source (attribution:|text from)/);
  return {
    source: source.id,
    attribution: await attribution.textContent(),
    licenceLinks: await attribution.getByRole("link").evaluateAll((links) =>
      links.map((link) => ({ name: link.textContent, href: link.getAttribute("href") }))),
    excerpts: excerpts.length,
    excerptDigest: digest(JSON.stringify(excerpts)),
  };
}

async function checkApprovedCatalog(path) {
  const bytes = readFileSync(path);
  assert.equal(digest(bytes), approvedHash);
  const [investigation] = JSON.parse(bytes).investigations;
  const [version] = investigation.versions;
  assert.equal(investigation.slug, "england-drought");
  assert.equal(version.number, 1);
  assert.equal(version.sources.length, 4);
  await withReader(path, null, async (page, origin) => {
    const results = [];
    for (const source of version.sources) {
      results.push(await evidence(page, origin, investigation, version, source));
    }
    console.log(JSON.stringify({ catalogSha256: approvedHash, sources: results }, null, 2));
    assert.deepEqual(results.map(({ excerpts }) => excerpts), [4, 2, 2, 2]);
    for (const result of results) {
      assert.equal(result.attribution, `Source text from Environment Agency via GOV.UK, under the ${ogl}.`);
      assert.deepEqual(result.licenceLinks, [{ name: ogl, href: oglUrl }]);
    }
  });
  assert.equal(digest(readFileSync(path)), approvedHash);
}

const stamp = "2026-11-23T12:21:03Z";
// The approved identity is used with an authored excerpt to exercise the fallback in CI.
const legacy = {
  id: "av_fce212ee3e7938b8ff51812b0d325c15",
  url: "https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports",
  policy: "govuk-drought-demo@2026-11-23-r2",
  text_digest: "sha256:9f050f3d57f7fb8ca5f3796bea0e7b2c162d138c357843a1cca1515fa2aa8414",
  publisher: "Environment Agency",
  title: "Attribution browser fixture",
  collected_at: stamp,
  declared_at: null,
  discovery: "seed",
};

function fixture(source, { slug = "england-drought", number = 1,
  machineId = "mv_9951e83b4cfa18cd93e519ff9d2bf283", relatedUrl = "https://www.gov.uk/government/publications/test" } = {}) {
  const related = { ...source, id: "av_" + "0".repeat(30), url: relatedUrl };
  const quote = "An authored excerpt.";
  return {
    slug,
    title: "Attribution browser fixture",
    question: "Can we see the source and its licence?",
    summary: "Local browser test.",
    versions: [{
      number,
      machine_id: machineId,
      published_at: stamp,
      status: "complete",
      sources: [source, related],
      relationships: source.redistribution === "link_only" ? [] : [{
        id: "rel_" + "0".repeat(30),
        from: source.id,
        to: related.id,
        kind: "explicit_hyperlink",
        basis: "observed",
        method: "test",
        citations: [{ source: source.id, start: 0, end: quote.length, quote }],
      }],
      limitations: ["Local browser test."],
      corrections: [],
      requests: null,
    }],
  };
}

async function checkSyntheticCatalogs() {
  const path = join(syntheticDir, "catalog.json");
  const showcase = join(syntheticDir, "fictional.json");
  const fictional = fixture({
    ...legacy, url: "http://eco-lanceur.example/report", license_name: ogl, license_url: oglUrl,
  }, { slug: "fictional-licence-check", relatedUrl: "http://eco-lanceur.example/related" });
  writeFileSync(showcase, JSON.stringify({
    contract: "civiscope-fictional-showcase-1", material: "fictional", investigations: [fictional],
  }));
  const write = (investigation) => {
    const temp = path + ".tmp";
    writeFileSync(temp, JSON.stringify({ contract: "civiscope-publication-1", investigations: [investigation] }));
    renameSync(temp, path);
  };
  write(fixture(legacy));
  const explicit = "Creative Commons Attribution 4.0";
  const explicitUrl = "https://creativecommons.org/licenses/by/4.0/";
  const publisherOnly = "Source attribution: Environment Agency.";
  const cases = [
    ["approved identity", legacy, {}, `Source text from Environment Agency via GOV.UK, under the ${ogl}.`, [{ name: ogl, href: oglUrl }]],
    ["explicit licence", { ...legacy, license_name: explicit, license_url: explicitUrl }, {},
      `Source attribution: Environment Agency — ${explicit}.`, [{ name: explicit, href: explicitUrl }]],
    ["explicit name without link", { ...legacy, license_name: explicit }, {},
      `Source attribution: Environment Agency — ${explicit}.`, []],
    ["explicit absence", { ...legacy, license_name: null, license_url: null }, {}, publisherOnly, []],
    ["link only", { ...legacy, redistribution: "link_only" }, {}, publisherOnly, []],
    ["different version", legacy, { number: 2 }, publisherOnly, []],
    ["different stored publication", legacy, { machineId: "mv_" + "1".repeat(30) }, publisherOnly, []],
    ["different policy", { ...legacy, policy: "another-policy@1" }, {}, publisherOnly, []],
    ["different digest", { ...legacy, text_digest: "sha256:" + "0".repeat(64) }, {}, publisherOnly, []],
    ["unverified GOV.UK source", { ...legacy, id: "av_" + "1".repeat(30) }, {}, publisherOnly, []],
    ["unlicensed external source", { ...legacy, url: "https://www.bbc.co.uk/news" }, {}, publisherOnly, []],
  ];
  await withReader(path, showcase, async (page, origin) => {
    for (const [label, source, options, text, links] of cases) {
      const investigation = fixture(source, options);
      write(investigation);
      const result = await evidence(page, origin, investigation, investigation.versions[0], source);
      assert.equal(result.attribution, text, label);
      assert.deepEqual(result.licenceLinks, links, label);
      if (source.redistribution === "link_only") {
        assert.equal(result.excerpts, 0);
        await page.getByText(/^Link-only reference:/).waitFor();
      }
      console.log(`PASS: ${label}`);
    }
    const [version] = fictional.versions;
    const [source] = version.sources;
    const url = `/cases/${fictional.slug}/versions/1/evidence/${source.id}`;
    assert.equal((await page.goto(origin + url))?.status(), 200);
    const main = page.getByRole("main");
    await main.getByText(/^Fictional source address/).waitFor();
    assert.equal(await main.getByRole("link", { name: /^Read the original|Open Government Licence/ }).count(), 0);
    assert.equal(await main.getByText(/^Source (attribution:|text from)/).count(), 0);
    assert.equal(await main.locator("mark").textContent(), version.relationships[0].citations[0].quote);
    console.log("PASS: fictional source");
  });
}

const browser = await chromium.launch();
try {
  if (approvedCatalog) await checkApprovedCatalog(resolve(approvedCatalog));
  await checkSyntheticCatalogs();
} finally {
  await browser.close();
  rmSync(syntheticDir, { recursive: true, force: true });
}
