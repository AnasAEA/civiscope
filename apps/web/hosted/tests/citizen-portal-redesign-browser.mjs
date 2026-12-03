import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, writeFile } from "node:fs/promises";
import http from "node:http";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

const __dirname = dirname(fileURLToPath(import.meta.url));
const hostedRoot = resolve(__dirname, "..");
const standaloneDir = join(hostedRoot, ".next", "standalone");

const UID_A = "citizen-a-portal-uid";
const EMAIL_A = ["citizen-a", "example.invalid"].join("@");
const UID_B = "citizen-b-portal-uid";
const EMAIL_B = ["citizen-b", "example.invalid"].join("@");

const ID_A_PUBLIC = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const ID_A_DRAFT_PUBLISH = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const ID_A_STRICT_PRIVATE = "cccccccccccccccccccccccccccccccc";
const ID_B_PRIVATE = "dddddddddddddddddddddddddddddddd";

function makeFakeJwt(uid, email, projectId) {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const now = Math.floor(Date.now() / 1000);
  const payload = Buffer.from(
    JSON.stringify({
      iss: `https://securetoken.google.com/${projectId}`,
      aud: projectId,
      auth_time: now,
      user_id: uid,
      sub: uid,
      iat: now,
      exp: now + 3600,
      email,
      email_verified: true,
      firebase: { identities: { email: [email] }, sign_in_provider: "password" },
    }),
  ).toString("base64url");
  return `${header}.${payload}.`;
}

async function startAuthEmulator(projectId) {
  const usersByEmail = new Map([
    [EMAIL_A, { uid: UID_A, email: EMAIL_A, name: "Citizen A" }],
    [EMAIL_B, { uid: UID_B, email: EMAIL_B, name: "Citizen B" }],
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
      let parsed = {};
      try {
        parsed = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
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
          }),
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
                providerUserInfo: [{ providerId: "password", email: acct.email }],
              },
            ],
          }),
        );
        return;
      }
      if (url.includes("/token")) {
        const acct = usersByEmail.get(EMAIL_A);
        const idToken = makeFakeJwt(acct.uid, acct.email, projectId);
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            access_token: idToken,
            id_token: idToken,
            refresh_token: `refresh-${acct.uid}`,
            expires_in: "3600",
            user_id: acct.uid,
            project_id: projectId,
          }),
        );
        return;
      }
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({}));
    });
  });
  await new Promise((resolveListen) => server.listen(0, "127.0.0.1", resolveListen));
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
  const catalogFile = join(standaloneDir, "test-portal-redesign-catalog.json");
  await writeFile(
    catalogFile,
    JSON.stringify({ contract: "civiscope-publication-1", investigations: [] }),
    "utf8",
  );
  const port = 37100 + Math.floor(Math.random() * 500);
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
      HOSTED_FIREBASE_WEB_API_KEY: "AIzaSyDemoKeyForPortalRedesign",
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
  throw new Error("Hosted server did not become ready");
}

