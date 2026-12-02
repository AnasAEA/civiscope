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
const pair1 = generateKeyPairSync("rsa", { modulusLength: 2048 });
const pair2 = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk1 = { ...pair1.publicKey.export({ format: "jwk" }), kid: "key-1" };
const jwk2 = { ...pair2.publicKey.export({ format: "jwk" }), kid: "key-2" };

function makeJwt(
  payload: Record<string, unknown>,
  header: Record<string, unknown> = { alg: "RS256", kid: "key-1" },
  key = pair1.privateKey
) {
  const h = Buffer.from(JSON.stringify(header)).toString("base64url");
  const p = Buffer.from(JSON.stringify(payload)).toString("base64url");
  const sig = sign("RSA-SHA256", Buffer.from(`${h}.${p}`), key).toString("base64url");
  return `${h}.${p}.${sig}`;
}

test("verifyFirebaseLiveToken accepts valid RS256 token and returns deterministic actor and exp", async () => {
  const now = Math.floor(Date.now() / 1000);
  const exp = now + 600;
  const token = makeJwt({
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "firebase-user-uid-12345",
    iat: now - 10,
    auth_time: now - 10,
    exp,
    email_verified: true,
  });
  const verified = await verifyFirebaseLiveToken(
    token,
    PROJECT,
    async () => new Map([["key-1", jwk1]])
  );
  assert.deepEqual(verified, { actor: firebaseActorId("firebase-user-uid-12345"), exp });
  assert.match(verified!.actor, /^[a-f0-9]{32}$/);
});

test("verifyFirebaseLiveToken retries JWKS fetch once on key rotation (unknown kid)", async () => {
  const now = Math.floor(Date.now() / 1000);
  const calls: boolean[] = [];
  const token = makeJwt(
    {
      iss: `https://securetoken.google.com/${PROJECT}`,
      aud: PROJECT,
      sub: "rotated-key-user-99",
      iat: now - 5,
      exp: now + 300,
      email_verified: true,
    },
    { alg: "RS256", kid: "key-2" },
    pair2.privateKey
  );
  const verified = await verifyFirebaseLiveToken(token, PROJECT, async (force = false) => {
    calls.push(force);
    return force ? new Map([["key-2", jwk2]]) : new Map([["key-1", jwk1]]);
  });
  assert.deepEqual(calls, [false, true]);
  assert.equal(verified?.actor, firebaseActorId("rotated-key-user-99"));
});

test("verifyFirebaseLiveToken rejects expired, wrong iss/aud/alg, future auth_time, unverified email, and tampered tokens", async () => {
  const now = Math.floor(Date.now() / 1000);
  const base = {
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "firebase-user-uid-12345",
    iat: now - 10,
    auth_time: now - 10,
    exp: now + 600,
    email_verified: true,
  };
  const loader = async () => new Map([["key-1", jwk1]]);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, exp: now - 5 }), PROJECT, loader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, aud: "wrong-project" }), PROJECT, loader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, iss: "https://evil.example" }), PROJECT, loader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, auth_time: now + 900 }), PROJECT, loader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt({ ...base, email_verified: false }), PROJECT, loader), null);
  assert.equal(await verifyFirebaseLiveToken(makeJwt(base, { alg: "HS256", kid: "key-1" }), PROJECT, loader), null);
  const valid = makeJwt(base);
  assert.equal(await verifyFirebaseLiveToken(valid.slice(0, -4) + "AAAA", PROJECT, loader), null);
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
