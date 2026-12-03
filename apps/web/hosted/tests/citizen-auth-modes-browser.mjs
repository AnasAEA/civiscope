import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { connect } from "node:net";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

/**
 * Browser regression for the sign-in modes of the citizen pages, run against the reader build
 * in emulator mode with stubbed Firebase and API answers:
 *
 * 1. Google-only, registration closed (the read-only Gate C configuration): no password or
 *    email field anywhere, a first Google sign-in refused by Firebase (ADMIN_ONLY_OPERATION)
 *    shows the closed-registration message, a Google user without a Civiscope account is not
 *    offered registration, /recover points to Google Account recovery, and /account/action
 *    scrubs the code without sending it to Firebase.
 * 2. Google-only, registration open: the terms gate, Firebase sign-up still closed, the API's
 *    "Registration is closed", then a Google registration that reaches the dashboard.
 * 3. Full provider (HOSTED_PASSWORD_AUTH_ENABLED=true): the password forms are all still there,
 *    a closed Firebase sign-up maps to the same message, password reset and the reset action
 *    link still reach Firebase, and password sign-in works.
 * 4. Full provider, registration closed: /register is closed for both providers while existing
 *    password accounts can still sign in and recover.
 * 5. Google-only with the registration mirror on but web writes off (D1 with a mis-set mirror, or
 *    emergency read-only containment): registration stays closed, nothing invites account
 *    creation, account writes (sign out everywhere, closure) aren't offered, and password
 *    sessions kept from case 3 are signed out of /dashboard and /admin before any API call.
 *    That includes an account with Google and password linked that signed in with its password:
 *    the pages go by the token's sign_in_provider, not by the linked providers. The same linked
 *    account signed in with Google is accepted (positive control), and a Google session whose
 *    token can't be refreshed is refused (fail closed).
 * 6. Google-only with writes and registration on (D2): every request checks the token it sends.
 *    H's two-tab case first: a page signed in with Google gets the same account's password
 *    session copied in from another tab (same uid, so Firebase only fires onIdTokenChanged) and
 *    must not send it. Then a password token handed to the request itself, after the page
 *    loaded, on a forced refresh before closure, on the "Email verification required" retry, on
 *    registration and on the admin console's recent-sign-in retry. The admin retry also runs once
 *    with a valid Google session.
 *
 * The API stub reads the sign_in_provider of every bearer token it gets, and the Google-only
 * cases check that only Google tokens reached it.
 *
 * Case 1 also covers an unverified Google address (no inbox or resend copy) and case 2 the
 * Google reauthentication that has to happen before POST /me/close.
 *
 * The Google popup runs the real Firebase SDK flow. Only Google's gapi iframe loader is replaced
 * (see GAPI_STUB), and the test plays the auth event the Firebase helper iframe would send.
 * The SDK then calls accounts:signInWithIdp on the stub like it would on Identity Toolkit.
 *
 * These flags only choose what the pages show. Firebase and the API still enforce sign-up and
 * registration, which is why the stubs answer the refusals themselves.
 */

const PROJECT_ID = "demo-civiscope";
const WEB_PORT = 13112;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;
const TERMS_VERSION = "2026-12-01";
const PRINCIPAL_ID = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const FAKE_ACTION_CODE = "fake-action-code-must-not-leave-the-browser";

const SIGN_UP_CLOSED = /Registration is closed right now, so no new account can be created/;
const REGISTRATION_CLOSED = /Registration is closed right now, so Civiscope can't create new citizen accounts/;
const GOOGLE_RECOVERY_URL = "https://accounts.google.com/signin/recovery";
const PASSWORD_SESSION_ENDED = /Password sign-in is turned off on Civiscope, so this browser's earlier password session/;
const SESSION_CHECK_FAILED = /Civiscope couldn't confirm how this browser signed in/;
const GOOGLE_UNVERIFIED = /Google still reports this address as unverified/;

// One counter for both stubs, so the test can tell which request came first.
let sequence = 0;

// Stands in for https://apis.google.com/js/api.js. The SDK finds window.gapi already loaded,
// opens its helper "iframe" through it and registers the authEvent handler we call later.
const GAPI_STUB = () => {
  const iframe = {
    restyle: async () => {},
    ping: (callback) => {
      callback();
      return Promise.resolve();
    },
    register: (name, handler) => {
      if (name === "authEvent") window.__civiscopeTestAuthEvent = handler;
    },
    send: () => {},
  };
  window.gapi = {
    load: (_name, options) => options.callback(),
    iframes: {
      CROSS_ORIGIN_IFRAMES_FILTER: () => true,
      Iframe: function Iframe() {},
      getContext: () => ({ open: (_options, onOpen) => onOpen(iframe) }),
    },
  };
};

function testAddress(name) {
  return [name, "example.invalid"].join("@");
}

function makeUnsignedJwt(claims) {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  return `${header}.${payload}.`;
}

function decodeJwt(token) {
  try {
    return JSON.parse(Buffer.from(String(token).split(".")[1], "base64url").toString("utf8"));
  } catch {
    return null;
  }
}

function firebaseError(res, message) {
  res.writeHead(400, { "Content-Type": "application/json" });
  res.end(JSON.stringify({ error: { code: 400, message, errors: [{ message, domain: "global", reason: "invalid" }] } }));
}