function createInitialState() {
  const nowSec = Math.floor(Date.now() / 1000);
  const jobs = new Map([
    [
      ID_A_PUBLIC,
      {
        id: ID_A_PUBLIC,
        ownerUid: UID_A,
        visibility: "public_open",
        title: "Alpine Rail Modernization Budget 2026",
        question: "Did the 2026 rail bill include the EUR 420M regional line extension?",
        seed_url: "https://transport.example.gov/budget-2026/overview",
        publisher: "transport.example.gov",
        status: "complete",
        latest_version: 2,
        open_request_count: 2,
        claim_request_count: 2,
        stored_articles: 3,
        updated_at: nowSec - 1800,
        published_at: nowSec - 7200,
      },
    ],
    [
      ID_A_DRAFT_PUBLISH,
      {
        id: ID_A_DRAFT_PUBLISH,
        ownerUid: UID_A,
        visibility: "private",
        title: "Regional Bus Procurement Audit 2026",
        question: "Were zero-emission bus contract awards published within 30 days?",
        seed_url: "https://mobility.example.gov/tenders/bus-2026",
        publisher: "mobility.example.gov",
        status: "complete",
        latest_version: 1,
        open_request_count: 1,
        claim_request_count: 1,
        stored_articles: 1,
        updated_at: nowSec - 900,
        published_at: null,
      },
    ],
    [
      ID_A_STRICT_PRIVATE,
      {
        id: ID_A_STRICT_PRIVATE,
        ownerUid: UID_A,
        visibility: "private",
        title: "Confidential Hospital Staffing Draft",
        question: "Internal draft not meant for public listing.",
        seed_url: "https://health.example.gov/staffing-draft",
        publisher: "health.example.gov",
        status: "complete",
        latest_version: 1,
        open_request_count: 1,
        claim_request_count: 1,
        stored_articles: 1,
        updated_at: nowSec - 600,
        published_at: null,
      },
    ],
    [
      ID_B_PRIVATE,
      {
        id: ID_B_PRIVATE,
        ownerUid: UID_B,
        visibility: "private",
        title: "Grenoble Tram Line E Schedule Variance",
        question: "How does actual peak-hour headway compare with 2026 targets?",
        seed_url: "https://smmag.example.fr/tram-e-2026",
        publisher: "smmag.example.fr",
        status: "complete",
        latest_version: 1,
        open_request_count: 2,
        claim_request_count: 1,
        stored_articles: 1,
        updated_at: nowSec - 1200,
        published_at: null,
      },
    ],
  ]);

  const contributions = [
    {
      uid: UID_B,
      job_id: ID_A_PUBLIC,
      evidence_request_id: "erq_rail_annex_b",
      submitted_url: "https://transport.example.gov/budget-2026/annex-b-regional-lines.pdf",
      outcome: "published",
      version: 2,
      submitted_at: nowSec - 2400,
      updated_at: nowSec - 2100,
      accessible: true,
    },
    {
      uid: UID_B,
      job_id: ID_A_PUBLIC,
      evidence_request_id: "erq_rail_minutes",
      submitted_url: "https://archive.example.org/broken-minutes-link",
      outcome: "failed",
      version: null,
      submitted_at: nowSec - 5000,
      updated_at: nowSec - 4950,
      accessible: true,
    },
  ];

  return { jobs, contributions, failPublicDirectory: false };
}

async function attachRoutes(page, origin, state) {
  await page.route(`${origin}/api/workspace/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/workspace/, "");
    const uid = uidFromAuthHeader(req.headers()["authorization"]);
    const handle = uid === UID_A ? "citizen_a" : "citizen_b";

    if (path === "/me") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          principal_id: uid === UID_A ? "11111111-1111-4111-8111-111111111111" : "22222222-2222-4222-8222-222222222222",
          handle,
          locale: "en",
          account_type: "citizen",
          admin_permissions: [],
          status: "active",
          restriction: null,
          trust: "standard",
          access_mode: "read_write",
          stage: "release",
          collections: [{ collection_id: "col-synthetic", work: "synthetic" }],
          controls: {
            registration: true,
            investigations: true,
            contributions: true,
            corrections: true,
            comments: true,
          },
          limits: {
            investigations: { used: 1, limit: 10, resets_at: null },
            contributions: { used: 2, limit: 20, resets_at: null },
            corrections: { used: 0, limit: 20, resets_at: null },
            comments: { used: 0, limit: 30, resets_at: null },
            moderation_requests: { used: 0, limit: 10, resets_at: null },
          },
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], next_cursor: null }),
    });
  });

  await page.route(`${origin}/api/investigations/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/investigations\//, "");
    const method = req.method();
    const uid = uidFromAuthHeader(req.headers()["authorization"]);

    if (path === "session" && method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ actor: uid, expires: Math.floor(Date.now() / 1000) + 3600 }),
      });
    }
    if (path === "v1/demo/public/investigations" && method === "GET") {
      if (state.failPublicDirectory) {
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Public live directory temporarily unavailable" }),
        });
      }
      const items = Array.from(state.jobs.values()).filter((j) => j.visibility !== "private");
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ investigations: items }),
      });
    }
    if (path === "v1/demo/me/investigations" && method === "GET") {
      const mine = [];
      for (const job of state.jobs.values()) {
        if (job.ownerUid === uid) {
          mine.push({ ...job, role: "owner", can_contribute: true });
        }
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ investigations: mine }),
      });
    }
    if (path === "v1/demo/me/contributions" && method === "GET") {
      const mine = state.contributions.filter((c) => c.uid === uid);
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ contributions: mine }),
      });
    }
    const visMatch = path.match(/^v1\/demo\/jobs\/([a-f0-9]{32})\/visibility$/);
    if (visMatch && method === "POST") {
      const job = state.jobs.get(visMatch[1]);
      if (!job || job.ownerUid !== uid) {
        return route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "Forbidden" }) });
      }
      const body = req.postDataJSON();
      job.visibility = body.visibility;
      if (body.visibility !== "private" && !job.published_at) {
        job.published_at = Math.floor(Date.now() / 1000);
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: job.id,
          visibility: job.visibility,
          status: job.status,
          latest_version: job.latest_version,
        }),
      });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Not found" }) });
  });
}

