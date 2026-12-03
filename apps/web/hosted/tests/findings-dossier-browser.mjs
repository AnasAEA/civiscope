import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import axe from "axe-core";
import { chromium } from "playwright";
import { insufficientQuestionFindingsFixture, questionFindingsFixture } from "./fixtures/question-findings.ts";

/**
 * Findings-first dossier on archived analyzer output:
 * - Findings is the default tab and reports claim findings, never a verdict on the article;
 * - model-assisted support, unchecked independence, repeated copies and unsettled claims are
 *   labelled apart, and a conflict is shown first;
 * - claim and evidence passages open at their exact offsets in the saved copy;
 * - open questions keep their request IDs, accept sources only on the latest version, and the
 *   contribute action lands in Help investigate with the request selected;
 * - version changes come from the versioned bundles and say a received source is not a verification;
 * - empty and insufficient states invent nothing; an abstained row is never a one-sided finding;
 *   old deep links still work;
 * - axe and 320/390 px layouts on the new views.
 *
 * Every check runs and reports on its own, so one run lists all failures.
 */

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = join(here, "..", "..");
const hostedRoot = join(webRoot, "hosted");
const standaloneDir = join(hostedRoot, ".next", "standalone");
const shotsDir = process.env.FINDINGS_SHOTS_DIR || "";

const JOB_CPI = "f1d0000000000000000000000000c0a2";
const JOB_DETERMINISTIC = "f1d0000000000000000000000000d371";
const JOB_EMPTY = "f1d000000000000000000000000e0e01";
const JOB_UNAVAILABLE = "f1d000000000000000000000000a0a01";
const JOB_CONFLICT = "f1d00000000000000000000000c0f11c";
const JOB_ABSTAINED = "f1d0000000000000000000000ab57a1d";
const JOB_PRIVATE = "f1d000000000000000000000000b0b01";
const JOB_FOCUSED = "f1d000000000000000000000000ca001";
const JOB_FOCUSED_GAP = "f1d000000000000000000000000ca002";

const CBS_URL = "https://www.cbsnews.com/news/october-cpi-report-elevated-inflation/";
const REQ_SLOWED = "erq_476777849b423cb2da3ae3a0e10d21a1";
const CLAIM_REQUESTS = [
  "erq_476777849b423cb2da3ae3a0e10d21a1",
  "erq_d39f798efd822934c94c01525510c758",
  "erq_ddfac43c6e2dadfe9eab172a79ce3dc9",
];
const CLAIM_SUPPORTED = ["clm_809427ac7d5a86ba2853931e9555f06b", "clm_df5a8ea0d35d46a60f8206f54db56902", REQ_SLOWED];
const CLAIM_CONTRADICTED = "clm_4c887acb33702553b8027d9731193804";
const CLAIM_ENERGY = "clm_809427ac7d5a86ba2853931e9555f06b";
const VERDICT_WORDS = /\b(true|false|fake|accurate|inaccurate|misleading|verified|debunked|trustworthy)\b/i;
const CAF_SOURCE_TITLE = "Palmarès des CAF Awards";
const CAF_QUESTION = "Quel club a remporté le trophée du meilleur club masculin ?";

async function loadFixture(name) {
  return JSON.parse(await readFile(join(here, "fixtures", name), "utf8")).bundle;
}

function summaryFor(id, title, bundles, extra = {}) {
  return {
    id,
    mode: "live",
    state: "complete",
    phase: "finished",
    progress: 100,
    elapsed_seconds: 18,
    has_result: true,
    error: null,
    slot_held: false,
    visibility: "public_open",
    can_contribute: true,
    can_manage_visibility: false,
    latest_version: bundles.length,
    max_versions: 6,
    directory: { title, question: null, publisher: "abc7.com" },
    versions: bundles.map((bundle, index) => ({
      version: index + 1,
      version_record_id: bundle.version_record_id,
      machine_version_id: bundle.machine_version?.machine_version_id ?? `mv_missing_${index}`,
      evidence_request_id: index === 0 ? null : REQ_SLOWED,
      submitted_url: index === 0 ? null : CBS_URL,
      contributed_by: "owner",
      created_at: 1764750000 + index * 600,
    })),
    ...extra,
  };
}

