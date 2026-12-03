import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, mkdir, writeFile } from "node:fs/promises";
import http from "node:http";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = join(here, "..", "..");
const hostedRoot = join(webRoot, "hosted");
const standaloneDir = join(hostedRoot, ".next", "standalone");
const shotsDir = process.env.TWO_CITIZEN_SHOTS_DIR || "";

const JOB_PUBLIC_ID = "33333333333333333333333333333333";
const JOB_PRIVATE_ID = "44444444444444444444444444444444";
const REQ_ID = "erq_587888950c534dc3eb4bf4b1f21e32b2";
const RECORD_V1 = "c535f5ce-1088-588b-92cd-da047fc7781a";
const RECORD_V2 = "d64606df-2199-699c-a3de-eb1580d8892b";
const ARTIFACT_ID_1 = "av_bbc_article_1";
const BBC_URL = "https://www.bbc.com/news/articles/c0r58e200jyo";
const PRIVATE_URL = "https://www.bbc.com/news/articles/private-draft-001";
const EMAIL_A = ["citizen-a", "example.invalid"].join("@");
const EMAIL_B = ["citizen-b", "example.invalid"].join("@");

function makeBundle(versionNum) {
  const isV2 = versionNum === 2;
  const vr = isV2 ? RECORD_V2 : RECORD_V1;
  const mv = isV2 ? "mv_two_00000000000000000002" : "mv_two_00000000000000000001";
  const seedText =
    "BBC report cites regional transit ministry figures without linking the primary budget table.";
  const claimQuote = "BBC report cites regional transit ministry figures";

  return {
    format: 1,
    analysis_seconds: 0.28,
    version_record_id: vr,
    machine_version: {
      generated_by: "machine",
      machine_version_id: mv,
      investigation_id: `demo-${JOB_PUBLIC_ID}`,
      run_id: "run-two-citizen-1",
      created_at: isV2 ? "2026-12-02T11:15:00Z" : "2026-12-02T11:00:00Z",
      run_status: "complete",
      stop_reason: "frontier_exhausted",
      artifacts: [
        { artifact_id: "a1", version_id: ARTIFACT_ID_1, source_url: BBC_URL, text_digest: "b".repeat(64) },
      ],
      chronology: [
        {
          version_id: ARTIFACT_ID_1,
          source_url: BBC_URL,
          title: "BBC Alpine transit budget report",
          declared_published_at: "2026-12-02T09:00:00Z",
          collected_at: "2026-12-02T11:00:00Z",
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
          title: "Primary regional ministry budget table",
          reason: "Article cites regional transit ministry figures without linking the budget table.",
          action: "Submit the official regional ministry budget publication.",
          limitation_codes: [],
          gap: { state: "open", detail: isV2 ? "Candidate received" : "Awaiting primary source" },
          references: [
            {
              artifact_version_id: ARTIFACT_ID_1,
              label: "BBC Alpine transit budget report",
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
                    label: "ministry.example.gov",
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
      started_at: "2026-12-02T11:00:00Z",
      finished_at: "2026-12-02T11:00:05Z",
      request: { seed_url: BBC_URL },
      acquisitions: [
        { requested_url: BBC_URL, final_url: BBC_URL, fetch_status: "fetched", discovery_parent_url: null },
      ],
      artifacts: [
        {
          artifact_id: "a1",
          version_id: ARTIFACT_ID_1,
          source_url: BBC_URL,
          text_digest: "b".repeat(64),
          title: "BBC Alpine transit budget report",
          text: seedText,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(seedText).length }],
          provenance: { connector: "public", collected_at: "2026-12-02T11:00:00Z", discovery_method: "seed" },
          declared_published_at: "2026-12-02T09:00:00Z",
        },
      ],
    },
  };
}

function makeFakeJwt(uid, email, projectId) {
  const now = Math.floor(Date.now() / 1000);
  const h = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const p = Buffer.from(
    JSON.stringify({
      iss: `https://securetoken.google.com/${projectId}`,
      aud: projectId,
      sub: uid,
      user_id: uid,
      email,
      email_verified: true,
      auth_time: now - 5,
      iat: now - 5,
      exp: now + 3600,
      firebase: { sign_in_provider: "google.com" },
    })
  ).toString("base64url");
  return `${h}.${p}.`;
}

async function startMultiUserAuthEmulator(projectId) {
  const usersByEmail = new Map([
    [EMAIL_A, { uid: "citizen-a-uid-101", email: EMAIL_A, name: "Citizen A" }],
    [EMAIL_B, { uid: "citizen-b-uid-202", email: EMAIL_B, name: "Citizen B" }],
  ]);
  const usersByToken = new Map();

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
      const rawBody = Buffer.concat(chunks).toString("utf8");
      let parsed = {};
      try {
        parsed = JSON.parse(rawBody || "{}");
      } catch {
        parsed = {};
      }
      const url = req.url || "";

      if (url.includes("accounts:signInWithPassword")) {
        const acct = usersByEmail.get(parsed.email) ?? usersByEmail.get(EMAIL_A);
        const idToken = makeFakeJwt(acct.uid, acct.email, projectId);
        const refreshToken = `refresh-${acct.uid}`;
        usersByToken.set(idToken, acct);
        usersByToken.set(refreshToken, acct);
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: acct.uid,
            email: acct.email,
            displayName: acct.name,
            idToken,
            refreshToken,
            expiresIn: "3600",
            registered: true,
          })
        );
        return;
      }
      if (url.includes("accounts:lookup")) {
        const acct = usersByToken.get(parsed.idToken) ?? usersByEmail.get(EMAIL_A);
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            users: [
              {
                localId: acct.uid,
                email: acct.email,
                emailVerified: true,
                displayName: acct.name,
                providerUserInfo: [
                  { providerId: "google.com", federatedId: acct.uid, email: acct.email },
                ],
              },
            ],
          })
        );
        return;
      }
      if (url.includes("token")) {
        const params = new URLSearchParams(rawBody);
        const rt = params.get("refresh_token") || parsed.refresh_token || "";
        const acct = usersByToken.get(rt) ?? usersByEmail.get(EMAIL_A);
        const idToken = makeFakeJwt(acct.uid, acct.email, projectId);
        usersByToken.set(idToken, acct);
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            access_token: idToken,
            id_token: idToken,
            refresh_token: rt || `refresh-${acct.uid}`,
            expires_in: "3600",
            user_id: acct.uid,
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
  return { server, origin: `http://127.0.0.1:${port}` };
}

