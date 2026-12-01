import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { request as httpRequest } from "node:http";
import { setTimeout as delay } from "node:timers/promises";

const PORT = 13105;
const CITIZEN_ROUTES = ["/register", "/login", "/recover", "/account/action", "/dashboard", "/admin"];
const UUID = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";

function sendRequest(path, { method = "GET", headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = httpRequest(
      { hostname: "127.0.0.1", port: PORT, path, method, headers },
      (res) => {
        const chunks = [];
        res.on("data", (c) => chunks.push(c));
        res.on("end", () => {
          resolve({
            status: res.statusCode,
            headers: res.headers,
            text: Buffer.concat(chunks).toString("utf8"),
          });
        });
      },
    );
    req.on("error", reject);
    if (body) req.write(body);
    req.end();
  });
}

async function waitForHealth() {
  for (let i = 0; i < 60; i++) {
    try {
      const res = await sendRequest("/healthz");
      if (res.status === 200) return;
    } catch {
      // retry
    }
    await delay(200);
  }
  throw new Error("Timed out waiting for hosted Next server");
}

function startServer(env) {
  return spawn(
    process.execPath,
    ["node_modules/next/dist/bin/next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(PORT)],
    { cwd: process.cwd(), env: { ...process.env, ...env }, stdio: "pipe" },
  );
}

// 1. Hosted citizen mode with synthetic nonce CSP build
const hostedEnv = {
  HOSTED_CITIZEN_ENABLED: "true",
  HOSTED_WORKSPACE_WRITES_ENABLED: "true",
  HOSTED_SYNTHETIC_ORIGIN: "https://citizen.example",
  HOSTED_WEB_ORIGIN: "https://citizen.example",
  HOSTED_READ_ONLY_ORIGIN: "https://reader.example",
  HOSTED_PRIVATE_API_ORIGIN: "https://api.citizen.example",
  HOSTED_WORKLOAD_AUDIENCE: "https://api.citizen.example",
  HOSTED_FIREBASE_PROJECT_ID: "civiscope-citizen-test",
  HOSTED_FIREBASE_AUTH_DOMAIN: "citizen.firebaseapp.com",
  HOSTED_FIREBASE_WEB_API_KEY: "test-api-key",
  HOSTED_SYNTHETIC_AUTH_ORIGINS: JSON.stringify({
    frame: "https://citizen.firebaseapp.com",
    script: ["https://apis.google.com"],
    connect: ["https://identitytoolkit.googleapis.com", "https://securetoken.googleapis.com"],
  }),
};

let server = startServer(hostedEnv);
try {
  await waitForHealth();
  for (const route of CITIZEN_ROUTES) {
    const r1 = await sendRequest(route, { headers: { Host: "citizen.example" } });
    const r2 = await sendRequest(route, { headers: { Host: "citizen.example" } });
    assert.equal(r1.status, 200, `Expected 200 on ${route} with matching Host`);
    const csp1 = String(r1.headers["content-security-policy"] ?? "");
    const csp2 = String(r2.headers["content-security-policy"] ?? "");
    const nonce1 = csp1.match(/'nonce-([^']+)'/)?.[1];
    const nonce2 = csp2.match(/'nonce-([^']+)'/)?.[1];
    assert(nonce1 && nonce2 && nonce1 !== nonce2, `Expected distinct per-request nonces on ${route}`);
    assert(!/unsafe-inline|unsafe-eval|\*/.test(csp1), `Disallowed CSP directive on ${route}: ${csp1}`);
    assert(csp1.includes("frame-src https://citizen.firebaseapp.com"), `Missing frame-src on ${route}`);
    assert.equal(r1.headers["cross-origin-opener-policy"], "same-origin-allow-popups", `COOP on ${route}`);
    assert.equal(r1.headers["referrer-policy"], "no-referrer", `Referrer-Policy on ${route}`);
    assert.equal(r1.headers["x-content-type-options"], "nosniff", `nosniff on ${route}`);
    assert.equal(r1.headers["cache-control"], "no-store", `Cache-Control on ${route}`);

    const wrongHost = await sendRequest(route, { headers: { Host: "evil.example" } });
    assert.equal(wrongHost.status, 404, `Expected 404 on ${route} with wrong Host`);
  }

  // Same-origin proxy mutation protections (POST and PUT)
  const crossOriginPost = await sendRequest("/api/workspace/me/registration", {
    method: "POST",
    headers: {
      Host: "citizen.example",
      Origin: "https://evil.example",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ terms_version: "2026-12-01", locale: "en" }),
  });
  assert.equal(crossOriginPost.status, 403);
  assert.equal(JSON.parse(crossOriginPost.text).detail, "Request origin is not allowed");

  const crossOriginPut = await sendRequest(`/api/workspace/me/follows/${UUID}`, {
    method: "PUT",
    headers: {
      Host: "citizen.example",
      Origin: "https://evil.example",
    },
  });
  assert.equal(crossOriginPut.status, 403);
  assert.equal(JSON.parse(crossOriginPut.text).detail, "Request origin is not allowed");

  // Unsigned emulator JWT must be rejected in hosted citizen mode
  const unsignedToken = await sendRequest("/api/workspace/me", {
    headers: {
      Host: "citizen.example",
      Authorization: "Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiJ1In0.",
    },
  });
  assert.equal(unsignedToken.status, 401);
  assert.equal(JSON.parse(unsignedToken.text).detail, "Valid sign-in required");

  // Hosted default: Google-only pages, and registration closed without HOSTED_REGISTRATION_ENABLED
  const page = async (route) => (await sendRequest(route, { headers: { Host: "citizen.example" } })).text;
  const login = await page("/login");
  assert(login.includes("Continue with Google"), "Google sign-in on /login");
  assert(!/type="password"|type="email"|Forgot password/.test(login), "No password form on hosted /login by default");
  const register = await page("/register");
  assert(register.includes("No new accounts right now"), "Closed registration on hosted /register");
  assert(!/type="password"|type="email"|Continue with Google/.test(register), "No sign-up controls while closed");
  const recover = await page("/recover");
  assert(recover.includes('href="https://accounts.google.com/signin/recovery"'), "Google Account recovery link");
  assert(!/type="password"|type="email"|Send password reset link/.test(recover), "No reset form on hosted /recover");

  console.log("Hosted citizen CSP, Host, Origin, COOP, Referrer-Policy, token and Google-only checks PASSED.");
} finally {
  server.kill("SIGTERM");
  await delay(500);
}

