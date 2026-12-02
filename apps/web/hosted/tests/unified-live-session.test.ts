import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { test } from "node:test";

import {
  classifyUnifiedLiveRoute,
  edgeOriginPolicy,
  firebaseActorId,
  isTrustedCanonicalHost,
  mintUnifiedSessionCookie,
  readUnifiedSessionCookie,
  resolveUnifiedLiveAuth,
  unifiedLiveConfig,
  verifyUnifiedFirebaseToken,
  type UnifiedLiveConfig,
} from "../lib/unified-live-session.ts";

const PROJECT = "civiscope-citizen-2026-anas";
const pair1 = generateKeyPairSync("rsa", { modulusLength: 2048 });
const pair2 = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk1 = { ...pair1.publicKey.export({ format: "jwk" }), kid: "key-1" };
const jwk2 = { ...pair2.publicKey.export({ format: "jwk" }), kid: "key-2" };

const EDGE_TOKEN = "edge-shared-secret-token-0123456789abcdef";

const CONFIG: UnifiedLiveConfig = {
  origin: "https://civiscope-citizen-web-667190067067.europe-west9.run.app",
  canonicalOrigin: "https://civiscope.cloud.run",
  edgeAuthToken: EDGE_TOKEN,
  gateway: "https://civiscope-live-gateway-251562048715.europe-west9.run.app",
  proxyKey: "a".repeat(64),
  sessionKey: "b".repeat(64),
  stop: Math.floor(Date.now() / 1000) + 7200,
  firebaseProjectId: PROJECT,
  googleOnly: true,
};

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

test("unifiedLiveConfig requires complete isolated gateway config and defaults to googleOnly", () => {
  assert.equal(unifiedLiveConfig({}), null);
  const valid = unifiedLiveConfig({
    HOSTED_WEB_ORIGIN: CONFIG.origin,
    LIVE_GATEWAY_ORIGIN: CONFIG.gateway,
    LIVE_PROXY_KEY: CONFIG.proxyKey,
    LIVE_SESSION_KEY: CONFIG.sessionKey,
    LIVE_STOP_EPOCH: String(CONFIG.stop),
    HOSTED_FIREBASE_PROJECT_ID: PROJECT,
  });
  assert.ok(valid);
  assert.equal(valid!.googleOnly, true);
  // Reject gateway == origin
  assert.equal(
    unifiedLiveConfig({
      HOSTED_WEB_ORIGIN: CONFIG.gateway,
      LIVE_GATEWAY_ORIGIN: CONFIG.gateway,
      LIVE_PROXY_KEY: CONFIG.proxyKey,
      LIVE_SESSION_KEY: CONFIG.sessionKey,
      LIVE_STOP_EPOCH: String(CONFIG.stop),
      HOSTED_FIREBASE_PROJECT_ID: PROJECT,
    }),
    null
  );
});

test("single Google Firebase sign-in preserves deterministic actor, refreshes on rotation, and enforces googleOnly", async () => {
  const now = Math.floor(Date.now() / 1000);
  const exp = now + 900;
  const googleToken = makeJwt({
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "citizen-google-uid-42",
    iat: now - 10,
    auth_time: now - 10,
    exp,
    email_verified: true,
    firebase: { sign_in_provider: "google.com" },
  });
  const loader = async () => new Map([["key-1", jwk1]]);
  const verified = await verifyUnifiedFirebaseToken(googleToken, PROJECT, {
    googleOnly: true,
    nowSeconds: now,
    jwksLoader: loader,
  });
  assert.deepEqual(verified, {
    actor: firebaseActorId("citizen-google-uid-42"),
    exp,
    provider: "google.com",
  });

  // Password provider rejected under googleOnly
  const passwordToken = makeJwt({
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "citizen-google-uid-42",
    iat: now - 10,
    exp,
    email_verified: true,
    firebase: { sign_in_provider: "password" },
  });
  assert.equal(
    await verifyUnifiedFirebaseToken(passwordToken, PROJECT, {
      googleOnly: true,
      nowSeconds: now,
      jwksLoader: loader,
    }),
    null
  );

  // Key rotation triggers forced JWKS refresh once
  const refreshCalls: boolean[] = [];
  const rotatedToken = makeJwt(
    {
      iss: `https://securetoken.google.com/${PROJECT}`,
      aud: PROJECT,
      sub: "citizen-google-uid-42",
      iat: now - 5,
      exp,
      email_verified: true,
      firebase: { sign_in_provider: "google.com" },
    },
    { alg: "RS256", kid: "key-2" },
    pair2.privateKey
  );
  const rotated = await verifyUnifiedFirebaseToken(rotatedToken, PROJECT, {
    googleOnly: true,
    nowSeconds: now,
    jwksLoader: async (force = false) => {
      refreshCalls.push(force);
      return force ? new Map([["key-2", jwk2]]) : new Map([["key-1", jwk1]]);
    },
  });
  assert.deepEqual(refreshCalls, [false, true]);
  assert.equal(rotated?.actor, firebaseActorId("citizen-google-uid-42"));
});

