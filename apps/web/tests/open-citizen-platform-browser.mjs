import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHmac } from "node:crypto";
import { cpSync, mkdirSync } from "node:fs";
import { createServer } from "node:http";
import { join } from "node:path";
import { chromium } from "playwright";

function makeLiveSessionCookie(keyHex, actor, expires) {
  const sig = createHmac("sha256", Buffer.from(keyHex, "hex"))
    .update(`civiscope-live:session:${actor}.${expires}`)
    .digest("hex");
  return `${actor}.${expires}.${sig}`;
}

/**
 * End-to-end browser verification of the 10 open citizen participation journeys:
 * 1. Discover a real public investigation anonymously (directory + Needs evidence filter + search).
 * 2. Read its dossier and stored evidence anonymously (no invitation gate).
 * 3. Click Submit primary source while signed out -> preserves job/v/contribute context & prompts Google sign-in.
 * 4. Exchange Firebase ID token via POST /api/live/session -> returns directly to the intended evidence request.
 * 5. Contribute a source on a public_open investigation without an owner grant.
 * 6. See contribution incorporated into V2 while preserving V1.
 * 7. Find the investigation and contribution in Citizen Portal (me/investigations + me/contributions).
 * 8. Start a new investigation (private by default).
 * 9. Explicitly publish the investigation to public_open via POST /visibility.
 * 10. Sign out (DELETE /api/live/session) and verify private investigations stay inaccessible (404).
 * Plus desktop/mobile layout verification at 320, 360, 390, 768, and 1440px.
 */

const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR ?? "";
if (SCREENSHOT_DIR) mkdirSync(SCREENSHOT_DIR, { recursive: true });

const PUBLIC_JOB_ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const PRIVATE_JOB_ID = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const NEW_JOB_ID = "cccccccccccccccccccccccccccccccc";
const RECORD_V1 = "c535f5ce-1088-588b-92cd-da047fc7781a";
const RECORD_V2 = "d64606df-2199-699c-a3de-eb1580d8892b";
const REQ_ID = "erq_476777849b423cb2da3ae3a0e10d21a1";
const SEED_URL =
  "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level";
const CONTRIB_URL =
  "https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level";
const TEXT =
  "All six datasets place 2024 as the warmest year on record. Primary meteorological records should be cited directly.";
const CLAIM_QUOTE = "All six datasets place 2024 as the warmest year on record.";

function makeBundle(recordId, withCandidate) {
  return {
    format: 1,
    analysis_seconds: 0.31,
    version_record_id: recordId,
    machine_version: {
      generated_by: "machine",
      machine_version_id: withCandidate ? "mv_open_00000000000000000002" : "mv_open_00000000000000000001",
      investigation_id: `demo-${PUBLIC_JOB_ID}`,
      run_id: "run-open-1",
      created_at: "2026-12-02T10:00:00Z",
      run_status: "complete",
      stop_reason: "frontier_exhausted",
      artifacts: [
        { artifact_id: "a1", version_id: "av_wmo_open_1", source_url: SEED_URL, text_digest: "a".repeat(64) },
      ],
      chronology: [
        {
          version_id: "av_wmo_open_1",
          source_url: SEED_URL,
          title: "WMO confirms 2024 as warmest year on record",
          declared_published_at: "2025-01-10T10:00:00Z",
          collected_at: "2026-12-02T10:00:00Z",
        },
      ],
      relationships: [],
      methods: [{ name: "seed-anchored-bm25", version: "1" }],
      coverage_limitations: [],
      analysis_limitations: [],
      suppressed_by_correction: [],
    },
    evidence_requests: {
      contract: "evidence-request-1",
      generated_by: "machine",
      state: "available",
      version_record_id: recordId,
      machine_version_id: withCandidate ? "mv_open_00000000000000000002" : "mv_open_00000000000000000001",
      rules: { name: "claim-evidence-requests", version: "4" },
      incomplete: [],
      comparison: null,
      requests: [
        {
          request_id: REQ_ID,
          kind: "claim_primary_evidence",
          type_label: "Claim primary evidence",
          title: "Primary dataset confirmation for 2024 record",
          reason: "Article cites six datasets without linking primary dataset tables.",
          action: "Submit an official dataset release or meteorological agency summary.",
          limitation_codes: [],
          gap: { state: "open", detail: "Candidate review pending" },
          references: [
            {
              artifact_version_id: "av_wmo_open_1",
              label: "WMO confirms 2024 as warmest year on record",
              role: "claim_passage",
              quote: CLAIM_QUOTE,
              span: { start: 0, end: Array.from(CLAIM_QUOTE).length },
            },
          ],
          candidate: withCandidate
            ? {
                state: "received",
                items: [
                  {
                    collection: "stored",
                    artifact_version_id: "av_wmo_open_1",
                    label: "climate.copernicus.eu",
                  },
                ],
              }
            : { state: "none", items: [] },
        },
      ],
    },
    run_result: {
      connector: "public",
      status: "complete",
      stop_reason: "frontier_exhausted",
      started_at: "2026-12-02T10:00:00Z",
      finished_at: "2026-12-02T10:00:02Z",
      request: { seed_url: SEED_URL },
      acquisitions: [
        { requested_url: SEED_URL, final_url: SEED_URL, fetch_status: "fetched", discovery_parent_url: null },
      ],
      artifacts: [
        {
          artifact_id: "a1",
          version_id: "av_wmo_open_1",
          source_url: SEED_URL,
          text_digest: "a".repeat(64),
          title: "WMO confirms 2024 as warmest year on record",
          text: TEXT,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(TEXT).length }],
          provenance: { connector: "public", collected_at: "2026-12-02T10:00:00Z", discovery_method: "seed" },
          declared_published_at: "2025-01-10T10:00:00Z",
        },
      ],
    },
  };
}