function uidFromAuthHeader(header) {
  if (!header || !header.startsWith("Bearer ")) return null;
  try {
    const payload = JSON.parse(Buffer.from(header.slice(7).split(".")[1], "base64url").toString("utf8"));
    return typeof payload.sub === "string" ? payload.sub : null;
  } catch {
    return null;
  }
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
  const catalogFile = join(standaloneDir, "test-two-citizen-catalog.json");
  await writeFile(
    catalogFile,
    JSON.stringify({ contract: "civiscope-publication-1", investigations: [] }),
    "utf8"
  );
  const port = 35500 + Math.floor(Math.random() * 1000);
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
      HOSTED_CITIZEN_WRITES_ENABLED: "true",
      HOSTED_FIREBASE_PROJECT_ID: "demo-civiscope",
      HOSTED_FIREBASE_WEB_API_KEY: "AIzaSyDemoKeyForTwoCitizen12345",
      HOSTED_FIREBASE_AUTH_DOMAIN: "demo-civiscope.firebaseapp.com",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: authEmulatorOrigin,
      HOSTED_CITIZEN_DEV_API_ORIGIN: "http://127.0.0.1:8788",
      HOSTED_LIVE_DEV_GATEWAY_ORIGIN: "http://127.0.0.1:8787",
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

async function attachSharedRoutes(page, origin, state) {
  // Mock Gate D Workspace API returning synthetic fixtures ("Alpine token", "Blue sludge")
  await page.route(`${origin}/api/workspace/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/workspace/, "");
    const uid = uidFromAuthHeader(req.headers()["authorization"]);
    const handle = uid === "citizen-a-uid-101" ? "ilias" : "citizen_b";

    if (path === "/me") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          account_id: `acct-${uid}`,
          handle,
          locale: "en",
          trust: "standard",
          status: "active",
          account_type: "citizen",
          access_mode: "open",
          restriction: null,
          collections: [{ collection_id: "col-synthetic", work: "synthetic" }],
          controls: {
            investigations: true,
            contributions: true,
            corrections: true,
            comments: true,
            moderation_requests: true,
          },
          limits: {
            investigations: { used: 0, limit: 10, resets_at: null },
            contributions: { used: 0, limit: 20, resets_at: null },
            corrections: { used: 0, limit: 20, resets_at: null },
            comments: { used: 0, limit: 30, resets_at: null },
            moderation_requests: { used: 0, limit: 10, resets_at: null },
          },
        }),
      });
    }
    if (path === "/investigations") {
      // Legacy Workspace API returns ONLY synthetic Gate D fixtures
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              investigation_id: "inv-synth-1",
              collection_id: "col-synthetic",
              work: "synthetic",
              title: "Alpine token",
              created_at: "2026-12-01T10:00:00Z",
              created_by: { handle: "operator_fixture" },
              current_version: { sequence: 1 },
              open_requests: 2,
              following: false,
              locked: false,
            },
            {
              investigation_id: "inv-synth-2",
              collection_id: "col-synthetic",
              work: "synthetic",
              title: "Blue sludge",
              created_at: "2026-12-01T09:00:00Z",
              created_by: { handle: "operator_fixture" },
              current_version: { sequence: 1 },
              open_requests: 1,
              following: false,
              locked: false,
            },
          ],
          next_cursor: null,
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], next_cursor: null }),
    });
  });

  // Mock unified Live Gateway (/api/investigations/*) shared across Citizen A and Citizen B
  await page.route(`${origin}/api/investigations/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/investigations\//, "");
    const method = req.method();
    const uid = uidFromAuthHeader(req.headers()["authorization"]);

    if (path === "session" && method === "POST") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ actor: uid, expires: Math.floor(Date.now() / 1000) + 3600 }) });
    }
    if (path === "session" && method === "DELETE") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ signed_out: true }) });
    }
    if (path === "v1/demo/public/investigations" && method === "GET") {
      const publicItems = Array.from(state.jobs.values())
        .filter((j) => j.visibility !== "private")
        .map((j) => ({
          id: j.id,
          visibility: j.visibility,
          title: j.directory.title,
          question: j.directory.question,
          seed_url: j.seedUrl,
          publisher: j.directory.publisher,
          status: "complete",
          latest_version: j.latest_version,
          open_request_count: j.directory.open_request_count,
          claim_request_count: 1,
          stored_articles: j.latest_version,
          updated_at: 1796210000,
          published_at: 1796210000,
        }));
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ investigations: publicItems }) });
    }
    if (path === "v1/demo/jobs" && method === "POST") {
      assert.ok(uid, "Creating live investigation requires auth");
      const body = req.postDataJSON();
      state.creations.push({ uid, body });
      const id = body.visibility === "private" ? JOB_PRIVATE_ID : JOB_PUBLIC_ID;
      const job = {
        id,
        ownerUid: uid,
        seedUrl: body.url,
        mode: "live",
        state: "complete",
        phase: "finished",
        progress: 100,
        elapsed_seconds: 5,
        has_result: true,
        error: null,
        slot_held: false,
        visibility: body.visibility || "private",
        latest_version: 1,
        directory: {
          title: body.title || "BBC Alpine transit budget report",
          question: body.question || "Does the regional ministry budget confirm the BBC figure?",
          publisher: new URL(body.url).hostname,
          open_request_count: 1,
        },
        versions: [
          { version: 1, version_record_id: RECORD_V1, machine_version_id: "mv_two_00000000000000000001", contributed_by: "owner", created_at: 1796210000 },
        ],
      };
      state.jobs.set(id, job);
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ ...job, can_contribute: true, can_manage_visibility: true }),
      });
    }
    if (path.startsWith("v1/demo/jobs/") && method === "GET") {
      const parts = path.split("/");
      const id = parts[3];
      const job = state.jobs.get(id);
      if (!job || (job.visibility === "private" && job.ownerUid !== uid)) {
        return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "unknown_job" }) });
      }
      if (parts.length === 4) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            ...job,
            can_contribute: job.visibility === "public_open" || job.ownerUid === uid,
            can_manage_visibility: job.ownerUid === uid,
          }),
        });
      }
      const ver = parts[5] ? Number(parts[5]) : job.latest_version;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(makeBundle(ver)) });
    }
    if (path.endsWith("/contribute") && method === "POST") {
      assert.ok(uid, "Contribution requires auth");
      const id = path.split("/")[3];
      const job = state.jobs.get(id);
      if (!job || job.visibility !== "public_open") {
        return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "contributions_closed" }) });
      }
      const body = req.postDataJSON();
      job.latest_version = 2;
      job.directory.open_request_count = 0;
      job.versions.push({
        version: 2,
        version_record_id: RECORD_V2,
        machine_version_id: "mv_two_00000000000000000002",
        contributed_by: "contributor_b2b2b2b2b2b2",
        created_at: 1796211000,
      });
      state.contributions.push({
        uid,
        job_id: id,
        evidence_request_id: body.evidence_request_id,
        submitted_url: body.url,
        outcome: "published",
        version: 2,
        submitted_at: 1796211000,
        updated_at: 1796211000,
        accessible: true,
      });
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ...job, mode: "contribute", can_contribute: true, can_manage_visibility: job.ownerUid === uid }),
      });
    }
    if (path === "v1/demo/me/investigations" && method === "GET") {
      assert.ok(uid);
      const mine = [];
      for (const job of state.jobs.values()) {
        const contributed = state.contributions.some((c) => c.uid === uid && c.job_id === job.id);
        if (job.ownerUid === uid || contributed) {
          mine.push({
            id: job.id,
            visibility: job.visibility,
            role: job.ownerUid === uid ? "owner" : "contributor",
            title: job.directory.title,
            question: job.directory.question,
            seed_url: job.seedUrl,
            publisher: job.directory.publisher,
            status: "complete",
            latest_version: job.latest_version,
            open_request_count: job.directory.open_request_count,
            claim_request_count: 1,
            stored_articles: job.latest_version,
            updated_at: 1796210000,
          });
        }
      }
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ investigations: mine }) });
    }
    if (path === "v1/demo/me/contributions" && method === "GET") {
      assert.ok(uid);
      const mine = state.contributions.filter((c) => c.uid === uid);
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ contributions: mine }) });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "not_found" }) });
  });
}