test("resolveUnifiedLiveAuth handles Bearer refresh, cookie expiry, logout, and refuses stale-cookie fallback", async () => {
  const now = Math.floor(Date.now() / 1000);
  const actor = firebaseActorId("citizen-google-uid-42");
  const validCookie = mintUnifiedSessionCookie(CONFIG.sessionKey, actor, now + 600);
  const expiredCookie = mintUnifiedSessionCookie(CONFIG.sessionKey, actor, now - 10);
  const loader = async () => new Map([["key-1", jwk1]]);

  // Valid cookie works without Bearer
  const fromCookie = await resolveUnifiedLiveAuth({
    authorizationHeader: null,
    cookieValue: validCookie,
    config: CONFIG,
    nowSeconds: now,
    jwksLoader: loader,
  });
  assert.equal(fromCookie.ok, true);
  if (fromCookie.ok) {
    assert.equal(fromCookie.actor, actor);
    assert.equal(fromCookie.source, "cookie");
    assert.equal(fromCookie.shouldRefreshCookie, false);
  }

  // Expired cookie is rejected
  const fromExpired = await resolveUnifiedLiveAuth({
    authorizationHeader: null,
    cookieValue: expiredCookie,
    config: CONFIG,
    nowSeconds: now,
    jwksLoader: loader,
  });
  assert.deepEqual(fromExpired, { ok: false, reason: "invalid_cookie" });

  // After logout (cleared cookie & no Bearer), returns anonymous
  const afterLogout = await resolveUnifiedLiveAuth({
    authorizationHeader: null,
    cookieValue: undefined,
    config: CONFIG,
    nowSeconds: now,
    jwksLoader: loader,
  });
  assert.deepEqual(afterLogout, { ok: false, reason: "anonymous" });

  // Invalid Bearer token NEVER falls back to valid cookie
  const badBearerWithGoodCookie = await resolveUnifiedLiveAuth({
    authorizationHeader: "Bearer invalid.jwt.token",
    cookieValue: validCookie,
    config: CONFIG,
    nowSeconds: now,
    jwksLoader: loader,
  });
  assert.deepEqual(badBearerWithGoodCookie, { ok: false, reason: "invalid_token" });

  // Valid refreshed Bearer token overrides stale cookie and flags cookie refresh
  const refreshedToken = makeJwt({
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "citizen-google-uid-42",
    iat: now - 5,
    exp: now + 1800,
    email_verified: true,
    firebase: { sign_in_provider: "google.com" },
  });
  const fromBearer = await resolveUnifiedLiveAuth({
    authorizationHeader: `Bearer ${refreshedToken}`,
    cookieValue: expiredCookie,
    config: CONFIG,
    nowSeconds: now,
    jwksLoader: loader,
  });
  assert.equal(fromBearer.ok, true);
  if (fromBearer.ok) {
    assert.equal(fromBearer.actor, actor);
    assert.equal(fromBearer.source, "bearer");
    assert.equal(fromBearer.shouldRefreshCookie, true);
    assert.equal(fromBearer.exp, now + 1800);
  }
  assert.equal(readUnifiedSessionCookie(expiredCookie, CONFIG.sessionKey, now), null);
});

