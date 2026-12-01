import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

/**
 * Permanent browser regression test for P0 administrator UI controls:
 * 1. Permission gating: an admin with only `admin:investigations` lands on Investigations,
 *    sees lock/unlock controls, does not see hide/withdraw controls, and other tabs stay disabled.
 * 2. Account details, suspension with reason/note/confirmation, and lifting suspensions.
 * 3. Lock and unlock investigations from the Investigations tab.
 * 4. Hide and restore content (corrections, comments) via Investigations and Moderation actions.
 * 5. Active-correction dispute resolution journey: 409 Correction is still active opens
 *    the active correction check, moderator withdraws the active correction with fresh
 *    revision and machine_version_id, then resolves the dispute as overturned.
 * 6. Recent-sign-in handling (403 Recent sign-in required) on a write prompts reauthentication
 *    and automatically retries the pending action once.
 */

const PROJECT_ID = "demo-civiscope";
const WEB_PORT = 13109;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;

const UUID_ADMIN = "10000000-1111-4222-8333-444455550001";
const UUID_CITIZEN = "20000000-1111-4222-8333-444455550002";
const UUID_INV = "30000000-1111-4222-8333-444455550003";
const UUID_VER = "40000000-1111-4222-8333-444455550004";
const UUID_CORR = "50000000-1111-4222-8333-444455550005";
const UUID_CORR_WITHDRAW = "50000000-1111-4222-8333-444455550009";
const UUID_COMMENT = "60000000-1111-4222-8333-444455550006";
const UUID_DISPUTE = "70000000-1111-4222-8333-444455550007";
const UUID_RESTRICTION = "80000000-1111-4222-8333-444455550008";
const NOW = "2026-12-02T10:00:00+00:00";

function makeUnsignedJwt(claims) {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  return `${header}.${payload}.`;
}

function startAuthStub() {
  const uid = "uid-admin-browser-1";
  const email = ["admin-browser", "example.invalid"].join("@");
  let tokenVersion = 1;
  const makeToken = () => {
    const nowSec = Math.floor(Date.now() / 1000);
    return makeUnsignedJwt({
      iss: `https://securetoken.google.com/${PROJECT_ID}`,
      aud: PROJECT_ID,
      sub: uid,
      user_id: uid,
      email,
      email_verified: true,
      auth_time: nowSec,
      iat: nowSec,
      exp: nowSec + 3600,
      tv: tokenVersion,
      firebase: { sign_in_provider: "password" },
    });
  };

  let reauthCount = 0;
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
        tokenVersion += 1;
        reauthCount += 1;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: uid,
            email,
            idToken: makeToken(),
            refreshToken: `refresh-admin-${tokenVersion}`,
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
            access_token: makeToken(),
            id_token: makeToken(),
            refresh_token: `refresh-admin-${tokenVersion}`,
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

  return { server, email, getReauthCount: () => reauthCount };
}

