import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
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
 *    creation, account writes (sign out everywhere, closure) aren't offered, and a password
 *    session kept from case 3 is signed out of /dashboard and /admin before any API call.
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
    requests: [],
  };

  function addUser(uid, email, provider, verified = true) {
    users.set(uid, { uid, email, provider, verified });
  }

  function tokenFor(uid) {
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
      firebase: { sign_in_provider: user.provider, identities: {} },
    });
  }

  function signInResponse(uid, extra = {}) {
    const user = users.get(uid);
    return {
      localId: uid,
      email: user.email,
      idToken: tokenFor(uid),
      refreshToken: `refresh-${uid}`,
      expiresIn: "3600",
      ...extra,
    };
  }

  addUser("uid-password-1", testAddress("citizen-password"), "password");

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
        const uid = "uid-google-1";
        addUser(uid, testAddress("citizen-google"), "google.com", state.googleVerified);
        json(
          res,
          200,
          signInResponse(uid, {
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
        const user = [...users.values()].find((u) => u.email === body.email && u.provider === "password");
        if (!user) {
          firebaseError(res, "INVALID_LOGIN_CREDENTIALS");
          return;
        }
        json(res, 200, signInResponse(user.uid, { registered: true }));
        return;
      }

      if (url.pathname.endsWith("/accounts:lookup")) {
        const uid = decodeJwt(body.idToken)?.sub;
        const user = users.get(uid);
        if (!user) {
          firebaseError(res, "USER_NOT_FOUND");
          return;
        }
        const providerUserInfo =
          user.provider === "google.com"
            ? [{ providerId: "google.com", email: user.email, rawId: "google-subject-1", federatedId: "https://accounts.google.com/google-subject-1" }]
            : [{ providerId: "password", email: user.email, rawId: user.email }];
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
        const uid = refresh.replace(/^refresh-/, "");
        if (!users.has(uid)) {
          firebaseError(res, "INVALID_REFRESH_TOKEN");
          return;
        }
        const token = tokenFor(uid);
        json(res, 200, {
          access_token: token,
          id_token: token,
          refresh_token: refresh,
          expires_in: "3600",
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

function meBody(handle) {
  return {
    principal_id: PRINCIPAL_ID,
    handle,
    locale: "fr",
    account_type: "citizen",
    admin_permissions: [],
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
    registrations: [],
    requests: [],
  };
  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const raw = Buffer.concat(chunks).toString("utf8");
      state.requests.push({ method: req.method, path: url.pathname, seq: ++sequence });

      if (req.method === "GET" && url.pathname === "/me") {
        if (!state.registered) {
          json(res, 403, { detail: "Registration required" });
          return;
        }
        json(res, 200, { ...meBody(state.handle), access_mode: state.accessMode });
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

async function startWeb(authUrl, apiUrl, flags) {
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
    },
  );
  await waitForUrl(`${WEB_URL}/healthz`);
  return proc;
}

async function stopWeb(proc) {
  if (!proc || proc.exitCode !== null) return;
  const exited = new Promise((resolve) => proc.once("exit", resolve));
  proc.kill("SIGTERM");
  await Promise.race([exited, delay(5000)]);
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

async function signInWithPassword(page, keepSignedIn) {
  await page.goto(`${WEB_URL}/login`);
  await page.fill("#login-email", testAddress("citizen-password"));
  await page.fill("#login-password", "Civiscope#2026A");
  if (keepSignedIn) await page.getByRole("checkbox", { name: /Keep me signed in/ }).check();
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");
}

function countAuth(authStub, suffix) {
  return authStub.state.requests.filter((r) => r.path.endsWith(suffix)).length;
}

const authStub = startAuthStub();
const apiStub = startApiStub();
let webProc;
let browser;
// Password sessions signed in under case 3 and reopened under case 5.
const retained = {};

try {
  const authUrl = await listen(authStub.server);
  const apiUrl = await listen(apiStub.server);
  browser = await chromium.launch();

  // 1. Google-only, registration closed (matches the read-only Gate C web revision)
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
    await page.getByRole("button", { name: "Sign out" }).click();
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
    await page.getByRole("button", { name: "Sign out" }).click();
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
    console.log("PASS: Google-only with closed registration");
  }
  await stopWeb(webProc);

  // 2. Google-only, registration open (Gate D web configuration)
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

    // A second browser that kept its password session on this device, for the admin console
    const admin = await newPage(browser);
    await signInWithPassword(admin.page, true);
    await admin.page.getByRole("heading", { name: "@citizen-pass0001" }).waitFor();

    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    retained.dashboard = { context, page, pageErrors };
    retained.admin = admin;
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
    console.log("PASS: full provider with closed registration");
  }
  await stopWeb(webProc);

  // 5. Google-only, the registration mirror on but web writes off
  webProc = await startWeb(authUrl, apiUrl, {
    HOSTED_WORKSPACE_WRITES_ENABLED: "false",
    HOSTED_REGISTRATION_ENABLED: "true",
  });
  {
    // Password sessions kept from case 3 are signed out before the pages call the API
    const apiBefore = apiStub.state.requests.length;
    await retained.dashboard.page.goto(`${WEB_URL}/dashboard`);
    await retained.dashboard.page.getByRole("status").filter({ hasText: PASSWORD_SESSION_ENDED }).waitFor();
    await retained.dashboard.page.getByRole("heading", { name: "Sign in to open your citizen dashboard" }).waitFor();
    await retained.admin.page.goto(`${WEB_URL}/admin`);
    await retained.admin.page.getByRole("status").filter({ hasText: PASSWORD_SESSION_ENDED }).waitFor();
    await retained.admin.page.getByRole("heading", { name: "Administrator sign-in required" }).waitFor();
    assert.equal(apiStub.state.requests.length, apiBefore, "A retained password session must not reach the API");
    for (const { page } of [retained.dashboard, retained.admin]) {
      await page.reload();
      await page.getByRole("link", { name: "Sign in" }).first().waitFor();
      assert.equal(await page.getByText(PASSWORD_SESSION_ENDED).count(), 0, "The session must be gone after a reload");
      assert.equal(await page.locator('input[type="password"]').count(), 0);
    }
    assert.equal(apiStub.state.requests.length, apiBefore);
    for (const kept of [retained.dashboard, retained.admin]) {
      assert.deepEqual(kept.pageErrors, [], `Unexpected page errors: ${kept.pageErrors.join("; ")}`);
      await kept.context.close();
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
    await page.getByRole("button", { name: "Sign out" }).click();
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
    console.log("PASS: Google-only with the registration mirror on and writes off");
  }

  console.log("PASS: citizen sign-in modes browser regression");
} finally {
  if (browser) await browser.close();
  await stopWeb(webProc);
  authStub.server.close();
  apiStub.server.close();
}
