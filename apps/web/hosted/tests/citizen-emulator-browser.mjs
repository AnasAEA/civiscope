import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

const PROJECT_ID = "demo-civiscope";
const AUTH_PORT = 19099;
const API_PORT = 18787;
const WEB_PORT = 13100;
const AUTH_URL = `http://127.0.0.1:${AUTH_PORT}`;
const API_URL = `http://127.0.0.1:${API_PORT}`;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;

const UUID_PRINCIPAL = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";

const tempDir = mkdtempSync(join(tmpdir(), "civiscope-fb-emu-"));
writeFileSync(
  join(tempDir, "firebase.json"),
  JSON.stringify({ emulators: { auth: { host: "127.0.0.1", port: AUTH_PORT } } }),
);

const apiState = {
  registered: new Map(),
  revokedCount: 0,
  closed: new Set(),
};

function decodeJwtPayload(authHeader) {
  const token = authHeader?.match(/^Bearer (.+)$/i)?.[1];
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  return JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8"));
}

function startMockCitizenApi() {
  return new Promise((resolve) => {
    const server = createServer((req, res) => {
      const chunks = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        const url = new URL(req.url ?? "/", API_URL);
        const bodyRaw = Buffer.concat(chunks).toString("utf8");
        const body = bodyRaw ? JSON.parse(bodyRaw) : null;
        const claims = decodeJwtPayload(req.headers.authorization);
        if (!claims?.sub) {
          res.writeHead(401, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Valid sign-in required" }));
          return;
        }
        const sub = claims.sub;
        if (apiState.closed.has(sub)) {
          res.writeHead(403, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Account closed" }));
          return;
        }
        if (!claims.email_verified) {
          res.writeHead(403, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ detail: "Email verification required" }));
          return;
        }

        if (req.method === "POST" && url.pathname === "/me/registration") {
          const existing = apiState.registered.get(sub);
          if (existing) {
            res.writeHead(200, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ principal_id: existing.principal_id, handle: existing.handle }));
            return;
          }
          const rec = {
            principal_id: UUID_PRINCIPAL,
            handle: "citizen-emu00001",
            locale: body?.locale === "fr" ? "fr" : "en",
          };
          apiState.registered.set(sub, rec);
          res.writeHead(201, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ principal_id: rec.principal_id, handle: rec.handle }));
          return;
        }

        if (req.method === "GET" && url.pathname === "/me") {
          const rec = apiState.registered.get(sub);
          if (!rec) {
            res.writeHead(403, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Registration required" }));
            return;
          }
          res.writeHead(200, { "Content-Type": "application/json" });
          res.end(JSON.stringify({
            principal_id: rec.principal_id,
            handle: rec.handle,
            locale: rec.locale,
            account_type: "citizen",
            admin_permissions: [],
            status: "active",
            restriction: null,
            trust: "new",
            access_mode: "read_write",
            stage: "rehearsal",
            controls: { registration: true, investigations: true, contributions: true, corrections: true, comments: true },
            limits: {
              investigations: { used: 0, limit: 1, resets_at: null },
              contributions: { used: 0, limit: 3, resets_at: null },
              corrections: { used: 0, limit: 2, resets_at: null },
              comments: { used: 0, limit: 10, resets_at: null },
              moderation_requests: { used: 0, limit: 5, resets_at: null },
            },
            collections: [{ collection_id: "citizen-synthetic", work: "synthetic" }],
          }));
          return;
        }

        if (req.method === "POST" && url.pathname === "/me/sessions/revoke") {
          apiState.revokedCount += 1;
          res.writeHead(204);
          res.end();
          return;
        }

        if (req.method === "POST" && url.pathname === "/me/close") {
          assert.equal(body?.confirm, "close");
          apiState.closed.add(sub);
          res.writeHead(204);
          res.end();
          return;
        }

        if (req.method === "GET" && ["/investigations", "/me/follows", "/me/activity"].includes(url.pathname)) {
          res.writeHead(200, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ items: [], next_before: null }));
          return;
        }

        res.writeHead(404, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ detail: "Resource not found" }));
      });
    });
    server.listen(API_PORT, "127.0.0.1", () => resolve(server));
  });
}