async function openSubmission(page, origin) {
  const scripts = /\/_next\/static\/chunks\/.*\.js(?:\?|$)/;
  const { promise: scriptsReleased, resolve: releaseScripts } = Promise.withResolvers();
  const holdScript = async (route) => {
    await scriptsReleased;
    await route.continue();
  };
  await page.route(scripts, holdScript);
  const form = page.locator('[data-section="investigation-submission-form"]');
  try {
    await Promise.all([
      page.waitForRequest(scripts),
      page.goto(`${origin}/investigations/new`, { waitUntil: "commit" }),
    ]);
    const main = page.locator("#main");
    await main.waitFor();
    assert.equal(await form.count(), 0, "The server page exposes a submission form before hydration");
    await main.getByRole("status").filter({ hasText: "Preparing the investigation form" }).waitFor();
  } finally {
    releaseScripts();
    await page.unroute(scripts, holdScript);
  }
  await form.waitFor();
}

async function main() {
  if (shotsDir) await mkdir(shotsDir, { recursive: true });
  const emulator = await startMultiUserAuthEmulator("demo-civiscope");
  const { child, origin } = await startHostedServer(emulator.origin);

  const state = { jobs: new Map(), creations: [], contributions: [] };
  const browser = await chromium.launch();

  try {
    // --- Citizen A ---
    const ctxA = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pageA = await ctxA.newPage();
    await attachSharedRoutes(pageA, origin, state);

    await pageA.goto(`${origin}/login`, { waitUntil: "domcontentloaded" });
    await pageA.fill('input[type="email"]', EMAIL_A);
    await pageA.fill('input[type="password"]', "TestPassword123!");
    await pageA.getByRole("button", { name: /^Sign in with email$/i }).click();
    await pageA.waitForURL(`${origin}/dashboard`, { timeout: 15000 });

    // Citizen A creates a public-open investigation from /investigations/new
    await openSubmission(pageA, origin);
    await pageA.fill("#submission-seed-url", BBC_URL);
    await pageA.getByText("Add a custom title (optional)").click();
    await pageA.fill("#submission-title", "BBC Alpine transit budget report");
    await pageA.locator('input[name="visibility"][value="public_open"]').check();
    await pageA.getByRole("button", { name: "Start investigation" }).click();
    await pageA.getByRole("link", { name: /Open investigation/i }).first().click();
    await pageA.waitForURL(`${origin}/investigations/${JOB_PUBLIC_ID}`, { timeout: 10000 });

    // Citizen A also creates a private investigation
    await openSubmission(pageA, origin);
    assert.equal(
      await pageA.getByRole("link", { name: "Open your last investigation" }).getAttribute("href"),
      `/investigations/${JOB_PUBLIC_ID}`
    );
    await pageA.fill("#submission-seed-url", PRIVATE_URL);
    await pageA.getByText("Add a custom title (optional)").click();
    await pageA.fill("#submission-title", "Private draft dossier");
    await pageA.getByRole("button", { name: "Start investigation" }).click();
    await pageA.getByRole("link", { name: /Open investigation/i }).first().click();
    await pageA.waitForURL(`${origin}/investigations/${JOB_PRIVATE_ID}`, { timeout: 10000 });
    console.log("PASS A: Citizen A created public and private investigations after delayed hydration");

    // --- Citizen B (independent browser context & account) ---
    const ctxB = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pageB = await ctxB.newPage();
    await attachSharedRoutes(pageB, origin, state);

    await pageB.goto(`${origin}/login`, { waitUntil: "domcontentloaded" });
    await pageB.fill('input[type="email"]', EMAIL_B);
    await pageB.fill('input[type="password"]', "TestPassword123!");
    await pageB.getByRole("button", { name: /^Sign in with email$/i }).click();
    await pageB.waitForURL(`${origin}/dashboard`, { timeout: 15000 });

    // Open Citizen Portal -> Explore investigations
    await pageB.getByRole("tab", { name: /Explore investigations/i }).click();
    const liveExplore = pageB.locator('[data-section="portal-live-explore"]');
    await liveExplore.waitFor({ timeout: 10000 });
    await liveExplore.getByText("BBC Alpine transit budget report").waitFor({ timeout: 10000 });

    // Synthetic Gate D fixtures ("Alpine token", "Blue sludge") and Citizen A's private investigation MUST NOT appear
    const bodyExplore = await pageB.locator("#main").innerText();
    assert.equal(bodyExplore.includes("Alpine token"), false, "Synthetic fixture 'Alpine token' must be hidden from ordinary discovery");
    assert.equal(bodyExplore.includes("Blue sludge"), false, "Synthetic fixture 'Blue sludge' must be hidden from ordinary discovery");
    assert.equal(bodyExplore.includes("Private draft dossier"), false, "Citizen A's private investigation must not appear for Citizen B");

    // Live investigation card must NOT display unsupported Follow or Corrections buttons
    assert.equal(await liveExplore.getByRole("button", { name: /Follow/i }).count(), 0, "Live card must not show unsupported Follow button");
    assert.equal(await liveExplore.getByRole("button", { name: /corrections/i }).count(), 0, "Live card must not show unsupported corrections button");
    if (shotsDir) await pageB.screenshot({ path: join(shotsDir, "two-citizen-b-explore-1440.png") });

    // Needs evidence filter keeps Citizen A's open investigation visible
    await pageB.getByLabel("Needs evidence").check();
    await liveExplore.getByText("BBC Alpine transit budget report").waitFor({ timeout: 5000 });

    // My investigations filter hides Citizen A's investigation until Citizen B owns or contributes
    await pageB.getByLabel("My investigations").check();
    await pageB.getByText("No investigations match these filters").waitFor({ timeout: 5000 });
    await pageB.getByLabel("My investigations").uncheck();
    console.log("PASS B1: Citizen B sees Citizen A's public_open investigation in Portal -> Explore, with synthetic fixtures & private jobs hidden and filters working");

    // Open Contribute & requests tab
    await pageB.getByRole("tab", { name: /Contribute & requests/i }).click();
    const liveRequests = pageB.locator('[data-section="portal-live-requests"]');
    await liveRequests.waitFor({ timeout: 10000 });
    await liveRequests.getByText("BBC Alpine transit budget report").waitFor({ timeout: 5000 });
    const reqText = await pageB.locator("#main").innerText();
    assert.equal(reqText.includes("Alpine token"), false, "Contribute & requests must not list synthetic fixture 'Alpine token'");
    if (shotsDir) await pageB.screenshot({ path: join(shotsDir, "two-citizen-b-requests-1440.png") });

    // Click Contribute evidence -> routes directly to /investigations/<id>#evidence-requests and allows contribution
    await liveRequests.getByRole("link", { name: "Contribute evidence" }).click();
    await pageB.waitForURL(new RegExp(`/investigations/${JOB_PUBLIC_ID}`), { timeout: 10000 });
    await pageB.getByRole("button", { name: /Submit primary source|Contribute/i }).first().click();
    await pageB.fill("#contrib-url", "https://ministry.example.gov/transit-budget-2026");
    await pageB.getByRole("button", { name: "Submit source" }).click();
    await pageB.getByText("Contribution incorporated in Version 2.").waitFor({ timeout: 10000 });
    console.log("PASS B2: Citizen B routed from Contribute & requests directly to live dossier and published V2");

    // Citizen B attempting to open Citizen A's private investigation gets 404 denied state
    await pageB.goto(`${origin}/investigations/${JOB_PRIVATE_ID}`, { waitUntil: "domcontentloaded" });
    await pageB.locator('[data-section="private-denied"]').waitFor({ timeout: 10000 });
    console.log("PASS B3: Citizen A's private investigation remains inaccessible (404 denied) to Citizen B");

    assert.deepEqual(state.creations, [
      {
        uid: "citizen-a-uid-101",
        body: { mode: "live", url: BBC_URL, visibility: "public_open", title: "BBC Alpine transit budget report" },
      },
      {
        uid: "citizen-a-uid-101",
        body: { mode: "live", url: PRIVATE_URL, visibility: "private", title: "Private draft dossier" },
      },
    ], "Each investigation must send exactly one creation POST with the entered draft");
    console.log("PASS: Public and private creation sent exactly one POST each with the entered draft");

    await ctxA.close();
    await ctxB.close();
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
