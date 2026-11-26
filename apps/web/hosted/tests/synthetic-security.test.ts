import assert from "node:assert/strict";
import { test } from "node:test";

import { syntheticCsp, syntheticSecurity } from "../lib/synthetic-security.ts";

const origin = "https://synthetic.example";
const frame = "https://auth.example";
const env = {
  HOSTED_SYNTHETIC_ORIGIN: origin,
  HOSTED_WEB_ORIGIN: origin,
  HOSTED_READ_ONLY_ORIGIN: "https://reader.example",
  HOSTED_FIREBASE_AUTH_DOMAIN: "auth.example",
  HOSTED_SYNTHETIC_AUTH_ORIGINS: JSON.stringify({
    frame, script: ["https://script.example"], connect: ["https://connect.example"],
  }),
};

test("keeps a deployment without a synthetic policy in its original mode", () => {
  assert.equal(syntheticSecurity({ HOSTED_WEB_ORIGIN: "https://reader.example" }), null);
});

test("requires an exact synthetic site, separate read-only origin and matching helper frame", () => {
  for (const change of [
    { HOSTED_SYNTHETIC_ORIGIN: undefined },
    { HOSTED_WEB_ORIGIN: "https://other.example" },
    { HOSTED_READ_ONLY_ORIGIN: origin },
    { HOSTED_FIREBASE_AUTH_DOMAIN: "other.example" },
    { HOSTED_SYNTHETIC_AUTH_ORIGINS: undefined },
  ]) assert.equal(syntheticSecurity({ ...env, ...change }), "invalid");
});

test("rejects wildcard, path, directive and scheme sources", () => {
  for (const source of ["https://*.example", "https://script.example/path", "https://host.example;", "http://host.example", "*"]) {
    for (const list of ["connect", "script"]) {
      assert.equal(syntheticSecurity({
        ...env, HOSTED_SYNTHETIC_AUTH_ORIGINS: JSON.stringify({ frame, script: [], connect: [], [list]: [source] }),
      }), "invalid");
    }
  }
});

test("builds an enforced policy from exact sources and the response nonce", () => {
  const policy = syntheticSecurity(env);
  assert(policy && policy !== "invalid");
  assert.equal(policy.host, "synthetic.example");
  const csp = syntheticCsp(policy, "some-nonce");
  assert(csp.includes("script-src 'self' 'nonce-some-nonce' https://script.example;"));
  assert(csp.includes("connect-src 'self' https://connect.example;"));
  assert(csp.includes("frame-src https://auth.example;"));
  assert(!/unsafe-inline|unsafe-eval|strict-dynamic|\*/.test(csp));
});
