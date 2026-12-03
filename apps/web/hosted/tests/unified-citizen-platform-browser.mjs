import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { cp, mkdir, writeFile } from "node:fs/promises";
import http from "node:http";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = join(here, "..", "..");
const hostedRoot = join(webRoot, "hosted");
const standaloneDir = join(hostedRoot, ".next", "standalone");
const shotsDir = process.env.UNIFIED_SHOTS_DIR || "";

const JOB_PUBLIC_OPEN = "11111111111111111111111111111111";
const JOB_PRIVATE_NEW = "22222222222222222222222222222222";
const REQ_ID = "erq_476777849b423cb2da3ae3a0e10d21a1";
const VERSION_RECORD_V1 = "c535f5ce-1088-588b-92cd-da047fc7781a";
const VERSION_RECORD_V2 = "d64606df-2199-699c-a3de-eb1580d8892b";
const ARTIFACT_ID_1 = "av_seed_article_1";
const TEST_EMAIL = ["citizen-test", "example.invalid"].join("@");

function makeBundle(versionNum) {
  const isV2 = versionNum === 2;
  const vr = isV2 ? VERSION_RECORD_V2 : VERSION_RECORD_V1;
  const mv = isV2 ? "mv_open_00000000000000000002" : "mv_open_00000000000000000001";
  const seedUrl = "https://metro-daily.example.org/news/transit-expansion-2026";
  const seedText =
    "City council announced a 12 percent transit expansion for 2026 without linking the signed treasury decree.";
  const claimQuote = "City council announced a 12 percent transit expansion for 2026";

  return {
    format: 1,
    analysis_seconds: 0.31,
    version_record_id: vr,
    machine_version: {
      generated_by: "machine",
      machine_version_id: mv,
      investigation_id: `demo-${JOB_PUBLIC_OPEN}`,
      run_id: "run-unified-1",
      created_at: isV2 ? "2026-12-02T10:15:00Z" : "2026-12-02T10:00:00Z",
      run_status: "complete",
      stop_reason: "frontier_exhausted",
      artifacts: [
        { artifact_id: "a1", version_id: ARTIFACT_ID_1, source_url: seedUrl, text_digest: "a".repeat(64) },
      ],
      chronology: [
        {
          version_id: ARTIFACT_ID_1,
          source_url: seedUrl,
          title: "City council announces 2026 transit expansion",
          declared_published_at: "2026-12-02T08:00:00Z",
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
      version_record_id: vr,
      machine_version_id: mv,
      rules: { name: "claim-evidence-requests", version: "4" },
      incomplete: [],
      comparison: null,
      requests: [
        {
          request_id: REQ_ID,
          kind: "claim_primary_evidence",
          type_label: "Claim primary evidence",
          title: "Primary treasury decree for 2026 transit funding",
          reason: "Article reports a 12% transit expansion without linking the signed treasury decree.",
          action: "Submit the official treasury decree confirming the allocation.",
          limitation_codes: [],
          gap: { state: "open", detail: isV2 ? "Candidate received" : "Awaiting primary source" },
          references: [
            {
              artifact_version_id: ARTIFACT_ID_1,
              label: "City council announces 2026 transit expansion",
              role: "claim_passage",
              quote: claimQuote,
              span: { start: 0, end: Array.from(claimQuote).length },
            },
          ],
          candidate: isV2
            ? {
                state: "received",
                items: [
                  {
                    collection: "stored",
                    artifact_version_id: ARTIFACT_ID_1,
                    label: "treasury.example.gov",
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
      finished_at: "2026-12-02T10:00:08Z",
      request: { seed_url: seedUrl },
      acquisitions: [
        { requested_url: seedUrl, final_url: seedUrl, fetch_status: "fetched", discovery_parent_url: null },
      ],
      artifacts: [
        {
          artifact_id: "a1",
          version_id: ARTIFACT_ID_1,
          source_url: seedUrl,
          text_digest: "a".repeat(64),
          title: "City council announces 2026 transit expansion",
          text: seedText,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(seedText).length }],
          provenance: { connector: "public", collected_at: "2026-12-02T10:00:00Z", discovery_method: "seed" },
          declared_published_at: "2026-12-02T08:00:00Z",
        },
      ],
    },
  };
}

function makeFakeJwt(uid, projectId) {
  const now = Math.floor(Date.now() / 1000);
  const h = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const p = Buffer.from(
    JSON.stringify({
      iss: `https://securetoken.google.com/${projectId}`,
      aud: projectId,
      sub: uid,
      user_id: uid,
      email: TEST_EMAIL,
      email_verified: true,
      auth_time: now - 5,
      iat: now - 5,
      exp: now + 3600,
      firebase: { sign_in_provider: "google.com" },
    })
  ).toString("base64url");
  return `${h}.${p}.`;
}

async function startAuthEmulatorMock(projectId) {
  const uid = "unified-citizen-uid-42";
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      res.setHeader("Access-Control-Allow-Origin", "*");
      res.setHeader("Access-Control-Allow-Headers", "*");
      res.setHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }
      const idToken = makeFakeJwt(uid, projectId);
      const url = req.url || "";
      if (url.includes("accounts:lookup")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            users: [
              {
                localId: uid,
                email: TEST_EMAIL,
                emailVerified: true,
                displayName: "Unified Citizen",
                providerUserInfo: [
                  { providerId: "google.com", federatedId: uid, email: TEST_EMAIL },
                ],
              },
            ],
          })
        );
        return;
      }
      if (url.includes("accounts:signInWithPassword") || url.includes("accounts:signInWithIdp")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: uid,
            email: TEST_EMAIL,
            displayName: "Unified Citizen",
            idToken,
            refreshToken: "fake-refresh-token",
            expiresIn: "3600",
            registered: true,
          })
        );
        return;
      }
      if (url.includes("token")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            access_token: idToken,
            id_token: idToken,
            refresh_token: "fake-refresh-token",
            expires_in: "3600",
            user_id: uid,
            project_id: projectId,
          })
        );
        return;
      }
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({}));
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  return { server, origin: `http://127.0.0.1:${port}`, uid };
}

