import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { createServer } from "node:http";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * End-to-end browser verification for the redesigned /investigations/new submission experience:
 * 1. Invalid URL validation with exact correction guidance and 1-click clean URL fixes,
 *    plus rejection of private/local addresses and embedded credentials without fixes.
 * 2. Default visibility (private), public_read / public_open selection, and progressive disclosure
 *    for optional custom title.
 * 3. Draft persistence across reload and smooth Google sign-in continuation without losing input.
 * 4. Rejected requests (401, 422, 429 with Retry-After, 503) preserving user input and showing
 *    appropriate recovery actions.
 * 5. Duplicate submission prevention while a submission request is in flight.
 * 6. Real job phase progression (queued -> collecting -> analyzing -> finished) with no fabricated
 *    percentage progress, completion navigation to /investigations/{id}, and failed-job edit/retry.
 * 7. Responsive desktop (1440px) and mobile (390px, 320px) layout checks (zero overflow, 44px
 *    touch targets), axe-core accessibility audits, and screenshots when CIVISCOPE_SCREENSHOT_DIR is set.
 */

const PROJECT_ID = "demo-civiscope";
const WEB_PORT = 13125;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;
const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR || "";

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

function startAuthStub() {
  const uid = "uid-submission-citizen";
  const email = testAddress("citizen-submission");

  function tokenFor() {
    const now = Math.floor(Date.now() / 1000);
    return makeUnsignedJwt({
      iss: `https://securetoken.google.com/${PROJECT_ID}`,
      aud: PROJECT_ID,
      sub: uid,
      user_id: uid,
      email,
      email_verified: true,
      auth_time: now,
      iat: now,
      exp: now + 3600,
      firebase: { sign_in_provider: "google.com", identities: {} },
    });
  }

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
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: uid,
            email,
            displayName: "Citizen Tester",
            idToken: tokenFor(),
            refreshToken: `refresh~google.com~${uid}`,
            expiresIn: "3600",
            providerId: "google.com",
            federatedId: "https://accounts.google.com/google-subject-sub-1",
            emailVerified: true,
            rawUserInfo: "{}",
            isNewUser: false,
          })
        );
        return;
      }

      if (url.pathname.endsWith("/accounts:lookup")) {
        const sub = decodeJwt(body.idToken)?.sub || uid;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            users: [
              {
                localId: sub,
                email,
                displayName: "Citizen Tester",
                emailVerified: true,
                providerUserInfo: [
                  {
                    providerId: "google.com",
                    email,
                    rawId: `google-${sub}`,
                    federatedId: `https://accounts.google.com/google-${sub}`,
                  },
                ],
              },
            ],
          })
        );
        return;
      }

      if (url.pathname.endsWith("/token")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            access_token: tokenFor(),
            id_token: tokenFor(),
            refresh_token: `refresh~google.com~${uid}`,
            expires_in: "3600",
            token_type: "Bearer",
            user_id: uid,
            project_id: PROJECT_ID,
          })
        );
        return;
      }

      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({}));
    });
  });

  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({
        url: `http://127.0.0.1:${addr.port}`,
        close: () => new Promise((r) => server.close(() => r())),
      });
    });
  });
}

async function waitForServer(url, timeoutMs = 20_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      // Wait for Next.js to start
    }
    await delay(200);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function runAxeAudit(page, label) {
  await page.addScriptTag({ content: axe.source });
  const results = await page.evaluate(async () => {
    return window.axe.run(document, {
      rules: {
        "color-contrast": { enabled: true },
      },
    });
  });
  const bad = results.violations.filter((v) =>
    ["critical", "serious", "moderate"].includes(v.impact || "")
  );
  assert.equal(
    bad.length,
    0,
    `axe-core violations on ${label}: ${bad.map((v) => `${v.id} (${v.impact}): ${v.help}`).join("; ")}`
  );
}

async function assertNoHorizontalOverflow(page, label) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  assert.ok(
    metrics.scrollWidth <= metrics.innerWidth,
    `Horizontal overflow on ${label}: scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`
  );
}