function json(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

function startAuthStub() {
  const users = new Map();
  const state = {
    // What accounts:signInWithIdp answers: "admin_only" is Firebase with client sign-up off
    // and no account yet for this Google identity.
    idp: "admin_only",
    signUp: "admin_only",
    googleVerified: true,
    // Which account a Google sign-in lands on.
    googleUid: "uid-google-1",
    // Seconds Firebase says each ID token lasts. Below 30 the SDK treats it as expired at once.
    expiresIn: "3600",
    // When set, a refresh answers with an ID token of this sign-in method, same refresh token.
    // Stands for the User holding a password token without a new session showing up as one, so
    // only the request's own check can see it.
    refreshProvider: null,
    requests: [],
  };

  function addUser(uid, email, providers, verified = true) {
    users.set(uid, { uid, email, providers, verified });
  }

  // The refresh token remembers how the session signed in, like Firebase keeps
  // sign_in_provider across refreshes.
  function refreshTokenFor(uid, provider) {
    return `refresh~${provider}~${uid}`;
  }

  function tokenFor(uid, provider) {
    const user = users.get(uid);
    const now = Math.floor(Date.now() / 1000);
    return makeUnsignedJwt({
      iss: `https://securetoken.google.com/${PROJECT_ID}`,
      aud: PROJECT_ID,
      sub: uid,
      user_id: uid,
      email: user.email,
      email_verified: user.verified,
      auth_time: now,
      iat: now,
      exp: now + 3600,
      firebase: { sign_in_provider: provider, identities: {} },
    });
  }

  function signInResponse(uid, provider, extra = {}) {
    const user = users.get(uid);
    return {
      localId: uid,
      email: user.email,
      idToken: tokenFor(uid, provider),
      refreshToken: refreshTokenFor(uid, provider),
      expiresIn: state.expiresIn,
      ...extra,
    };
  }

  addUser("uid-password-1", testAddress("citizen-password"), ["password"]);
  // One account with both methods linked, so providerData always lists google.com.
  addUser("uid-linked-1", testAddress("citizen-linked"), ["google.com", "password"]);

  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const raw = Buffer.concat(chunks).toString("utf8");
      res.setHeader("Access-Control-Allow-Origin", "*");
      res.setHeader("Access-Control-Allow-Headers", "*");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }
      state.requests.push({ path: url.pathname, query: url.search, body: raw, seq: ++sequence });

      // The popup's page. Nothing happens in it: the test plays the helper's auth event.
      if (url.pathname === "/emulator/auth/handler") {
        res.writeHead(200, { "Content-Type": "text/html" });
        res.end("<!doctype html><title>Test Google sign-in</title><p>Test Google sign-in</p>");
        return;
      }

      let body = {};
      try {
        body = raw && req.headers["content-type"]?.includes("json") ? JSON.parse(raw) : {};
      } catch {
        body = {};
      }

      if (url.pathname.endsWith("/accounts:signInWithIdp")) {
        if (state.idp === "admin_only") {
          firebaseError(res, "ADMIN_ONLY_OPERATION");
          return;
        }
        const uid = state.googleUid;
        if (!users.has(uid)) addUser(uid, testAddress("citizen-google"), ["google.com"]);
        users.get(uid).verified = state.googleVerified;
        json(
          res,
          200,
          signInResponse(uid, "google.com", {
            providerId: "google.com",
            federatedId: "https://accounts.google.com/google-subject-1",
            emailVerified: state.googleVerified,
            rawUserInfo: "{}",
            isNewUser: state.idp === "new",
          }),
        );
        return;
      }

      if (url.pathname.endsWith("/accounts:signUp")) {
        if (state.signUp === "admin_only") {
          firebaseError(res, "ADMIN_ONLY_OPERATION");
          return;
        }
        firebaseError(res, "OPERATION_NOT_ALLOWED");
        return;
      }

      if (url.pathname.endsWith("/accounts:signInWithPassword")) {
        const user = [...users.values()].find((u) => u.email === body.email && u.providers.includes("password"));
        if (!user) {
          firebaseError(res, "INVALID_LOGIN_CREDENTIALS");
          return;
        }
        json(res, 200, signInResponse(user.uid, "password", { registered: true }));
        return;
      }

      if (url.pathname.endsWith("/accounts:lookup")) {
        const uid = decodeJwt(body.idToken)?.sub;
        const user = users.get(uid);
        if (!user) {
          firebaseError(res, "USER_NOT_FOUND");
          return;
        }
        const providerUserInfo = user.providers.map((providerId) =>
          providerId === "google.com"
            ? { providerId, email: user.email, rawId: `google-${uid}`, federatedId: `https://accounts.google.com/google-${uid}` }
            : { providerId, email: user.email, rawId: user.email },
        );
        json(res, 200, { users: [{ localId: uid, email: user.email, emailVerified: user.verified, providerUserInfo }] });
        return;
      }

      // user.delete() at the end of account closure
      if (url.pathname.endsWith("/accounts:delete")) {
        json(res, 200, {});
        return;
      }

      if (url.pathname.endsWith("/accounts:sendOobCode")) {
        json(res, 200, { email: body.email });
        return;
      }

      // verifyPasswordResetCode (only the full-provider mode may get here)
      if (url.pathname.endsWith("/accounts:resetPassword")) {
        json(res, 200, { email: testAddress("citizen-password"), requestType: "PASSWORD_RESET" });
        return;
      }

      if (url.pathname.endsWith("/token")) {
        const refresh = new URLSearchParams(raw).get("refresh_token") ?? "";
        const [, provider, uid] = refresh.split("~");
        if (!users.has(uid)) {
          firebaseError(res, "INVALID_REFRESH_TOKEN");
          return;
        }
        const token = tokenFor(uid, state.refreshProvider ?? provider);
        json(res, 200, {
          access_token: token,
          id_token: token,
          refresh_token: refresh,
          expires_in: state.expiresIn,
          user_id: uid,
          project_id: PROJECT_ID,
        });
        return;
      }

      json(res, 404, { error: { message: "NOT_FOUND" } });
    });
  });

  return { server, state };
}

function meBody(handle, accountType = "citizen", adminPermissions = []) {
  return {
    principal_id: PRINCIPAL_ID,
    handle,
    locale: "fr",
    account_type: accountType,
    admin_permissions: adminPermissions,
    status: "active",
    restriction: null,
    trust: "new",
    access_mode: "read_write",
    stage: "rehearsal",
    controls: { registration: true, investigations: true, contributions: true, corrections: true, comments: true },
    limits: {
      investigations: { used: 0, limit: 10, resets_at: null },
      contributions: { used: 0, limit: 20, resets_at: null },
      corrections: { used: 0, limit: 20, resets_at: null },
      comments: { used: 0, limit: 50, resets_at: null },
      moderation_requests: { used: 0, limit: 20, resets_at: null },
    },
    collections: [{ collection_id: "citizen-fixture", work: "synthetic" }],
  };
}

function startApiStub() {
  const state = {
    registered: false,
    handle: "citizen-google01",
    // What POST /me/registration answers for a new identity.
    registration: "closed",
    accessMode: "read_write",
    accountType: "citizen",
    adminPermissions: [],
    controls: { registration: true, investigations: true, contributions: true, corrections: true, comments: true },
    // One "Email verification required" on GET /me, and one "Recent sign-in required" on an admin write.
    verificationRequiredOnce: false,
    recentSignInOnce: false,
    registrations: [],
    requests: [],
  };
  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const raw = Buffer.concat(chunks).toString("utf8");
      // How the session that sent this signed in, from its bearer token.
      const bearer = (req.headers.authorization ?? "").replace(/^Bearer /i, "");
      const provider = decodeJwt(bearer)?.firebase?.sign_in_provider ?? null;
      state.requests.push({ method: req.method, path: url.pathname, seq: ++sequence, provider });

      if (req.method === "GET" && url.pathname === "/me") {
        if (!state.registered) {
          json(res, 403, { detail: "Registration required" });
          return;
        }
        if (state.verificationRequiredOnce) {
          state.verificationRequiredOnce = false;
          json(res, 403, { detail: "Email verification required" });
          return;
        }
        json(res, 200, {
          ...meBody(state.handle, state.accountType, state.adminPermissions),
          access_mode: state.accessMode,
          controls: state.controls,
        });
        return;
      }
      if (req.method === "GET" && url.pathname === "/admin/controls") {
        json(res, 200, state.controls);
        return;
      }
      if (req.method === "PUT" && url.pathname.startsWith("/admin/controls/")) {
        if (state.recentSignInOnce) {
          state.recentSignInOnce = false;
          json(res, 403, { detail: "Recent sign-in required" });
          return;
        }
        state.controls[url.pathname.split("/").at(-1)] = JSON.parse(raw || "{}").enabled;
        res.writeHead(204);
        res.end();
        return;
      }
      if (req.method === "POST" && (url.pathname === "/me/close" || url.pathname === "/me/sessions/revoke")) {
        res.writeHead(204);
        res.end();
        return;
      }
      if (req.method === "POST" && url.pathname === "/me/registration") {
        state.registrations.push(JSON.parse(raw || "{}"));
        if (state.registration === "closed") {
          json(res, 403, { detail: "Registration is closed" });
          return;
        }
        state.registered = true;
        json(res, 201, { principal_id: PRINCIPAL_ID, handle: state.handle });
        return;
      }
      if (
        req.method === "GET" &&
        ["/investigations", "/me/follows", "/me/activity", "/me/moderation-requests", "/me/receipts"].includes(
          url.pathname,
        )
      ) {
        json(res, 200, { items: [], next_before: null });
        return;
      }
      json(res, 404, { detail: "Resource not found" });
    });
  });
  return { server, state };
}