test("classifyUnifiedLiveRoute enforces strict path/query allowlist and blocks traversal or internal routes", () => {
  const id = "a".repeat(32);
  assert.equal(classifyUnifiedLiveRoute("GET", ["session"], ""), "session");
  assert.equal(classifyUnifiedLiveRoute("POST", ["session"], ""), "session");
  assert.equal(classifyUnifiedLiveRoute("DELETE", ["session"], ""), "session");
  assert.equal(classifyUnifiedLiveRoute("POST", ["session"], "?id_token=leak"), "rejected");

  assert.equal(classifyUnifiedLiveRoute("GET", ["v1", "demo", "public", "investigations"], ""), "public_read");
  assert.equal(
    classifyUnifiedLiveRoute("GET", ["v1", "demo", "public", "investigations"], "?open_only=true"),
    "public_read"
  );
  assert.equal(
    classifyUnifiedLiveRoute("GET", ["v1", "demo", "public", "investigations"], "?evil=1"),
    "rejected"
  );
  assert.equal(classifyUnifiedLiveRoute("GET", ["v1", "demo", "jobs", id], ""), "public_read");
  assert.equal(classifyUnifiedLiveRoute("GET", ["v1", "demo", "me", "investigations"], ""), "auth_read");
  assert.equal(classifyUnifiedLiveRoute("GET", ["v1", "demo", "me", "contributions"], ""), "auth_read");
  assert.equal(classifyUnifiedLiveRoute("POST", ["v1", "demo", "jobs"], ""), "auth_write");
  assert.equal(classifyUnifiedLiveRoute("POST", ["v1", "demo", "jobs", id, "contribute"], ""), "auth_write");
  assert.equal(classifyUnifiedLiveRoute("POST", ["v1", "demo", "jobs", id, "visibility"], ""), "auth_write");
  assert.equal(classifyUnifiedLiveRoute("DELETE", ["v1", "demo", "jobs", id], ""), "auth_delete");

  // Negative checks: internal callback, traversal, replays, arbitrary paths
  assert.equal(classifyUnifiedLiveRoute("POST", ["internal", "capture", id], ""), "rejected");
  assert.equal(classifyUnifiedLiveRoute("GET", ["v1", "demo", "..", "internal"], ""), "rejected");
  assert.equal(classifyUnifiedLiveRoute("DELETE", ["v1", "demo", "public", "investigations"], ""), "rejected");
});