async function startHostedServer() {
  await cp(join(hostedRoot, ".next", "static"), join(standaloneDir, "hosted", ".next", "static"), { recursive: true, force: true });
  await cp(join(hostedRoot, "public"), join(standaloneDir, "hosted", "public"), { recursive: true, force: true });
  const catalogFile = join(standaloneDir, "test-findings-dossier-catalog.json");
  await writeFile(catalogFile, JSON.stringify({ contract: "civiscope-publication-1", investigations: [] }), "utf8");
  const port = 38700 + Math.floor(Math.random() * 1000);
  const child = spawn("node", ["hosted/server.js"], {
    cwd: standaloneDir,
    env: {
      ...process.env,
      PORT: String(port),
      HOSTNAME: "127.0.0.1",
      NODE_ENV: "production",
      CIVISCOPE_PUBLICATION_FILE: catalogFile,
      HOSTED_CITIZEN_ENABLED: "true",
      HOSTED_FIREBASE_PROJECT_ID: "demo-civiscope",
      HOSTED_FIREBASE_WEB_API_KEY: "AIzaSyDemoKeyForFindingsDossier12345",
      HOSTED_FIREBASE_AUTH_DOMAIN: "demo-civiscope.firebaseapp.com",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099",
      HOSTED_LIVE_DEV_GATEWAY_ORIGIN: "http://127.0.0.1:8787",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const origin = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 60; i++) {
    try {
      const response = await fetch(`${origin}/healthz`);
      if (response.ok) return { child, origin };
    } catch {
      // wait for the standalone server
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  child.kill();
  throw new Error("Hosted standalone server did not become ready");
}

const results = [];
async function check(name, fn) {
  try {
    await fn();
    results.push({ name, ok: true });
    console.log(`PASS ${name}`);
  } catch (error) {
    results.push({ name, ok: false, error: error instanceof Error ? error.message : String(error) });
    console.log(`FAIL ${name}: ${error instanceof Error ? error.message.split("\n")[0] : error}`);
  }
}

async function shot(page, name, fullPage = true) {
  if (!shotsDir) return;
  await page.screenshot({ path: join(shotsDir, name), fullPage });
}

async function axeViolations(page) {
  if (!(await page.evaluate(() => Boolean(window.axe)))) await page.addScriptTag({ content: axe.source });
  return page.evaluate(async () => {
    const result = await window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    });
    return result.violations.map(({ id, nodes }) => `${id} x${nodes.length}: ${nodes[0]?.target?.join(" ")}`);
  });
}

function quoteOf(item) {
  return item.span.quote;
}

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

async function main() {
  if (shotsDir) await mkdir(shotsDir, { recursive: true });
  const v1 = await loadFixture("cpi-162-v1.archived-redacted.json");
  const v2 = await loadFixture("cpi-162-v2.archived-redacted.json");
  const frozen = await loadFixture("cpi-prod-deterministic-v1.archived-redacted.json");
  const empty = { ...frozen, claim_comparisons: undefined };
  delete empty.claim_comparisons;
  const unavailable = { ...frozen, machine_version: null, evidence_requests: null, claim_comparisons: undefined };
  delete unavailable.claim_comparisons;

  // A conflict, derived from archived V2 so every span still matches its saved text.
  const conflict = structuredClone(v2);
  const contradicted = conflict.claim_comparisons.comparisons.find((row) => row.claim.claim_id === CLAIM_CONTRADICTED);
  const cbsPage = conflict.run_result.artifacts.find((a) => a.source_url === CBS_URL).version_id;
  contradicted.status = "contradicts";
  contradicted.reason = "matching_scope_with_difference";
  const cbsPassage = v2.claim_comparisons.comparisons
    .flatMap((row) => row.evidence)
    .find((item) => item.span.artifact_version_id === cbsPage);
  contradicted.evidence.push({
    ...cbsPassage,
    relationship: "contradicts",
    reason: "figure_mismatch",
    detail: "The passage gives a different figure for the same month and measure.",
    uncertainty: null,
    source_independence: "unknown",
  });

  // An abstention with a support on another page, the shape K2 derived from archived V2: the energy
  // claim's row abstains because one of its passages holds statements that disagree. Spans unchanged.
  const abstained = structuredClone(v2);
  const abstainedRow = abstained.claim_comparisons.comparisons.find((row) => row.claim.claim_id === CLAIM_ENERGY);
  abstainedRow.status = "abstains";
  abstainedRow.reason = "conflicting_evidence";
  const selfDisagreeing = abstainedRow.evidence.find((item) => item.relationship === "insufficient");
  Object.assign(selfDisagreeing, {
    reason: "conflicting_evidence",
    detail: "Statements within this passage disagree.",
    uncertainty: "No finding is drawn from this passage.",
  });

  const focused = {
    ...v2,
    run_result: { ...v2.run_result, artifacts: [...v2.run_result.artifacts, { ...questionFindingsFixture.artifact, title: CAF_SOURCE_TITLE }] },
    question_findings: {
      ...questionFindingsFixture.bundle.question_findings,
      version_record_id: v2.version_record_id,
      machine_version_id: v2.machine_version.machine_version_id,
    },
  };
  const focusedGap = {
    ...v2,
    question_findings: {
      ...insufficientQuestionFindingsFixture.question_findings,
      version_record_id: v2.version_record_id,
      machine_version_id: v2.machine_version.machine_version_id,
      actionable_request_ids: [REQ_SLOWED],
    },
  };
  const focusedSummary = summaryFor(JOB_FOCUSED, "CAF awards", [v1, focused], {
    directory: { title: "CAF awards", question: "Directory description", publisher: "example.org" },
    question_context: { question: CAF_QUESTION, question_ref: focused.question_findings.question_ref },
  });

  const summaries = {
    [JOB_CPI]: summaryFor(JOB_CPI, "CPI archived analyzer replay (#162)", [v1, v2]),
    [JOB_DETERMINISTIC]: summaryFor(JOB_DETERMINISTIC, "CPI frozen deterministic production V1", [frozen]),
    [JOB_EMPTY]: summaryFor(JOB_EMPTY, "CPI bundle without claim comparison", [empty]),
    [JOB_UNAVAILABLE]: summaryFor(JOB_UNAVAILABLE, "CPI bundle without analysis", [unavailable]),
    [JOB_CONFLICT]: summaryFor(JOB_CONFLICT, "CPI with a conflicting passage", [conflict], { visibility: "public_read", can_contribute: false }),
    [JOB_ABSTAINED]: summaryFor(JOB_ABSTAINED, "CPI with an abstained claim", [abstained]),
    [JOB_FOCUSED]: focusedSummary,
    [JOB_FOCUSED_GAP]: summaryFor(JOB_FOCUSED_GAP, "CPI focused gap", [focusedGap], {
      question_context: { question: "Did inflation slow in October?", question_ref: focusedGap.question_findings.question_ref },
    }),
  };
  const versionsByJob = {
    [JOB_CPI]: { 1: v1, 2: v2 },
    [JOB_DETERMINISTIC]: { 1: frozen },
    [JOB_EMPTY]: { 1: empty },
    [JOB_UNAVAILABLE]: { 1: unavailable },
    [JOB_CONFLICT]: { 1: conflict },
    [JOB_ABSTAINED]: { 1: abstained },
    [JOB_FOCUSED]: { 1: v1, 2: focused },
    [JOB_FOCUSED_GAP]: { 1: focusedGap },
  };

  const { child, origin } = await startHostedServer();
  let serverErr = "";
  child.stderr.on("data", (chunk) => {
    serverErr += chunk.toString();
  });
  const browser = await chromium.launch();

  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    const versionRequests = [];
    await page.route(`${origin}/api/investigations/**`, async (route) => {
      const path = new URL(route.request().url()).pathname.replace("/api/investigations/v1/demo", "");
      const match = path.match(/^\/jobs\/([a-f0-9]{32})(?:\/(result|versions\/(\d)))?$/);
      if (!match || !summaries[match[1]]) {
        return route.fulfill({ status: 404, json: { detail: "unknown_job" } });
      }
      const [, jobId, suffix, versionText] = match;
      if (!suffix) return route.fulfill({ json: summaries[jobId] });
      const versions = versionsByJob[jobId];
      const version = suffix === "result" ? Object.keys(versions).length : Number(versionText);
      versionRequests.push(`${jobId}:${version}`);
      return route.fulfill({ json: versions[version] });
    });

    const findingsTab = page.getByRole("tab", { name: "Findings" });
    const summary = page.locator('[data-section="findings-summary"]');
    const reader = page.locator('[data-section="saved-passage-reader"]');

    await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
    await summary.waitFor({ timeout: 20_000 });

    await check("Findings is the default tab and states claim findings, not a verdict", async () => {
      assert.equal(await findingsTab.getAttribute("aria-selected"), "true");
      const tabs = await page.getByRole("tab").allInnerTexts();
      assert.deepEqual(
        tabs.map((text) => text.replace(/\s*\d+$/, "").trim()),
        ["Findings", "Help investigate", "Sources", "Connections", "Methodology"]
      );
      const headline = await summary.locator('[data-field="findings-headline"]').innerText();
      assert.match(headline, /compared 10 claims/);
      assert.match(headline, /3 claims with a supporting passage and 7 not settled/);
      assert.match(headline, /not a verdict on the article/);
      assert.doesNotMatch(headline, VERDICT_WORDS);
      const counts = await summary.locator('[data-section="findings-counts"] dd.tabular-nums').allInnerTexts();
      assert.deepEqual(counts, ["0", "3", "7"]);
      // The graph and process metrics are no longer on the default view.
      assert.equal(await page.locator('[data-section="evidence-graph"]').count(), 0);
      assert.equal(await page.locator('[data-section="investigation-overview"]').count(), 0);
      await shot(page, "cpi-v2-findings-1440.png");
      await page.getByRole("tablist").scrollIntoViewIfNeeded();
      await page.evaluate(() => window.scrollBy(0, -80));
      await shot(page, "cpi-v2-findings-top-1440.png", false);
      await page.evaluate(() => window.scrollTo(0, 0));
    });

    await check("Supporting findings show the claim, its source, model assistance and unchecked independence", async () => {
      const cards = page.locator('[data-section="findings-supporting"] [data-section="claim-finding"]');
      assert.equal(await cards.count(), 3);
      assert.deepEqual((await cards.evaluateAll((nodes) => nodes.map((n) => n.dataset.claimId))).sort(), [...CLAIM_SUPPORTED].sort());
      for (let index = 0; index < 3; index++) {
        const card = cards.nth(index);
        assert.equal(await card.getAttribute("data-basis"), "model");
        const text = await card.innerText();
        assert.match(text, /Supporting passage found/);
        assert.match(text, /Model-assisted/);
        assert.match(text, /Independence not checked/);
        assert.match(text, /Added by a contributor/);
        assert.match(await card.locator('[data-field="interpretation"]').innerText(), /According to a language model/);
        assert.match(await card.locator('[data-field="interpretation"]').innerText(), /not independent confirmation/);
        assert.ok((await card.locator('[data-finding-origin="model_assisted"]').count()) > 0);
      }
      // The request that received the CBS page is still open and says receipt is not verification.
      const slowed = page.locator(`[data-section="claim-finding"][data-claim-id="${REQ_SLOWED}"]`);
      const requestLine = slowed.locator('[data-section="finding-request"]');
      assert.match(await requestLine.innerText(), new RegExp(`${REQ_SLOWED}.*open`));
      assert.match(await requestLine.locator('[data-field="candidate-received"]').innerText(), /does not verify the claim/);
    });

    await check("Unsettled claims are listed apart, request-bound ones first", async () => {
      const section = page.locator('[data-section="findings-unsettled"]');
      await section.getByRole("heading", { name: "Claims the evidence does not settle (7)" }).waitFor();
      const shown = section.locator('[data-section="claim-finding"]');
      assert.equal(await shown.count(), 4);
      const firstTwo = await shown.evaluateAll((nodes) => nodes.slice(0, 2).map((n) => n.dataset.claimId));
      assert.deepEqual(firstTwo.sort(), CLAIM_REQUESTS.slice(1).sort());
      await section.getByRole("button", { name: "Show 3 more unsettled claims" }).click();
      assert.equal(await shown.count(), 7);
      assert.ok(
        (await shown.evaluateAll((nodes) => nodes.map((n) => n.dataset.stance))).every((stance) => stance === "unresolved")
      );
      const first = shown.first();
      assert.match(await first.locator('[data-field="interpretation"]').innerText(), /none was close enough/);
      assert.equal(await first.getByRole("button", { name: /Submit primary source/ }).count(), 0, "the action lives in Open questions");
    });

    await check("Evidence passage opens at its exact offsets in the saved copy", async () => {
      const card = page.locator(`[data-section="claim-finding"][data-claim-id="${REQ_SLOWED}"]`);
      const passage = card.locator('li[data-relationship="supports"]').first();
      const quote = (await passage.locator("blockquote").innerText()).trim().slice(1, -1);
      await passage.getByRole("button", { name: /^Read exact passage on / }).click();
      await reader.waitFor({ timeout: 3000 });
      assert.equal((await reader.locator("mark").allTextContents()).join(""), quote);
      await page.waitForTimeout(400);
      const mark = await reader.locator("mark").first().boundingBox();
      assert.ok(mark && mark.y >= 0 && mark.y < 900, `highlight at y=${mark?.y}`);
      await reader.getByRole("button", { name: "Close reader" }).click();
    });

    await check("Claim passage opens in the article copy", async () => {
      const card = page.locator(`[data-section="claim-finding"][data-claim-id="${REQ_SLOWED}"]`);
      await card.getByRole("button", { name: /^Read it in the article on abc7\.com/ }).click();
      await reader.waitFor({ timeout: 3000 });
      assert.equal(
        (await reader.locator("mark").allTextContents()).join(""),
        "Still, inflation slowed on a monthly basis from September, when prices climbed 0.6%."
      );
      await reader.getByRole("button", { name: "Close reader" }).click();
    });

    await check("Open questions keep request IDs and guidance; documents are summarised", async () => {
      const section = page.locator('[data-section="open-questions"]');
      await section.getByRole("heading", { name: "Open questions you can help answer (30)" }).waitFor();
      const cards = section.locator('[data-section="open-question"]');
      const ids = await cards.evaluateAll((nodes) => nodes.map((n) => [n.dataset.requestId, n.dataset.questionKind]));
      assert.deepEqual(ids.filter(([, kind]) => kind === "claim").map(([id]) => id).sort(), [...CLAIM_REQUESTS].sort());
      assert.deepEqual(ids.filter(([, kind]) => kind !== "claim").map(([, kind]) => kind), ["corroboration", "date"]);
      const slowed = section.locator(`[data-request-id="${REQ_SLOWED}"]`);
      assert.match(await slowed.innerText(), /Where does this figure or statement come from\?/);
      assert.match(await slowed.locator('[data-field="candidate-received"]').innerText(), /does not answer the question or verify the claim/);
      assert.match(await slowed.innerText(), new RegExp(REQ_SLOWED));
      assert.match(await section.locator('[data-section="open-questions-documents"]').innerText(), /25 linked pages could not be saved or read/);
      await section.scrollIntoViewIfNeeded();
      if (shotsDir) await section.screenshot({ path: join(shotsDir, "cpi-v2-open-questions-1440.png") });
    });

    await check("Finding cards link to their open question", async () => {
      const card = page.locator(`[data-section="claim-finding"][data-claim-id="${REQ_SLOWED}"]`);
      await card.getByRole("link", { name: "Go to this open question" }).click();
      await page.waitForTimeout(300);
      assert.equal(new URL(page.url()).hash, `#question-${REQ_SLOWED}`);
      const box = await page.locator(`#question-${REQ_SLOWED}`).boundingBox();
      assert.ok(box && box.y >= 0 && box.y < 900, `question at y=${box?.y}`);
    });

    await check("Contributing from Findings opens Help investigate with the request selected", async () => {
      const question = page.locator(`[data-section="open-question"][data-request-id="${CLAIM_REQUESTS[1]}"]`);
      await question.getByRole("button", { name: /^Submit primary source/ }).click();
      const helpTab = page.getByRole("tab", { name: /Help investigate/ });
      assert.equal(await helpTab.getAttribute("aria-selected"), "true");
      const panel = page.locator('[data-section="contextual-contribution"]');
      await panel.waitFor({ timeout: 3000 });
      assert.match(await panel.innerText(), new RegExp(CLAIM_REQUESTS[1]));
      assert.equal(new URL(page.url()).searchParams.get("contribute"), CLAIM_REQUESTS[1]);
      await page.locator('[data-section="help-guidance"]').waitFor();
      await page.locator('[data-section="grouped-evidence-requests"]').waitFor();
      assert.deepEqual(await axeViolations(page), []);
      await shot(page, "cpi-v2-help-investigate-1440.png", false);
    });

    await check("Version 2 explains what changed and loads Version 1 only when asked", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
      const changes = page.locator('[data-section="version-changes"]');
      await changes.waitFor({ timeout: 20_000 });
      assert.equal(await changes.getAttribute("data-previous-compared"), "false");
      // Closed by default: only the summary line shows until it is opened.
      assert.equal(await changes.evaluate((node) => node.open), false);
      const summaryLine = changes.locator("summary");
      assert.match(await summaryLine.innerText(), /What changed in Version 2\s+2 requests received a source, still open$/);
      await changes.locator("summary").click();
      const text = await changes.innerText();
      assert.match(text, /What changed in Version 2/);
      assert.match(text, /A source was submitted \(www\.cbsnews\.com\) for request erq_476777849b423cb2da3ae3a0e10d21a1/);
      assert.match(text, /2 evidence requests received a source and remain open\. Receiving a source does not verify a claim\./);
      assert.match(text, /could not be matched one by one with Version 1/);
      const before = versionRequests.length;
      assert.equal(versionRequests.slice(-1)[0], `${JOB_CPI}:2`);
      await changes.getByRole("button", { name: "Compare claims with Version 1" }).click();
      await changes.locator('[data-field="claim-changes"]').waitFor({ timeout: 5000 });
      assert.deepEqual(versionRequests.slice(before), [`${JOB_CPI}:1`]);
      assert.equal(await changes.getAttribute("data-previous-compared"), "true");
      assert.match(await changes.locator('[data-field="claim-changes"]').innerText(), /3 claims changed/);
      assert.match(await summaryLine.innerText(), /2 new saved pages · 3 claims changed · 2 requests received a source, still open$/);
      assert.match(await changes.locator('[data-field="added-sources"]').innerText(), /stockanalysis\.com \(added by a contributor\)/);
      // The dossier itself still shows Version 2.
      const workspace = page.locator('[data-section="dossier-workspace"]');
      assert.equal(await workspace.getAttribute("data-version-record-id"), v2.version_record_id);
      assert.equal(await page.locator('[data-section="version-timeline"]').getByRole("button", { name: /^V2\b/ }).getAttribute("aria-pressed"), "true");
      await changes.scrollIntoViewIfNeeded();
      if (shotsDir) await changes.screenshot({ path: join(shotsDir, "cpi-v2-version-changes-1440.png") });
    });

    await check("An earlier version is readable but takes no contributions", async () => {
      await page.locator('[data-section="version-timeline"]').getByRole("button", { name: /^V1\b/ }).click();
      await page.waitForFunction(
        (record) => document.querySelector('[data-section="dossier-workspace"]')?.getAttribute("data-version-record-id") === record,
        v1.version_record_id
      );
      assert.equal(await page.locator('[data-section="version-changes"]').count(), 0);
      assert.equal(await page.locator('[data-section="citizen-findings"]').getAttribute("data-findings-state"), "insufficient");
      assert.equal(await page.getByRole("button", { name: /Submit primary source/ }).count(), 0);
      assert.match(await page.locator('[data-field="contribution-access"]').first().innerText(), /earlier version.*Version 2/);
      await page.getByRole("tab", { name: /Help investigate/ }).click();
      assert.equal(await page.getByRole("button", { name: /Submit primary source/ }).count(), 0);
      await findingsTab.click();
      // A contribute link to an earlier version explains instead of offering a form the gateway would refuse.
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=1&contribute=${REQ_SLOWED}`);
      const panel = page.locator('[data-section="contextual-contribution"]');
      await panel.waitFor({ timeout: 20_000 });
      await panel.locator('[data-field="contribution-access"]').waitFor({ timeout: 5000 });
      assert.match(await panel.innerText(), /earlier version.*Version 2/);
      assert.equal(await page.locator("#contrib-url").count(), 0);
      assert.equal(await page.locator('[data-section="contribute-auth-prompt"]').count(), 0);
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=1`);
      await page.locator('[data-section="findings-summary"]').waitFor({ timeout: 20_000 });
      // Back on V2 the change summary uses the V1 bundle already loaded.
      const before = versionRequests.length;
      await page.locator('[data-section="version-timeline"]').getByRole("button", { name: /^V2\b/ }).click();
      await page.locator('[data-section="version-changes"][data-previous-compared="true"]').waitFor({ timeout: 5000 });
      assert.deepEqual(versionRequests.slice(before), [`${JOB_CPI}:2`]);
    });

    await check("Insufficient evidence: nothing settled, every claim still listed", async () => {
      await page.goto(`${origin}/investigations/${JOB_DETERMINISTIC}?v=1`);
      await summary.waitFor({ timeout: 20_000 });
      assert.equal(await page.locator('[data-section="citizen-findings"]').getAttribute("data-findings-state"), "insufficient");
      assert.match(await summary.innerText(), /None of them is supported or contradicted by a saved passage yet/);
      assert.match(await summary.innerText(), /not a sign the article is right or wrong/);
      assert.equal(await page.locator('[data-section="findings-supporting"]').count(), 0);
      assert.equal(await page.locator('[data-section="findings-conflicting"]').count(), 0);
      await page.locator('[data-section="findings-insufficient"]').waitFor();
      assert.equal(await page.locator('[data-section="findings-unsettled"] [data-section="claim-finding"]').count(), 3);
      assert.equal(await page.getByText(/Model-assisted/).count(), 0);
      assert.doesNotMatch(await summary.locator('[data-field="findings-headline"]').innerText(), VERDICT_WORDS);
      await shot(page, "frozen-deterministic-insufficient-1440.png");
    });

    await check("No claim comparison: an empty state that still offers the open questions", async () => {
      await page.goto(`${origin}/investigations/${JOB_EMPTY}?v=1`);
      await summary.waitFor({ timeout: 20_000 });
      assert.equal(await page.locator('[data-section="citizen-findings"]').getAttribute("data-findings-state"), "not_compared");
      assert.match(await page.locator('[data-section="findings-empty"]').innerText(), /says nothing about whether the article is accurate/);
      assert.equal(await page.locator('[data-section="claim-finding"]').count(), 0);
      assert.equal(await page.locator('[data-section="findings-counts"]').count(), 0);
      assert.equal(await page.locator('[data-section="open-question"][data-question-kind="claim"]').count(), 3);
      await shot(page, "no-comparison-empty-1440.png");
    });

    await check("No analysis at all: unavailable state, no invented questions", async () => {
      await page.goto(`${origin}/investigations/${JOB_UNAVAILABLE}?v=1`);
      await summary.waitFor({ timeout: 20_000 });
      assert.equal(await page.locator('[data-section="citizen-findings"]').getAttribute("data-findings-state"), "unavailable");
      assert.match(await summary.innerText(), /could not analyse this version/);
      assert.match(await page.locator('[data-section="open-questions"]').innerText(), /Evidence requests are not available for this version/);
      assert.equal(await page.locator('[data-section="open-question"]').count(), 0);
    });

    await check("An abstained claim is not settled, both sides stay readable, and it counts nowhere as support", async () => {
      await page.goto(`${origin}/investigations/${JOB_ABSTAINED}?v=1`);
      await summary.waitFor({ timeout: 20_000 });
      const headline = await summary.locator('[data-field="findings-headline"]').innerText();
      assert.match(headline, /2 claims with a supporting passage and 8 not settled \(1 where the saved passages disagree\)/);
      assert.deepEqual(await summary.locator('[data-section="findings-counts"] dd.tabular-nums').allInnerTexts(), ["0", "2", "8"]);
      assert.equal(await page.locator(`[data-section="findings-supporting"] [data-claim-id="${CLAIM_ENERGY}"]`).count(), 0);
      assert.equal(await page.locator('[data-section="findings-supporting"] [data-section="claim-finding"]').count(), 2);
      const unsettled = page.locator('[data-section="findings-unsettled"]');
      const more = unsettled.getByRole("button", { name: /more unsettled/ });
      if (await more.count()) await more.click();
      const card = unsettled.locator(`[data-section="claim-finding"][data-claim-id="${CLAIM_ENERGY}"]`);
      await card.waitFor({ timeout: 3000 });
      assert.equal(await card.getAttribute("data-stance"), "unresolved");
      assert.match(await card.innerText(), /Not settled by the evidence/);
      assert.doesNotMatch(await card.innerText(), /Supporting passage found/);
      assert.match(
        await card.locator('[data-field="interpretation"]').innerText(),
        /^A saved passage holds statements that disagree with each other, so the comparison left this claim unsettled\./
      );
      const weighed = card.locator('[data-field="weighed-passages"] > li');
      assert.deepEqual(await weighed.evaluateAll((nodes) => nodes.map((n) => [n.dataset.relationship, n.dataset.findingOrigin])), [
        ["disagrees", "no_finding"],
        ["supports", "model_assisted"],
      ]);
      const disagreeing = weighed.nth(0);
      assert.match(await disagreeing.innerText(), /Statements disagree/);
      assert.match(await disagreeing.innerText(), /Statements within this passage disagree\./);
      assert.match(await weighed.nth(1).innerText(), /Model-assisted/);
      // Each side opens at its exact offsets in the saved copy.
      for (const index of [0, 1]) {
        const item = weighed.nth(index);
        const quote = (await item.locator("blockquote").innerText()).trim().slice(1, -1);
        await item.getByRole("button", { name: /^Read exact passage on / }).click();
        await reader.waitFor({ timeout: 3000 });
        assert.equal((await reader.locator("mark").allTextContents()).join(""), quote);
        await reader.getByRole("button", { name: "Close reader" }).click();
      }
      assert.equal(quoteOf(selfDisagreeing), (await disagreeing.locator("blockquote").innerText()).trim().slice(1, -1));
      assert.deepEqual(await axeViolations(page), []);
      await card.scrollIntoViewIfNeeded();
      if (shotsDir) await card.screenshot({ path: join(shotsDir, "abstained-finding-card-1440.png") });
    });

    await check("A conflicting passage is shown first and read-only investigations offer no action", async () => {
      await page.goto(`${origin}/investigations/${JOB_CONFLICT}?v=1`);
      await summary.waitFor({ timeout: 20_000 });
      const sections = await page.locator('[data-section^="findings-"]').evaluateAll((nodes) => nodes.map((n) => n.dataset.section));
      assert.ok(sections.indexOf("findings-conflicting") < sections.indexOf("findings-supporting"), sections.join(","));
      const card = page.locator(`[data-section="findings-conflicting"] [data-claim-id="${CLAIM_CONTRADICTED}"]`);
      assert.equal(await card.getAttribute("data-stance"), "conflicting");
      assert.equal(await card.getAttribute("data-basis"), "rules");
      const text = await card.innerText();
      assert.match(text, /Conflicting passage found/);
      assert.match(text, /Rule match/);
      assert.match(text, /measure different things/);
      assert.match(text, /does not show which one is right/);
      assert.match(await summary.locator('[data-field="findings-headline"]').innerText(), /1 claim with a conflicting passage/);
      assert.equal(await page.getByRole("button", { name: /Submit primary source/ }).count(), 0);
      assert.match(await page.locator('[data-field="contribution-access"]').first().innerText(), /not open to contributions/);
      await card.scrollIntoViewIfNeeded();
      if (shotsDir) await card.screenshot({ path: join(shotsDir, "conflict-finding-card-1440.png") });
    });

    await check("Old and new deep links land on the right view", async () => {
      const cases = [
        [`?v=2&tab=overview`, "Findings"],
        [`?v=2&tab=findings`, "Findings"],
        [`?v=2&tab=evidence`, "Help investigate"],
        [`?v=2&tab=sources`, "Sources"],
        [`?v=2&tab=connections`, "Connections"],
        [`?v=2&tab=methodology`, "Methodology"],
        [`?v=2&tab=evidence#evidence-requests`, "Help investigate"],
        [`?v=2#evidence-requests`, "Help investigate"],
        [`?v=2&contribute=${CLAIM_REQUESTS[2]}`, "Help investigate"],
        [`?v=2&tab=nonsense`, "Findings"],
      ];
      for (const [query, tab] of cases) {
        await page.goto(`${origin}/investigations/${JOB_CPI}${query}`);
        const selected = page.getByRole("tab", { selected: true });
        await selected.waitFor({ timeout: 20_000 });
        await page.waitForTimeout(150);
        assert.equal((await selected.innerText()).replace(/\s*\d+$/, "").trim(), tab, query);
        if (query.includes("contribute=")) {
          await page.locator('[data-section="contextual-contribution"]').waitFor({ timeout: 3000 });
        }
      }
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=connections`);
      await page.locator('[data-section="evidence-graph"]').waitFor({ timeout: 20_000 });
      await page.locator('[data-section="investigation-overview"]').waitFor();
      await page.locator('[data-section="connections-panel"]').waitFor();
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=sources`);
      const sources = page.locator('[data-section="saved-sources"]');
      await sources.waitFor({ timeout: 20_000 });
      assert.equal(await sources.getByText("Contributed source", { exact: true }).count(), 2);
      assert.equal(await sources.getByText("Submitted article", { exact: true }).count(), 1);
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2&tab=methodology`);
      const coverage = page.locator('[data-field="coverage-summary"]');
      await coverage.waitFor({ timeout: 20_000 });
      assert.match(await coverage.innerText(), /7 of 10 pages tried were saved \(3 blocked by the site's robots rules\)/);
    });

    await check("Private investigations stay private", async () => {
      await page.goto(`${origin}/investigations/${JOB_PRIVATE}`);
      await page.locator('[data-section="private-denied"]').waitFor({ timeout: 20_000 });
      assert.equal(await page.locator('[data-section="citizen-findings"]').count(), 0);
    });

    await check("Findings and open questions have no axe violations", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
      await summary.waitFor({ timeout: 20_000 });
      await page.locator('[data-section="findings-unsettled"]').getByRole("button", { name: /more unsettled/ }).click();
      assert.deepEqual(await axeViolations(page), []);
      await page.goto(`${origin}/investigations/${JOB_CONFLICT}?v=1`);
      await summary.waitFor({ timeout: 20_000 });
      assert.deepEqual(await axeViolations(page), []);
    });

    await check("Question findings precede claim counts and keep the original quote in both languages", async () => {
      const focusedPanel = page.locator('[data-section="question-findings"]');
      const quote = questionFindingsFixture.bundle.question_findings.passages[0].span.quote;
      async function assertFocused(heading, link) {
        await focusedPanel.getByRole("heading", { name: heading }).waitFor({ timeout: 20_000 });
        assert.equal(await focusedPanel.locator('[data-field="citizen-question"]').textContent(), CAF_QUESTION);
        assert.equal(await page.getByText("Directory description", { exact: true }).count(), 0);
        assert.equal(await focusedPanel.getByText(CAF_SOURCE_TITLE, { exact: true }).textContent(), CAF_SOURCE_TITLE);
        assert.equal(await focusedPanel.locator("blockquote").textContent(), quote);
        assert.equal(await focusedPanel.locator("blockquote").getAttribute("lang"), "fr");
        assert.equal(await focusedPanel.getByRole("link", { name: new RegExp(link) }).getAttribute("href"), questionFindingsFixture.artifact.source_url);
        assert.ok((await focusedPanel.boundingBox()).y < (await summary.boundingBox()).y);
      }
      try {
        await page.setExtraHTTPHeaders({ "Accept-Language": "en-US,en;q=0.9" });
        await page.goto(`${origin}/investigations/${JOB_FOCUSED}?v=2`);
        await assertFocused("Findings for this question", "Open the source");
        await page.getByRole("button", { name: "Français", exact: true }).click();
        await assertFocused("Résultats pour cette question", "Ouvrir la source");
        assert.equal(await page.locator("html").getAttribute("lang"), "fr");
        assert.equal(new URL(page.url()).searchParams.get("v"), "2");
        await page.reload();
        await assertFocused("Résultats pour cette question", "Ouvrir la source");
        assert.deepEqual(await axeViolations(page), []);
        await focusedPanel.getByRole("button", { name: "Lire le passage conservé" }).click();
        await reader.locator("mark").first().waitFor();
        assert.equal((await reader.locator("mark").allTextContents()).join(""), quote);
        await page.goto(`${origin}/investigations/${JOB_FOCUSED}?v=1`);
        await summary.waitFor({ timeout: 20_000 });
        assert.equal(await focusedPanel.locator('[data-field="citizen-question"]').textContent(), CAF_QUESTION);
        assert.equal(await focusedPanel.locator("blockquote").count(), 0);
        assert.match(await page.locator('[data-section="open-questions"]').innerText(), /Questions ouvertes/);
        focusedSummary.question_context = { question: CAF_QUESTION, question_ref: "other_question" };
        await page.goto(`${origin}/investigations/${JOB_FOCUSED}?v=2`);
        await focusedPanel.getByText("Les résultats pour cette question n’ont pas pu être lus dans cette version.").waitFor();
        assert.equal(await focusedPanel.locator("blockquote").count(), 0);
        focusedSummary.question_context = { question: CAF_QUESTION, question_ref: focused.question_findings.question_ref };
        await page.setExtraHTTPHeaders({ "Accept-Language": "fr-FR,fr;q=0.9" });
        await page.reload();
        await assertFocused("Résultats pour cette question", "Ouvrir la source");
        await page.getByRole("button", { name: "English", exact: true }).click();
        await assertFocused("Findings for this question", "Open the source");
        await page.reload();
        await assertFocused("Findings for this question", "Open the source");
        assert.equal(await page.locator("html").getAttribute("lang"), "en");
      } finally {
        focusedSummary.question_context = { question: CAF_QUESTION, question_ref: focused.question_findings.question_ref };
        await page.setExtraHTTPHeaders({});
      }
    });

    await check("Focused contributions use the supplied open request and keep failed fetches in diagnostics", async () => {
      await page.goto(`${origin}/investigations/${JOB_FOCUSED_GAP}`);
      const focusedPanel = page.locator('[data-section="question-findings"]');
      await focusedPanel.getByText("Insufficient evidence", { exact: true }).waitFor({ timeout: 20_000 });
      assert.equal(await focusedPanel.locator("blockquote").count(), 0);
      assert.deepEqual(await focusedPanel.locator("[data-request-id]").evaluateAll((rows) => rows.map((row) => row.dataset.requestId)), [REQ_SLOWED]);
      assert.equal(await page.locator('[data-section="open-questions-documents"]').count(), 0);
      await focusedPanel.getByRole("button", { name: "Collection diagnostics" }).click();
      const failure = v2.run_result.acquisitions.find((item) => item.fetch_status !== "fetched");
      await page.locator('[data-section="methodology-panel"]').getByText(failure.requested_url, { exact: true }).waitFor();
      await findingsTab.click();
      await focusedPanel.getByRole("button", { name: "Submit a primary source" }).click();
      assert.match(await page.locator('[data-section="contextual-contribution"]').innerText(), new RegExp(REQ_SLOWED));
    });

    await check("Findings tabs keep the ARIA keyboard pattern", async () => {
      await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
      await findingsTab.waitFor({ timeout: 20_000 });
      await findingsTab.focus();
      await page.keyboard.press("ArrowRight");
      const help = page.getByRole("tab", { name: /Help investigate/ });
      assert.equal(await help.getAttribute("aria-selected"), "true");
      assert.equal(await help.evaluate((node) => document.activeElement === node), true);
      await page.keyboard.press("End");
      assert.equal(await page.getByRole("tab", { name: "Methodology" }).getAttribute("aria-selected"), "true");
      await page.keyboard.press("Home");
      assert.equal(await findingsTab.getAttribute("aria-selected"), "true");
      const panel = page.getByRole("tabpanel");
      assert.equal(await panel.getAttribute("aria-labelledby"), await findingsTab.getAttribute("id"));
    });

    for (const width of [320, 390]) {
      await check(`Mobile ${width} px findings, help and connections views have no overflow`, async () => {
        await page.setViewportSize({ width, height: 844 });
        for (const query of ["?v=2", "?v=2&tab=evidence", "?v=2&tab=connections"]) {
          await page.goto(`${origin}/investigations/${JOB_CPI}${query}`);
          await page.getByRole("tabpanel").waitFor({ timeout: 20_000 });
          await page.waitForTimeout(200);
          const value = await overflow(page);
          assert.ok(value <= 1, `${query}: horizontal overflow ${value}px`);
        }
        await page.goto(`${origin}/investigations/${JOB_CPI}?v=2`);
        await summary.waitFor({ timeout: 20_000 });
        await shot(page, `cpi-v2-findings-${width}.png`);
        await page.locator('[data-section="findings-supporting"]').scrollIntoViewIfNeeded();
        await shot(page, `cpi-v2-finding-card-${width}.png`, false);
        await page.getByRole("tablist").scrollIntoViewIfNeeded();
        await shot(page, `cpi-v2-findings-top-${width}.png`, false);
        await page.setViewportSize({ width: 1440, height: 900 });
      });
    }

    await check("No uncaught page errors", async () => {
      assert.deepEqual(pageErrors, []);
    });
  } finally {
    await browser.close();
    child.kill();
  }

  const failed = results.filter((item) => !item.ok);
  console.log(`\n${results.length - failed.length}/${results.length} findings dossier checks passed`);
  if (failed.length > 0) {
    if (serverErr) console.error(serverErr.slice(-2000));
    for (const item of failed) console.error(`- ${item.name}\n  ${item.error}`);
    process.exit(1);
  }
}

await main();