async function waitForUrl(url, timeoutMs = 45_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      // retry
    }
    await delay(300);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function getOobCode(email, requestType) {
  for (let i = 0; i < 30; i++) {
    const res = await fetch(`${AUTH_URL}/emulator/v1/projects/${PROJECT_ID}/oobCodes`);
    const data = await res.json();
    const match = (data.oobCodes ?? []).filter(
      (item) => item.email?.toLowerCase() === email.toLowerCase() && item.requestType === requestType,
    ).at(-1);
    if (match?.oobCode) return match.oobCode;
    await delay(200);
  }
  throw new Error(`No ${requestType} oobCode found in Firebase Auth Emulator for ${email}`);
}

let emulatorProc;
let webProc;
let apiServer;
let browser;

try {
  apiServer = await startMockCitizenApi();

  emulatorProc = spawn(
    "npx",
    ["--yes", "firebase-tools@15.37.0", "emulators:start", "--only", "auth", "--project", PROJECT_ID],
    { cwd: tempDir, stdio: "pipe" },
  );
  await waitForUrl(`${AUTH_URL}/emulator/v1/projects/${PROJECT_ID}/oobCodes`, 60_000);
  console.log("Official Firebase Auth Emulator ready on", AUTH_URL);

  webProc = spawn(
    "corepack",
    ["pnpm", "exec", "next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(WEB_PORT)],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        HOSTED_CITIZEN_ENABLED: "true",
        HOSTED_FIREBASE_AUTH_EMULATOR_URL: AUTH_URL,
        HOSTED_CITIZEN_DEV_API_ORIGIN: API_URL,
        HOSTED_WEB_ORIGIN: WEB_URL,
        HOSTED_FIREBASE_PROJECT_ID: PROJECT_ID,
      },
      stdio: "pipe",
    },
  );
  await waitForUrl(`${WEB_URL}/healthz`, 30_000);
  console.log("Next hosted app ready on", WEB_URL);

  browser = await chromium.launch();
  const context = await browser.newContext();
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));

  // Construct synthetic RFC 2606 .invalid test addresses at runtime so no literal addresses are tracked.
  const testAddress = (local) => [local, "example.invalid"].join("@");
  const email = testAddress("emulator-citizen");
  const pass1 = "Civiscope#2026A";
  const pass2 = "Civiscope#2026B";

  // 1. Register with email/password (default session persistence: remember-me unchecked)
  await page.goto(`${WEB_URL}/register`);
  await page.selectOption("#reg-locale", "fr");
  await page.getByLabel(/I accept the Civiscope citizen participation terms/).check();
  await page.fill("#reg-email", email);
  await page.fill("#reg-password", pass1);
  await page.fill("#reg-confirm", pass1);
  await page.getByRole("button", { name: "Create citizen account" }).click();
  await page.getByRole("heading", { name: "Verify your email address" }).waitFor();

  // 2. Fetch real verification oobCode from official Auth Emulator and open /account/action
  const verifyCode = await getOobCode(email, "VERIFY_EMAIL");
  const actionRes = await page.goto(`${WEB_URL}/account/action?mode=verifyEmail&oobCode=${encodeURIComponent(verifyCode)}`);
  assert.equal(actionRes?.headers()["referrer-policy"], "no-referrer");
  await page.getByRole("heading", { name: "Email address verified" }).waitFor();
  assert.equal(new URL(page.url()).search, "", "oobCode must be stripped from URL via history.replaceState");

  // 3. Open dashboard -> completes registration with refreshed token (email_verified=true)
  await page.getByRole("link", { name: "Open citizen dashboard" }).click();
  await page.waitForURL("**/dashboard");
  await page.getByRole("heading", { name: "Complete your Civiscope citizen registration" }).waitFor();
  await page.selectOption("#dash-reg-locale", "fr");
  await page.getByLabel(/I accept the Civiscope citizen participation terms/).check();
  await page.getByRole("button", { name: "Complete registration" }).click();
  await page.getByRole("heading", { name: "@citizen-emu00001" }).waitFor();
  await page.getByText("Locale: fr").waitFor();

  // 4. Verify session persistence (browserSessionPersistence by default: stored in sessionStorage, not localStorage)
  const storageDefault = await page.evaluate(() => ({
    sessionKeys: Object.keys(sessionStorage).filter((k) => k.includes("firebase:authUser")),
    localKeys: Object.keys(localStorage).filter((k) => k.includes("firebase:authUser")),
  }));
  assert(storageDefault.sessionKeys.length > 0, "Default sign-in should use browserSessionPersistence");
  assert.equal(storageDefault.localKeys.length, 0, "Default sign-in must not persist to localStorage");

  // Reloading same tab keeps session
  await page.reload();
  await page.getByRole("heading", { name: "@citizen-emu00001" }).waitFor();

  // 5. Sign out and sign in with "Keep me signed in on this device" (browserLocalPersistence)
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", email);
  await page.fill("#login-password", pass1);
  await page.getByLabel(/Keep me signed in on this device/).check();
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");
  await page.getByRole("heading", { name: "@citizen-emu00001" }).waitFor();

  // Open a brand new tab in the same context -> local persistence survives across tabs
  const secondTab = await context.newPage();
  await secondTab.goto(`${WEB_URL}/dashboard`);
  await secondTab.getByRole("heading", { name: "@citizen-emu00001" }).waitFor();
  await secondTab.close();

  // 6. Session revocation (POST /me/sessions/revoke)
  await page.getByRole("tab", { name: "Account & sessions" }).click();
  await page.getByRole("button", { name: "Sign out everywhere" }).click();
  await page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
  assert.equal(apiState.revokedCount, 1);

  // 7. Password recovery (neutral message for nonexistent + real email, then /account/action resetPassword)
  await page.goto(`${WEB_URL}/recover`);
  await page.fill("#recover-email", testAddress("nobody"));
  await page.getByRole("button", { name: "Send password reset link" }).click();
  await page.getByText("If an account exists for this address, we sent a link").waitFor();

  await page.goto(`${WEB_URL}/recover`);
  await page.fill("#recover-email", email);
  await page.getByRole("button", { name: "Send password reset link" }).click();
  await page.getByText("If an account exists for this address, we sent a link").waitFor();

  const resetCode = await getOobCode(email, "PASSWORD_RESET");
  await page.goto(`${WEB_URL}/account/action?mode=resetPassword&oobCode=${encodeURIComponent(resetCode)}`);
  await page.getByRole("heading", { name: "Choose a new password" }).waitFor();
  assert.equal(new URL(page.url()).search, "", "reset oobCode must be stripped from URL");
  await page.fill("#action-new-password", pass2);
  await page.fill("#action-confirm-password", pass2);
  await page.getByRole("button", { name: "Save new password" }).click();
  await page.getByRole("heading", { name: "Password updated" }).waitFor();

  // 8. Sign in with new password and complete account closure (reauth -> POST /me/close -> user.delete())
  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", email);
  await page.fill("#login-password", pass2);
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");
  await page.getByRole("heading", { name: "@citizen-emu00001" }).waitFor();

  await page.getByRole("tab", { name: "Account & sessions" }).click();
  await page.fill("#close-password", pass2);
  await page.fill("#close-confirm", "close");
  await page.getByRole("button", { name: "Reauthenticate & close account" }).click();
  await page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
  await page.getByText("Your Civiscope account has been closed.").waitFor();
  assert.equal(apiState.closed.size, 1);

  // Confirm deleted Firebase user can no longer sign in
  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", email);
  await page.fill("#login-password", pass2);
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.getByRole("alert").waitFor();

  assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
  console.log("Official Firebase Auth Emulator browser validation PASSED (registration, verification link + oobCode strip, token refresh, session & local persistence, session revocation, password recovery, account closure).");
} finally {
  await browser?.close();
  webProc?.kill("SIGTERM");
  emulatorProc?.kill("SIGTERM");
  apiServer?.closeAllConnections?.();
  apiServer?.close();
  rmSync(tempDir, { recursive: true, force: true });
}