test("canonical origin EDGE_AUTH_TOKEN checks, direct vs edge, spoofing, dedicated key, and account switching", async () => {
  // Fail-closed when canonicalOrigin != origin without EDGE_AUTH_TOKEN
  assert.equal(
    edgeOriginPolicy(CONFIG.origin, { LIVE_CANONICAL_ORIGIN: CONFIG.canonicalOrigin }),
    null
  );
  assert.equal(
    edgeOriginPolicy(CONFIG.origin, {
      LIVE_CANONICAL_ORIGIN: CONFIG.canonicalOrigin,
      EDGE_AUTH_TOKEN: "too-short",
    }),
    null
  );
  // Direct upstream mode (no edge router configured) works without EDGE_AUTH_TOKEN
  const directPolicy = edgeOriginPolicy(CONFIG.origin, {});
  assert.ok(directPolicy);
  assert.equal(
    isTrustedCanonicalHost("civiscope-citizen-web-667190067067.europe-west9.run.app", null, null, directPolicy!),
    true
  );

  // Rejects reusing LIVE_PROXY_KEY as LIVE_SESSION_KEY or missing dedicated LIVE_SESSION_KEY
  assert.equal(
    unifiedLiveConfig({
      HOSTED_WEB_ORIGIN: CONFIG.origin,
      LIVE_CANONICAL_ORIGIN: CONFIG.canonicalOrigin,
      EDGE_AUTH_TOKEN: EDGE_TOKEN,
      LIVE_GATEWAY_ORIGIN: CONFIG.gateway,
      LIVE_PROXY_KEY: CONFIG.proxyKey,
      LIVE_SESSION_KEY: CONFIG.proxyKey,
      LIVE_STOP_EPOCH: String(CONFIG.stop),
      HOSTED_FIREBASE_PROJECT_ID: PROJECT,
    }),
    null
  );
  assert.equal(
    unifiedLiveConfig({
      HOSTED_WEB_ORIGIN: CONFIG.origin,
      LIVE_GATEWAY_ORIGIN: CONFIG.gateway,
      LIVE_PROXY_KEY: CONFIG.proxyKey,
      LIVE_INVITE_KEY: CONFIG.sessionKey,
      LIVE_STOP_EPOCH: String(CONFIG.stop),
      HOSTED_FIREBASE_PROJECT_ID: PROJECT,
    }),
    null
  );

  // Legitimate edge request (upstream Host + X-Forwarded-Host + valid X-Civiscope-Edge-Auth)
  assert.equal(
    isTrustedCanonicalHost(
      "civiscope-citizen-web-667190067067.europe-west9.run.app",
      "civiscope.cloud.run",
      EDGE_TOKEN,
      CONFIG
    ),
    true
  );
  // Direct canonical host request
  assert.equal(isTrustedCanonicalHost("civiscope.cloud.run", null, null, CONFIG), true);
  // Direct upstream request without edge headers when edge router is configured -> rejected
  assert.equal(
    isTrustedCanonicalHost("civiscope-citizen-web-667190067067.europe-west9.run.app", null, null, CONFIG),
    false
  );
  // Spoofed X-Forwarded-Host without X-Civiscope-Edge-Auth -> rejected
  assert.equal(
    isTrustedCanonicalHost(
      "civiscope-citizen-web-667190067067.europe-west9.run.app",
      "civiscope.cloud.run",
      null,
      CONFIG
    ),
    false
  );
  // Incorrect X-Civiscope-Edge-Auth token (same length and different length) -> rejected
  assert.equal(
    isTrustedCanonicalHost(
      "civiscope-citizen-web-667190067067.europe-west9.run.app",
      "civiscope.cloud.run",
      EDGE_TOKEN.slice(0, -1) + "0",
      CONFIG
    ),
    false
  );
  assert.equal(
    isTrustedCanonicalHost(
      "civiscope-citizen-web-667190067067.europe-west9.run.app",
      "civiscope.cloud.run",
      "wrong-token",
      CONFIG
    ),
    false
  );
  // Foreign Host with valid edge token -> rejected
  assert.equal(
    isTrustedCanonicalHost("evil.example", "civiscope.cloud.run", EDGE_TOKEN, CONFIG),
    false
  );

  // Account switching: User B's Bearer token immediately supersedes User A's cookie
  const now = Math.floor(Date.now() / 1000);
  const actorA = firebaseActorId("citizen-account-A");
  const actorB = firebaseActorId("citizen-account-B");
  const cookieA = mintUnifiedSessionCookie(CONFIG.sessionKey, actorA, now + 600);
  const tokenB = makeJwt({
    iss: `https://securetoken.google.com/${PROJECT}`,
    aud: PROJECT,
    sub: "citizen-account-B",
    iat: now - 5,
    exp: now + 1200,
    email_verified: true,
    firebase: { sign_in_provider: "google.com" },
  });
  const switched = await resolveUnifiedLiveAuth({
    authorizationHeader: `Bearer ${tokenB}`,
    cookieValue: cookieA,
    config: CONFIG,
    nowSeconds: now,
    jwksLoader: async () => new Map([["key-1", jwk1]]),
  });
  assert.equal(switched.ok, true);
  if (switched.ok) {
    assert.equal(switched.actor, actorB);
    assert.notEqual(switched.actor, actorA);
    assert.equal(switched.source, "bearer");
    assert.equal(switched.shouldRefreshCookie, true);
  }
});