async function startHostedServer(authEmulatorOrigin) {
  await cp(join(hostedRoot, ".next", "static"), join(standaloneDir, "hosted", ".next", "static"), {
    recursive: true,
    force: true,
  });
  await cp(join(hostedRoot, "public"), join(standaloneDir, "hosted", "public"), {
    recursive: true,
    force: true,
  });
  const catalogFile = join(standaloneDir, "test-catalog.json");
  await writeFile(
    catalogFile,
    JSON.stringify({
      contract: "civiscope-publication-1",
      investigations: [],
    }),
    "utf8"
  );
  const port = 34500 + Math.floor(Math.random() * 1000);
  const child = spawn("node", ["hosted/server.js"], {
    cwd: standaloneDir,
    env: {
      ...process.env,
      PORT: String(port),
      HOSTNAME: "127.0.0.1",
      NODE_ENV: "production",
      CIVISCOPE_PUBLICATION_FILE: catalogFile,
      HOSTED_CITIZEN_ENABLED: "true",
      HOSTED_PASSWORD_AUTH_ENABLED: "true",
      HOSTED_FIREBASE_PROJECT_ID: "demo-civiscope",
      HOSTED_FIREBASE_WEB_API_KEY: "AIzaSyDemoKeyForUnifiedTest12345",
      HOSTED_FIREBASE_AUTH_DOMAIN: "demo-civiscope.firebaseapp.com",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: authEmulatorOrigin,
      HOSTED_LIVE_DEV_GATEWAY_ORIGIN: "http://127.0.0.1:8787",
      CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN: "https://civiscope-live-web-000000000001.europe-west9.run.app",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const origin = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`${origin}/healthz`);
      if (r.ok) return { child, origin };
    } catch {
      // wait
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  child.kill();
  throw new Error("Hosted standalone server did not become ready");
}

async function main() {
  if (shotsDir) await mkdir(shotsDir, { recursive: true });
  const emulator = await startAuthEmulatorMock("demo-civiscope");
  const { child, origin } = await startHostedServer(emulator.origin);

  const actorHash = createHash("sha256").update(`firebase:${emulator.uid}`).digest("hex").slice(0, 32);
  let publicVersion = 1;
  let createdJob = null;
  let sessionDeleteCount = 0;
  let sessionPostCount = 0;
  const contributions = [];

  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    // Intercept /api/investigations/* on the SAME canonical origin to simulate the live gateway responses
    await page.route(`${origin}/api/investigations/**`, async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      const path = url.pathname.replace(/^\/api\/investigations\//, "");
      const method = req.method();
      const hasBearer = Boolean(req.headers()["authorization"]?.startsWith("Bearer "));

      if (path === "session" && method === "POST") {
        sessionPostCount++;
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ actor: actorHash, expires: Math.floor(Date.now() / 1000) + 3600 }) });
      }
      if (path === "session" && method === "DELETE") {
        sessionDeleteCount++;
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ signed_out: true }) });
      }
      if (path === "v1/demo/public/investigations" && method === "GET") {
        const list = [
          {
            id: JOB_PUBLIC_OPEN,
            visibility: "public_open",
            title: "City council 2026 transit funding claim",
            question: "Does an official treasury decree confirm the 12% transit increase?",
            seed_url: "https://metro-daily.example.org/news/transit-expansion-2026",
            publisher: "metro-daily.example.org",
            status: "complete",
            latest_version: publicVersion,
            open_request_count: publicVersion === 1 ? 1 : 0,
            claim_request_count: 1,
            stored_articles: publicVersion === 1 ? 1 : 2,
            updated_at: 1796200000,
            published_at: 1796199000,
          },
        ];
        if (createdJob && createdJob.visibility !== "private") {
          list.unshift({
            id: createdJob.id,
            visibility: createdJob.visibility,
            title: createdJob.directory.title,
            question: createdJob.directory.question,
            seed_url: "https://climate-report.example.org/2026/glaciers",
            publisher: "climate-report.example.org",
            status: "complete",
            latest_version: 1,
            open_request_count: 1,
            claim_request_count: 1,
            stored_articles: 1,
            updated_at: 1796205000,
            published_at: 1796205000,
          });
        }
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ investigations: list }) });
      }
      if (path === `v1/demo/jobs/${JOB_PUBLIC_OPEN}` && method === "GET") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: JOB_PUBLIC_OPEN,
            mode: "live",
            state: "complete",
            phase: "finished",
            progress: 100,
            elapsed_seconds: 8,
            has_result: true,
            error: null,
            slot_held: false,
            visibility: "public_open",
            can_contribute: true,
            can_manage_visibility: false,
            latest_version: publicVersion,
            directory: {
              title: "City council 2026 transit funding claim",
              question: "Does an official treasury decree confirm the 12% transit increase?",
              publisher: "metro-daily.example.org",
              open_request_count: publicVersion === 1 ? 1 : 0,
            },
            versions:
              publicVersion === 1
                ? [{ version: 1, version_record_id: VERSION_RECORD_V1, machine_version_id: "mv_unified_v1", contributed_by: "owner", created_at: 1796199000 }]
                : [
                    { version: 1, version_record_id: VERSION_RECORD_V1, machine_version_id: "mv_unified_v1", contributed_by: "owner", created_at: 1796199000 },
                    { version: 2, version_record_id: VERSION_RECORD_V2, machine_version_id: "mv_unified_v2", contributed_by: "contributor_a1b2c3d4e5f6", created_at: 1796201000 },
                  ],
          }),
        });
      }
      if (path.startsWith(`v1/demo/jobs/${JOB_PUBLIC_OPEN}/`) && method === "GET") {
        const ver = path.endsWith("/versions/1") ? 1 : path.endsWith("/versions/2") ? 2 : publicVersion;
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(makeBundle(ver)) });
      }
      if (path === `v1/demo/jobs/${JOB_PUBLIC_OPEN}/contribute` && method === "POST") {
        assert.ok(hasBearer, "Contribution must carry unified Firebase Bearer token");
        const body = req.postDataJSON();
        assert.deepEqual(body, {
          evidence_request_id: REQ_ID,
          url: "https://treasury.example.gov/decrees/2026-14",
          version_record_id: VERSION_RECORD_V1,
        });
        publicVersion = 2;
        contributions.push({
          job_id: JOB_PUBLIC_OPEN,
          evidence_request_id: body.evidence_request_id,
          submitted_url: body.url,
          outcome: "published",
          version: 2,
          submitted_at: 1796201000,
          updated_at: 1796201000,
          accessible: true,
        });
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: JOB_PUBLIC_OPEN,
            mode: "contribute",
            state: "complete",
            phase: "finished",
            progress: 100,
            elapsed_seconds: 4,
            has_result: true,
            error: null,
            slot_held: false,
            visibility: "public_open",
            can_contribute: true,
            can_manage_visibility: false,
            latest_version: 2,
            directory: {
              title: "City council 2026 transit funding claim",
              question: "Does an official treasury decree confirm the 12% transit increase?",
              publisher: "metro-daily.example.org",
              open_request_count: 0,
            },
            versions: [
              { version: 1, version_record_id: VERSION_RECORD_V1, machine_version_id: "mv_unified_v1", contributed_by: "owner", created_at: 1796199000 },
              { version: 2, version_record_id: VERSION_RECORD_V2, machine_version_id: "mv_unified_v2", contributed_by: "contributor_a1b2c3d4e5f6", created_at: 1796201000 },
            ],
          }),
        });
      }
      if (path === "v1/demo/jobs" && method === "POST") {
        assert.ok(hasBearer, "Starting investigation must carry unified Firebase Bearer token");
        const body = req.postDataJSON();
        assert.deepEqual(body, {
          mode: "live",
          url: "https://www.bbc.co.uk/news/articles/cqe85n2mmkg3o",
          visibility: "private",
          title: "Public article investigation",
        });
        createdJob = {
          id: JOB_PRIVATE_NEW,
          mode: "live",
          state: "complete",
          phase: "finished",
          progress: 100,
          elapsed_seconds: 6,
          has_result: true,
          error: null,
          slot_held: false,
          visibility: body.visibility || "private",
          can_contribute: true,
          can_manage_visibility: true,
          latest_version: 1,
          directory: {
            title: body.title || "Public article investigation",
            question: body.question || null,
            publisher: "www.bbc.co.uk",
            open_request_count: 1,
          },
          versions: [
            { version: 1, version_record_id: VERSION_RECORD_V1, machine_version_id: "mv_unified_v1", contributed_by: "owner", created_at: 1796205000 },
          ],
        };
        return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(createdJob) });
      }
      if (path === `v1/demo/jobs/${JOB_PRIVATE_NEW}` && method === "GET") {
        if (!createdJob || (createdJob.visibility === "private" && !hasBearer)) {
          return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "unknown_job" }) });
        }
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(createdJob) });
      }
      if (path.startsWith(`v1/demo/jobs/${JOB_PRIVATE_NEW}/`) && method === "GET") {
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(makeBundle(1)) });
      }
      if (path === `v1/demo/jobs/${JOB_PRIVATE_NEW}/visibility` && method === "POST") {
        assert.ok(hasBearer);
        const body = req.postDataJSON();
        createdJob = { ...createdJob, visibility: body.visibility };
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(createdJob) });
      }
      if (path === "v1/demo/me/investigations" && method === "GET") {
        assert.ok(hasBearer);
        const items = [];
        if (createdJob) {
          items.push({
            id: createdJob.id,
            visibility: createdJob.visibility,
            role: "owner",
            title: createdJob.directory.title,
            question: createdJob.directory.question,
            seed_url: "https://climate-report.example.org/2026/glaciers",
            publisher: "climate-report.example.org",
            status: "complete",
            latest_version: 1,
            open_request_count: 1,
            claim_request_count: 1,
            stored_articles: 1,
            updated_at: 1796205000,
          });
        }
        if (contributions.length > 0) {
          items.push({
            id: JOB_PUBLIC_OPEN,
            visibility: "public_open",
            role: "contributor",
            title: "City council 2026 transit funding claim",
            question: "Does an official treasury decree confirm the 12% transit increase?",
            seed_url: "https://metro-daily.example.org/news/transit-expansion-2026",
            publisher: "metro-daily.example.org",
            status: "complete",
            latest_version: publicVersion,
            open_request_count: 0,
            claim_request_count: 1,
            stored_articles: 2,
            updated_at: 1796201000,
          });
        }
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ investigations: items }) });
      }
      if (path === "v1/demo/me/contributions" && method === "GET") {
        assert.ok(hasBearer);
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ contributions }) });
      }
      return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "not_found" }) });
    });

    // 1. Homepage: permanent nav + zero external live-web links
    await page.goto(`${origin}/`, { waitUntil: "domcontentloaded" });
    const navLinks = await page.locator("header nav a").evaluateAll((els) => els.map((e) => ({ text: e.textContent?.trim(), href: e.getAttribute("href") })));
    assert.ok(navLinks.some((l) => l.href === "/cases"), "Nav must include /cases");
    assert.ok(navLinks.some((l) => l.href === "/investigations/new"), "Nav must include /investigations/new");
    assert.ok(navLinks.some((l) => l.href === "/dashboard"), "Nav must include /dashboard");
    const externalLiveLinks = await page.locator('a[href*="civiscope-live-web"]').count();
    assert.equal(externalLiveLinks, 0, "Homepage must not link to external civiscope-live-web");
    assert.ok(
      (await page.locator('main a[href="/investigations/new"]').count()) >= 2,
      "Homepage hero and bottom CTA must route Start investigation to /investigations/new"
    );
    if (shotsDir) await page.screenshot({ path: join(shotsDir, "unified-home-1440.png") });
    console.log("PASS 1: Unified homepage & permanent single-origin navigation (0 external live-web links)");

    // 2. Central Investigations directory (/cases)
    await page.goto(`${origin}/cases`, { waitUntil: "domcontentloaded" });
    await page.getByText("City council 2026 transit funding claim").waitFor({ timeout: 10000 });
    assert.equal(await page.locator('a[href*="civiscope-live-web"]').count(), 0, "/cases must not link to external civiscope-live-web");
    const inspectHref = await page.getByRole("link", { name: "Read investigation" }).first().getAttribute("href");
    assert.ok(inspectHref?.startsWith(`/investigations/${JOB_PUBLIC_OPEN}`), `Expected internal /investigations/ link, got ${inspectHref}`);
    if (shotsDir) await page.screenshot({ path: join(shotsDir, "unified-cases-1440.png") });
    console.log("PASS 2: Central /cases directory renders live investigations with internal links");

    // 3. Anonymous reading of /investigations/[id] + signed-out contribution prompt
    await page.goto(`${origin}/investigations/${JOB_PUBLIC_OPEN}`, { waitUntil: "domcontentloaded" });
    await page.getByText("Live public-web capture").first().waitFor({ timeout: 10000 });
    await page.getByRole("button", { name: /Submit primary source|Contribute/i }).first().click();
    await page.locator('[data-section="contribute-auth-prompt"]').waitFor({ timeout: 5000 });
    assert.ok(page.url().includes(`contribute=${REQ_ID}`), "Context ?contribute= must be preserved in URL");
    console.log("PASS 3: Anonymous dossier reading, live provenance badge, and signed-out contribution context preservation");

    // 4. Single sign-in on /login (using emulator password form to obtain real Firebase Auth user in SDK)
    await page.goto(`${origin}/login`, { waitUntil: "domcontentloaded" });
    await page.fill('input[type="email"]', TEST_EMAIL);
    await page.fill('input[type="password"]', "TestPassword123!");
    await page.getByRole("button", { name: /^Sign in with email$/i }).click();
    await page.waitForURL(`${origin}/dashboard`, { timeout: 15000 });
    console.log("PASS 4: Single Firebase sign-in lands in unified Citizen Portal (/dashboard)");

    // 5. Navigate back to /investigations/[id]?contribute=... — ZERO second sign-in prompt!
    await page.goto(`${origin}/investigations/${JOB_PUBLIC_OPEN}?contribute=${REQ_ID}`, { waitUntil: "domcontentloaded" });
    assert.equal(await page.locator('[data-section="contribute-auth-prompt"]').count(), 0, "Signed-in user must not see a second sign-in prompt");
    await page.fill("#contrib-url", "https://treasury.example.gov/decrees/2026-14");
    await page.getByRole("button", { name: "Submit source" }).click();
    await page.getByText("Contribution incorporated in Version 2.").waitFor({ timeout: 10000 });
    if (shotsDir) await page.screenshot({ path: join(shotsDir, "unified-investigation-v2-1440.png") });
    console.log("PASS 5: Open contribution without second sign-in publishes V2 while preserving V1");

    // 6. Start from the portal, submit to the public-web Gateway, then publish
    await page.goto(`${origin}/dashboard`, { waitUntil: "domcontentloaded" });
    const portalStart = page.locator(".citizen-hero-actions").getByRole("link", {
      name: "Start investigation",
      exact: true,
    });
    await portalStart.waitFor();
    assert.equal(await page.getByRole("tab", { name: "Create investigation", exact: true }).count(), 0);
    assert.deepEqual(
      await page.getByRole("link", { name: "Start investigation", exact: true })
        .evaluateAll((links) => [...new Set(links.map((link) => link.getAttribute("href")))]),
      ["/investigations/new"]
    );
    await portalStart.click();
    await page.waitForURL(`${origin}/investigations/new`);
    assert.equal(await page.getByLabel("Collection", { exact: true }).count(), 0);
    assert.equal(await page.locator('[data-section="unified-start-auth"]').count(), 0, "Signed-in user must not see sign-in prompt on /investigations/new");
    await page.fill("#submission-seed-url", "https://www.bbc.co.uk/news/articles/cqe85n2mmkg3o");
    await page.getByText("Add a custom title (optional)").click();
    await page.fill("#submission-title", "Public article investigation");
    await page.getByRole("button", { name: "Start investigation" }).click();
    await page.getByRole("link", { name: /Open investigation/i }).first().click();
    await page.waitForURL(`${origin}/investigations/${JOB_PRIVATE_NEW}`, { timeout: 10000 });
    await page.locator('[data-section="owner-visibility"]').getByRole("button", { name: /Public — open to contributions/i }).click();
    await page.getByText(/Visibility updated to Public — open to contributions/i).waitFor({ timeout: 10000 });
    console.log("PASS 6: Portal sent the BBC URL to the public-web Gateway and explicitly published via owner visibility controls");

    // 7. Unified Citizen Portal (/dashboard) directly renders personal live investigations & contributions
    await page.goto(`${origin}/dashboard`, { waitUntil: "domcontentloaded" });
    const myInvSection = page.locator('[data-section="portal-my-investigations"]');
    await myInvSection.waitFor({ timeout: 10000 });
    await myInvSection.getByText("Public article investigation").waitFor({ timeout: 10000 });
    const myContribSection = page.locator('[data-section="portal-my-contributions"]');
    await myContribSection.waitFor({ timeout: 10000 });
    await myContribSection.getByText(/treasury\.example\.gov\/decrees\/2026-14/).waitFor({ timeout: 10000 });
    assert.equal(await page.locator('a[href*="civiscope-live-web"]').count(), 0, "Dashboard must not link to a second portal");
    if (shotsDir) await page.screenshot({ path: join(shotsDir, "unified-dashboard-1440.png") });
    console.log("PASS 7: Unified Citizen Portal directly displays personal live investigations & contributions");

    // 8. Responsive mobile check (320, 360, 390, 768, 1440)
    for (const width of [320, 360, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      for (const routePath of ["/", "/cases", `/investigations/${JOB_PUBLIC_OPEN}`, "/dashboard"]) {
        await page.goto(`${origin}${routePath}`, { waitUntil: "domcontentloaded" });
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        assert.ok(overflow <= 1, `Horizontal overflow ${overflow}px on ${routePath} at ${width}px`);
      }
      if (width === 390 && shotsDir) {
        await page.goto(`${origin}/cases`, { waitUntil: "domcontentloaded" });
        await page.screenshot({ path: join(shotsDir, "unified-cases-390.png") });
      }
    }
    console.log("PASS 8: 0px horizontal overflow across /, /cases, /investigations/[id], /dashboard at 320/360/390/768/1440px");

    // 9. Single coherent logout from header clears BOTH live session cookie and Firebase auth
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`${origin}/cases`, { waitUntil: "domcontentloaded" });
    await page.locator("header").getByRole("button", { name: "Sign out" }).click();
    await page.locator("header").getByRole("link", { name: "Sign in" }).waitFor({ timeout: 10000 });
    assert.ok(sessionDeleteCount >= 1, "Sign out must call DELETE /api/investigations/session");
    assert.ok(sessionPostCount >= 1, "Dashboard load must sync POST /api/investigations/session");

    // Verify private job is inaccessible after logout
    createdJob.visibility = "private";
    await page.goto(`${origin}/investigations/${JOB_PRIVATE_NEW}`, { waitUntil: "domcontentloaded" });
    await page.locator('[data-section="private-denied"]').waitFor({ timeout: 10000 });
    console.log("PASS 9: Coherent single logout clears live session + Firebase auth, and private job returns 404 denied state");

    for (const path of ["/", "/cases", "/login", "/register", "/investigations/new", `/investigations/${JOB_PUBLIC_OPEN}`, "/dashboard"]) {
      await page.goto(`${origin}${path}`, { waitUntil: "domcontentloaded" });
      assert.equal(new URL(page.url()).origin, origin, path);
      assert.equal(await page.locator('input[name="invite"], #contribution-code').count(), 0, path);
      assert.doesNotMatch(await page.locator("main").innerText(), /invitation code|invitation required|operator invitation/i, path);
      assert.equal(await page.locator('a[href*="://civiscope-live-web-"]').count(), 0, path);
    }
    console.log("PASS 10: Ordinary citizen routes show no invitation code or links to the old live site");
  } finally {
    await browser.close();
    child.kill("SIGTERM");
    emulator.server.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