async function triggerGoogleSignInFromButton(page, buttonLocator, authUrl) {
  const popupPromise = page.waitForEvent("popup");
  await buttonLocator.click();
  const popup = await popupPromise;
  await popup.waitForURL(/\/emulator\/auth\/handler\?/);
  const handler = new URL(popup.url());
  const eventId = handler.searchParams.get("eventId");
  assert.ok(eventId, "Popup URL must include Firebase eventId");
  await page.waitForFunction(() => typeof window.__civiscopeTestAuthEvent === "function");
  await page.evaluate(
    ({ id, urlResponse }) =>
      window.__civiscopeTestAuthEvent({
        authEvent: {
          type: "signInViaPopup",
          eventId: id,
          urlResponse,
          sessionId: `test-session-${id}`,
          postBody: null,
          tenantId: null,
          error: null,
        },
      }),
    { id: eventId, urlResponse: `${authUrl}/emulator/auth/handler?code=ok` }
  );
  await popup.close().catch(() => {});
}

async function maybeShot(page, name) {
  if (!SCREENSHOT_DIR) return;
  await mkdir(SCREENSHOT_DIR, { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0));
  await delay(50);
  await page.screenshot({ path: join(SCREENSHOT_DIR, name), fullPage: true });
}

async function main() {
  const authStub = await startAuthStub();
  const nextProc = spawn(
    process.execPath,
    [join(process.cwd(), "node_modules/next/dist/bin/next"), "start", "hosted", "-H", "127.0.0.1", "-p", String(WEB_PORT)],
    {
      env: {
        ...process.env,
        HOSTED_CITIZEN_ENABLED: "true",
        HOSTED_FIREBASE_AUTH_EMULATOR_URL: authStub.url,
        HOSTED_CITIZEN_DEV_API_ORIGIN: authStub.url,
        HOSTED_LIVE_DEV_GATEWAY_ORIGIN: authStub.url,
        HOSTED_WEB_ORIGIN: WEB_URL,
        HOSTED_FIREBASE_PROJECT_ID: PROJECT_ID,
        HOSTED_CITIZEN_TERMS_VERSION: "2026-12-01",
      },
      stdio: ["ignore", "pipe", "pipe"],
    }
  );

  let serverStderr = "";
  nextProc.stderr.on("data", (d) => {
    serverStderr += d.toString();
  });

  const browser = await chromium.launch({ headless: true });

  try {
    await waitForServer(`${WEB_URL}/investigations/new`);

    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await context.addInitScript(GAPI_STUB);
    const page = await context.newPage();

    // Stub session sync endpoint cleanly
    await page.route("**/api/investigations/session", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    });

    // Dynamic API route behavior controller
    let postHandler = async (route) => {
      await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "unconfigured" }) });
    };
    let getJobHandler = async (route) => {
      await route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "unknown_job" }) });
    };
    // Owner's investigation index, used to settle a POST whose outcome the browser never saw.
    let myInvestigations = [];
    let myInvestigationsReads = 0;
    await page.route("**/api/investigations/v1/demo/me/investigations", async (route) => {
      myInvestigationsReads += 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ investigations: myInvestigations }),
      });
    });

    await page.route("**/api/investigations/v1/demo/jobs", async (route) => {
      if (route.request().method() === "POST") {
        await postHandler(route);
        return;
      }
      await route.continue();
    });

    await page.route("**/api/investigations/v1/demo/jobs/*", async (route) => {
      if (route.request().method() === "GET") {
        await getJobHandler(route);
        return;
      }
      await route.continue();
    });

    await page.goto(`${WEB_URL}/investigations/new`, { waitUntil: "domcontentloaded" });
    await page.locator("#submission-seed-url").waitFor({ state: "visible", timeout: 15_000 });
    await page.getByRole("button", { name: /Sign in with Google & start/i }).waitFor({ state: "visible", timeout: 15_000 });

    // 1. Verify initial layout, default private visibility, collapsed optional title, and axe
    // The form says it starts from one public article and that the focus is not answered automatically.
    await page.getByRole("heading", { level: 1, name: "Start from a public article", exact: true }).waitFor();
    assert.equal(await page.getByLabel("Public article URL", { exact: true }).getAttribute("id"), "submission-seed-url");
    const focusInput = page.getByLabel("Investigation focus (optional)", { exact: true });
    assert.equal(await focusInput.getAttribute("id"), "submission-question");
    assert.equal(await focusInput.getAttribute("maxlength"), "280", "The focus must stop at the gateway's 280 characters");
    assert.match(
      await page.locator("#submission-question-hint").innerText(),
      /does not answer it automatically: the analysis always starts\s+from the article/
    );
    assert.equal(await page.getByText("What do you want to verify?").count(), 0);
    await assertNoHorizontalOverflow(page, "desktop-initial-1440");
    await runAxeAudit(page, "desktop-initial-1440");
    const privateRadio = page.locator('input[type="radio"][name="visibility"][value="private"]');
    assert.equal(await privateRadio.isChecked(), true, "Private visibility must be selected by default");
    const titleDetails = page.locator("details.disclosure");
    assert.equal(await titleDetails.getAttribute("open"), null, "Custom title must be collapsed by default");
    await maybeShot(page, "01-submission-form-desktop-1440.png");

    // 2. Test invalid URLs & 1-click fixes
    const urlInput = page.locator("#submission-seed-url");
    const submitBtn = page.locator('button[type="submit"]');

    // Empty submit
    await submitBtn.click();
    await page.locator('[data-url-error-code="empty"]').waitFor({ state: "visible" });
    assert.equal(await urlInput.getAttribute("aria-invalid"), "true");

    // Missing scheme + tracking query -> 1-click fix
    await urlInput.fill("www.nasa.gov/news-release/dart-impact/?utm_source=social#top");
    await urlInput.blur();
    await page.locator('[data-url-error-code="missing_scheme"]').waitFor({ state: "visible" });
    await maybeShot(page, "02-submission-url-validation-1440.png");
    await runAxeAudit(page, "desktop-url-error-1440");
    await page.getByRole("button", { name: /Add https:\/\/ and clean URL/i }).click();
    assert.equal(await urlInput.inputValue(), "https://www.nasa.gov/news-release/dart-impact/");
    assert.equal(await urlInput.getAttribute("aria-invalid"), "false");

    // Private/local host -> rejected with no suggested fix
    await urlInput.fill("https://127.0.0.1/internal-report");
    await urlInput.blur();
    await page.locator('[data-url-error-code="private_host"]').waitFor({ state: "visible" });
    assert.equal(
      await page.locator('[data-url-error-code="private_host"] button').count(),
      0,
      "Private host must not offer a suggested fix button"
    );

    // Query parameter -> 1-click remove
    await urlInput.fill("https://public.wmo.int/media/news/report?utm_medium=share");
    await urlInput.blur();
    await page.locator('[data-url-error-code="query_or_fragment"]').waitFor({ state: "visible" });
    await page.getByRole("button", { name: /Remove extra parameters/i }).click();
    assert.equal(await urlInput.inputValue(), "https://public.wmo.int/media/news/report");

    // 3. Test draft persistence across reload AND Google sign-in continuation without losing input
    const questionInput = page.locator("#submission-question");
    await questionInput.fill("Does the WMO report confirm 1.55C above pre-industrial levels?");
    await page.locator("details.disclosure summary").click();
    await page.locator("#submission-title").fill("WMO 2024 temperature check");
    await page.locator('input[type="radio"][name="visibility"][value="public_open"]').check();

    // Reload while signed out -> verify draft restored from sessionStorage
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator("#submission-seed-url").waitFor({ state: "visible", timeout: 15_000 });
    await page.waitForFunction(() => {
      const el = document.querySelector("#submission-seed-url");
      return el && el.value === "https://public.wmo.int/media/news/report";
    });
    assert.equal(
      await questionInput.inputValue(),
      "Does the WMO report confirm 1.55C above pre-industrial levels?"
    );
    assert.equal(await page.locator("#submission-title").inputValue(), "WMO 2024 temperature check");
    assert.equal(
      await page.locator('input[type="radio"][name="visibility"][value="public_open"]').isChecked(),
      true
    );

    // Now click "Sign in with Google & start" -> verify auth continuation submits exact preserved draft!
    const receivedPayloads = [];
    let pollCount = 0;
    postHandler = async (route) => {
      const authHeader = route.request().headers()["authorization"] || "";
      assert.ok(authHeader.startsWith("Bearer "), "Submission must carry Google Bearer token");
      receivedPayloads.push(route.request().postDataJSON());
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          id: "job-sub-001",
          mode: "live",
          state: "running",
          phase: "queued",
          progress: 0,
          elapsed_seconds: 1,
          has_result: false,
          error: null,
          slot_held: true,
          visibility: "public_open",
        }),
      });
    };

    // The first job stays in "collecting" until the reload check below is done.
    let holdFirstJob = true;
    getJobHandler = async (route) => {
      if (holdFirstJob) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: "job-sub-001",
            mode: "live",
            state: "running",
            phase: "collecting",
            progress: 25,
            elapsed_seconds: 4,
            has_result: false,
            error: null,
            slot_held: true,
            visibility: "public_open",
          }),
        });
        return;
      }
      pollCount += 1;
      const phases = [
        { state: "running", phase: "collecting", elapsed_seconds: 4, has_result: false },
        { state: "running", phase: "analyzing", elapsed_seconds: 9, has_result: false },
        { state: "complete", phase: "finished", elapsed_seconds: 14, has_result: true, latest_version: 1 },
      ];
      const current = phases[Math.min(pollCount - 1, phases.length - 1)];
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "job-sub-001",
          mode: "live",
          progress: 0,
          error: null,
          slot_held: current.state === "running",
          visibility: "public_open",
          ...current,
        }),
      });
    };

    await triggerGoogleSignInFromButton(
      page,
      page.getByRole("button", { name: /Sign in with Google & start/i }),
      authStub.url
    );

    await page.locator('[data-section="submission-progress"]').waitFor({ state: "visible" });
    assert.equal(receivedPayloads.length, 1);
    assert.deepEqual(receivedPayloads[0], {
      mode: "live",
      url: "https://public.wmo.int/media/news/report",
      visibility: "public_open",
      title: "WMO 2024 temperature check",
      question: "Does the WMO report confirm 1.55C above pre-industrial levels?",
    });

    // Verify no fabricated percentage in progress UI
    const progressText = await page.locator('[data-section="submission-progress"]').innerText();
    assert.equal(progressText.includes("%"), false, "Progress UI must not invent percentage values");
    await maybeShot(page, "03-submission-progress-1440.png");
    await runAxeAudit(page, "desktop-progress-1440");

    // K's #180 F1 repro: reload the tab while the accepted job is still running. The page must
    // restore the accepted job, and nothing may send a second creation POST, even if the user
    // presses Start on whatever the page shows.
    await page.reload({ waitUntil: "domcontentloaded" });
    await page
      .locator('[data-section="submission-progress"], #submission-seed-url')
      .first()
      .waitFor({ state: "visible", timeout: 15_000 });
    await delay(1500);
    await maybeShot(page, "06-accepted-job-after-reload-1440.png");
    const startAgain = page.getByRole("button", { name: /^Start investigation$/i });
    if ((await startAgain.count()) > 0 && (await startAgain.isEnabled())) {
      await startAgain.click();
      await delay(1500);
    }
    assert.equal(
      receivedPayloads.length,
      1,
      `Reload after a 202 sent ${receivedPayloads.length - 1} more identical creation POST(s)`
    );
    await page.locator('[data-section="submission-progress"]').waitFor({ state: "visible", timeout: 5_000 });
    assert.equal(await page.locator("#submission-seed-url").count(), 0, "The draft form must not come back for an accepted job");
    assert.equal(
      await page.getByRole("link", { name: /^Open investigation page$/i }).getAttribute("href"),
      "/investigations/job-sub-001"
    );
    holdFirstJob = false;

    // Wait for completion state & verify Open investigation navigation link
    await page.getByRole("link", { name: /^Open investigation$/i }).waitFor({ state: "visible", timeout: 10_000 });
    const openHref = await page.getByRole("link", { name: /^Open investigation$/i }).getAttribute("href");
    assert.equal(openHref, "/investigations/job-sub-001");
    // The job is public and open, so the next step is sharing it, not changing visibility.
    assert.match(
      await page.locator('[data-section="submission-next-step"]').innerText(),
      /share the investigation's link so the people who know where the evidence is/
    );
    await maybeShot(page, "04-submission-complete-1440.png");
    await runAxeAudit(page, "desktop-complete-1440");

    // 4. Start another -> test rejected requests (401, 422, 429, 503) preserving user input
    await page.getByRole("button", { name: /Start another investigation/i }).click();
    await urlInput.waitFor({ state: "visible" });
    await urlInput.fill("https://www.nasa.gov/news-release/dart-impact/");
    await questionInput.fill("Check orbital period reduction figure.");

    // 4a. 401 sign_in_required
    postHandler = async (route) => {
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({ detail: "sign_in_required" }),
      });
    };
    await submitBtn.click();
    await page.locator('[data-submit-error-kind="auth"]').waitFor({ state: "visible" });
    assert.equal(await urlInput.inputValue(), "https://www.nasa.gov/news-release/dart-impact/");
    assert.equal(await questionInput.inputValue(), "Check orbital period reduction figure.");

    // 4b. 422 invalid_public_url
    postHandler = async (route) => {
      await route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({ detail: "invalid_public_url" }),
      });
    };
    await submitBtn.click();
    await page.locator('[data-submit-error-kind="validation"]').waitFor({ state: "visible" });
    assert.equal(await urlInput.inputValue(), "https://www.nasa.gov/news-release/dart-impact/");

    // 4c. 429 actor_rate_limit with Retry-After
    postHandler = async (route) => {
      await route.fulfill({
        status: 429,
        headers: { "Retry-After": "30" },
        contentType: "application/json",
        body: JSON.stringify({ detail: "actor_rate_limit" }),
      });
    };
    await submitBtn.click();
    const rateAlert = page.locator('[data-submit-error-kind="rate_limit"]');
    await rateAlert.waitFor({ state: "visible" });
    assert.match(await rateAlert.innerText(), /30 seconds/);
    assert.equal(await questionInput.inputValue(), "Check orbital period reduction figure.");

    // 4d. 503 live_backend_unavailable: the browser cannot know whether the gateway reserved a
    // job before the proxy gave up, so the page checks the owner's investigations first and only
    // sends a new POST when the citizen explicitly asks for it.
    let retrySucceeded = false;
    let unconfirmedPosts = 0;
    postHandler = async (route) => {
      unconfirmedPosts += 1;
      if (!retrySucceeded) {
        retrySucceeded = true;
        await route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "live_backend_unavailable" }),
        });
        return;
      }
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          id: "job-sub-failed",
          mode: "live",
          state: "failed",
          phase: "finished",
          progress: 100,
          elapsed_seconds: 3,
          has_result: true,
          error: "seed_unavailable",
          slot_held: false,
          visibility: "private",
        }),
      });
    };
    const readsBeforeUnconfirmed = myInvestigationsReads;
    await submitBtn.click();
    const unconfirmed = page.locator('[data-submit-error-kind="unconfirmed"]');
    await unconfirmed.waitFor({ state: "visible" });
    assert.ok(myInvestigationsReads > readsBeforeUnconfirmed, "An unconfirmed start must be checked against My investigations");
    assert.equal(await page.getByRole("button", { name: /^Try again$/i }).count(), 0, "No blind retry for an unconfirmed start");
    await page.getByRole("button", { name: /^Check again$/i }).click();
    await unconfirmed.waitFor({ state: "visible" });
    assert.equal(unconfirmedPosts, 1, "Check again must not send a creation POST");
    await maybeShot(page, "07-unconfirmed-start-1440.png");
    await runAxeAudit(page, "desktop-unconfirmed-1440");
    await page.getByRole("button", { name: /^Submit again$/i }).click();

    const progressPanel = page.locator('[data-section="submission-progress"]');
    async function assertTerminalPhases(expected) {
      await progressPanel.waitFor({ state: "visible" });
      assert.deepEqual(await progressPanel.locator("[data-phase]").evaluateAll((steps) => steps.map((step) => step.dataset.state)), expected);
      assert.equal(await progressPanel.locator('[aria-current="step"]').count(), 0);
    }

    await assertTerminalPhases(["done", "failed", "skipped", "skipped"]);
    assert.match(await progressPanel.locator('[data-phase="collecting"]').innerText(), /Failed/);
    assert.doesNotMatch(await progressPanel.innerText(), /Ready/);
    await page.getByRole("button", { name: "Français", exact: true }).click();
    await progressPanel.locator('[data-phase="collecting"]').getByText("Échec", { exact: true }).waitFor();
    assert.match(await progressPanel.locator('[data-phase="finished"]').innerText(), /Publication du dossier/);
    assert.doesNotMatch(await progressPanel.innerText(), /Prête/);
    await page.getByRole("button", { name: "English", exact: true }).click();

    // Failed and cancelled runs can be edited without losing the source or question.
    await page.getByRole("button", { name: /Edit and try again/i }).waitFor({ state: "visible" });
    await page.getByRole("button", { name: /Edit and try again/i }).click();
    await urlInput.waitFor({ state: "visible" });
    assert.equal(await urlInput.inputValue(), "https://www.nasa.gov/news-release/dart-impact/");
    assert.equal(await questionInput.inputValue(), "Check orbital period reduction figure.");

    for (const [state, error, expected] of [
      ["failed", "analyzing_failed", ["done", "unknown", "failed", "skipped"]],
      ["cancelled", null, ["unknown", "unknown", "unknown", "skipped"]],
    ]) {
      postHandler = (route) => route.fulfill({ status: 202, json: {
        id: state === "failed" ? "f".repeat(32) : "c".repeat(32),
        mode: "live",
        state,
        phase: "finished",
        progress: 100,
        elapsed_seconds: 3,
        has_result: false,
        error,
        slot_held: false,
        visibility: "private",
      } });
      await submitBtn.click();
      await assertTerminalPhases(expected);
      assert.doesNotMatch(await progressPanel.innerText(), /Ready/);
      await page.getByRole("button", { name: /Edit and try again/i }).click();
      await urlInput.waitFor({ state: "visible" });
    }

    // 5. Duplicate submission prevention while in flight
    let inFlightCount = 0;
    postHandler = async (route) => {
      inFlightCount += 1;
      await delay(350);
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          id: "job-sub-dedup",
          mode: "live",
          state: "complete",
          phase: "finished",
          progress: 0,
          elapsed_seconds: 2,
          has_result: true,
          latest_version: 1,
          error: null,
          slot_held: false,
          visibility: "private",
        }),
      });
    };
    await submitBtn.click();
    await page.evaluate(() => {
      const form = document.querySelector("form");
      if (form) {
        form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
        form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      }
    });
    await page.getByRole("link", { name: /^Open investigation$/i }).waitFor({ state: "visible" });
    await assertTerminalPhases(["done", "done", "done", "done"]);
    assert.match(await progressPanel.locator('[data-phase="finished"]').innerText(), /Ready/);
    assert.equal(inFlightCount, 1, "Concurrent duplicate submission must be prevented");

    // 5b. The gateway reserved the job, but the browser only saw a 503 from the proxy. The page
    // must find the job in My investigations and follow it, without a second POST.
    function ownedEntry(id, seedUrl) {
      return {
        id,
        visibility: "private",
        title: new URL(seedUrl).hostname,
        question: null,
        seed_url: seedUrl,
        publisher: new URL(seedUrl).hostname,
        status: "running",
        latest_version: null,
        open_request_count: 0,
        claim_request_count: 0,
        stored_articles: 0,
        updated_at: Date.now() / 1000,
        published_at: null,
        role: "owner",
        can_contribute: true,
      };
    }
    function runningJob(id, state = "running") {
      return {
        id,
        mode: "live",
        state,
        phase: state === "running" ? "collecting" : "finished",
        progress: state === "running" ? 25 : 100,
        elapsed_seconds: 5,
        has_result: state !== "running",
        latest_version: state === "running" ? null : 1,
        error: null,
        slot_held: state === "running",
        visibility: "private",
      };
    }
    const jobStates = new Map();
    getJobHandler = async (route) => {
      const id = new URL(route.request().url()).pathname.split("/").pop();
      if (!jobStates.has(id)) {
        await route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "unknown_job" }) });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(runningJob(id, jobStates.get(id))) });
    };

    await page.getByRole("button", { name: /Start another investigation/i }).click();
    await urlInput.waitFor({ state: "visible" });
    const acceptedBehind503 = "a1".repeat(16);
    const acceptedBehind503Url = "https://www.who.int/news/item/cholera-situation-update";
    await urlInput.fill(acceptedBehind503Url);
    let ambiguousPosts = 0;
    postHandler = async (route) => {
      ambiguousPosts += 1;
      jobStates.set(acceptedBehind503, "running");
      myInvestigations = [ownedEntry(acceptedBehind503, acceptedBehind503Url)];
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "live_backend_unavailable" }),
      });
    };
    await submitBtn.click();
    await page.locator('[data-section="submission-progress"]').waitFor({ state: "visible", timeout: 10_000 });
    assert.equal(
      await page.getByRole("link", { name: /^Open investigation page$/i }).getAttribute("href"),
      `/investigations/${acceptedBehind503}`
    );
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator('[data-section="submission-progress"]').waitFor({ state: "visible", timeout: 15_000 });
    await delay(1000);
    assert.equal(ambiguousPosts, 1, "A start accepted behind a 503 must not be posted again");
    jobStates.set(acceptedBehind503, "complete");
    await page.getByRole("link", { name: /^Open investigation$/i }).waitFor({ state: "visible", timeout: 10_000 });

    // 5c. The tab reloads while the POST is still in flight. The gateway answers after the page
    // is gone; the reloaded page finds the job through My investigations.
    await page.getByRole("button", { name: /Start another investigation/i }).click();
    await urlInput.waitFor({ state: "visible" });
    const acceptedWhileReloading = "b2".repeat(16);
    const acceptedWhileReloadingUrl = "https://www.ecdc.europa.eu/en/news-events/measles-update";
    await urlInput.fill(acceptedWhileReloadingUrl);
    let inFlightPosts = 0;
    let postArrived;
    const postSeen = new Promise((resolve) => {
      postArrived = resolve;
    });
    postHandler = async (route) => {
      inFlightPosts += 1;
      jobStates.set(acceptedWhileReloading, "running");
      myInvestigations = [ownedEntry(acceptedWhileReloading, acceptedWhileReloadingUrl), ...myInvestigations];
      postArrived();
      await delay(3000);
      await route
        .fulfill({ status: 202, contentType: "application/json", body: JSON.stringify(runningJob(acceptedWhileReloading)) })
        .catch(() => {});
    };
    await submitBtn.click();
    await postSeen;
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator('[data-section="submission-progress"]').waitFor({ state: "visible", timeout: 15_000 });
    assert.equal(
      await page.getByRole("link", { name: /^Open investigation page$/i }).getAttribute("href"),
      `/investigations/${acceptedWhileReloading}`
    );
    await delay(1000);
    assert.equal(inFlightPosts, 1, "Reload during an in-flight POST must not send it again");
    await maybeShot(page, "08-in-flight-start-restored-1440.png");
    jobStates.set(acceptedWhileReloading, "complete");
    await page.getByRole("link", { name: /^Open investigation$/i }).waitFor({ state: "visible", timeout: 10_000 });

    // 6. Mobile layout verification (390px and 320px)
    await page.getByRole("button", { name: /Start another investigation/i }).click();
    await urlInput.waitFor({ state: "visible" });

    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      await delay(100);
      await assertNoHorizontalOverflow(page, `mobile-${width}px`);
      await runAxeAudit(page, `mobile-${width}px`);
      const btnBox = await submitBtn.boundingBox();
      assert.ok(btnBox && btnBox.height >= 44, `Primary button touch target must be >=44px at ${width}px`);
      await maybeShot(page, `05-submission-form-mobile-${width}.png`);
    }

    console.log("PASS: /investigations/new submission browser verification succeeded.");
  } catch (err) {
    if (serverStderr) {
      console.error("Next.js stderr:", serverStderr);
    }
    throw err;
  } finally {
    await browser.close();
    nextProc.kill("SIGTERM");
    await authStub.close();
  }
}

await main();