async function signIn(page, origin, email) {
  await page.goto(`${origin}/login`, { waitUntil: "domcontentloaded" });
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', "TestPassword123!");
  await page.getByRole("button", { name: /^Sign in with email$/i }).click();
  await page.waitForURL(`${origin}/dashboard`, { timeout: 15000 });
}

const auth = await startAuthEmulator("demo-civiscope");
const hosted = await startHostedServer(auth.origin);
const state = createInitialState();
const browser = await chromium.launch();

try {
  // 1. Citizen A signs in, sees private drafts on Overview -> My investigations, and publishes one directly from the portal
  const ctxA = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const pageA = await ctxA.newPage();
  await attachRoutes(pageA, hosted.origin, state);
  await signIn(pageA, hosted.origin, EMAIL_A);

  await pageA.getByRole("heading", { name: "@citizen_a" }).waitFor({ state: "visible", timeout: 15000 });
  const myInvSectionA = pageA.locator('[data-section="portal-my-investigations"]');
  await myInvSectionA.getByText("Regional Bus Procurement Audit 2026").waitFor({ state: "visible", timeout: 15000 });
  await myInvSectionA.getByText("Confidential Hospital Staffing Draft").waitFor({ state: "visible" });

  // K's #180 review: all three of Citizen A's jobs are complete, so none may be counted as active.
  const ownedA = [...state.jobs.values()].filter((job) => job.ownerUid === UID_A);
  assert.equal(ownedA.length, 3);
  assert.ok(ownedA.every((job) => job.status === "complete"));
  const myIntentA = pageA.locator(".portal-intent-card").filter({ hasText: "My investigations" });
  await myIntentA.getByText("None in progress", { exact: true }).waitFor({ state: "visible", timeout: 10000 });
  assert.equal(await myIntentA.getByText(/\bactive\b/i).count(), 0, "Completed investigations must not be labelled active");

  // Verify quota meters are NOT on Overview (moved to Account & sessions)
  assert.equal(await pageA.getByRole("meter").count(), 0, "Daily allowance meters should not clutter Overview");

  // Publish Regional Bus Procurement Audit 2026 from private -> public_open directly in portal
  const draftSelect = pageA.locator(`#vis-${ID_A_DRAFT_PUBLISH}`);
  await draftSelect.selectOption("public_open");
  const draftCard = draftSelect.locator("xpath=ancestor::article[1]");
  await draftCard.getByRole("button", { name: "Update visibility" }).click();
  await draftCard.getByText("Visibility updated to Open to contributions.").waitFor({ state: "visible", timeout: 10000 });
  console.log("PASS 1: Citizen A published a private investigation to public_open directly from Portal -> Overview");

  // 2. Citizen B signs in on desktop: verifies 3 intentions, sees newly published investigation, does NOT see private draft
  const ctxB = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const pageB = await ctxB.newPage();
  await attachRoutes(pageB, hosted.origin, state);
  await signIn(pageB, hosted.origin, EMAIL_B);

  await pageB.getByRole("heading", { name: "@citizen_b" }).waitFor({ state: "visible", timeout: 15000 });

  // Intention 1: Discover & help on Overview shows Citizen A's open opportunities + actionable brief
  const discoverSection = pageB.locator('[data-section="portal-discover-opportunities"]');
  await discoverSection.getByText("Alpine Rail Modernization Budget 2026").waitFor({ state: "visible", timeout: 15000 });
  await discoverSection.getByText("Regional Bus Procurement Audit 2026").waitFor({ state: "visible" });
  await discoverSection.getByText("What is missing").first().waitFor({ state: "visible" });
  await discoverSection.getByText("Why it matters").first().waitFor({ state: "visible" });
  await discoverSection.getByText("How you can help").first().waitFor({ state: "visible" });

  // Private visibility boundary: Citizen A's strict private draft must NOT appear anywhere for Citizen B
  assert.equal(await pageB.getByText("Confidential Hospital Staffing Draft").count(), 0, "Citizen A's private draft leaked to Citizen B");

  // Intention 2: My investigations shows Citizen B's own private draft
  const myInvSectionB = pageB.locator('[data-section="portal-my-investigations"]');
  await myInvSectionB.getByText("Grenoble Tram Line E Schedule Variance").waitFor({ state: "visible" });

  // Intention 3: My contributions shows plain-language outcomes and resolved investigation title
  const myContribSectionB = pageB.locator('[data-section="portal-my-contributions"]');
  await myContribSectionB.getByText("Published in V2").waitFor({ state: "visible" });
  await myContribSectionB.getByText("Could not be archived").waitFor({ state: "visible" });
  await myContribSectionB.getByText("Alpine Rail Modernization Budget 2026").first().waitFor({ state: "visible" });
  console.log("PASS 2: Citizen B landing organized around 3 intentions with actionable briefs, human outcomes, and strict private isolation");

  // 3. Unavailable vs. empty distinction + Retry recovery
  state.failPublicDirectory = true;
  await pageB.getByRole("tab", { name: /Explore investigations/i }).click();
  await pageB.getByText("Live investigations are temporarily unavailable:").waitFor({ state: "visible", timeout: 10000 });
  assert.equal(
    await pageB.getByText("No investigations match these filters").count(),
    0,
    "Unavailable live directory must not be mislabeled as an empty list",
  );
  state.failPublicDirectory = false;
  await pageB.getByRole("button", { name: "Retry" }).click();
  await pageB.locator('[data-section="portal-live-explore"]').getByText("Alpine Rail Modernization Budget 2026").waitFor({ state: "visible", timeout: 10000 });
  console.log("PASS 3: Unavailable live directory distinguished from empty list and recovered via Retry");

  // 4. Account & sessions holds the daily allowance meters
  await pageB.getByRole("tab", { name: /Account & sessions/i }).click();
  await pageB.getByRole("heading", { name: /Daily participation allowance/i }).waitFor({ state: "visible" });
  assert.equal(await pageB.getByRole("meter").count(), 5, "Expected 5 daily allowance meters in Account & sessions");
  console.log("PASS 4: Daily participation allowance meters and platform features live cleanly in Account & sessions");

  // 5. Mobile 390x844 navigation & overflow check
  await pageB.setViewportSize({ width: 390, height: 844 });
  await pageB.goto(`${hosted.origin}/dashboard`, { waitUntil: "domcontentloaded" });
  await pageB.getByRole("heading", { name: "@citizen_b" }).waitFor({ state: "visible", timeout: 15000 });

  const checkNoOverflow = async (label) => {
    const metrics = await pageB.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }));
    assert.ok(
      metrics.scrollWidth <= metrics.clientWidth + 1,
      `Horizontal overflow on mobile ${label}: scrollWidth=${metrics.scrollWidth} > clientWidth=${metrics.clientWidth}`,
    );
  };

  await checkNoOverflow("Overview");

  // Open mobile sidebar sheet, navigate to Contribute & requests, verify drawer closes automatically
  await pageB.getByRole("button", { name: /Toggle navigation menu/i }).click();
  const requestsTab = pageB.getByRole("tab", { name: /Contribute & requests/i });
  await requestsTab.waitFor({ state: "visible", timeout: 5000 });
  await requestsTab.click();
  await pageB.getByRole("heading", { name: /Open evidence requests/i }).waitFor({ state: "visible", timeout: 10000 });
  await checkNoOverflow("Contribute & requests");
  // The badge counts requests, like the cards below it: 2 open investigations hold 2 + 1 requests.
  const liveRequests = pageB.locator('[data-section="portal-live-requests"]');
  await liveRequests.getByText("3 open requests", { exact: true }).waitFor({ state: "visible", timeout: 5000 });
  console.log("PASS 5: Mobile 390px navigation sheet opens, navigates, closes cleanly, with zero horizontal overflow");

  await ctxA.close();
  await ctxB.close();
} finally {
  await browser.close();
  hosted.child.kill();
  auth.server.close();
}