function startApiStub() {
  const state = {
    permissions: [
      "admin:accounts",
      "admin:moderation",
      "admin:investigations",
      "admin:audit",
      "admin:config",
    ],
    citizenSuspended: false,
    restrictions: [],
    invLocked: false,
    invHidden: false,
    corrHidden: false,
    corrWithdrawn: false,
    commentHidden: false,
    disputeResolved: null,
    controls: {
      registration: true,
      investigations: true,
      contributions: true,
      corrections: true,
      comments: true,
    },
    requireReauthOnNextControlWrite: true,
    failRetryWithReauthCount: 0,
    staleNextLift: false,
    actions: [],
    actionSeq: 1,
    moderationActionPosts: 0,
  };

  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const raw = Buffer.concat(chunks).toString("utf8");
      const body = raw ? JSON.parse(raw) : null;

      if (req.method === "GET" && url.pathname === "/me") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            principal_id: UUID_ADMIN,
            handle: "citizen-admin001",
            locale: null,
            account_type: "administrator",
            admin_permissions: state.permissions,
            status: "active",
            restriction: null,
            trust: "standard",
            access_mode: "read_write",
            stage: "rehearsal",
            controls: state.controls,
            limits: {
              investigations: { used: 0, limit: 10, resets_at: null },
              contributions: { used: 0, limit: 20, resets_at: null },
              corrections: { used: 0, limit: 20, resets_at: null },
              comments: { used: 0, limit: 50, resets_at: null },
              moderation_requests: { used: 0, limit: 20, resets_at: null },
            },
            collections: [{ collection_id: "citizen-fixture", work: "synthetic" }],
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === "/admin/accounts") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            items: [
              {
                principal_id: UUID_ADMIN,
                handle: "citizen-admin001",
                account_type: "administrator",
                enrollment: "operator",
                status: "active",
                created_at: NOW,
                open_requests: 0,
              },
              {
                principal_id: UUID_CITIZEN,
                handle: "citizen-target01",
                account_type: "citizen",
                enrollment: "self_service",
                status: state.citizenSuspended ? "suspended" : "active",
                created_at: NOW,
                open_requests: 1,
              },
            ],
            next_before: null,
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === `/admin/accounts/${UUID_CITIZEN}`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            principal_id: UUID_CITIZEN,
            handle: "citizen-target01",
            account_type: "citizen",
            enrollment: "self_service",
            status: state.citizenSuspended ? "suspended" : "active",
            created_at: NOW,
            open_requests: 1,
            restrictions: state.restrictions,
            activity_counts: {
              investigations: 1,
              contributions: 2,
              corrections: 1,
              comments: 1,
              moderation_requests: 1,
            },
          }),
        );
        return;
      }

      if (req.method === "POST" && url.pathname === `/admin/accounts/${UUID_CITIZEN}/restrictions`) {
        assert.equal(body.kind, "suspended");
        state.citizenSuspended = true;
        const restrictionId =
          state.restrictions.length === 0
            ? UUID_RESTRICTION
            : "80000000-1111-4222-8333-444455550018";
        state.restrictions.unshift({
          restriction_id: restrictionId,
          kind: "suspended",
          reason_code: body.reason_code,
          note: body.note,
          ends_at: body.ends_at ?? null,
          actor: { handle: "citizen-admin001" },
          created_at: NOW,
          lifted_at: null,
          lifted_by: null,
        });
        res.writeHead(201, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ restriction_id: restrictionId }));
        return;
      }

      if (req.method === "POST" && url.pathname.startsWith("/admin/restrictions/") && url.pathname.endsWith("/lift")) {
        const targetId = url.pathname.split("/")[3];
        if (state.staleNextLift) {
          state.staleNextLift = false;
          state.citizenSuspended = false;
          state.restrictions = state.restrictions.map((r) =>
            r.restriction_id === targetId
              ? { ...r, lifted_at: NOW, lifted_by: { handle: "citizen-admin002" } }
              : r,
          );
          res.writeHead(409, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Restriction is already lifted" }));
          return;
        }
        assert.equal(body.note, "Appeal reviewed and accepted");
        state.citizenSuspended = false;
        state.restrictions = state.restrictions.map((r) =>
          r.restriction_id === targetId
            ? { ...r, lifted_at: NOW, lifted_by: { handle: "citizen-admin001" } }
            : r,
        );
        res.writeHead(204);
        res.end();
        return;
      }

      if (req.method === "GET" && url.pathname === "/investigations") {
        const items = state.invHidden
          ? []
          : [
              {
                investigation_id: UUID_INV,
                title: "Water utility audit",
                collection_id: "citizen-fixture",
                work: "synthetic",
                created_at: NOW,
                created_by: { handle: "citizen-target01" },
                current_version: {
                  version_record_id: UUID_VER,
                  sequence: 1,
                  created_at: NOW,
                },
                open_requests: 0,
                locked: state.invLocked,
                following: false,
              },
            ];
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            investigation_id: UUID_INV,
            revision: state.corrWithdrawn ? 3 : 2,
            applied_revision: state.corrWithdrawn ? 3 : 2,
            update_pending: false,
            current_version: {
              version_record_id: UUID_VER,
              sequence: 1,
              created_at: NOW,
            },
            active_correction_ids: state.corrWithdrawn || state.corrHidden ? [] : [UUID_CORR],
            title: "Water utility audit",
            created_by: { handle: "citizen-target01" },
            locked: state.invLocked,
            lock_action_id: null,
            following: false,
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/versions/${UUID_VER}`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ version_record_id: UUID_VER, machine_version_id: "mv_admin_stub_01" }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/corrections`) {
        const items = [];
        if (!state.corrHidden) {
          items.push({
            correction_id: UUID_CORR,
            investigation_id: UUID_INV,
            action: "reject",
            target_version_record_id: UUID_VER,
            relationship_id: "rel_water_01",
            prior_correction_id: null,
            reason: "Disputed citizen rejection",
            author: { handle: "citizen-target01" },
            authority: "citizen",
            disputed: !state.disputeResolved,
            created_at: NOW,
            accepted_revision: 2,
            active: !state.corrWithdrawn,
            successor_id: state.corrWithdrawn ? UUID_CORR_WITHDRAW : null,
          });
        }
        if (state.corrWithdrawn) {
          items.push({
            correction_id: UUID_CORR_WITHDRAW,
            investigation_id: UUID_INV,
            action: "withdraw",
            target_version_record_id: UUID_VER,
            relationship_id: "rel_water_01",
            prior_correction_id: UUID_CORR,
            reason: "Withdrawing after moderator review",
            author: { handle: "citizen-admin001" },
            authority: "citizen",
            disputed: false,
            created_at: NOW,
            accepted_revision: 3,
            active: false,
            successor_id: null,
          });
        }
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items }));
        return;
      }

      if (req.method === "POST" && url.pathname === `/investigations/${UUID_INV}/corrections`) {
        assert.equal(body.action, "withdraw");
        assert.equal(body.prior_correction_id, UUID_CORR);
        assert.equal(body.expected_machine_version_id, "mv_admin_stub_01");
        assert.equal(body.expected_revision, 2);
        state.corrWithdrawn = true;
        res.writeHead(202, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ correction: { correction_id: UUID_CORR_WITHDRAW } }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/comments`) {
        const items = state.commentHidden
          ? []
          : [
              {
                comment_id: UUID_COMMENT,
                author: { handle: "citizen-target01" },
                target: { kind: "version", version_record_id: UUID_VER, id: null },
                reply_to: null,
                stance: "context",
                body: "Comment containing private phone number",
                created_at: NOW,
                state: "visible",
              },
            ];
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/admin/moderation-requests") {
        const items = state.disputeResolved
          ? []
          : [
              {
                request_id: UUID_DISPUTE,
                kind: "dispute",
                target: { kind: "correction", id: UUID_CORR },
                investigation_id: UUID_INV,
                reason_code: "wrong_correction",
                note: "Primary source supports this relationship",
                reporter: { handle: "citizen-reporter1" },
                state: "open",
                resolution: null,
                target_summary: {
                  title: "Water utility audit",
                  excerpt: "Disputed citizen rejection",
                  author: { handle: "citizen-target01" },
                  hidden: state.corrHidden,
                  locked: state.invLocked,
                },
                created_at: NOW,
              },
            ];
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "POST" && url.pathname === `/admin/moderation-requests/${UUID_DISPUTE}/resolve`) {
        if (body.outcome === "overturned" && !state.corrWithdrawn) {
          res.writeHead(409, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Correction is still active" }));
          return;
        }
        state.disputeResolved = body.outcome;
        res.writeHead(204);
        res.end();
        return;
      }

      if (req.method === "POST" && url.pathname === "/admin/moderation-actions") {
        state.moderationActionPosts += 1;
        const id = `90000000-1111-4222-8333-44445555000${state.actionSeq++}`;
        if (body.target.kind === "investigation" && body.action === "lock") state.invLocked = true;
        if (body.target.kind === "investigation" && body.action === "unlock") state.invLocked = false;
        if (body.target.kind === "investigation" && body.action === "hide") state.invHidden = true;
        if (body.target.kind === "investigation" && body.action === "restore") state.invHidden = false;
        if (body.target.kind === "correction" && body.action === "hide") state.corrHidden = true;
        if (body.target.kind === "correction" && body.action === "restore") state.corrHidden = false;
        if (body.target.kind === "comment" && body.action === "hide") state.commentHidden = true;
        if (body.target.kind === "comment" && body.action === "restore") state.commentHidden = false;

        state.actions.unshift({
          action_id: id,
          target: body.target,
          investigation_id: UUID_INV,
          action: body.action,
          reason_code: body.reason_code,
          note: body.note,
          actor: { handle: "citizen-admin001" },
          request_id: body.request_id ?? null,
          created_at: NOW,
          target_summary: {
            title: "Water utility audit",
            excerpt: body.target.kind === "comment" ? "Comment containing private phone number" : "Disputed citizen rejection",
            author: { handle: "citizen-target01" },
            hidden:
              body.target.kind === "investigation"
                ? state.invHidden
                : body.target.kind === "correction"
                  ? state.corrHidden
                  : state.commentHidden,
            locked: state.invLocked,
          },
        });
        res.writeHead(201, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ action_id: id }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/admin/moderation-actions") {
        const synced = state.actions.map((act) => ({
          ...act,
          target_summary: {
            ...act.target_summary,
            hidden:
              act.target.kind === "investigation"
                ? state.invHidden
                : act.target.kind === "correction"
                  ? state.corrHidden
                  : state.commentHidden,
            locked: state.invLocked,
          },
        }));
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: synced, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/admin/controls") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(state.controls));
        return;
      }

      if (req.method === "PUT" && url.pathname.startsWith("/admin/controls/")) {
        if (state.failRetryWithReauthCount > 0) {
          state.failRetryWithReauthCount -= 1;
          res.writeHead(403, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Recent sign-in required" }));
          return;
        }
        if (state.requireReauthOnNextControlWrite) {
          state.requireReauthOnNextControlWrite = false;
          res.writeHead(403, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Recent sign-in required" }));
          return;
        }
        const key = url.pathname.split("/").at(-1);
        state.controls[key] = body.enabled;
        res.writeHead(204);
        res.end();
        return;
      }

      if (req.method === "GET" && url.pathname === "/admin/audit") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: [], next_before: null }));
        return;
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
    process.execPath,
    ["node_modules/next/dist/bin/next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(WEB_PORT)],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        HOSTED_CITIZEN_ENABLED: "true",
        HOSTED_PASSWORD_AUTH_ENABLED: "true",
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
  page.on("pageerror", (e) => pageErrors.push(e.message));

  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", authStub.email);
  await page.fill("#login-password", "Civiscope#2026Admin");
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");

  // 1. Permission gating: admin with ONLY admin:investigations
  apiStub.state.permissions = ["admin:investigations"];
  await page.goto(`${WEB_URL}/admin`);
  await page.getByRole("heading", { name: "Civiscope platform operations" }).waitFor();
  await page.getByRole("heading", { name: "Investigations" }).waitFor();
  assert.equal(await page.getByRole("tab", { name: "Accounts" }).isDisabled(), true);
  assert.equal(await page.getByRole("tab", { name: "Moderation queue" }).isDisabled(), true);
  assert.equal(await page.getByRole("tab", { name: "Investigations" }).isDisabled(), false);
  await page.getByText("Water utility audit").waitFor();
  assert.equal(await page.getByRole("button", { name: "Lock investigation" }).count(), 1);
  assert.equal(await page.getByRole("button", { name: "Hide investigation" }).count(), 0);

  // Restore full P0 admin permissions for the rest of the journey
  apiStub.state.permissions = [
    "admin:accounts",
    "admin:moderation",
    "admin:investigations",
    "admin:audit",
    "admin:config",
  ];
  await page.reload();
  await page.getByRole("heading", { name: "Accounts", exact: true }).waitFor();

  // 2. Inspect account, suspend with reason/note/confirm, verify active restriction, lift suspension
  const citizenRow = page.locator("tr", { hasText: "@citizen-target01" });
  const adminRow = page.locator("tr", { hasText: "@citizen-admin001" });
  assert.equal(await adminRow.getByRole("button", { name: "Suspend" }).isDisabled(), true);
  assert.equal(await adminRow.getByRole("button", { name: "Cut sessions" }).isDisabled(), true);

  await citizenRow.getByRole("button", { name: "Inspect" }).click();
  const detailPanel = page.getByRole("region", { name: "Account details" });
  await detailPanel.getByText("Investigations: 1").waitFor();
  await detailPanel.getByText("No active restrictions on this account.").waitFor();

  await citizenRow.getByRole("button", { name: "Suspend" }).click();
  const suspendForm = page.getByRole("form", { name: "Suspend account" });
  await suspendForm.locator("#suspend-reason-code").selectOption("abuse");
  await suspendForm.locator("#suspend-note").fill("Repeated abusive edits");
  await suspendForm.getByRole("checkbox").check();
  await suspendForm.getByRole("button", { name: "Confirm suspension" }).click();
  await page.getByText("Suspended @citizen-target01.").waitFor();
  await detailPanel.getByText("Active restrictions (1)").waitFor();
  await detailPanel.getByText("Repeated abusive edits").waitFor();

  await detailPanel.getByRole("button", { name: "Lift suspension" }).click();
  const liftForm = detailPanel.getByRole("form", { name: "Lift suspension" });
  await liftForm.locator("#lift-note").fill("Appeal reviewed and accepted");
  await liftForm.getByRole("checkbox").check();
  await liftForm.getByRole("button", { name: "Confirm lift" }).click();
  await page.getByText("Lifted suspension for @citizen-target01.").waitFor();
  await detailPanel.getByText("Active restrictions (0)").waitFor();
  await detailPanel.getByText("Restriction history (1)").waitFor();

  // 2b. Stale restriction 409 Restriction is already lifted closes lift form and refreshes account detail
  await citizenRow.getByRole("button", { name: "Suspend" }).click();
  const suspendForm2 = page.getByRole("form", { name: "Suspend account" });
  await suspendForm2.locator("#suspend-reason-code").selectOption("spam");
  await suspendForm2.locator("#suspend-note").fill("Second suspension for stale lift check");
  await suspendForm2.getByRole("checkbox").check();
  await suspendForm2.getByRole("button", { name: "Confirm suspension" }).click();
  await detailPanel.getByText("Active restrictions (1)").waitFor();

  await detailPanel.getByRole("button", { name: "Lift suspension" }).click();
  const staleLiftForm = detailPanel.getByRole("form", { name: "Lift suspension" });
  await staleLiftForm.locator("#lift-note").fill("Attempting lift after another admin already lifted");
  await staleLiftForm.getByRole("checkbox").check();
  apiStub.state.staleNextLift = true;
  await staleLiftForm.getByRole("button", { name: "Confirm lift" }).click();
  await page.getByText("This account restriction has already been lifted.").waitFor();
  assert.equal(await detailPanel.getByRole("form", { name: "Lift suspension" }).count(), 0);
  await detailPanel.getByText("Active restrictions (0)").waitFor();
  await detailPanel.getByText("Restriction history (2)").waitFor();

  // 3. Lock and unlock investigation + confirmation guard + hide comment + restore comment
  await page.getByRole("tab", { name: "Investigations" }).click();
  await page.getByText("Water utility audit").waitFor();
  await page.getByRole("button", { name: "Lock investigation" }).click();
  let modForm = page.getByRole("form", { name: "Moderation action", exact: true });
  await modForm.locator("#mod-action-reason").selectOption("other");
  await modForm.locator("#mod-action-note").fill("Locking during review");
  const postsBeforeUnconfirmed = apiStub.state.moderationActionPosts;
  await modForm.getByRole("button", { name: "Confirm lock" }).click();
  await page.getByText("Confirm this moderation action before submitting.").waitFor();
  assert.equal(apiStub.state.moderationActionPosts, postsBeforeUnconfirmed);
  await modForm.getByRole("checkbox").check();
  await modForm.getByRole("button", { name: "Confirm lock" }).click();
  await page.getByText(/Lock recorded for investigation/).waitFor();
  await page.getByRole("button", { name: "Unlock investigation" }).waitFor();

  await page.getByRole("button", { name: "Unlock investigation" }).click();
  modForm = page.getByRole("form", { name: "Moderation action", exact: true });
  await modForm.locator("#mod-action-note").fill("Review complete");
  await modForm.getByRole("checkbox").check();
  await modForm.getByRole("button", { name: "Confirm unlock" }).click();
  await page.getByText(/Unlock recorded for investigation/).waitFor();

  await page.getByRole("button", { name: "Inspect content" }).click();
  const inspected = page.getByRole("region", { name: "Inspected investigation" });
  const originalCorrection = inspected.getByRole("listitem").filter({ hasText: "Disputed citizen rejection" });
  await originalCorrection.getByRole("button", { name: "Withdraw correction", exact: true }).waitFor();
  await inspected.getByText("Comment containing private phone number").waitFor();
  await inspected.getByRole("button", { name: "Hide comment" }).click();
  modForm = page.getByRole("form", { name: "Moderation action", exact: true });
  await modForm.locator("#mod-action-reason").selectOption("personal_data");
  await modForm.locator("#mod-action-note").fill("Personal phone number exposed");
  await modForm.getByRole("checkbox").check();
  await modForm.getByRole("button", { name: "Confirm hide" }).click();
  await page.getByText(/Hide recorded for comment/).waitFor();
  await inspected.getByText("No visible comments.").waitFor();

  // Restore hidden comment from Moderation actions history
  await page.getByRole("tab", { name: "Moderation actions" }).click();
  const commentAction = page.locator("li.citizen-activity-item", {
    hasText: "Personal phone number exposed",
  });
  await commentAction.getByRole("button", { name: "Restore comment" }).click();
  modForm = page.getByRole("form", { name: "Moderation action", exact: true });
  await modForm.locator("#mod-action-note").fill("Restored after redaction check");
  await modForm.getByRole("checkbox").check();
  await modForm.getByRole("button", { name: "Confirm restore" }).click();
  await page.getByText(/Restore recorded for comment/).waitFor();
  assert.equal(apiStub.state.commentHidden, false);

  // 4. Complete active-correction dispute resolution journey
  await page.getByRole("tab", { name: "Moderation queue" }).click();
  const disputeCard = page.locator("li.citizen-card", {
    hasText: "Primary source supports this relationship",
  });
  await disputeCard.waitFor();
  await disputeCard.getByRole("button", { name: "Resolve request" }).click();
  const resolveForm = disputeCard.getByRole("form", { name: "Resolve moderation request" });
  await resolveForm.locator("select").selectOption("overturned");
  await resolveForm.locator("textarea").fill("Attempting overturn before withdrawal");
  await resolveForm.getByRole("checkbox").check();
  await resolveForm.getByRole("button", { name: "Confirm resolution" }).click();

  // 409 Correction is still active automatically opens the active correction withdrawal panel
  await page.getByText("Withdraw the active correction first before resolving this dispute as overturned.").waitFor();
  const disputeWorkflow = disputeCard.locator("[aria-label='Correction dispute workflow']");
  await disputeWorkflow.getByText("rel_water_01").waitFor();
  await disputeWorkflow.locator("textarea").fill("Withdrawing after moderator review");
  await disputeWorkflow.getByRole("checkbox").check();
  await disputeWorkflow.getByRole("button", { name: "Withdraw active correction" }).click();
  await page.getByText(/Withdrew active correction/).waitFor();
  await disputeWorkflow.getByText(/already withdrawn/).waitFor();

  await disputeWorkflow.getByRole("button", { name: "Resolve as overturned" }).click();
  await resolveForm.locator("textarea").fill("Overturned after withdrawing active correction");
  await resolveForm.getByRole("checkbox").check();
  await resolveForm.getByRole("button", { name: "Confirm resolution" }).click();
  await page.getByText(/resolved as overturned/i).waitFor();
  assert.equal(apiStub.state.disputeResolved, "overturned");

  await page.getByRole("tab", { name: "Investigations" }).click();
  await page.getByRole("button", { name: "Inspect content" }).click();
  const withdrawal = inspected.getByRole("listitem").filter({ hasText: "Withdrawing after moderator review" });
  await originalCorrection.getByText("Inactive", { exact: true }).waitFor();
  await withdrawal.waitFor();
  for (const [row, message] of [
    [originalCorrection, "Inactive correction must have no withdrawal control"],
    [withdrawal, "Withdrawal record must have no withdrawal control"],
  ]) {
    assert.equal(await row.getByRole("button", { name: "Withdraw correction", exact: true }).count(), 0, message);
  }

  // 5. Recent-sign-in handling on write (403 -> reauthenticate -> automatic retry once)
  await page.getByRole("tab", { name: "Platform pauses" }).click();
  const commentsRow = page.locator(".citizen-toggle-item", { hasText: "comments" });
  await commentsRow.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: "Confirm pause" }).click();

  const reauthPanel = page.getByRole("alert", { name: "Recent sign-in required" });
  await reauthPanel.waitFor();
  await reauthPanel.getByText(/Pending action: Pause comments/).waitFor();
  const beforeReauth = authStub.getReauthCount();
  await reauthPanel.locator("#admin-reauth-password").fill("Civiscope#2026Admin");
  await reauthPanel.getByRole("button", { name: "Reauthenticate and retry" }).click();
  await page.getByText('Control "comments" set to paused.').waitFor();
  assert.equal(authStub.getReauthCount(), beforeReauth + 1);
  assert.equal(apiStub.state.controls.comments, false);

  // 5b. Reauth retries at most once: a second 403 Recent sign-in required on the retry stops without looping
  apiStub.state.failRetryWithReauthCount = 2;
  await commentsRow.getByRole("button", { name: "Resume" }).click();
  await page.getByRole("button", { name: "Confirm resume" }).click();
  await reauthPanel.waitFor();
  await reauthPanel.locator("#admin-reauth-password").fill("Civiscope#2026Admin");
  await reauthPanel.getByRole("button", { name: "Reauthenticate and retry" }).click();
  const retryDeadline = Date.now() + 10_000;
  while (apiStub.state.failRetryWithReauthCount > 0 && Date.now() < retryDeadline) {
    await delay(50);
  }
  assert.equal(apiStub.state.failRetryWithReauthCount, 0);
  await page.getByText("Please confirm your sign-in again to complete this action.").waitFor();
  await delay(150);
  assert.equal(await page.getByRole("alert", { name: "Recent sign-in required" }).count(), 0);

  assert.deepEqual(pageErrors, [], `Unexpected browser page errors: ${pageErrors.join("; ")}`);
  console.log("PASS: Admin P0 controls browser regression suite");
} finally {
  if (browser) await browser.close();
  if (webProc) webProc.kill("SIGTERM");
  authStub.server.close();
  apiStub.server.close();
}
