import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

/**
 * Permanent browser regression test for CitizenDashboard moderation mutations:
 * 1. Stale 404 closes the correction moderation form (mutation: stale keeps form open).
 * 2. Stale 404 refreshes the inspected investigation so hidden corrections disappear
 *    (mutation: no investigation refresh after stale).
 * 3. Successful dispute refreshes the inspected investigation so the Disputed badge
 *    appears immediately (mutation: no investigation refresh after success).
 * 4. Withdrawal corrections show "Withdrawal" with Flag only (no Dispute button),
 *    while Rejection corrections show "Rejection" with both Dispute and Flag.
 * 5. Moderation-action stale 404 closes the lock dispute form and refreshes the lock status.
 */

const PROJECT_ID = "demo-civiscope";
const WEB_PORT = 13104;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;

const UUID_PRINCIPAL = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const UUID_INV = "5e6f7081-1111-4222-8333-444455559999";
const UUID_VER = "1a2b3c4d-1111-4222-8333-444455556666";
const UUID_CORR_REJECT = "2b3c4d5e-1111-4222-8333-444455551111";
const UUID_CORR_WITHDRAW = "3c4d5e6f-1111-4222-8333-444455552222";
const UUID_LOCK_ACTION = "708192a3-1111-4222-8333-44445555bbbb";
const UUID_REQ_1 = "8192a3b4-1111-4222-8333-44445555cccc";
const NOW = "2026-12-02T10:00:00+00:00";

function makeUnsignedJwt(claims) {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  return `${header}.${payload}.`;
}

function startAuthStub() {
  const uid = "uid-browser-regression-1";
  const email = ["citizen-browser", "example.invalid"].join("@");
  const nowSec = Math.floor(Date.now() / 1000);
  const idToken = makeUnsignedJwt({
    iss: `https://securetoken.google.com/${PROJECT_ID}`,
    aud: PROJECT_ID,
    sub: uid,
    user_id: uid,
    email,
    email_verified: true,
    auth_time: nowSec,
    iat: nowSec,
    exp: nowSec + 3600,
    firebase: { sign_in_provider: "password" },
  });

  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      res.setHeader("Access-Control-Allow-Origin", "*");
      res.setHeader("Access-Control-Allow-Headers", "*");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }

      if (url.pathname.endsWith("/accounts:signInWithPassword")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: uid,
            email,
            idToken,
            refreshToken: "refresh-browser-regression-1",
            expiresIn: "3600",
            registered: true,
          }),
        );
        return;
      }

      if (url.pathname.endsWith("/accounts:lookup")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            users: [
              {
                localId: uid,
                email,
                emailVerified: true,
                providerUserInfo: [{ providerId: "password", email, rawId: email }],
              },
            ],
          }),
        );
        return;
      }

      if (url.pathname.endsWith("/token")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            access_token: idToken,
            id_token: idToken,
            refresh_token: "refresh-browser-regression-1",
            expires_in: "3600",
            user_id: uid,
            project_id: PROJECT_ID,
          }),
        );
        return;
      }

      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: { message: "NOT_FOUND" } }));
    });
  });

  return { server, email };
}

