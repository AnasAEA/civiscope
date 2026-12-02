import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { test } from "node:test";

import {
  buildLiveCsp,
  firebaseActorId,
  liveFirebaseClientConfig,
  verifyFirebaseLiveToken,
} from "./live-hosted-session.ts";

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

test("liveFirebaseClientConfig reads runtime server env vars and buildLiveCsp scopes Firebase endpoints narrowly", () => {
  assert.equal(liveFirebaseClientConfig({}), null);
  const strictCsp = buildLiveCsp(null);
  assert.ok(strictCsp.includes("connect-src 'self'"));
  assert.equal(strictCsp.includes("identitytoolkit.googleapis.com"), false);

  const cfg = liveFirebaseClientConfig({
    LIVE_FIREBASE_PROJECT_ID: PROJECT,
    LIVE_FIREBASE_API_KEY: "AIzaSyExampleKey12345",
    LIVE_FIREBASE_AUTH_EMULATOR_URL: "https://evil.example:9099", // non-loopback must be ignored
  });
  assert.deepEqual(cfg, {
    projectId: PROJECT,
    apiKey: "AIzaSyExampleKey12345",
    authDomain: `${PROJECT}.firebaseapp.com`,
    emulatorUrl: null,
  });

  const firebaseCsp = buildLiveCsp(cfg);
  assert.ok(firebaseCsp.includes("https://identitytoolkit.googleapis.com"));
  assert.ok(firebaseCsp.includes("https://securetoken.googleapis.com"));
  assert.ok(firebaseCsp.includes("https://apis.google.com"));
  assert.ok(firebaseCsp.includes(`https://${PROJECT}.firebaseapp.com`));
  assert.ok(firebaseCsp.includes("frame-src https://civiscope-citizen-2026-anas.firebaseapp.com https://accounts.google.com"));
  assert.ok(firebaseCsp.includes("frame-ancestors 'none'"));
  assert.equal(firebaseCsp.includes("evil.example"), false);
});