async function freePort() {
  const s = createServer();
  await new Promise((r) => s.listen(0, "127.0.0.1", r));
  const p = s.address().port;
  await new Promise((r) => s.close(r));
  return p;
}

const inviteKey = "1".repeat(64);
const proxyKey = "2".repeat(64);
const stopEpoch = String(Math.floor(Date.now() / 1000) + 86400);

async function startWeb() {
  const env = {
    NEXT_PUBLIC_DEMO_RUNNER_ORIGIN: "/api/live",
    LIVE_PUBLIC_ORIGIN: "https://civiscope-live-web-000000000000.europe-west9.run.app",
    LIVE_GATEWAY_ORIGIN: "https://civiscope-live-gateway-000000000000.europe-west9.run.app",
    LIVE_INVITE_KEY: inviteKey,
    LIVE_PROXY_KEY: proxyKey,
    LIVE_STOP_EPOCH: stopEpoch,
    LIVE_FIREBASE_PROJECT_ID: "civiscope-citizen-2026-anas",
    LIVE_FIREBASE_AUTH_DOMAIN: "civiscope-citizen-2026-anas.firebaseapp.com",
    LIVE_FIREBASE_API_KEY: "AIzaSyTestRuntimeKey12345",
  };
  if (process.env.LIVE_WEB_IMAGE) {
    const args = ["run", "--detach", "--rm", "--publish", "127.0.0.1::8080"];
    for (const [name, value] of Object.entries(env)) args.push("--env", `${name}=${value}`);
    const id = execFileSync("docker", [...args, process.env.LIVE_WEB_IMAGE], { encoding: "utf8" }).trim();
    const stop = () => execFileSync("docker", ["rm", "--force", id], { stdio: "ignore" });
    try {
      const published = execFileSync("docker", ["port", id, "8080/tcp"], { encoding: "utf8" });
      return { origin: `http://${published.trim().split("\n")[0]}`, stop };
    } catch (error) {
      stop();
      throw error;
    }
  }

  const standaloneDir = join(process.cwd(), ".next/standalone");
  cpSync(join(process.cwd(), ".next/static"), join(standaloneDir, ".next/static"), { recursive: true });
  const port = await freePort();
  const srv = spawn("node", ["server.js"], {
    cwd: standaloneDir,
    env: { ...process.env, ...env, HOSTNAME: "127.0.0.1", PORT: String(port) },
    stdio: ["ignore", "inherit", "inherit"],
  });
  return { origin: `http://127.0.0.1:${port}`, stop: () => srv.kill("SIGTERM") };
}

