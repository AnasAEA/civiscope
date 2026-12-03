import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { chromium } from "playwright";
import { startPackagedServer } from "./packaged-runtime.mjs";

const fixtures = process.env.PACKAGED_FIXTURES;
const shots = process.env.PACKAGED_SHOTS;
const read = async (name) => JSON.parse(await readFile(join(fixtures, name), "utf8"));
const cases = new Map();
function register(name, bundles) {
  const id = (cases.size + 1).toString(16).padStart(32, "0");
  const summary = {
    id, mode: "live", state: "complete", phase: "finished", progress: 100,
    elapsed_seconds: 18, has_result: true, error: null, slot_held: false,
    visibility: "public_open", can_contribute: true, can_manage_visibility: false,
    latest_version: bundles.length,
    directory: { title: name, question: null, publisher: "bulletin.civiscope-demo.org" },
    versions: bundles.map((bundle, index) => ({
      version: index + 1,
      version_record_id: bundle.version_record_id,
      machine_version_id: bundle.machine_version.machine_version_id,
      evidence_request_id: null,
      submitted_url: null,
      contributed_by: "owner",
      created_at: 1764750000 + index * 600,
    })),
  };
  const entry = { id, name, bundles, summary };
  cases.set(id, entry);
  return entry;
}

const histories = [];
for (const name of [
  "search-success-semantic-semantic", "search-success-deterministic-deterministic",
  "search-failed-semantic-deterministic", "search-failed-deterministic-deterministic",
]) {
  histories.push(register(name, [await read(`${name}-v1.json`), await read(`${name}-v2.json`)]));
}
const failedSearch = await read("modified-183-failed-search-fetch.bundle.json");
const failedHyperlinks = await read("modified-183-failed-hyperlink-fetches.bundle.json");
const unknown = structuredClone(failedSearch);
unknown.run_result.acquisitions.at(-1).discovery_method = null;
unknown.run_result.acquisitions.at(-1).discovery_parent_url = null;
const legacy = structuredClone(failedHyperlinks);
for (const acquisition of legacy.run_result.acquisitions) {
  delete acquisition.discovery_method;
  delete acquisition.outgoing_links;
}
const controls = [
  [register("analyzer-validated-failed-search", [failedSearch]), ["found via search"]],
  [register("analyzer-validated-failed-hyperlinks", [failedHyperlinks]), ["found via link", "found via link"]],
  [register("reader-only-unknown", [unknown]), ["discovery unconfirmed"]],
  [register("reader-only-legacy", [legacy]), ["discovery unconfirmed", "discovery unconfirmed"]],
];

