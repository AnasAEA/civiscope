import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import test from "node:test";

import { deleteApp, initializeApp } from "firebase/app";
import { connectAuthEmulator, inMemoryPersistence, initializeAuth, validatePassword, type Auth } from "firebase/auth";

import { passwordPolicyError, passwordPolicyHint } from "../lib/citizen-password.ts";

// The effective policy Firebase returned for the citizen project after Require was set (29 Nov 2026).
const LIVE_POLICY = JSON.parse(readFileSync(new URL("./firebase-password-policy.json", import.meta.url), "utf8"));

// Serves the policy the way the Auth endpoint does, so the real SDK check runs against it.
async function withPolicy(policy: unknown, run: (auth: Auth) => Promise<void>): Promise<number> {
  let policyRequests = 0;
  const server = createServer((req, res) => {
    if (req.url?.includes("/v2/passwordPolicy")) {
      policyRequests += 1;
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(policy));
      return;
    }
    res.writeHead(404, { "Content-Type": "application/json" });
    res.end("{}");
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  assert(address && typeof address === "object");
  const app = initializeApp(
    { apiKey: "demo-civiscope-api-key", authDomain: "localhost", projectId: "demo-civiscope" },
    `password-policy-${Date.now()}-${Math.random()}`,
  );
  const auth = initializeAuth(app, { persistence: inMemoryPersistence });
  connectAuthEmulator(auth, `http://127.0.0.1:${address.port}`, { disableWarnings: true });
  try {
    await run(auth);
  } finally {
    await deleteApp(app);
    await new Promise((resolve) => server.close(resolve));
  }
  return policyRequests;
}

const PHRASES: Record<string, string> = {
  "min length": "be at least 12 characters long",
  "max length": "be at most 4096 characters long",
  uppercase: "include an uppercase letter",
  lowercase: "include a lowercase letter",
  digit: "include a number",
  "supported symbol": "include an allowed symbol",
};

test("the SDK check behind both password forms matches the provider's vectors under the live policy", async () => {
  // Same vectors as the provider record, plus an emoji and the maximum length.
  const vectors: [string, string, string[]][] = [
    ["minimum length", "Abbbbbbbbb7!", []],
    ["one character short", "Abbbbbbbb7!", ["min length"]],
    ["no uppercase", "abbbbbbbbb7!", ["uppercase"]],
    ["no lowercase", "ABBBBBBBBB7!", ["lowercase"]],
    ["no digit", "Abbbbbbbbbc!", ["digit"]],
    ["no symbol", "Abbbbbbbbb7x", ["supported symbol"]],
    ["plus alone fails the supported-symbol check", "Abbbbbbbbb7+", ["supported symbol"]],
    ["space alone fails the supported-symbol check", "Abbbbbbbbb7 ", ["supported symbol"]],
    ["emoji alone fails the supported-symbol check", "Abbbbbbbbb7\u{1F4A1}", ["supported symbol"]],
    ["one character over the maximum", `A7!${"b".repeat(4094)}`, ["max length"]],
    ["only lowercase", "lowercase", ["min length", "uppercase", "digit", "supported symbol"]],
  ];
  for (const symbol of LIVE_POLICY.allowedNonAlphanumericCharacters) {
    vectors.push([`qualifying symbol ${JSON.stringify(symbol)}`, `Abbbbbbbbb7${symbol}`, []]);
  }
  assert.equal(vectors.length, 41);

  const policyRequests = await withPolicy(LIVE_POLICY, async (auth) => {
    for (const [label, candidate, expected] of vectors) {
      const status = await validatePassword(auth, candidate);
      const failures = [];
      if (status.meetsMinPasswordLength === false) failures.push("min length");
      if (status.meetsMaxPasswordLength === false) failures.push("max length");
      if (status.containsUppercaseLetter === false) failures.push("uppercase");
      if (status.containsLowercaseLetter === false) failures.push("lowercase");
      if (status.containsNumericCharacter === false) failures.push("digit");
      if (status.containsNonAlphanumericCharacter === false) failures.push("supported symbol");
      assert.deepEqual(failures, expected, label);
      assert.equal(status.isValid, expected.length === 0, label);

      const message = passwordPolicyError(status);
      if (!expected.length) {
        assert.equal(message, null, label);
        continue;
      }
      assert(message, label);
      for (const failure of expected) assert(message.includes(PHRASES[failure]), `${label}: ${message}`);
      for (const [failure, phrase] of Object.entries(PHRASES)) {
        if (!expected.includes(failure)) assert(!message.includes(phrase), `${label} wrongly lists ${failure}`);
      }
      assert.equal(message.includes("Allowed symbols: ^ $ *"), expected.includes("supported symbol"), label);
    }
  });
  // The SDK caches the policy, so the hint lookup and every submit check share one request.
  assert.equal(policyRequests, 1);
});

test("the hint reads the whole live policy from an empty candidate", async () => {
  await withPolicy(LIVE_POLICY, async (auth) => {
    const status = await validatePassword(auth, "");
    assert.equal(status.isValid, false);
    const hint = passwordPolicyHint(status.passwordPolicy);
    assert.equal(
      hint,
      "Use at least 12 characters, including a lowercase letter, an uppercase letter, a number and a symbol. " +
        `Allowed symbols: ${LIVE_POLICY.allowedNonAlphanumericCharacters.join(" ")}`,
    );
    assert(hint?.endsWith("~ ` -"), "the list ends without a period, since '.' is an allowed symbol");
    assert(!hint?.includes("+"), "plus is not an allowed symbol");
  });
});

test("an unenforced policy adds no hint and no client-side error", async () => {
  const off = { ...LIVE_POLICY, enforcementState: "OFF" };
  await withPolicy(off, async (auth) => {
    const status = await validatePassword(auth, "short");
    assert.equal(status.passwordPolicy.enforcementState, "OFF");
    assert.equal(passwordPolicyHint(status.passwordPolicy), null);
    // Firebase applies its own minimum on signup and reset, and the form maps that error.
    assert.equal(passwordPolicyError(status), null);
  });
});
