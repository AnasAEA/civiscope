import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { test } from "node:test";

import { firebaseActorId, verifyFirebaseLiveToken } from "./live-hosted-session.ts";

const PROJECT = "civiscope-citizen-2026-anas";
const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = { ...publicKey.export({ format: "jwk" }), kid: "key-1" };
const jwksLoader = async () => new Map([["key-1", jwk]]);

function makeJwt(payload: Record<string, unknown>, header: Record<string, unknown> = { alg: "RS256", kid: "key-1" }) {
  const h = Buffer.from(JSON.stringify(header)).toString("base64url");
  const p = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const sig = sign("RSA-SHA256", Buffer.from(`${h}.${p}`), privateKey).toString("base64url");
  return `${h}.${p}.${sig}`;
}

test("verifyFirebaseLiveToken accepts valid RS256 Firebase token and derives deterministic 32-hex actor", async () => {
  const now = Math.floor(Date.now() / 1000);
  const token = makeJwt({
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "firebase-user-uid-12345",
    iat: now - 10,
    exp: now + 600,
    email_verified: true,
  });
  const actor = await verifyFirebaseLiveToken(token, PROJECT, jwksLoader);
  assert.equal(actor, firebaseActorId("firebase-user-uid-12345"));
  assert.match(actor!, /^[a-f0-9]{32}$/);
});

test("verifyFirebaseLiveToken rejects expired, wrong-audience, unverified-email, and tampered tokens", async () => {
  const now = Math.floor(Date.now() / 1000);
  const base = {
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "firebase-user-uid-12345",
    iat: now - 10,
    exp: now + 600,
    email_verified: true,
  };
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, exp: now - 5 }), PROJECT, jwksLoader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, aud: "wrong-project" }), PROJECT, jwksLoader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, email_verified: false }), PROJECT, jwksLoader), null);
  const valid = makeJwt(base);
  const tampered = valid.slice(0, -4) + "AAAA";
  assert.equal(await verifyFirebaseLiveToken(tampered, PROJECT, jwksLoader), null);
});