function listen(server) {
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      resolve(`http://127.0.0.1:${address.port}`);
    });
  });
}

// Whether anything still accepts connections on the web port.
function webPortOpen() {
  return new Promise((resolve) => {
    const socket = connect({ host: "127.0.0.1", port: WEB_PORT });
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("error", () => resolve(false));
  });
}

// `next start` runs under corepack and pnpm, so the server is a grandchild of the process spawned
// here. startWeb gives the three their own process group, and this says whether any is left.
function groupRunning(pid) {
  try {
    process.kill(-pid, 0);
    return true;
  } catch (err) {
    return err.code === "EPERM";
  }
}

async function startWeb(authUrl, apiUrl, flags) {
  // A server left from the previous case would answer /healthz, and the browser, for this one.
  assert.equal(await webPortOpen(), false, `Port ${WEB_PORT} still answers before the next server starts`);
  const proc = spawn(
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
        HOSTED_CITIZEN_TERMS_VERSION: TERMS_VERSION,
        HOSTED_PASSWORD_AUTH_ENABLED: undefined,
        HOSTED_REGISTRATION_ENABLED: undefined,
        HOSTED_WORKSPACE_WRITES_ENABLED: undefined,
        ...flags,
      },
      stdio: "pipe",
      detached: true,
    },
  );
  let output = "";
  for (const stream of [proc.stdout, proc.stderr]) {
    stream.on("data", (chunk) => {
      output += chunk;
    });
  }
  const deadline = Date.now() + 30_000;
  for (;;) {
    // Exiting here means it never served, for example because the port was taken.
    if (proc.exitCode !== null || proc.signalCode !== null) {
      throw new Error(`next start exited before serving:\n${output}`);
    }
    try {
      const res = await fetch(`${WEB_URL}/healthz`);
      if (res.status < 500) return proc;
    } catch {
      // still starting
    }
    if (Date.now() > deadline) throw new Error(`Timed out waiting for ${WEB_URL}/healthz:\n${output}`);
    await delay(250);
  }
}

// Stops the whole process group and waits until it is gone and the port refuses connections.
// corepack exiting says nothing about the Next server under it.
async function stopWeb(proc) {
  if (!proc) return;
  for (const [signal, timeoutMs] of [
    ["SIGTERM", 10_000],
    ["SIGKILL", 5_000],
  ]) {
    try {
      process.kill(-proc.pid, signal);
    } catch {
      // already gone
    }
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (!groupRunning(proc.pid) && !(await webPortOpen())) return;
      await delay(100);
    }
    console.log(`The web server didn't stop after ${signal}`);
  }
  throw new Error(`The web server on port ${WEB_PORT} didn't stop`);
}

async function newPage(browser) {
  const context = await browser.newContext();
  await context.addInitScript(GAPI_STUB);
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));
  return { context, page, pageErrors };
}

async function assertNoPasswordUi(page, where) {
  assert.equal(await page.locator('input[type="password"]').count(), 0, `No password field on ${where}`);
  assert.equal(await page.locator('input[type="email"]').count(), 0, `No email field on ${where}`);
  assert.equal(await page.getByText(/forgot password/i).count(), 0, `No forgotten-password link on ${where}`);
  assert.equal(await page.getByRole("button", { name: /email/i }).count(), 0, `No email button on ${where}`);
  assert.equal(await page.getByText(/password policy|verification email/i).count(), 0, `No password copy on ${where}`);
}

// Waits for the Google popup the click opens and checks it is Firebase's Google handler for the
// expected operation. Returns a function that delivers the helper's auth event, after which the
// SDK exchanges it on accounts:signInWithIdp.
async function openGooglePopup(page, click, authUrl, authType = "signInViaPopup") {
  const popupPromise = page.waitForEvent("popup");
  await click();
  const popup = await popupPromise;
  await popup.waitForURL(/\/emulator\/auth\/handler\?/);
  const handler = new URL(popup.url());
  assert.equal(handler.origin, authUrl, "Popup must open the Firebase auth handler");
  assert.equal(handler.searchParams.get("providerId"), "google.com");
  assert.equal(handler.searchParams.get("authType"), authType);
  const eventId = handler.searchParams.get("eventId");
  assert(eventId, "Popup URL must carry the SDK's event ID");
  await page.waitForFunction(() => typeof window.__civiscopeTestAuthEvent === "function");
  return () => deliverAuthEvent(page, authUrl, authType, eventId);
}

async function signInThroughGooglePopup(page, buttonName, authUrl) {
  const deliver = await openGooglePopup(page, () => page.getByRole("button", { name: buttonName }).click(), authUrl);
  await deliver();
}

async function deliverAuthEvent(page, authUrl, authType, eventId) {
  const answer = await page.evaluate(
    ({ type, eventId: id, urlResponse }) =>
      window.__civiscopeTestAuthEvent({
        authEvent: {
          type,
          eventId: id,
          urlResponse,
          sessionId: `test-session-${id}`,
          postBody: null,
          tenantId: null,
          error: null,
        },
      }),
    { type: authType, eventId, urlResponse: `${authUrl}/emulator/auth/handler?providerId=google.com&test=1` },
  );
  assert.equal(answer?.status, "ACK", "The SDK must accept the popup's auth event");
}

// No link or button anywhere on the page (shared footer included) asks to create an account.
async function assertNoCreateInvitation(page, where) {
  assert.equal(await page.locator('a[href="/register"]').count(), 0, `No /register link on ${where}`);
  assert.equal(await page.getByText(/create (a |your )?(citizen )?account/i).count(), 0, `No create-account copy on ${where}`);
}

function apiCount(apiStub, method, path) {
  return apiStub.state.requests.filter((r) => r.method === method && r.path === path).length;
}

async function signInWithPassword(page, keepSignedIn, account = "citizen-password") {
  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", testAddress(account));
  await page.fill("#login-password", "Civiscope#2026A");
  if (keepSignedIn) await page.getByRole("checkbox", { name: /Keep me signed in/ }).check();
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");
}

function countAuth(authStub, suffix) {
  return authStub.state.requests.filter((r) => r.path.endsWith(suffix)).length;
}

// Every API request since `from` carried a Google token, whatever the pages showed.
function assertGoogleTokensOnly(apiStub, from, where) {
  const others = apiStub.state.requests.slice(from).filter((r) => r.provider !== "google.com");
  assert.deepEqual(
    others.map((r) => `${r.method} ${r.path} (${r.provider})`),
    [],
    `Only Google tokens may reach the API (${where})`,
  );
}

async function waitUntil(check, what, timeoutMs = 10_000) {
  const deadline = Date.now() + timeoutMs;
  while (!check()) {
    if (Date.now() > deadline) throw new Error(`Timed out waiting for ${what}`);
    await delay(50);
  }
}

// A Google sign-in on /login that lands on the dashboard, the account's handle in view and the
// first load's requests done.
async function signInWithGoogleToDashboard(page, authUrl, handle, keepSignedIn = false) {
  await page.goto(`${WEB_URL}/login`);
  if (keepSignedIn) await page.getByRole("checkbox", { name: /Keep me signed in/ }).check();
  await signInThroughGooglePopup(page, "Continue with Google", authUrl);
  await page.waitForURL("**/dashboard");
  await page.getByRole("heading", { name: `@${handle}` }).waitFor();
  await page.waitForLoadState("networkidle");
}