function startApiStub() {
  const state = {
    locked: true,
    lockActionId: UUID_LOCK_ACTION,
    rejectDisputed: false,
    rejectHidden: false,
    withdrawHidden: false,
    extraInvestigation: false,
    extraActivity: false,
    myRequests: [],
    correctionReads: 0,
    investigationReads: 0,
    investigationsListReads: 0,
    activityReads: 0,
    myRequestsReads: 0,
    holdNextCorrectionsRead: false,
    releaseCorrectionsRead: null,
  };

  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", async () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const bodyRaw = Buffer.concat(chunks).toString("utf8");
      const body = bodyRaw ? JSON.parse(bodyRaw) : null;

      if (req.method === "GET" && url.pathname === "/me") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            principal_id: UUID_PRINCIPAL,
            handle: "citizen-reg00001",
            locale: "en",
            account_type: "citizen",
            admin_permissions: [],
            status: "active",
            restriction: null,
            trust: "standard",
            access_mode: "read_write",
            stage: "rehearsal",
            controls: {
              registration: true,
              investigations: true,
              contributions: true,
              corrections: true,
              comments: true,
            },
            limits: {
              investigations: { used: 0, limit: 10, resets_at: null },
              contributions: { used: 0, limit: 20, resets_at: null },
              corrections: { used: 0, limit: 20, resets_at: null },
              comments: { used: 0, limit: 50, resets_at: null },
              moderation_requests: { used: state.myRequests.length, limit: 20, resets_at: null },
            },
            collections: [{ collection_id: "citizen-fixture", work: "synthetic" }],
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === "/investigations") {
        state.investigationsListReads += 1;
        const items = [
          {
            investigation_id: UUID_INV,
            title: "Municipal contracts review",
            collection_id: "citizen-fixture",
            work: "synthetic",
            created_at: NOW,
            created_by: { handle: "citizen-author01" },
            current_version: {
              version_record_id: UUID_VER,
              sequence: 1,
              created_at: NOW,
            },
            open_requests: 0,
            locked: state.locked,
            following: false,
          },
        ];
        if (state.extraInvestigation) {
          items.push({
            investigation_id: "92a3b4c5-1111-4222-8333-44445555dddd",
            title: "Newly added dossier",
            collection_id: "citizen-fixture",
            work: "synthetic",
            created_at: NOW,
            created_by: { handle: "citizen-author01" },
            current_version: {
              version_record_id: UUID_VER,
              sequence: 1,
              created_at: NOW,
            },
            open_requests: 0,
            locked: false,
            following: false,
          });
        }
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}`) {
        state.investigationReads += 1;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            investigation_id: UUID_INV,
            revision: 2,
            applied_revision: 2,
            update_pending: false,
            current_version: {
              version_record_id: UUID_VER,
              sequence: 1,
              created_at: NOW,
            },
            active_correction_ids: state.rejectHidden ? [] : [UUID_CORR_REJECT],
            title: "Municipal contracts review",
            created_by: { handle: "citizen-author01" },
            locked: state.locked,
            lock_action_id: state.locked ? state.lockActionId : null,
            following: false,
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/corrections`) {
        state.correctionReads += 1;
        if (state.holdNextCorrectionsRead) {
          state.holdNextCorrectionsRead = false;
          await new Promise((resolve) => {
            state.releaseCorrectionsRead = resolve;
          });
          state.releaseCorrectionsRead = null;
        }
        const items = [];
        if (!state.rejectHidden) {
          items.push({
            correction_id: UUID_CORR_REJECT,
            investigation_id: UUID_INV,
            action: "reject",
            target_version_record_id: UUID_VER,
            relationship_id: "rel_contract_01",
            prior_correction_id: null,
            reason: "Different tender reference",
            author: { handle: "citizen-author01" },
            authority: "citizen",
            disputed: state.rejectDisputed,
            created_at: NOW,
            accepted_revision: 2,
            active: true,
            successor_id: null,
          });
        }
        if (!state.withdrawHidden) {
          items.push({
            correction_id: UUID_CORR_WITHDRAW,
            investigation_id: UUID_INV,
            action: "withdraw",
            target_version_record_id: UUID_VER,
            relationship_id: "rel_contract_02",
            prior_correction_id: UUID_CORR_REJECT,
            reason: "Withdrawing earlier objection",
            author: { handle: "citizen-author01" },
            authority: "citizen",
            disputed: false,
            created_at: NOW,
            accepted_revision: 2,
            active: false,
            successor_id: null,
          });
        }
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/comments`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: [], next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/follows") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: [], next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/activity") {
        state.activityReads += 1;
        const items = state.extraActivity
          ? [
              {
                kind: "investigation",
                id: UUID_INV,
                investigation_id: UUID_INV,
                title: "Updated activity item",
                created_at: NOW,
                receipt_id: null,
                state: "completed",
                moderation_action_id: null,
              },
            ]
          : [];
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/moderation-requests") {
        state.myRequestsReads += 1;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: state.myRequests, next_before: null }));
        return;
      }

      if (req.method === "POST" && url.pathname === "/moderation-requests") {
        if (body?.target?.kind === "moderation_action") {
          if (!state.locked || body.target.id !== state.lockActionId) {
            res.writeHead(404, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Resource not found" }));
            return;
          }
          res.writeHead(201, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ request_id: UUID_REQ_1, state: "open" }));
          return;
        }

        if (body?.target?.kind === "correction") {
          if (body.target.id === UUID_CORR_REJECT && state.rejectHidden) {
            res.writeHead(404, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Resource not found" }));
            return;
          }
          if (body.target.id === UUID_CORR_WITHDRAW && state.withdrawHidden) {
            res.writeHead(404, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Resource not found" }));
            return;
          }
          if (body.target.id === UUID_CORR_WITHDRAW && body.kind === "dispute") {
            res.writeHead(422, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Withdrawal corrections cannot be disputed" }));
            return;
          }
          if (body.target.id === UUID_CORR_REJECT && body.kind === "dispute") {
            state.rejectDisputed = true;
          }
          state.myRequests.unshift({
            request_id: UUID_REQ_1,
            kind: body.kind,
            target: body.target,
            investigation_id: UUID_INV,
            reason_code: body.reason_code,
            note: body.note ?? null,
            state: "open",
            resolution_note: null,
            resolved_at: null,
            created_at: NOW,
          });
          res.writeHead(201, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ request_id: UUID_REQ_1, state: "open" }));
          return;
        }
      }

      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ detail: "Resource not found" }));
    });
  });

  return { server, state };
}

async function listen(server) {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const addr = server.address();
  assert(addr && typeof addr === "object");
  return `http://127.0.0.1:${addr.port}`;
}