await mkdir(shots, { recursive: true });
const { child, origin } = await startPackagedServer(37700);
let browser;
try {
  const readiness = await fetch(`${origin}/readyz`);
  assert.equal(readiness.status, 200);
  assert.deepEqual(await readiness.json(), { status: "ok" });
  const media = await fetch(`${origin}/media/hero-earth-night-1080p.webm`, {
    headers: { Range: "bytes=0-31" },
  });
  assert.equal(media.status, 206);
  assert.match(media.headers.get("content-type"), /^video\/webm\b/);
  assert.equal((await media.arrayBuffer()).byteLength, 32);
  console.log("PASS packaged health, catalog readiness and media range response");

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(`${origin}/api/investigations/**`, async (route) => {
    const path = new URL(route.request().url()).pathname;
    const match = /\/jobs\/([a-f0-9]{32})(?:\/(result|versions\/(\d+)))?$/.exec(path);
    const entry = match && cases.get(match[1]);
    if (!entry) return route.fulfill({ status: 404, json: { detail: "unknown_job" } });
    if (!match[2]) return route.fulfill({ json: entry.summary });
    return route.fulfill({ json: entry.bundles[match[3] ? Number(match[3]) - 1 : entry.bundles.length - 1] });
  });

  async function open(entry, version, tab) {
    const response = await page.goto(`${origin}/investigations/${entry.id}?v=${version}&tab=${tab}`);
    assert.equal(response.status(), 200);
    const workspace = page.locator('[data-section="dossier-workspace"]');
    await workspace.waitFor();
    const bundle = entry.bundles[version - 1];
    assert.equal(await workspace.getAttribute("data-version-record-id"), bundle.version_record_id);
    return bundle;
  }

  for (const entry of histories) {
    for (const version of [1, 2]) {
      const bundle = await open(entry, version, "evidence");
      const panels = page.locator('[data-section="bounded-claim-comparison"]');
      await panels.first().waitFor();
      const more = page.getByRole("button", { name: /Show \d+ more requests? in this group/i });
      while (await more.count()) await more.first().click();
      const rows = bundle.claim_comparisons.comparisons;
      assert.deepEqual(await panels.evaluateAll((nodes) => nodes.map((node) => node.dataset.claimId).sort()),
        rows.map((row) => row.claim.claim_id).sort());
      const profile = bundle.comparison_profile?.used ?? "deterministic";
      assert.equal(await panels.and(page.locator(`[data-comparison-profile="${profile}"]`)).count(), rows.length);
      if (version === 2) {
        assert.equal(bundle.machine_version.changes.previous_version_id,
          entry.bundles[0].machine_version.machine_version_id);
        assert.deepEqual([...new Set(bundle.run_result.artifacts.map((item) => item.provenance.source_policy.version))].sort(),
          ["2", "2-search"]);
      }
      const searchFindings = page.locator('li[data-discovery-method="search_index"]');
      if (entry.name.startsWith("search-success")) {
        assert.ok(await searchFindings.count());
        const finding = searchFindings.first();
        assert.match(await finding.innerText(), /Found via search/);
        assert.doesNotMatch(await finding.innerText(), /Independence: independent|independently verified/i);
        const quote = (await finding.locator("blockquote").innerText()).slice(1, -1);
        await finding.getByRole("link", { name: /Inspect exact passage/ }).press("Enter");
        const reader = page.locator('[data-section="saved-passage-reader"]');
        await reader.waitFor();
        assert.equal((await reader.locator("mark").allTextContents()).join(""), quote);
      } else {
        assert.equal(await searchFindings.count(), 0);
      }
      console.log(`PASS G2 ${entry.name} V${version}, ${rows.length} comparison rows, ${profile}`);
      if (version === 2) await page.screenshot({ path: join(shots, `${entry.name}-v2.png`) });
    }
  }

  for (const [entry, expected] of controls) {
    const bundle = await open(entry, 1, "connections");
    const graph = page.locator('[data-section="evidence-graph"]');
    const failures = bundle.run_result.acquisitions.filter((item) => item.fetch_status !== "fetched");
    const descriptions = [];
    assert.equal(failures.length, expected.length);
    for (const [index, label] of expected.entries()) {
      const failure = failures[index];
      const node = graph.locator(`[data-node-id="unreachable:${index}"]`);
      assert.ok((await node.getAttribute("aria-label")).includes(label));
      await node.press("Enter");
      const inspector = graph.locator('[data-section="graph-inspector"]');
      const text = await inspector.innerText();
      assert.ok(text.includes(failure.requested_url));
      if (label === "found via link") {
        const parent = bundle.run_result.artifacts.find((item) => item.source_url === failure.discovery_parent_url);
        const description = `Linked (not retrieved) · ${parent.title} → ${new URL(failure.requested_url).hostname}`;
        assert.ok(text.includes(description));
        descriptions[index] = description;
      } else {
        assert.match(text, /connected edges \(0\)/i);
      }
    }
    const paths = graph.locator('path[data-edge-kind="observed_hyperlink"]');
    const legend = graph.getByRole("button", { name: /^Observed hyperlink/ });
    assert.equal(await legend.innerText(), `Observed hyperlink (${await paths.count()})`);
    for (const description of descriptions.filter(Boolean)) {
      assert.equal(await paths.locator("title").filter({ hasText: description }).count(), 1);
    }
    await graph.scrollIntoViewIfNeeded();
    await page.screenshot({ path: join(shots, `${entry.name}-graph.png`) });
    await graph.getByRole("button", { name: "Accessible list" }).click();
    const list = graph.getByRole("list", { name: "Graph nodes" });
    for (const [index, label] of expected.entries()) {
      const text = await list.locator(`[data-node-id="unreachable:${index}"]`).innerText();
      assert.ok(text.includes(label) && text.includes(failures[index].requested_url));
      assert.equal(text.includes("Linked (not retrieved)"), label === "found via link");
      if (descriptions[index]) assert.ok(text.includes(descriptions[index]));
    }
    await page.screenshot({ path: join(shots, `${entry.name}-list.png`), fullPage: true });
    console.log(`PASS ${entry.name}, recorded parent, legend, tooltip and accessible-list provenance`);
  }
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  child.kill();
}