// The page dropped the session with the Google-only notice and shows its sign-in gate.
async function assertSessionRefused(page, gate, what) {
  await page
    .getByRole("status")
    .filter({ hasText: PASSWORD_SESSION_ENDED })
    .waitFor()
    .catch((err) => {
      throw new Error(`Session not refused (${what}): ${err.message}`);
    });
  await page.getByRole("heading", { name: gate }).waitFor();
}

const authStub = startAuthStub();
const apiStub = startApiStub();
let webProc;
let browser;
// Password sessions signed in under case 3 and reopened under case 5.
const retained = {};
// Tab B of case 6: a /login page loaded while password sign-in was offered (case 4).
let staleLogin;
// Where the API requests of the current Google-only case start.
let apiFrom = 0;

try {
  const authUrl = await listen(authStub.server);
  const apiUrl = await listen(apiStub.server);
  browser = await chromium.launch();

  // 1. Google-only, registration closed (matches the read-only Gate C web revision)
  apiFrom = apiStub.state.requests.length;
  webProc = await startWeb(authUrl, apiUrl, { HOSTED_WORKSPACE_WRITES_ENABLED: "false" });
  {
    const { context, page, pageErrors } = await newPage(browser);

    await page.goto(`${WEB_URL}/login`);
    await page.getByRole("button", { name: "Continue with Google" }).waitFor();
    await assertNoPasswordUi(page, "/login (Google-only)");
    await assertNoCreateInvitation(page, "/login (Google-only, closed)");
    await page.getByRole("link", { name: "Can't sign in to your Google Account?" }).waitFor();

    // First Google sign-in while Firebase client sign-up is off
    authStub.state.idp = "admin_only";
    const idpBefore = countAuth(authStub, "/accounts:signInWithIdp");
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.getByRole("alert").filter({ hasText: SIGN_UP_CLOSED }).waitFor();
    assert.equal(countAuth(authStub, "/accounts:signInWithIdp"), idpBefore + 1);
    assert.equal(new URL(page.url()).pathname, "/login");
    assert.doesNotMatch(await page.locator(".form-alert").innerText(), /auth\/|administrators only/i);

    // Existing Firebase Google user with no Civiscope account: not offered registration
    authStub.state.idp = "existing";
    apiStub.state.registered = false;
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "No Civiscope account for this sign-in" }).waitFor();
    await page.getByRole("status").filter({ hasText: REGISTRATION_CLOSED }).first().waitFor();
    assert.equal(await page.getByRole("button", { name: "Complete registration" }).count(), 0);
    assert.equal(await page.locator('input[type="checkbox"]').count(), 0, "No terms form while registration is closed");
    await page.locator("main").getByRole("button", { name: "Sign out", exact: true }).click();
    await page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
    await page.getByText("New citizen registrations are closed right now.").waitFor();
    await page.getByText(/Sign in with Google to access citizen participation/).waitFor();
    await assertNoCreateInvitation(page, "/dashboard gate (closed)");

    // Google reports the address unverified: no inbox or resend copy, Civiscope sends no mail
    authStub.state.googleVerified = false;
    await page.goto(`${WEB_URL}/login`);
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "Verify your email address to continue" }).waitFor();
    assert.equal(await page.getByRole("button", { name: /Resend verification/ }).count(), 0);
    await page.getByRole("button", { name: "Check again" }).click();
    await page.getByRole("status").filter({ hasText: GOOGLE_UNVERIFIED }).waitFor();
    assert.doesNotMatch(await page.locator("main").innerText(), /inbox|verification link/i);
    authStub.state.googleVerified = true;
    await page.locator("main").getByRole("button", { name: "Sign out", exact: true }).click();
    await page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();

    await page.goto(`${WEB_URL}/register`);
    await page.getByRole("heading", { level: 1, name: "Registration is closed" }).waitFor();
    await page.getByRole("heading", { name: "No new accounts right now" }).waitFor();
    await page.getByText(REGISTRATION_CLOSED).waitFor();
    assert.equal(await page.getByRole("button", { name: /Continue with Google/ }).count(), 0);
    await assertNoPasswordUi(page, "/register (closed)");
    await page.getByRole("main").getByRole("link", { name: "Sign in", exact: true }).first().waitFor();

    await page.goto(`${WEB_URL}/recover`);
    await page.getByRole("heading", { name: "Recover your Google Account" }).waitFor();
    const recovery = page.getByRole("link", { name: "Open Google Account recovery" });
    assert.equal(await recovery.getAttribute("href"), GOOGLE_RECOVERY_URL);
    assert.deepEqual((await recovery.getAttribute("rel"))?.split(/\s+/).sort(), ["noopener", "noreferrer"]);
    assert.equal(await page.locator("main input, main form").count(), 0, "No recovery form in Google-only mode");
    assert.equal(await page.getByRole("tab").count(), 0, "No reset or resend tabs in Google-only mode");
    await assertNoPasswordUi(page, "/recover (Google-only)");

    // Account action links: scrubbed at once and never sent to Firebase
    const authBefore = authStub.state.requests.length;
    for (const mode of ["resetPassword", "verifyEmail"]) {
      await page.goto(`${WEB_URL}/account/action?mode=${mode}&oobCode=${FAKE_ACTION_CODE}&apiKey=test&lang=en`);
      await page.getByRole("heading", { name: "Email links are not in use" }).waitFor();
      assert.equal(new URL(page.url()).search, "", `Query must be scrubbed for ${mode}`);
      assert.equal(new URL(page.url()).pathname, "/account/action");
      // Visible text only: Next's flight data for the first render still carries the request URL.
      assert(!(await page.locator("body").innerText()).includes(FAKE_ACTION_CODE), "Action code must not be shown");
      await assertNoPasswordUi(page, `/account/action ${mode} (Google-only)`);
    }
    await page.goto(`${WEB_URL}/account/action`);
    await page.getByRole("heading", { name: "Email links are not in use" }).waitFor();
    const actionRequests = authStub.state.requests.slice(authBefore);
    assert.equal(
      actionRequests.filter((r) => /accounts:(resetPassword|update|sendOobCode)/.test(r.path)).length,
      0,
      "Google-only mode must not process account action codes",
    );
    assert(
      actionRequests.every((r) => !r.body.includes(FAKE_ACTION_CODE) && !r.query.includes(FAKE_ACTION_CODE)),
      "The action code must never reach Firebase",
    );

    assert.equal(countAuth(authStub, "/accounts:signUp"), 0);
    assert.equal(countAuth(authStub, "/accounts:signInWithPassword"), 0);
    assert.equal(apiStub.state.registrations.length, 0, "No registration attempt while registration is closed");
    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    await context.close();
    assertGoogleTokensOnly(apiStub, apiFrom, "case 1");
    console.log("PASS: Google-only with closed registration");
  }
  await stopWeb(webProc);

  // 2. Google-only, registration open (Gate D web configuration)
  apiFrom = apiStub.state.requests.length;
  webProc = await startWeb(authUrl, apiUrl, {
    HOSTED_WORKSPACE_WRITES_ENABLED: "true",
    HOSTED_REGISTRATION_ENABLED: "true",
  });
  {
    const { context, page, pageErrors } = await newPage(browser);
    apiStub.state.registered = false;
    apiStub.state.registrations = [];

    await page.goto(`${WEB_URL}/register`);
    await page.getByRole("heading", { level: 1, name: "Create your citizen account" }).waitFor();
    await page.getByRole("button", { name: "Continue with Google", exact: true }).waitFor();
    await page.getByText("Accounts are created with Google sign-in.", { exact: false }).waitFor();
    await assertNoPasswordUi(page, "/register (Google-only)");

    // Terms first: no popup and no Firebase call without them
    const idpBefore = countAuth(authStub, "/accounts:signInWithIdp");
    await page.getByRole("button", { name: "Continue with Google", exact: true }).click();
    await page.getByRole("alert").filter({ hasText: "Confirm the citizen terms before creating an account." }).waitFor();
    assert.equal(countAuth(authStub, "/accounts:signInWithIdp"), idpBefore);
    assert.equal(context.pages().length, 1, "No popup before the terms are accepted");

    await page.locator("#reg-locale").selectOption("fr");
    await page.getByRole("checkbox", { name: /I accept the Civiscope citizen participation terms/ }).check();

    // Civiscope open, Firebase client sign-up still off
    authStub.state.idp = "admin_only";
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.getByRole("alert").filter({ hasText: SIGN_UP_CLOSED }).waitFor();
    assert.equal(apiStub.state.registrations.length, 0);

    // Firebase open, the API's switch or pause closed
    authStub.state.idp = "new";
    apiStub.state.registration = "closed";
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.getByRole("alert").filter({ hasText: REGISTRATION_CLOSED }).waitFor();
    assert.equal(apiStub.state.registrations.length, 1);
    assert.equal(new URL(page.url()).pathname, "/register");

    // Both open
    apiStub.state.registration = "open";
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "@citizen-google01" }).waitFor();
    assert.deepEqual(apiStub.state.registrations.at(-1), { terms_version: TERMS_VERSION, locale: "fr" });

    await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
    await page.getByRole("heading", { name: "Sessions & account closure" }).waitFor();
    assert.equal(await page.getByRole("link", { name: "Reset password" }).count(), 0);
    assert.equal(await page.locator('input[type="password"]').count(), 0);
    await page.locator(".citizen-kv").getByText("google.com", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Sign out everywhere" }).waitFor();

    // The API in read-only mode hides the account writes even with web writes on
    apiStub.state.accessMode = "read_only";
    await page.reload();
    await page.getByRole("heading", { name: "@citizen-google01" }).waitFor();
    await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
    await page.getByText(/Civiscope is read-only right now/).waitFor();
    assert.equal(await page.getByRole("button", { name: "Sign out everywhere" }).count(), 0);
    assert.equal(await page.locator("#close-confirm").count(), 0);
    apiStub.state.accessMode = "read_write";

    const fresh = await newPage(browser);
    await fresh.page.goto(`${WEB_URL}/login`);
    await fresh.page.getByRole("button", { name: "Continue with Google" }).waitFor();
    await assertNoPasswordUi(fresh.page, "/login (Google-only, open)");
    await fresh.page.getByRole("main").getByRole("link", { name: "Create a citizen account" }).waitFor();
    await fresh.page.locator('footer.site-footer a[href="/register"]').waitFor();
    await fresh.page.goto(`${WEB_URL}/dashboard`);
    await fresh.page.getByRole("link", { name: "Create citizen account" }).waitFor();

    // Closure: the Google reauthentication has to finish before POST /me/close is sent
    await page.reload();
    await page.getByRole("heading", { name: "@citizen-google01" }).waitFor();
    await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
    await page.fill("#close-confirm", "close");
    const closeBefore = apiCount(apiStub, "POST", "/me/close");
    const seqBefore = sequence;
    const deliverReauth = await openGooglePopup(
      page,
      () => page.getByRole("button", { name: "Reauthenticate & close account" }).click(),
      authUrl,
      "reauthViaPopup",
    );
    await delay(300);
    assert.equal(apiCount(apiStub, "POST", "/me/close"), closeBefore, "No close request before the reauthentication");
    await deliverReauth();
    await page.getByText("Your Civiscope account has been closed.").waitFor();
    const reauthSeq = authStub.state.requests.find((r) => r.seq > seqBefore && r.path.endsWith("/accounts:signInWithIdp"))?.seq;
    const closeSeq = apiStub.state.requests.find((r) => r.seq > seqBefore && r.method === "POST" && r.path === "/me/close")?.seq;
    const deleteSeq = authStub.state.requests.find((r) => r.seq > seqBefore && r.path.endsWith("/accounts:delete"))?.seq;
    assert(reauthSeq && closeSeq && deleteSeq, "Closure needs the reauthentication, the close call and the Firebase delete");
    assert(reauthSeq < closeSeq && closeSeq < deleteSeq, "Order must be reauthenticate, POST /me/close, then delete");

    assert.equal(countAuth(authStub, "/accounts:signUp"), 0);
    assert.equal(countAuth(authStub, "/accounts:signInWithPassword"), 0);
    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    assert.deepEqual(fresh.pageErrors, [], `Unexpected page errors: ${fresh.pageErrors.join("; ")}`);
    await fresh.context.close();
    await context.close();
    assertGoogleTokensOnly(apiStub, apiFrom, "case 2");
    console.log("PASS: Google-only with open registration");
  }
  await stopWeb(webProc);

  // 3. Full provider, registration open
  webProc = await startWeb(authUrl, apiUrl, {
    HOSTED_PASSWORD_AUTH_ENABLED: "true",
    HOSTED_WORKSPACE_WRITES_ENABLED: "true",
    HOSTED_REGISTRATION_ENABLED: "true",
  });
  {
    const { context, page, pageErrors } = await newPage(browser);

    await page.goto(`${WEB_URL}/login`);
    await page.getByRole("button", { name: "Continue with Google" }).waitFor();
    await page.locator("#login-email").waitFor();
    await page.locator("#login-password").waitFor();
    await page.getByRole("link", { name: "Forgot password?" }).waitFor();
    await page.getByRole("button", { name: "Sign in with email" }).waitFor();

    await page.goto(`${WEB_URL}/register`);
    await page.getByRole("button", { name: "Continue with Google (recommended)" }).waitFor();
    await page.fill("#reg-email", testAddress("new-password-citizen"));
    await page.fill("#reg-password", "Civiscope#2026Reg");
    await page.fill("#reg-confirm", "Civiscope#2026Reg");
    await page.getByRole("checkbox", { name: /I accept the Civiscope citizen participation terms/ }).check();
    const signUpBefore = countAuth(authStub, "/accounts:signUp");
    authStub.state.signUp = "admin_only";
    await page.getByRole("button", { name: "Create citizen account" }).click();
    await page.getByRole("alert").filter({ hasText: SIGN_UP_CLOSED }).waitFor();
    assert.equal(countAuth(authStub, "/accounts:signUp"), signUpBefore + 1);

    await page.goto(`${WEB_URL}/recover`);
    await page.getByRole("tab", { name: "Reset password" }).waitFor();
    await page.getByRole("tab", { name: "Resend verification" }).waitFor();
    const oobBefore = countAuth(authStub, "/accounts:sendOobCode");
    await page.fill("#recover-email", testAddress("citizen-password"));
    await page.getByRole("button", { name: "Send password reset link" }).click();
    await page.getByText("If an account exists for this address, we sent a link").waitFor();
    assert.equal(countAuth(authStub, "/accounts:sendOobCode"), oobBefore + 1);

    const resetBefore = authStub.state.requests.length;
    await page.goto(`${WEB_URL}/account/action?mode=resetPassword&oobCode=${FAKE_ACTION_CODE}`);
    await page.getByRole("heading", { name: "Choose a new password" }).waitFor();
    assert.equal(new URL(page.url()).search, "", "Query must be scrubbed in full-provider mode too");
    const resetCalls = authStub.state.requests
      .slice(resetBefore)
      .filter((r) => r.path.endsWith("/accounts:resetPassword"));
    assert.equal(resetCalls.length, 1);
    assert.equal(JSON.parse(resetCalls[0].body).oobCode, FAKE_ACTION_CODE);

    apiStub.state.registered = true;
    apiStub.state.handle = "citizen-pass0001";
    await signInWithPassword(page, false);
    await page.getByRole("heading", { name: "@citizen-pass0001" }).waitFor();
    await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
    await page.getByRole("link", { name: "Reset password" }).waitFor();
    await page.locator("#close-password").waitFor();

    // The account with Google and password linked, signed in with its password in two more
    // browsers (one keeps the session on the device), for the dashboard and the admin console
    const linkedDashboard = await newPage(browser);
    await signInWithPassword(linkedDashboard.page, false, "citizen-linked");
    await linkedDashboard.page.getByRole("heading", { name: "@citizen-pass0001" }).waitFor();
    const linkedAdmin = await newPage(browser);
    await signInWithPassword(linkedAdmin.page, true, "citizen-linked");
    await linkedAdmin.page.getByRole("heading", { name: "@citizen-pass0001" }).waitFor();

    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    retained.sessions = [
      { ...{ context, page, pageErrors }, name: "password-only on /dashboard", route: "/dashboard", gate: "Sign in to open your citizen dashboard" },
      { ...linkedDashboard, name: "linked via password on /dashboard", route: "/dashboard", gate: "Sign in to open your citizen dashboard" },
      { ...linkedAdmin, name: "linked via password on /admin", route: "/admin", gate: "Administrator sign-in required" },
    ];
    console.log("PASS: full provider with open registration");
  }
  await stopWeb(webProc);

  // 4. Full provider, registration closed
  webProc = await startWeb(authUrl, apiUrl, {
    HOSTED_PASSWORD_AUTH_ENABLED: "true",
    HOSTED_WORKSPACE_WRITES_ENABLED: "true",
  });
  {
    const { context, page, pageErrors } = await newPage(browser);
    await page.goto(`${WEB_URL}/register`);
    await page.getByRole("heading", { level: 1, name: "Registration is closed" }).waitFor();
    assert.equal(await page.getByRole("button", { name: /Continue with Google/ }).count(), 0);
    assert.equal(await page.locator('input[type="password"], input[type="email"]').count(), 0);

    await page.goto(`${WEB_URL}/login`);
    await page.locator("#login-password").waitFor();
    await page.getByRole("button", { name: "Continue with Google" }).waitFor();

    await page.goto(`${WEB_URL}/recover`);
    await page.locator("#recover-email").waitFor();

    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    await context.close();
    // Left open for case 6 (tab B of the two-tab check), with the password form on it.
    staleLogin = await newPage(browser);
    await staleLogin.page.goto(`${WEB_URL}/login`);
    await staleLogin.page.locator("#login-password").waitFor();
    console.log("PASS: full provider with closed registration");
  }
  await stopWeb(webProc);

  // 5. Google-only, the registration mirror on but web writes off
  apiFrom = apiStub.state.requests.length;
  webProc = await startWeb(authUrl, apiUrl, {
    HOSTED_WORKSPACE_WRITES_ENABLED: "false",
    HOSTED_REGISTRATION_ENABLED: "true",
  });
  {
    // Password sessions kept from case 3, the linked Google + password account included, are
    // signed out before the pages call the API
    const apiBefore = apiStub.state.requests.length;
    for (const kept of retained.sessions) {
      await kept.page.goto(`${WEB_URL}${kept.route}`);
      await kept.page
        .getByRole("status")
        .filter({ hasText: PASSWORD_SESSION_ENDED })
        .waitFor()
        .catch((err) => {
          throw new Error(`Retained session not refused (${kept.name}): ${err.message}`);
        });
      await kept.page.getByRole("heading", { name: kept.gate }).waitFor();
    }
    assert.equal(apiStub.state.requests.length, apiBefore, "A retained password session must not reach the API");
    for (const kept of retained.sessions) {
      await kept.page.reload();
      await kept.page.getByRole("heading", { name: kept.gate }).waitFor();
      assert.equal(await kept.page.getByText(PASSWORD_SESSION_ENDED).count(), 0, "The session must be gone after a reload");
      assert.equal(await kept.page.locator('input[type="password"]').count(), 0);
    }
    assert.equal(apiStub.state.requests.length, apiBefore);
    for (const kept of retained.sessions) {
      assert.deepEqual(kept.pageErrors, [], `Unexpected page errors: ${kept.pageErrors.join("; ")}`);
      await kept.context.close();
    }

    // Positive control: the same linked account signed in with Google is used normally
    authStub.state.idp = "existing";
    authStub.state.googleUid = "uid-linked-1";
    apiStub.state.registered = true;
    apiStub.state.handle = "citizen-linked01";
    {
      const linked = await newPage(browser);
      const meBefore = apiCount(apiStub, "GET", "/me");
      await linked.page.goto(`${WEB_URL}/login`);
      await signInThroughGooglePopup(linked.page, "Continue with Google", authUrl);
      await linked.page.waitForURL("**/dashboard");
      await linked.page
        .getByRole("heading", { name: "@citizen-linked01" })
        .waitFor()
        .catch((err) => {
          throw new Error(`Linked account signed in with Google was not accepted: ${err.message}`);
        });
      await linked.page.goto(`${WEB_URL}/admin`);
      await linked.page.getByRole("heading", { name: "Administrator access required" }).waitFor();
      assert(apiCount(apiStub, "GET", "/me") >= meBefore + 2, "Dashboard and admin console both used the Google session");
      assert.equal(await linked.page.getByText(PASSWORD_SESSION_ENDED).count(), 0);
      assert.deepEqual(linked.pageErrors, [], `Unexpected page errors: ${linked.pageErrors.join("; ")}`);
      await linked.context.close();
    }
    authStub.state.googleUid = "uid-google-1";

    // Fail closed: a Google session whose token can't be read again is not used. Short-lived
    // tokens make the SDK refresh on every read, and the refresh is then cut off.
    apiStub.state.handle = "citizen-google01";
    {
      const unreadable = await newPage(browser);
      authStub.state.expiresIn = "20";
      await unreadable.page.goto(`${WEB_URL}/login`);
      await signInThroughGooglePopup(unreadable.page, "Continue with Google", authUrl);
      await unreadable.page.waitForURL("**/dashboard");
      await unreadable.page.getByRole("heading", { name: "@citizen-google01" }).waitFor();
      // Let the first load's list requests finish so the count below only sees the reload.
      await unreadable.page.waitForLoadState("networkidle");
      await unreadable.context.route("**/securetoken.googleapis.com/**", (route) => route.abort());
      const beforeReload = apiStub.state.requests.length;
      await unreadable.page.reload();
      await unreadable.page.getByRole("status").filter({ hasText: SESSION_CHECK_FAILED }).waitFor();
      await unreadable.page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
      assert.equal(apiStub.state.requests.length, beforeReload, "An unverified session must not reach the API");
      authStub.state.expiresIn = "3600";
      await unreadable.context.close();
    }

    const { context, page, pageErrors } = await newPage(browser);
    await page.goto(`${WEB_URL}/register`);
    await page.getByRole("heading", { level: 1, name: "Registration is closed" }).waitFor();
    await page.getByRole("heading", { name: "No new accounts right now" }).waitFor();
    assert.equal(await page.getByRole("button", { name: /Continue with Google/ }).count(), 0);
    await assertNoPasswordUi(page, "/register (mirror on, writes off)");

    await page.goto(`${WEB_URL}/login`);
    await page.getByRole("button", { name: "Continue with Google" }).waitFor();
    await assertNoPasswordUi(page, "/login (mirror on, writes off)");
    await assertNoCreateInvitation(page, "/login (mirror on, writes off)");

    // A Google user without a Civiscope account gets the closed panel and sends nothing
    authStub.state.idp = "existing";
    apiStub.state.registered = false;
    apiStub.state.handle = "citizen-google01";
    const registrationsBefore = apiCount(apiStub, "POST", "/me/registration");
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "No Civiscope account for this sign-in" }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Complete registration" }).count(), 0);
    await page.locator("main").getByRole("button", { name: "Sign out", exact: true }).click();
    await page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
    await assertNoCreateInvitation(page, "/dashboard gate (mirror on, writes off)");

    // A registered Google citizen sees no account writes while the site is read-only
    apiStub.state.registered = true;
    await page.goto(`${WEB_URL}/login`);
    await signInThroughGooglePopup(page, "Continue with Google", authUrl);
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "@citizen-google01" }).waitFor();
    await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
    await page.getByRole("heading", { name: "Sessions & account closure" }).waitFor();
    await page.getByText(/Civiscope is read-only right now/).waitFor();
    assert.equal(await page.getByRole("button", { name: "Sign out everywhere" }).count(), 0);
    assert.equal(await page.getByRole("button", { name: /close account/i }).count(), 0);
    assert.equal(await page.locator("#close-confirm, #close-password").count(), 0);

    assert.equal(apiCount(apiStub, "POST", "/me/registration"), registrationsBefore);
    const writes = apiStub.state.requests.slice(apiBefore).filter((r) => r.method !== "GET");
    assert.deepEqual(writes, [], "No write reaches the API with web writes off");
    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    await context.close();
    assertGoogleTokensOnly(apiStub, apiFrom, "case 5");
    console.log("PASS: Google-only with the registration mirror on and writes off");
  }

  await stopWeb(webProc);

  // 6. Google-only with writes and registration on (D2): every request checks its own token
  apiFrom = apiStub.state.requests.length;
  webProc = await startWeb(authUrl, apiUrl, {
    HOSTED_WORKSPACE_WRITES_ENABLED: "true",
    HOSTED_REGISTRATION_ENABLED: "true",
  });
  {
    authStub.state.idp = "existing";
    authStub.state.googleUid = "uid-linked-1";
    apiStub.state.registered = true;
    apiStub.state.handle = "citizen-linked01";
    apiStub.state.accessMode = "read_write";
    const gate = "Sign in to open your citizen dashboard";

    // 6a. H's two-tab case. Tab A signs the linked account in with Google and keeps the session,
    // then opens the dashboard again (the SDK now follows the kept session in IndexedDB, as after
    // a restart). Tab B, the /login page left open from case 4, signs the same account in with its
    // password. Firebase copies that session into tab A's User: same uid, so only
    // onIdTokenChanged fires.
    {
      const { context, page: tabB } = staleLogin;
      const tabA = await context.newPage();
      const tabAErrors = [];
      tabA.on("pageerror", (err) => tabAErrors.push(err.message));
      // This context opened its /login page under case 4's full-provider server. Before anything
      // else, it has to be served this case's configuration: Google only, registration open.
      await tabA.goto(`${WEB_URL}/register`);
      await tabA.getByRole("heading", { level: 1, name: "Create your citizen account" }).waitFor();
      await tabA.getByRole("button", { name: "Continue with Google", exact: true }).waitFor();
      await assertNoPasswordUi(tabA, "/register served for case 6");
      await tabA.goto(`${WEB_URL}/login`);
      await tabA.getByRole("button", { name: "Continue with Google", exact: true }).waitFor();
      await assertNoPasswordUi(tabA, "/login served for case 6");
      await signInWithGoogleToDashboard(tabA, authUrl, "citizen-linked01", true);
      await tabA.reload();
      await tabA.getByRole("heading", { name: "@citizen-linked01" }).waitFor();
      await tabA.waitForLoadState("networkidle");
      await tabA.getByRole("tab", { name: /Settings|Account/ }).first().click();
      await tabA.getByRole("button", { name: "Sign out everywhere" }).waitFor();
      const beforeSync = apiStub.state.requests.length;

      // Tab B stays on /login. A dashboard there would sign the session out for both tabs and
      // hide what tab A does with it.
      await tabB.route((url) => url.pathname.startsWith("/dashboard"), (route) => route.abort());
      const passwordBefore = countAuth(authStub, "/accounts:signInWithPassword");
      await tabB.fill("#login-email", testAddress("citizen-linked"));
      await tabB.fill("#login-password", "Civiscope#2026A");
      await tabB.getByRole("checkbox", { name: /Keep me signed in/ }).check();
      await tabB.getByRole("button", { name: "Sign in with email" }).click();
      await waitUntil(
        () => countAuth(authStub, "/accounts:signInWithPassword") === passwordBefore + 1,
        "tab B's password sign-in",
      );

      // Tab A's SDK reads IndexedDB every 800 ms. Either tab A refuses the copied session by
      // itself, or it kept it and gets used the way a person would.
      const refused = await tabA
        .getByRole("status")
        .filter({ hasText: PASSWORD_SESSION_ENDED })
        .waitFor({ timeout: 5000 })
        .then(
          () => true,
          () => false,
        );
      if (!refused) {
        await tabA.getByRole("button", { name: "Sign out everywhere" }).click();
        await delay(1000);
      }
      assertGoogleTokensOnly(apiStub, beforeSync, "tab A after tab B's password sign-in");
      assert(refused, "Tab A must refuse the password session copied in from tab B");
      await tabA.getByRole("heading", { name: gate }).waitFor();
      assert.equal(apiStub.state.requests.length, beforeSync, "Nothing is sent with the copied session");
      await tabA.reload();
      await tabA.getByRole("heading", { name: gate }).waitFor();
      assert.deepEqual(tabAErrors, [], `Unexpected page errors: ${tabAErrors.join("; ")}`);
      await context.close();
    }

    // 6b. A password token handed to a request after the page loaded, on a token refresh.
    // Short-lived tokens make every read refresh. The refresh then answers with a password token
    // under the same refresh token, so nothing changes for the page's listener.
    {
      const { context, page, pageErrors } = await newPage(browser);
      authStub.state.expiresIn = "20";
      await signInWithGoogleToDashboard(page, authUrl, "citizen-linked01");
      await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
      await page.getByRole("button", { name: "Sign out everywhere" }).waitFor();
      const from = apiStub.state.requests.length;
      authStub.state.refreshProvider = "password";
      await page.getByRole("button", { name: "Sign out everywhere" }).click();
      await assertSessionRefused(page, gate, "password token on a refresh after page load");
      assert.equal(apiStub.state.requests.length, from, "No request with the refreshed password token");
      authStub.state.refreshProvider = null;
      authStub.state.expiresIn = "3600";
      assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
      await context.close();
    }

    // 6c. Closure: the Google reauthentication goes through, then the forced refresh before
    // POST /me/close returns a password token. Nothing is closed or deleted.
    {
      const { context, page, pageErrors } = await newPage(browser);
      await signInWithGoogleToDashboard(page, authUrl, "citizen-linked01");
      await page.getByRole("tab", { name: /Settings|Account/ }).first().click();
      await page.fill("#close-confirm", "close");
      const from = apiStub.state.requests.length;
      const deleteBefore = countAuth(authStub, "/accounts:delete");
      const deliverReauth = await openGooglePopup(
        page,
        () => page.getByRole("button", { name: "Reauthenticate & close account" }).click(),
        authUrl,
        "reauthViaPopup",
      );
      authStub.state.refreshProvider = "password";
      await deliverReauth();
      await assertSessionRefused(page, gate, "password token on the refresh before closure");
      assert.equal(apiStub.state.requests.length, from, "POST /me/close must not be sent");
      assert.equal(countAuth(authStub, "/accounts:delete"), deleteBefore, "The Firebase account must not be deleted");
      authStub.state.refreshProvider = null;
      assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
      await context.close();
    }

    // 6d. The "Email verification required" retry forces a refresh, and that refresh is a
    // password token: no second GET /me. (The sign-in's own tokens come from signInWithIdp, not
    // from a refresh.)
    {
      const { context, page, pageErrors } = await newPage(browser);
      apiStub.state.verificationRequiredOnce = true;
      authStub.state.refreshProvider = "password";
      const meBefore = apiCount(apiStub, "GET", "/me");
      const from = apiStub.state.requests.length;
      await page.goto(`${WEB_URL}/login`);
      await signInThroughGooglePopup(page, "Continue with Google", authUrl);
      await page.waitForURL("**/dashboard");
      await assertSessionRefused(page, gate, "password token on the verification retry");
      assert.equal(apiStub.state.verificationRequiredOnce, false, "The first GET /me was answered");
      assert.equal(apiCount(apiStub, "GET", "/me"), meBefore + 1, "Only the first GET /me, with the Google token");
      assertGoogleTokensOnly(apiStub, from, "verification retry");
      authStub.state.refreshProvider = null;
      assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
      await context.close();
    }

    // 6e. Registration forces a refresh before POST /me/registration. A password token there is
    // refused and nothing is registered.
    {
      const { context, page, pageErrors } = await newPage(browser);
      apiStub.state.registered = false;
      apiStub.state.registration = "open";
      authStub.state.idp = "new";
      authStub.state.googleUid = "uid-google-1";
      const registrationsBefore = apiStub.state.registrations.length;
      const from = apiStub.state.requests.length;
      await page.goto(`${WEB_URL}/register`);
      await page.locator("#reg-locale").selectOption("en");
      await page.getByRole("checkbox", { name: /I accept the Civiscope citizen participation terms/ }).check();
      authStub.state.refreshProvider = "password";
      await signInThroughGooglePopup(page, "Continue with Google", authUrl);
      await page.getByRole("alert").filter({ hasText: "Your session ended. Sign in again." }).waitFor();
      assert.equal(apiStub.state.registrations.length, registrationsBefore, "Nothing registered with a password token");
      assert.equal(apiStub.state.requests.length, from);
      assert.equal(new URL(page.url()).pathname, "/register");
      authStub.state.refreshProvider = null;
      assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
      await context.close();
    }

    // 6f. Admin console: its requests, and the recent-sign-in retry, first with a valid Google
    // session, then with a password token on the refresh after the reauthentication.
    {
      apiStub.state.registered = true;
      apiStub.state.handle = "citizen-admin001";
      apiStub.state.accountType = "administrator";
      apiStub.state.adminPermissions = ["admin:config"];
      authStub.state.idp = "existing";
      authStub.state.googleUid = "uid-linked-1";
      const { context, page, pageErrors } = await newPage(browser);
      const from = apiStub.state.requests.length;
      await page.goto(`${WEB_URL}/login`);
      await signInThroughGooglePopup(page, "Continue with Google", authUrl);
      await page.waitForURL("**/dashboard");
      await page.goto(`${WEB_URL}/admin`);
      await page.getByRole("tab", { name: "Platform pauses" }).click();
      const commentsRow = page.locator(".citizen-toggle-item", { hasText: "comments" });
      const reauthPanel = page.getByRole("alert", { name: "Recent sign-in required" });
      const puts = () => apiStub.state.requests.filter((r) => r.method === "PUT").length;
      assert(apiCount(apiStub, "GET", "/admin/controls") > 0, "The admin console loaded its controls");

      apiStub.state.recentSignInOnce = true;
      await commentsRow.getByRole("button", { name: "Pause" }).click();
      await page.getByRole("button", { name: "Confirm pause" }).click();
      await reauthPanel.waitFor();
      const putsBefore = puts();
      const deliver = await openGooglePopup(
        page,
        () => reauthPanel.getByRole("button", { name: "Reauthenticate and retry" }).click(),
        authUrl,
        "reauthViaPopup",
      );
      await deliver();
      await page.getByText('Control "comments" set to paused.').waitFor();
      assert.equal(puts(), putsBefore + 1, "The retry went through with the Google session");
      assert.equal(apiStub.state.controls.comments, false);

      apiStub.state.recentSignInOnce = true;
      await commentsRow.getByRole("button", { name: "Resume" }).click();
      await page.getByRole("button", { name: "Confirm resume" }).click();
      await reauthPanel.waitFor();
      const putsBeforeRetry = puts();
      const deliverAgain = await openGooglePopup(
        page,
        () => reauthPanel.getByRole("button", { name: "Reauthenticate and retry" }).click(),
        authUrl,
        "reauthViaPopup",
      );
      authStub.state.refreshProvider = "password";
      await deliverAgain();
      await assertSessionRefused(page, "Administrator sign-in required", "password token on the admin retry");
      assert.equal(puts(), putsBeforeRetry, "The retry must not be sent with a password token");
      assert.equal(apiStub.state.controls.comments, false);
      assertGoogleTokensOnly(apiStub, from, "admin console");
      authStub.state.refreshProvider = null;
      apiStub.state.accountType = "citizen";
      apiStub.state.adminPermissions = [];
      apiStub.state.controls.comments = true;
      assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
      await context.close();
    }
    authStub.state.googleUid = "uid-google-1";

    assertGoogleTokensOnly(apiStub, apiFrom, "case 6");
    console.log("PASS: Google-only, every request checks its own token");
  }

  console.log("PASS: citizen sign-in modes browser regression");
} finally {
  if (browser) await browser.close();
  // Don't let a stop failure hide the error that got us here.
  await stopWeb(webProc).catch((err) => console.error(err.message));
  authStub.server.close();
  apiStub.server.close();
}