async function waitForUrl(url, timeoutMs = 30_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      // retry
    }
    await delay(250);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

const authStub = startAuthStub();
const apiStub = startApiStub();
let webProc;
let browser;

try {
  const authUrl = await listen(authStub.server);
  const apiUrl = await listen(apiStub.server);

  webProc = spawn(
    "corepack",
    ["pnpm", "exec", "next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(WEB_PORT)],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        HOSTED_CITIZEN_ENABLED: "true",
        HOSTED_FIREBASE_AUTH_EMULATOR_URL: authUrl,
        HOSTED_CITIZEN_DEV_API_ORIGIN: apiUrl,
        HOSTED_WEB_ORIGIN: WEB_URL,
        HOSTED_FIREBASE_PROJECT_ID: PROJECT_ID,
      },
      stdio: "pipe",
    },
  );
  await waitForUrl(`${WEB_URL}/healthz`);

  browser = await chromium.launch();
  const context = await browser.newContext();
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));

  // Sign in and open dashboard
  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", authStub.email);
  await page.fill("#login-password", "Civiscope#2026A");
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");
  await page.getByRole("heading", { name: "@citizen-reg00001" }).waitFor();

  // Navigate to Explore -> Inspect corrections & comments
  await page.getByRole("tab", { name: /Explore/ }).click();
  await page.getByRole("button", { name: "Inspect corrections & comments" }).click();
  await page.getByText("rel_contract_01").waitFor();
  await page.getByText("rel_contract_02").waitFor();

  // Verify readable correction action labels and withdrawal dispute omission
  const rejectCard = page.locator("li.citizen-card", { hasText: "rel_contract_01" });
  const withdrawCard = page.locator("li.citizen-card", { hasText: "rel_contract_02" });
  await rejectCard.getByText("Rejection", { exact: true }).waitFor();
  await withdrawCard.getByText("Withdrawal", { exact: true }).waitFor();
  assert.equal(await rejectCard.getByRole("button", { name: "Dispute correction" }).count(), 1);
  assert.equal(await rejectCard.getByRole("button", { name: "Flag correction" }).count(), 1);
  assert.equal(await withdrawCard.getByRole("button", { name: "Dispute correction" }).count(), 0);
  assert.equal(await withdrawCard.getByRole("button", { name: "Flag correction" }).count(), 1);

  // Mutation 3: successful dispute closes form and refreshes investigation so Disputed badge appears
  const readsBeforeSuccess = apiStub.state.correctionReads;
  await rejectCard.getByRole("button", { name: "Dispute correction" }).click();
  await rejectCard.getByRole("button", { name: "Submit dispute" }).click();
  await page.getByText(/Dispute submitted/).waitFor();
  assert.equal(await rejectCard.getByRole("button", { name: "Submit dispute" }).count(), 0);
  await rejectCard.getByText("Disputed", { exact: true }).waitFor();
  assert(apiStub.state.correctionReads > readsBeforeSuccess, "Expected investigation corrections refresh after success");

  // Mutations 1 & 2: stale 404 closes form independently BEFORE refresh removes the card,
  // shows neutral notice, and refreshes investigation so hidden card disappears once refresh returns.
  await withdrawCard.getByRole("button", { name: "Flag correction" }).click();
  await withdrawCard.getByRole("button", { name: "Submit flag" }).waitFor();
  // Hide the withdrawal correction before the citizen submits, and hold the subsequent
  // corrections refresh so we can assert form closure while withdrawCard is still mounted.
  apiStub.state.withdrawHidden = true;
  apiStub.state.holdNextCorrectionsRead = true;
  const readsBeforeStale = apiStub.state.correctionReads;
  await withdrawCard.getByRole("button", { name: "Submit flag" }).click();
  await page.getByText("This correction is no longer available to flag. Refreshing the investigation.").waitFor();
  // Wait for the held corrections refresh to arrive while withdrawCard is still mounted.
  const holdDeadline = Date.now() + 5_000;
  while (!apiStub.state.releaseCorrectionsRead && Date.now() < holdDeadline) {
    await delay(25);
  }
  assert.equal(await withdrawCard.count(), 1, "Card should still be mounted while corrections refresh is held");
  assert.equal(
    await withdrawCard.locator("form").count(),
    0,
    "Stale 404 must close the form independently of card removal",
  );
  // Release the held refresh and verify the hidden card drops out of the DOM.
  assert(apiStub.state.releaseCorrectionsRead, "Expected investigation corrections refresh to be in flight");
  apiStub.state.releaseCorrectionsRead();
  await page.waitForFunction(() => !document.body.innerText.includes("rel_contract_02"));
  assert(apiStub.state.correctionReads > readsBeforeStale, "Expected investigation corrections refresh after stale 404");

  // Also verify stale 404 on investigation lock dispute closes form and refreshes lock state
  const invStatus = page.getByLabel("Investigation moderation status");
  await invStatus.getByRole("button", { name: "Dispute lock decision" }).click();
  await invStatus.getByRole("button", { name: "Submit dispute" }).waitFor();
  apiStub.state.locked = false;
  const invReadsBeforeStale = apiStub.state.investigationReads;
  await invStatus.getByRole("button", { name: "Submit dispute" }).click();
  await page.getByText(/no longer active or cannot be disputed/i).waitFor();
  assert.equal(await invStatus.getByRole("button", { name: "Submit dispute" }).count(), 0);
  await invStatus.getByText("Open", { exact: true }).waitFor();
  assert(apiStub.state.investigationReads > invReadsBeforeStale, "Expected investigation detail refresh after stale lock 404");

  // Mutation 4: switching to Activity & follows and Explore refreshes lists without a full page reload
  apiStub.state.extraActivity = true;
  apiStub.state.myRequests = [
    {
      request_id: UUID_REQ_1,
      kind: "dispute",
      target: { kind: "correction", id: UUID_CORR_REJECT },
      investigation_id: UUID_INV,
      reason_code: "wrong_correction",
      note: null,
      state: "dismissed",
      resolution_note: "Reviewed after tab switch",
      resolved_at: NOW,
      created_at: NOW,
    },
  ];
  const actReadsBefore = apiStub.state.activityReads;
  const reqReadsBefore = apiStub.state.myRequestsReads;
  await page.getByRole("tab", { name: /Activity & follows/ }).click();
  await page.getByText("Updated activity item").waitFor();
  await page.getByText(/Reviewed after tab switch/).waitFor();
  assert(apiStub.state.activityReads > actReadsBefore, "Expected GET /me/activity refresh on Activity tab switch");
  assert(apiStub.state.myRequestsReads > reqReadsBefore, "Expected GET /me/moderation-requests refresh on Activity tab switch");

  apiStub.state.extraInvestigation = true;
  const invListReadsBefore = apiStub.state.investigationsListReads;
  await page.getByRole("tab", { name: /Explore/ }).click();
  await page.getByText("Newly added dossier").waitFor();
  assert(apiStub.state.investigationsListReads > invListReadsBefore, "Expected GET /investigations refresh on Explore tab switch");

  assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
  console.log("PASS: CitizenDashboard browser regression tests (success refresh, independent stale 404 closure + refresh, tab refresh, readable labels)");
} finally {
  if (browser) await browser.close();
  if (webProc) webProc.kill("SIGTERM");
  authStub.server.close();
  apiStub.server.close();
}