// 1b. Same hosted service with password sign-in and registration switched on: the full forms
// come back under the same nonce CSP.
server = startServer({
  ...hostedEnv,
  HOSTED_PASSWORD_AUTH_ENABLED: "true",
  HOSTED_REGISTRATION_ENABLED: "true",
});
try {
  await waitForHealth();
  const expectations = {
    "/login": ['id="login-password"', "Continue with Google"],
    "/register": ['id="reg-password"', "Continue with Google (recommended)"],
    "/recover": ['id="recover-email"'],
  };
  for (const [route, needles] of Object.entries(expectations)) {
    const res = await sendRequest(route, { headers: { Host: "citizen.example" } });
    assert.equal(res.status, 200, `Expected 200 on ${route}`);
    assert(/'nonce-[^']+'/.test(String(res.headers["content-security-policy"] ?? "")), `Nonce CSP on ${route}`);
    for (const needle of needles) assert(res.text.includes(needle), `Expected ${needle} on ${route}`);
  }
  console.log("Hosted citizen full-provider pages under nonce CSP PASSED.");
} finally {
  server.kill("SIGTERM");
  await delay(500);
}

// 1c. The D2 web revision (Google-only, writes and registration on). The runbook checks the
// canonical /register for these strings right after promotion, because on a Cloud Run tag
// hostname Host enforcement answers 404 for every page and only /readyz gets through.
server = startServer({
  ...hostedEnv,
  HOSTED_PASSWORD_AUTH_ENABLED: "false",
  HOSTED_REGISTRATION_ENABLED: "true",
});
try {
  await waitForHealth();
  const register = await sendRequest("/register", { headers: { Host: "citizen.example" } });
  assert.equal(register.status, 200);
  assert(/'nonce-[^']+'/.test(String(register.headers["content-security-policy"] ?? "")), "Nonce CSP on /register");
  assert(register.text.includes('id="reg-locale"'), "Open Google registration on canonical /register");
  assert(register.text.includes("Continue with Google"), "Google button on canonical /register");
  assert(!/No new accounts right now|type="password"|type="email"/.test(register.text), "No closed card or password form");

  const tagHost = { Host: "d2-write-check---citizen-web-test.a.run.app" };
  const tagRegister = await sendRequest("/register", { headers: tagHost });
  assert.equal(tagRegister.status, 404, "Pages stay behind exact Host enforcement on a tag hostname");
  assert.equal(tagRegister.text, "", "The Host refusal has no page body");
  const tagReady = await sendRequest("/readyz", { headers: tagHost });
  assert([200, 503].includes(tagReady.status), `/readyz answers on a tag hostname, got ${tagReady.status}`);
  assert(["ok", "unavailable"].includes(JSON.parse(tagReady.text).status), "/readyz is the readiness route itself");
  console.log("Hosted D2 registration page and tag-hostname behaviour PASSED.");
} finally {
  server.kill("SIGTERM");
  await delay(500);
}

// 2. Default public reader mode (no citizen flags) returns 404 on all citizen routes
server = startServer({
  HOSTED_CITIZEN_ENABLED: "",
  HOSTED_WORKSPACE_ENABLED: "",
  HOSTED_SYNTHETIC_ORIGIN: "",
  HOSTED_READ_ONLY_ORIGIN: "",
  HOSTED_SYNTHETIC_AUTH_ORIGINS: "",
});
try {
  await waitForHealth();
  for (const route of CITIZEN_ROUTES) {
    const res = await sendRequest(route);
    assert.equal(res.status, 404, `Expected 404 in default mode on ${route}`);
  }
  console.log("Default public reader isolation (404 on all citizen routes) PASSED.");
} finally {
  server.kill("SIGTERM");
}
