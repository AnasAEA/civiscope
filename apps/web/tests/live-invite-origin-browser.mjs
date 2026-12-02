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
 * 1. The page as served: Referrer-Policy same-origin, the native invitation form sends the
 *    exact Origin, the session cookie is set, and in-page fetch writes pass the origin check.
 * 2. The same form in a document whose policy is no-referrer (what 7e8837c served): Chromium
 *    sends `Origin: null` and /api/live still answers 403 invalid_origin.
 * 3. Direct requests with a null, missing or foreign Origin are all refused.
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

function watchWrites(page) {
  const writes = [];
  page.on("request", (request) => {
    if (request.method() !== "GET" && new URL(request.url()).pathname.startsWith("/api/live/")) {
      writes.push(request);
    }
  });
  return writes;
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
    detail,
  };
}

async function submitInvite(page, token) {
  await page.fill('input[name="invite"]', token);
  const [response] = await Promise.all([
    page.waitForResponse((item) => new URL(item.url()).pathname === "/api/live/session"),
    page.click('form[action="/api/live/session"] button[type="submit"]'),
  ]);
  await page.waitForLoadState("load");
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

function direct(tlsPort, headers) {
  const body = new URLSearchParams({ invite: invite("c".repeat(32)) }).toString();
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

try {
  // 1. The page as the release serves it.
  const served = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await served.newPage();
  const writes = watchWrites(page);
  const landing = await page.goto(`${ORIGIN}/live-demo`);
  assert.equal(landing.status(), 200);
  evidence.served_referrer_policy = landing.headers()["referrer-policy"];
  assert.equal(evidence.served_referrer_policy, "same-origin");
  assert.equal(await page.evaluate(() => document.referrer === "" && window.isSecureContext), true);

  const signIn = await submitInvite(page, invite("a".repeat(32)));
  if (signIn.status() !== 303) {
    assert.fail(`sign-in answered ${signIn.status()} ${await signIn.text()}, expected a 303 redirect`);
  }
  assert.equal(signIn.headers()["referrer-policy"], "same-origin");
  await page.locator("#live-hero-title").waitFor();
  assert.equal(new URL(page.url()).pathname, "/live-demo");
  assert.equal(await page.locator('input[name="invite"]').count(), 0);
  const session = (await served.cookies(ORIGIN)).find((cookie) => cookie.name === COOKIE);
  assert(session, "the session cookie was not stored");
  assert.deepEqual([session.secure, session.httpOnly, session.sameSite], [true, true, "Strict"]);

  // Past the origin check the proxy asks the metadata server for a gateway token, and there is
  // none here: 503 live_backend_unavailable is the expected answer, 403 would be the bug.
  evidence.served_page_writes = await pageWrites(page);
  for (const result of evidence.served_page_writes) {
    assert.deepEqual([result.status, result.detail], [503, "live_backend_unavailable"], result.method);
  }
  evidence.served_requests = await Promise.all(writes.map(describe));
  assert.equal(evidence.served_requests.length, 3);
  for (const request of evidence.served_requests) {
    assert.equal(request.origin, ORIGIN, `${request.kind} ${request.method} ${request.path}`);
  }
  assert.equal(evidence.served_requests[0].kind, "native form");

  // 2. The same native form from a no-referrer document must still be refused.
  const strict = await browser.newContext({ ignoreHTTPSErrors: true });
  const strictPage = await strict.newPage();
  const strictWrites = watchWrites(strictPage);
  await strictPage.goto(`${ORIGIN}/live-demo`);
  await strictPage.evaluate(() => {
    const meta = document.createElement("meta");
    meta.name = "referrer";
    meta.content = "no-referrer";
    document.head.append(meta);
  });
  const refused = await submitInvite(strictPage, invite("b".repeat(32)));
  assert.equal(refused.status(), 403);
  assert.equal((await refused.json()).detail, "invalid_origin");
  assert.equal((await strict.cookies(ORIGIN)).some((cookie) => cookie.name === COOKIE), false);
  // Also record what Chromium sends for fetch writes from such a document, with a valid session.
  await strict.addCookies([{ ...session, sameSite: "Strict" }]);
  await strictPage.goto(`${ORIGIN}/live-demo`);
  await strictPage.evaluate(() => {
    const meta = document.createElement("meta");
    meta.name = "referrer";
    meta.content = "no-referrer";
    document.head.append(meta);
  });
  evidence.no_referrer_page_writes = await pageWrites(strictPage);
  evidence.no_referrer_requests = await Promise.all(strictWrites.map(describe));
  assert.equal(evidence.no_referrer_requests[0].kind, "native form");
  assert.equal(evidence.no_referrer_requests[0].origin, "null");
  for (const request of evidence.no_referrer_requests) {
    if (request.origin !== ORIGIN) {
      assert.deepEqual([request.status, request.detail], [403, "invalid_origin"], JSON.stringify(request));
    }
  }

  // 3. Direct requests: only the exact origin gets a session.
  evidence.direct = {
    exact: await direct(tlsPort, { origin: ORIGIN }),
    null: await direct(tlsPort, { origin: "null" }),
    null_same_site_fetch: await direct(tlsPort, { origin: "null", "sec-fetch-site": "same-origin" }),
    missing: await direct(tlsPort, {}),
    foreign: await direct(tlsPort, { origin: "https://civiscope-live-web-000000000001.europe-west9.run.app" }),
  };
  assert.deepEqual(evidence.direct.exact, { status: 303, detail: null, cookie: true });
  for (const name of ["null", "null_same_site_fetch", "missing", "foreign"]) {
    assert.deepEqual(evidence.direct[name], { status: 403, detail: "invalid_origin", cookie: false }, name);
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
