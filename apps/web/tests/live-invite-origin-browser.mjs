import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHmac, randomBytes } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer as createHttpServer } from "node:http";
import { request as httpsRequest } from "node:https";
import { connect } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer as createTlsServer } from "node:tls";
import { chromium } from "playwright";

/**
 * Invitation sign-in on the hosted live web, in a real Chromium, against the real server.
 *
 * Runs the live web image (LIVE_WEB_IMAGE) or a live standalone build (LIVE_WEB_STANDALONE)
 * behind a TLS front that only decrypts and passes bytes on, so every header the browser sees
 * comes from the server and every header the server sees comes from the browser. Chromium
 * reaches the canonical run.app host through --host-resolver-rules. Nothing is routed,
 * fulfilled or rewritten: Origin is whatever Chromium computes from the page's referrer policy.
 *
 * The form signs in two ways, and each is tested on its own:
 * 1. Native form, JavaScript off (no-JS users, or a submit before hydration). This is the path
 *    the Referrer-Policy header decides: same-origin sends the exact Origin, so a wrong code
 *    comes back to the form with the alert and a valid one gets the session and the same job
 *    and version. From a no-referrer document the same form sends `Origin: null` (what 7e8837c
 *    served) and still gets 403 invalid_origin.
 * 2. fetch sign-in, JavaScript on (components/live-invite-form.tsx): exact Origin, a wrong code
 *    shows the inline alert without leaving the page, a valid one lands signed in, and in-page
 *    writes pass the origin check.
 * 3. Direct requests with a null, missing, foreign or http:// Origin are all refused, and no
 *    write without the exact Origin was ever accepted. No invitation code shows up in a URL or a
 *    Location header.
 */

const HOST = "civiscope-live-web-000000000000.europe-west9.run.app";
const ORIGIN = `https://${HOST}`;
const GATEWAY = "https://civiscope-live-gateway-000000000000.europe-west9.run.app";
const INVITE_KEY = randomBytes(32).toString("hex");
const STOP = Math.floor(Date.now() / 1000) + 86_400;
const COOKIE = "__Host-civiscope-live";

function invite(actor) {
  const subject = `${actor}.${STOP - 60}`;
  const signature = createHmac("sha256", Buffer.from(INVITE_KEY, "hex"))
    .update(`civiscope-live:invite:${subject}`)
    .digest("hex");
  return `${subject}.${signature}`;
}

async function freePort() {
  const server = createHttpServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  await new Promise((resolve) => server.close(resolve));
  return port;
}