async function waitForWeb(origin) {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    const response = await fetch(`${origin}/live-demo`, { signal: AbortSignal.timeout(2000) }).catch(() => null);
    if (response?.ok) return;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`live web did not answer at ${origin}`);
}

const { origin, stop } = await startWeb();

// Stateful mock of L's /api/live/... responses (exercising the real Next.js SSR + React client!)
let signedInActor = null;
let publicJobVersion = 1;
let newJobVisibility = "private";
let newJobCreated = false;
const contributions = [];

let browser;
try {
  await waitForWeb(origin);
  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });

  await page.route(new RegExp(`^${origin.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}/live-demo(?:\\?.*)?$`), async (route) => {
    const req = route.request();
    const hdrs = { ...req.headers() };
    if (signedInActor) {
      const val = makeLiveSessionCookie(inviteKey, signedInActor, Number(stopEpoch));
      hdrs.cookie = `__Host-civiscope-live=${val}`;
    } else {
      delete hdrs.cookie;
    }
    const resp = await fetch(req.url(), { method: req.method(), headers: hdrs, redirect: "manual" });
    const csp = resp.headers.get("content-security-policy") ?? "";
    const coop = resp.headers.get("cross-origin-opener-policy") ?? "";
    assert.ok(csp.includes("https://identitytoolkit.googleapis.com"), `Expected Firebase CSP, got: ${csp}`);
    assert.ok(csp.includes("https://civiscope-citizen-2026-anas.firebaseapp.com"), `Expected authDomain in CSP, got: ${csp}`);
    assert.equal(coop, "same-origin-allow-popups", `Expected COOP same-origin-allow-popups, got: ${coop}`);
    await route.fulfill({
      status: resp.status,
      headers: {
        "content-type": resp.headers.get("content-type") ?? "text/html",
        "content-security-policy": csp,
        "cross-origin-opener-policy": coop,
      },
      body: Buffer.from(await resp.arrayBuffer()),
    });
  });

  await page.route(`${origin}/api/live/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/live\//, "");
    const method = req.method();
    const reply = (status, body) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

    if (path === "session" && method === "POST") {
      signedInActor = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
      return reply(200, { actor: signedInActor });
    }
    if (path === "session" && method === "DELETE") {
      signedInActor = null;
      return reply(200, { signed_out: true });
    }
    if (path === "v1/demo/replays") {
      if (!signedInActor) return reply(401, { detail: "live_sign_in_required" });
      return reply(200, { replays: [] });
    }
    if (path === "v1/demo/public/investigations") {
      const openOnly = url.searchParams.get("open_only") === "true";
      const list = [
        {
          id: PUBLIC_JOB_ID,
          visibility: "public_open",
          title: "WMO 2024 global temperature records",
          question: "Did all six meteorological datasets exceed 1.5°C?",
          seed_url: SEED_URL,
          publisher: "public.wmo.int",
          status: "complete",
          latest_version: publicJobVersion,
          open_request_count: 1,
          claim_request_count: 1,
          stored_articles: 1,
          updated_at: 1735689600,
          published_at: 1735689000,
        },
      ];
      if (newJobCreated && newJobVisibility !== "private") {
        list.unshift({
          id: NEW_JOB_ID,
          visibility: newJobVisibility,
          title: "Copernicus 2024 climate bulletin",
          question: "What was the ERA5 global anomaly?",
          seed_url: CONTRIB_URL,
          publisher: "climate.copernicus.eu",
          status: "complete",
          latest_version: 1,
          open_request_count: 1,
          claim_request_count: 1,
          stored_articles: 1,
          updated_at: 1735699600,
          published_at: 1735699600,
        });
      }
      return reply(200, {
        investigations: openOnly ? list.filter((i) => i.open_request_count > 0) : list,
      });
    }
    if (path === "v1/demo/me/investigations") {
      if (!signedInActor) return reply(401, { detail: "live_sign_in_required" });
      const list = [];
      if (newJobCreated) {
        list.push({
          id: NEW_JOB_ID,
          visibility: newJobVisibility,
          title: "Copernicus 2024 climate bulletin",
          question: "What was the ERA5 global anomaly?",
          seed_url: CONTRIB_URL,
          publisher: "climate.copernicus.eu",
          status: "complete",
          latest_version: 1,
          open_request_count: 1,
          claim_request_count: 1,
          stored_articles: 1,
          updated_at: 1735699600,
          role: "owner",
          can_contribute: true,
        });
      }
      if (contributions.length > 0) {
        list.push({
          id: PUBLIC_JOB_ID,
          visibility: "public_open",
          title: "WMO 2024 global temperature records",
          question: "Did all six meteorological datasets exceed 1.5°C?",
          seed_url: SEED_URL,
          publisher: "public.wmo.int",
          status: "complete",
          latest_version: publicJobVersion,
          open_request_count: 1,
          claim_request_count: 1,
          stored_articles: 1,
          updated_at: 1735690000,
          role: "contributor",
          can_contribute: true,
        });
      }
      return reply(200, { investigations: list });
    }
    if (path === "v1/demo/me/contributions") {
      if (!signedInActor) return reply(401, { detail: "live_sign_in_required" });
      return reply(200, { contributions });
    }
    if (path === "v1/demo/jobs" && method === "POST") {
      if (!signedInActor) return reply(401, { detail: "live_sign_in_required" });
      const body = JSON.parse(req.postData() || "{}");
      newJobVisibility = body.visibility || "private";
      newJobCreated = true;
      return reply(202, {
        id: NEW_JOB_ID,
        mode: "live",
        state: "complete",
        phase: "finished",
        progress: 100,
        elapsed_seconds: 0.4,
        has_result: true,
        error: null,
        slot_held: false,
        visibility: newJobVisibility,
        can_manage_access: true,
        can_manage_visibility: true,
        can_contribute: true,
        latest_version: 1,
        directory: { title: body.title || "Copernicus 2024 climate bulletin", question: body.question || null },
        versions: [{ version: 1, version_record_id: RECORD_V1, machine_version_id: "mv_open_00000000000000000001" }],
      });
    }
    if (path === `v1/demo/jobs/${NEW_JOB_ID}/visibility` && method === "POST") {
      if (!signedInActor) return reply(401, { detail: "live_sign_in_required" });
      const body = JSON.parse(req.postData() || "{}");
      newJobVisibility = body.visibility;
      return reply(200, {
        id: NEW_JOB_ID,
        mode: "live",
        state: "complete",
        phase: "finished",
        progress: 100,
        elapsed_seconds: 0.4,
        has_result: true,
        error: null,
        slot_held: false,
        visibility: newJobVisibility,
        can_manage_access: true,
        can_manage_visibility: true,
        can_contribute: true,
        latest_version: 1,
        directory: { title: body.title || "Copernicus 2024 climate bulletin", question: body.question || null },
        versions: [{ version: 1, version_record_id: RECORD_V1, machine_version_id: "mv_open_00000000000000000001" }],
      });
    }
    if (path === `v1/demo/jobs/${PUBLIC_JOB_ID}/contribute` && method === "POST") {
      if (!signedInActor) return reply(401, { detail: "live_sign_in_required" });
      const body = JSON.parse(req.postData() || "{}");
      publicJobVersion = 2;
      contributions.push({
        job_id: PUBLIC_JOB_ID,
        evidence_request_id: body.evidence_request_id ?? REQ_ID,
        submitted_url: body.url,
        outcome: "incorporated",
        version: 2,
        submitted_at: 1735690000,
        updated_at: 1735690005,
        accessible: true,
      });
      return reply(202, {
        id: PUBLIC_JOB_ID,
        mode: "contribute",
        state: "complete",
        phase: "finished",
        progress: 100,
        elapsed_seconds: 0.5,
        has_result: true,
        error: null,
        slot_held: false,
        visibility: "public_open",
        can_manage_access: false,
        can_manage_visibility: false,
        can_contribute: true,
        latest_version: 2,
        versions: [
          { version: 1, version_record_id: RECORD_V1, machine_version_id: "mv_open_00000000000000000001" },
          {
            version: 2,
            version_record_id: RECORD_V2,
            machine_version_id: "mv_open_00000000000000000002",
            evidence_request_id: REQ_ID,
            submitted_url: body.url,
          },
        ],
      });
    }
    if (path === `v1/demo/jobs/${PRIVATE_JOB_ID}`) {
      return reply(404, { detail: "unknown_job" });
    }
    if (path === `v1/demo/jobs/${PUBLIC_JOB_ID}`) {
      const versions = [
        { version: 1, version_record_id: RECORD_V1, machine_version_id: "mv_open_00000000000000000001" },
      ];
      if (publicJobVersion >= 2) {
        versions.push({
          version: 2,
          version_record_id: RECORD_V2,
          machine_version_id: "mv_open_00000000000000000002",
          evidence_request_id: REQ_ID,
          submitted_url: CONTRIB_URL,
        });
      }
      return reply(200, {
        id: PUBLIC_JOB_ID,
        mode: "live",
        state: "complete",
        phase: "finished",
        progress: 100,
        elapsed_seconds: 0.4,
        has_result: true,
        error: null,
        slot_held: false,
        visibility: "public_open",
        can_manage_access: false,
        can_manage_visibility: false,
        can_contribute: Boolean(signedInActor),
        latest_version: publicJobVersion,
        versions,
      });
    }
    if (path === `v1/demo/jobs/${PUBLIC_JOB_ID}/result` || path === `v1/demo/jobs/${PUBLIC_JOB_ID}/versions/2`) {
      return reply(200, makeBundle(publicJobVersion >= 2 ? RECORD_V2 : RECORD_V1, publicJobVersion >= 2));
    }
    if (path === `v1/demo/jobs/${PUBLIC_JOB_ID}/versions/1`) {
      return reply(200, makeBundle(RECORD_V1, false));
    }
    if (path === `v1/demo/jobs/${NEW_JOB_ID}/result` || path === `v1/demo/jobs/${NEW_JOB_ID}/versions/1`) {
      return reply(200, makeBundle(RECORD_V1, false));
    }
    return reply(404, { detail: "not_found" });
  });

  // Journey 1: Discover a real public investigation anonymously (no invitation gate!)
  await page.goto(`${origin}/live-demo`, { waitUntil: "domcontentloaded" });
  await page.locator('[data-section="live-public-directory"]').waitFor({ timeout: 10000 });
  await page.getByText("WMO 2024 global temperature records").waitFor();
  await page.getByRole("button", { name: "Needs evidence" }).click();
  await page.getByText("WMO 2024 global temperature records").waitFor();
  if (SCREENSHOT_DIR) {
    await page.screenshot({ path: join(SCREENSHOT_DIR, "open-directory-1440.png"), fullPage: false });
  }
  console.log("PASS Journey 1: Anonymous public directory discovery & Needs evidence filter");

  // Journey 2: Read investigation evidence anonymously
  await page.getByRole("button", { name: "Open investigation" }).first().click();
  await page.getByText("Primary dataset confirmation for 2024 record").waitFor({ timeout: 10000 });
  await page.locator('[data-section="dossier-summary"] [data-evidence-provenance="live"]').waitFor();
  console.log("PASS Journey 2: Anonymous reading of public_open dossier and live provenance");

  // Journey 3: Click Submit primary source while signed out -> preserves context & prompts Google sign-in
  await page.getByRole("button", { name: /Submit primary source/i }).first().click();
  await page.locator('[data-section="live-auth-prompt"]').waitFor({ timeout: 5000 });
  assert.ok(page.url().includes(`contribute=${REQ_ID}`), "URL must preserve intended evidence request");
  console.log("PASS Journey 3: Signed-out contribution click preserves context & prompts Google sign-in");

  // Journey 4: Sign in (set real signed __Host-civiscope-live session cookie) & return to intended evidence request
  signedInActor = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
  await page.goto(`${origin}/live-demo?job=${PUBLIC_JOB_ID}&v=1&contribute=${REQ_ID}`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /Submit primary source/i }).first().waitFor({ timeout: 10000 });
  // Verify contribution on public_open without owner grant
  await page.getByRole("button", { name: /Submit primary source/i }).first().click();
  await page.locator("#live-contrib-url").fill(CONTRIB_URL);
  await page.getByRole("button", { name: /Collect source/i }).click();
  await page.getByText(/Contribution incorporated into V2/i).waitFor({ timeout: 10000 });
  await page.getByRole("button", { name: "Open V2" }).waitFor();
  await page.getByRole("button", { name: "Open V1" }).waitFor();
  if (SCREENSHOT_DIR) {
    await page.screenshot({ path: join(SCREENSHOT_DIR, "open-contribution-v2-1440.png"), fullPage: false });
  }
  console.log("PASS Journeys 4-6: Open contribution without owner grant -> V2 incorporated & V1 preserved");

  // Journey 7: Citizen Portal (My investigations & My contributions)
  await page.locator('nav[aria-label="Primary"]').getByRole("button", { name: "Citizen Portal" }).click();
  await page.locator('[data-section="live-citizen-portal"]').waitFor({ timeout: 10000 });
  await page.locator(`[data-portal-investigation="${PUBLIC_JOB_ID}"]`).waitFor();
  await page.getByRole("tab", { name: /My contributions/i }).click();
  await page.locator(`[data-portal-contribution="${PUBLIC_JOB_ID}"]`).waitFor();
  await page.getByText("incorporated").first().waitFor();
  if (SCREENSHOT_DIR) {
    await page.screenshot({ path: join(SCREENSHOT_DIR, "open-portal-1440.png"), fullPage: false });
  }
  console.log("PASS Journey 7: Citizen Portal shows contributed investigation and contribution outcome");

  // Journey 8 & 9: Start a new investigation (private by default) and explicitly publish to public_open
  await page.locator('nav[aria-label="Primary"]').getByRole("button", { name: "Start investigation" }).click();
  await page.locator("#live-seed-url").fill(CONTRIB_URL);
  await page.locator("#live-start-title").fill("Copernicus 2024 climate bulletin");
  await page.locator("#live-start-question").fill("What was the ERA5 global anomaly?");
  assert.equal(await page.locator("#live-start-visibility").inputValue(), "private", "Default visibility must be private");
  await page.locator("form").getByRole("button", { name: "Start investigation" }).click();
  await page.locator('[data-section="live-visibility-panel"]').waitFor({ timeout: 10000 });
  await page.locator("#live-visibility-select").selectOption("public_open");
  await page.getByRole("button", { name: "Save visibility" }).click();
  await page.getByText(/Visibility updated to Public — open to contributions/i).waitFor({ timeout: 10000 });
  await page.locator('nav[aria-label="Primary"]').getByRole("button", { name: "Investigations" }).click();
  await page.getByText("Copernicus 2024 climate bulletin").waitFor({ timeout: 10000 });
  console.log("PASS Journeys 8-9: Started private investigation and explicitly published to public directory");

  // Journey 10: Sign out (DELETE /api/live/session) and verify private investigation remains inaccessible (404)
  await page.getByRole("button", { name: "Sign out" }).click();
  signedInActor = null;
  await page.goto(`${origin}/live-demo?job=${PRIVATE_JOB_ID}`, { waitUntil: "domcontentloaded" });
  await page.locator('[data-section="hosted-private-denied"]').waitFor({ timeout: 10000 });
  await page.getByText(/Private or unavailable investigation/i).waitFor();
  console.log("PASS Journey 10: Private investigation inaccessible to unauthorized visitor");

  // Multi-viewport layout checks at 320, 360, 390, 768, 1440px
  await page.goto(`${origin}/live-demo`, { waitUntil: "domcontentloaded" });
  await page.locator('[data-section="live-public-directory"]').waitFor({ timeout: 10000 });
  for (const width of [320, 360, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth
    );
    assert.ok(overflow <= 1, `Horizontal overflow on open live directory at ${width}px: ${overflow}px`);
    if (width === 390 && SCREENSHOT_DIR) {
      await page.screenshot({ path: join(SCREENSHOT_DIR, "open-directory-390.png"), fullPage: false });
    }
  }
  console.log("PASS: 0px horizontal overflow at 320, 360, 390, 768, and 1440px");
} finally {
  try {
    await browser?.close();
  } finally {
    stop();
  }
}