async function waitFor(port) {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/live-demo`, { redirect: "manual" });
      if (response.status === 200) return;
    } catch {
      // not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`live web did not answer 200 on 127.0.0.1:${port}/live-demo within 60 s`);
}

async function startWeb() {
  const env = {
    LIVE_PUBLIC_ORIGIN: ORIGIN,
    LIVE_GATEWAY_ORIGIN: GATEWAY,
    LIVE_INVITE_KEY: INVITE_KEY,
    LIVE_PROXY_KEY: randomBytes(32).toString("hex"),
    LIVE_STOP_EPOCH: String(STOP),
  };
  if (process.env.LIVE_WEB_IMAGE) {
    const args = ["run", "--detach", "--rm", "--publish", "127.0.0.1::8080"];
    for (const [name, value] of Object.entries(env)) args.push("--env", `${name}=${value}`);
    const id = execFileSync("docker", [...args, process.env.LIVE_WEB_IMAGE], { encoding: "utf8" }).trim();
    const stop = () => execFileSync("docker", ["rm", "--force", id], { stdio: "ignore" });
    try {
      const published = execFileSync("docker", ["port", id, "8080/tcp"], { encoding: "utf8" });
      const port = Number(published.trim().split("\n")[0].split(":").pop());
      await waitFor(port);
      return { port, stop, server: `image ${process.env.LIVE_WEB_IMAGE}` };
    } catch (error) {
      process.stderr.write(execFileSync("docker", ["logs", id], { encoding: "utf8" }));
      stop();
      throw error;
    }
  }
  const directory = process.env.LIVE_WEB_STANDALONE;
  assert(directory, "Set LIVE_WEB_IMAGE to a live web image, or LIVE_WEB_STANDALONE to the directory of a live standalone build");
  const port = await freePort();
  const child = spawn(process.execPath, ["server.js"], {
    cwd: directory,
    env: {
      ...process.env,
      ...env,
      NODE_ENV: "production",
      HOSTNAME: "127.0.0.1",
      PORT: String(port),
      NEXT_PUBLIC_DEMO_RUNNER_ORIGIN: "/api/live",
    },
    stdio: ["ignore", "inherit", "inherit"],
  });
  const stop = () => child.kill();
  try {
    await waitFor(port);
  } catch (error) {
    stop();
    throw error;
  }
  return { port, stop, server: `standalone ${directory}` };
}

async function startTlsFront(upstreamPort, directory) {
  execFileSync("openssl", [
    "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
    "-days", "1", "-subj", `/CN=${HOST}`, "-addext", `subjectAltName=DNS:${HOST}`,
    "-keyout", join(directory, "key.pem"), "-out", join(directory, "cert.pem"),
  ], { stdio: "ignore" });
  const options = {
    key: readFileSync(join(directory, "key.pem")),
    cert: readFileSync(join(directory, "cert.pem")),
  };
  // Decrypts and passes the bytes on: no header is added, removed or rewritten here.
  const server = createTlsServer(options, (socket) => {
    const upstream = connect(upstreamPort, "127.0.0.1");
    const close = () => {
      socket.destroy();
      upstream.destroy();
    };
    socket.on("error", close);
    upstream.on("error", close);
    socket.pipe(upstream).pipe(socket);
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return server;
}

const JOB = "a".repeat(32);
const SHARED = `/live-demo?job=${JOB}&v=2`;
const tokens = [];

function code(actor) {
  const token = invite(actor);
  tokens.push(token);
  return token;
}

function wrongCode(actor) {
  const token = `${actor}.${STOP - 60}.${"0".repeat(64)}`;
  tokens.push(token);
  return token;
}

function watch(page) {
  const seen = { writes: [], urls: [], locations: [] };
  page.on("request", (request) => {
    seen.urls.push(request.url());
    if (request.method() !== "GET" && new URL(request.url()).pathname.startsWith("/api/live/")) {
      seen.writes.push(request);
    }
  });
  page.on("response", (response) => {
    const location = response.headers().location;
    if (location) seen.locations.push(location);
  });
  return seen;
}

async function describe(request) {
  const response = await request.response();
  const headers = await request.allHeaders();
  let detail = null;
  if (response && response.status() !== 303) {
    detail = await response.json().then((body) => body.detail, () => null);
  }
  return {
    method: request.method(),
    path: new URL(request.url()).pathname,
    kind: request.isNavigationRequest() ? "native form" : request.resourceType(),
    origin: headers.origin ?? null,
    status: response?.status() ?? null,
    location: response?.headers().location ?? null,
    detail,
  };
}

async function hasSession(context) {
  return (await context.cookies(ORIGIN)).some((cookie) => cookie.name === COOKIE);
}

async function noReferrer(page) {
  await page.evaluate(() => {
    const meta = document.createElement("meta");
    meta.name = "referrer";
    meta.content = "no-referrer";
    document.head.append(meta);
  });
}

async function submitNative(page, token) {
  await page.fill('input[name="invite"]', token);
  // Focusing the input can start a smooth scroll. The click retry timer can stall with JS off.
  const [response] = await Promise.all([
    page.waitForResponse((item) => new URL(item.url()).pathname === "/api/live/session"),
    page.locator('form[action="/api/live/session"] button[type="submit"]').press("Enter"),
  ]);
  await page.waitForLoadState("load");
  return response;
}

async function hydrated(page) {
  // Before hydration a click submits natively, so wait until React owns the form.
  await page.waitForFunction(() => {
    const form = document.querySelector('form[action="/api/live/session"]');
    return Boolean(form) && Object.keys(form).some((key) => key.startsWith("__reactProps"));
  });
}

async function submitWithFetch(page, token) {
  await hydrated(page);
  await page.fill('input[name="invite"]', token);
  const [response] = await Promise.all([
    page.waitForResponse((item) => new URL(item.url()).pathname === "/api/live/session"),
    page.click('form[action="/api/live/session"] button[type="submit"]'),
  ]);
  return response;
}

async function pageWrites(page) {
  // Same mechanism as runnerRequest in components/live-public-web.tsx.
  return page.evaluate(async () => {
    const calls = [
      ["POST", "/api/live/v1/demo/jobs", { mode: "live", url: "https://www.gov.uk/" }],
      ["DELETE", `/api/live/v1/demo/jobs/${"0".repeat(32)}`, null],
    ];
    const results = [];
    for (const [method, path, body] of calls) {
      const response = await fetch(path, {
        method,
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
      });
      results.push({ method, status: response.status, detail: (await response.json()).detail });
    }
    return results;
  });
}

function assertSignedInOn(page, label) {
  const url = new URL(page.url());
  assert.deepEqual(
    [url.pathname, url.searchParams.get("job"), url.searchParams.get("v"), url.searchParams.get("access")],
    ["/live-demo", JOB, "2", null],
    `${label}: landed on ${url.pathname}${url.search}`
  );
}

function direct(tlsPort, headers) {
  const body = new URLSearchParams({ invite: code("c".repeat(32)) }).toString();
  return new Promise((resolve, reject) => {
    const request = httpsRequest({
      host: "127.0.0.1",
      port: tlsPort,
      servername: HOST,
      rejectUnauthorized: false,
      method: "POST",
      path: "/api/live/session",
      headers: {
        host: HOST,
        "content-type": "application/x-www-form-urlencoded",
        "content-length": Buffer.byteLength(body),
        ...headers,
      },
    }, (response) => {
      const chunks = [];
      response.on("data", (chunk) => chunks.push(chunk));
      response.on("end", () => {
        const text = Buffer.concat(chunks).toString();
        resolve({
          status: response.statusCode,
          detail: response.statusCode === 303 ? null : JSON.parse(text).detail,
          cookie: (response.headers["set-cookie"] ?? []).some((item) => item.startsWith(`${COOKIE}=`)),
        });
      });
    });
    request.on("error", reject);
    request.end(body);
  });
}

const scratch = mkdtempSync(join(tmpdir(), "civiscope-live-origin-"));
const web = await startWeb();
const front = await startTlsFront(web.port, scratch);
const tlsPort = front.address().port;
const browser = await chromium.launch({
  args: [`--host-resolver-rules=MAP ${HOST} 127.0.0.1:${tlsPort}`],
});
const evidence = { server: web.server, origin: ORIGIN, browser: browser.version() };
const watched = [];

try {
  // 1. Native form, JavaScript off.
  const native = await browser.newContext({ ignoreHTTPSErrors: true, javaScriptEnabled: false });
  const nativePage = await native.newPage();
  const nativeSeen = watch(nativePage);
  watched.push(nativeSeen);
  const landing = await nativePage.goto(`${ORIGIN}${SHARED}`);
  assert.equal(landing.status(), 200);
  evidence.served_referrer_policy = landing.headers()["referrer-policy"];
  assert.equal(evidence.served_referrer_policy, "same-origin");
  assert.equal(await nativePage.evaluate(() => document.referrer === "" && window.isSecureContext), true);

  const wrong = await submitNative(nativePage, wrongCode("b".repeat(32)));
  assert.equal(wrong.status(), 303);
  assert.equal(new URL(nativePage.url()).searchParams.get("access"), "invalid");
  assert.equal(new URL(nativePage.url()).searchParams.get("job"), JOB);
  assert.match(await nativePage.locator('[role="alert"]').innerText(), /invalid or expired/);
  assert.equal(await hasSession(native), false);

  await nativePage.goto(`${ORIGIN}${SHARED}`);
  const signIn = await submitNative(nativePage, code("a".repeat(32)));
  if (signIn.status() !== 303) {
    assert.fail(`native sign-in answered ${signIn.status()} ${await signIn.text()}, expected a 303 redirect`);
  }
  assert.equal(signIn.headers()["referrer-policy"], "same-origin");
  await nativePage.locator("#live-hero-title").waitFor();
  assert.equal(await nativePage.locator('input[name="invite"]').count(), 0);
  assertSignedInOn(nativePage, "native sign-in");
  const session = (await native.cookies(ORIGIN)).find((cookie) => cookie.name === COOKIE);
  assert(session, "the native sign-in stored no session cookie");
  assert.deepEqual([session.secure, session.httpOnly, session.sameSite], [true, true, "Strict"]);
  evidence.native_requests = await Promise.all(nativeSeen.writes.map(describe));
  assert.deepEqual(evidence.native_requests.map((item) => [item.kind, item.origin, item.status]), [
    ["native form", ORIGIN, 303],
    ["native form", ORIGIN, 303],
  ]);

  // The same native form from a no-referrer document must still be refused.
  const strict = await browser.newContext({ ignoreHTTPSErrors: true, javaScriptEnabled: false });
  const strictPage = await strict.newPage();
  const strictSeen = watch(strictPage);
  watched.push(strictSeen);
  await strictPage.goto(`${ORIGIN}${SHARED}`);
  await noReferrer(strictPage);
  const refused = await submitNative(strictPage, code("d".repeat(32)));
  assert.equal(refused.status(), 403);
  assert.equal((await refused.json()).detail, "invalid_origin");
  assert.equal(await hasSession(strict), false);
  evidence.no_referrer_native_requests = await Promise.all(strictSeen.writes.map(describe));
  assert.deepEqual(evidence.no_referrer_native_requests.map((item) => [item.kind, item.origin]), [
    ["native form", "null"],
  ]);

  // 2. fetch sign-in, JavaScript on.
  const scripted = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await scripted.newPage();
  const scriptedSeen = watch(page);
  watched.push(scriptedSeen);
  await page.goto(`${ORIGIN}${SHARED}`);
  const fetchWrong = await submitWithFetch(page, wrongCode("e".repeat(32)));
  assert.equal(fetchWrong.status(), 303);
  await page.locator('[role="alert"]', { hasText: "invalid or expired" }).waitFor();
  await page.waitForFunction(
    () => document.activeElement?.id === "live-invite",
    undefined,
    { timeout: 3000 },
  );
  assert.equal(await page.locator("#live-invite").getAttribute("aria-invalid"), "true");
  assert.equal(await page.locator("#live-invite").getAttribute("aria-describedby"), "live-invite-error");
  assert.equal(new URL(page.url()).pathname + new URL(page.url()).search, SHARED);
  assert.equal(await hasSession(scripted), false);

  const fetchSignIn = await submitWithFetch(page, code("f".repeat(32)));
  assert.equal(fetchSignIn.status(), 303);
  await page.locator("#live-hero-title").waitFor();
  assertSignedInOn(page, "fetch sign-in");
  assert.equal(await hasSession(scripted), true);

  // Past the origin check the proxy asks the metadata server for a gateway token, and there is
  // none here: 503 live_backend_unavailable is the expected answer, 403 would be the bug.
  evidence.page_writes = await pageWrites(page);
  for (const result of evidence.page_writes) {
    assert.deepEqual([result.status, result.detail], [503, "live_backend_unavailable"], result.method);
  }
  evidence.fetch_requests = await Promise.all(scriptedSeen.writes.map(describe));
  assert.deepEqual(evidence.fetch_requests.map((item) => [item.kind, item.path, item.origin]), [
    ["fetch", "/api/live/session", ORIGIN],
    ["fetch", "/api/live/session", ORIGIN],
    ["fetch", "/api/live/v1/demo/jobs", ORIGIN],
    ["fetch", `/api/live/v1/demo/jobs/${"0".repeat(32)}`, ORIGIN],
  ]);

  // fetch from a no-referrer document. Chromium 149 still sends the exact Origin there, but the
  // spec says null, so only the invariant is asserted: anything but the exact Origin gets 403.
  const loose = await browser.newContext({ ignoreHTTPSErrors: true });
  const loosePage = await loose.newPage();
  const looseSeen = watch(loosePage);
  watched.push(looseSeen);
  await loosePage.goto(`${ORIGIN}${SHARED}`);
  await hydrated(loosePage);
  await noReferrer(loosePage);
  await submitWithFetch(loosePage, code("9".repeat(32)));
  const [looseSession] = await Promise.all(looseSeen.writes.map(describe));
  evidence.no_referrer_fetch_session = looseSession;
  if (looseSession.origin === ORIGIN) {
    await loosePage.locator("#live-hero-title").waitFor();
    assert.equal(await hasSession(loose), true);
  } else {
    assert.deepEqual([looseSession.status, looseSession.detail], [403, "invalid_origin"]);
    assert.equal(await hasSession(loose), false);
  }

  // 3. Direct requests: only the exact origin gets a session.
  evidence.direct = {
    exact: await direct(tlsPort, { origin: ORIGIN }),
    null: await direct(tlsPort, { origin: "null" }),
    null_same_site_fetch: await direct(tlsPort, { origin: "null", "sec-fetch-site": "same-origin" }),
    missing: await direct(tlsPort, {}),
    foreign: await direct(tlsPort, { origin: "https://civiscope-live-web-000000000001.europe-west9.run.app" }),
    plain_http: await direct(tlsPort, { origin: `http://${HOST}` }),
  };
  assert.deepEqual(evidence.direct.exact, { status: 303, detail: null, cookie: true });
  for (const name of ["null", "null_same_site_fetch", "missing", "foreign", "plain_http"]) {
    assert.deepEqual(evidence.direct[name], { status: 403, detail: "invalid_origin", cookie: false }, name);
  }

  // No write without the exact Origin was ever accepted, and no code leaked into a URL.
  for (const seen of watched) {
    for (const request of await Promise.all(seen.writes.map(describe))) {
      if (request.origin !== ORIGIN) {
        assert.deepEqual([request.status, request.detail], [403, "invalid_origin"], JSON.stringify(request));
      }
    }
    for (const value of [...seen.urls, ...seen.locations]) {
      for (const token of tokens) {
        assert(!value.includes(token) && !value.includes(token.split(".")[2]), `invitation code in ${value}`);
      }
    }
  }

  console.log(JSON.stringify(evidence, null, 2));
  if (process.env.LIVE_ORIGIN_EVIDENCE) {
    writeFileSync(process.env.LIVE_ORIGIN_EVIDENCE, `${JSON.stringify(evidence, null, 2)}\n`);
  }
  console.log("Live invitation sign-in and origin checks PASSED.");
} finally {
  await browser.close();
  front.close();
  web.stop();
  rmSync(scratch, { recursive: true, force: true });
}
