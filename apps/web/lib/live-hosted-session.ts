import { createHash, createHmac, createPublicKey, timingSafeEqual, verify, type JsonWebKey } from "node:crypto";

export const liveCookie = "__Host-civiscope-live";
const tokenPattern = /^([a-f0-9]{32})\.([0-9]{10})\.([a-f0-9]{64})$/;
const FIREBASE_JWKS_URL =
  "https://www.googleapis.com/service_accounts/v1/jwk/securetoken%40system.gserviceaccount.com";

let cachedJwks: { keys: Map<string, JsonWebKey>; expires: number; lastForcedRefresh: number } | undefined;

function sign(key: string, purpose: "invite" | "session", subject: string) {
  return createHmac("sha256", Buffer.from(key, "hex"))
    .update(`civiscope-live:${purpose}:${subject}`)
    .digest();
}

export function liveConfig() {
  if (process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN !== "/api/live") return null;
  const { LIVE_PUBLIC_ORIGIN: origin, LIVE_GATEWAY_ORIGIN: gateway,
    LIVE_INVITE_KEY: inviteKey, LIVE_PROXY_KEY: proxyKey, LIVE_STOP_EPOCH: stop,
    LIVE_FIREBASE_PROJECT_ID: firebaseProjectId } = process.env;
  const runOrigin = /^https:\/\/[a-z0-9][a-z0-9.-]*\.run\.app$/;
  const key = /^[a-f0-9]{64}$/;
  const projectPattern = /^[a-z0-9][a-z0-9-]{2,62}[a-z0-9]$/;
  if (!origin || !runOrigin.test(origin) || !gateway || !runOrigin.test(gateway)
      || !inviteKey || !key.test(inviteKey) || !proxyKey || !key.test(proxyKey)
      || !stop || !/^\d{10}$/.test(stop)) return null;
  if (firebaseProjectId && !projectPattern.test(firebaseProjectId)) return null;
  return {
    origin,
    gateway,
    inviteKey,
    proxyKey,
    stop: Number(stop),
    firebaseProjectId: firebaseProjectId || null,
  };
}

export function firebaseActorId(uid: string): string {
  return createHash("sha256").update(`firebase:${uid}`).digest("hex").slice(0, 32);
}

async function fetchFirebaseJwks(forceRefresh = false): Promise<Map<string, JsonWebKey>> {
  const now = Date.now();
  if (!forceRefresh && cachedJwks && cachedJwks.expires > now) {
    return cachedJwks.keys;
  }
  if (forceRefresh && cachedJwks && now - cachedJwks.lastForcedRefresh < 15_000) {
    return cachedJwks.keys;
  }
  const response = await fetch(FIREBASE_JWKS_URL, {
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(4000),
  });
  if (!response.ok) throw new Error("firebase jwks unavailable");
  const body = (await response.json()) as { keys?: Array<JsonWebKey & { kid?: string }> };
  const keys = new Map<string, JsonWebKey>();
  for (const item of body.keys ?? []) {
    if (typeof item.kid === "string" && item.kty === "RSA") {
      keys.set(item.kid, item);
    }
  }
  const maxAgeMatch = /max-age=(\d+)/i.exec(response.headers.get("cache-control") ?? "");
  const ttlMs = Math.min(3600, Math.max(60, Number(maxAgeMatch?.[1] ?? 300))) * 1000;
  cachedJwks = {
    keys,
    expires: now + ttlMs,
    lastForcedRefresh: forceRefresh ? now : cachedJwks?.lastForcedRefresh ?? 0,
  };
  return keys;
}

export type VerifiedFirebaseSession = { actor: string; exp: number };

export async function verifyFirebaseLiveToken(
  idToken: string | undefined,
  projectId: string,
  jwksLoader: (forceRefresh?: boolean) => Promise<Map<string, JsonWebKey>> = fetchFirebaseJwks
): Promise<VerifiedFirebaseSession | null> {
  if (!idToken || idToken.length > 8192) return null;
  const parts = idToken.split(".");
  if (parts.length !== 3) return null;
  try {
    const header = JSON.parse(Buffer.from(parts[0], "base64url").toString("utf8")) as {
      alg?: string;
      kid?: string;
    };
    const payload = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8")) as {
      iss?: string;
      aud?: string;
      sub?: string;
      exp?: number;
      iat?: number;
      auth_time?: number;
      email_verified?: boolean;
    };
    const now = Math.floor(Date.now() / 1000);
    if (
      header.alg !== "RS256" ||
      !header.kid ||
      payload.iss !== `https://securetoken.google.com/${projectId}` ||
      payload.aud !== projectId ||
      typeof payload.sub !== "string" ||
      payload.sub.length < 4 ||
      payload.sub.length > 128 ||
      typeof payload.exp !== "number" ||
      payload.exp <= now ||
      typeof payload.iat !== "number" ||
      payload.iat > now + 300 ||
      (payload.auth_time !== undefined &&
        (typeof payload.auth_time !== "number" || payload.auth_time > now + 300)) ||
      payload.email_verified !== true
    ) {
      return null;
    }
    let keys = await jwksLoader(false);
    let jwk = keys.get(header.kid);
    if (!jwk) {
      keys = await jwksLoader(true);
      jwk = keys.get(header.kid);
    }
    if (!jwk) return null;
    const publicKey = createPublicKey({ key: jwk, format: "jwk" });
    const sig = Buffer.from(parts[2], "base64url");
    const ok = verify("RSA-SHA256", Buffer.from(`${parts[0]}.${parts[1]}`), publicKey, sig);
    return ok ? { actor: firebaseActorId(payload.sub), exp: payload.exp } : null;
  } catch {
    return null;
  }
}

export function liveParticipant(token: string | undefined, key: string, purpose: "invite" | "session") {
  const match = tokenPattern.exec(token ?? "");
  if (!match) return null;
  const [, actor, expiry, signature] = match;
  if (Number(expiry) <= Date.now() / 1000) return null;
  return timingSafeEqual(sign(key, purpose, `${actor}.${expiry}`), Buffer.from(signature, "hex"))
    ? actor : null;
}

export function liveSession(key: string, actor: string, expiry: number) {
  const subject = `${actor}.${expiry}`;
  return `${subject}.${sign(key, "session", subject).toString("hex")}`;
}

export function liveOpen(stop: number) {
  return Date.now() / 1000 < stop;
}

export type LiveFirebaseRuntimeConfig = {
  projectId: string;
  apiKey: string | null;
  authDomain: string;
  emulatorUrl: string | null;
};

const FIREBASE_PROJECT_RE = /^[a-z0-9][a-z0-9-]{2,62}[a-z0-9]$/;
const FIREBASE_DOMAIN_RE = /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$/;
const LOOPBACK_URL_RE = /^http:\/\/(?:127\.0\.0\.1|localhost):\d{2,5}$/;

/**
 * Reads public Firebase client configuration strictly at runtime from server environment variables
 * (never baked into the production image via NEXT_PUBLIC_*).
 */
export function liveFirebaseClientConfig(
  env: Record<string, string | undefined> = process.env
): LiveFirebaseRuntimeConfig | null {
  const projectId = env.LIVE_FIREBASE_PROJECT_ID?.trim() ?? "";
  if (!FIREBASE_PROJECT_RE.test(projectId)) return null;

  const rawDomain = (env.LIVE_FIREBASE_AUTH_DOMAIN ?? env.HOSTED_FIREBASE_AUTH_DOMAIN)?.trim() ?? "";
  const authDomain = rawDomain && FIREBASE_DOMAIN_RE.test(rawDomain)
    ? rawDomain
    : `${projectId}.firebaseapp.com`;

  const rawApiKey = (env.LIVE_FIREBASE_API_KEY ?? env.HOSTED_FIREBASE_API_KEY)?.trim() ?? "";
  const apiKey = rawApiKey && /^[A-Za-z0-9_-]{10,128}$/.test(rawApiKey) ? rawApiKey : null;

  const rawEmulator = (env.LIVE_FIREBASE_AUTH_EMULATOR_URL ?? env.HOSTED_FIREBASE_AUTH_EMULATOR_URL)?.trim() ?? "";
  const emulatorUrl = rawEmulator && LOOPBACK_URL_RE.test(rawEmulator) ? rawEmulator : null;

  return { projectId, apiKey, authDomain, emulatorUrl };
}

/**
 * Builds the narrowly scoped Content-Security-Policy for civiscope-live-web.
 * - Invitation-only mode (no Firebase project configured): strict connect-src 'self'.
 * - Open citizen mode (Firebase configured): allows only the required Google Identity,
 *   Secure Token, Firebase Auth, and project auth-domain popup/frame endpoints.
 */
export function buildLiveCsp(firebase: LiveFirebaseRuntimeConfig | null): string {
  if (!firebase) {
    return [
      "object-src 'none'",
      "base-uri 'none'",
      "frame-ancestors 'none'",
      "form-action 'self'",
      "connect-src 'self'",
      "img-src 'self' data:",
      "font-src 'self'",
    ].join("; ");
  }
  const authOrigin = `https://${firebase.authDomain}`;
  const connectSources = [
    "'self'",
    "https://identitytoolkit.googleapis.com",
    "https://securetoken.googleapis.com",
    "https://www.googleapis.com",
    "https://apis.google.com",
    authOrigin,
    ...(firebase.emulatorUrl ? [firebase.emulatorUrl] : []),
  ];
  const frameSources = [
    authOrigin,
    "https://accounts.google.com",
    ...(firebase.emulatorUrl ? [firebase.emulatorUrl] : []),
  ];
  return [
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
    `script-src 'self' 'unsafe-inline' https://apis.google.com`,
    `connect-src ${connectSources.join(" ")}`,
    `frame-src ${frameSources.join(" ")}`,
    "img-src 'self' data: https://lh3.googleusercontent.com",
    "font-src 'self'",
  ].join("; ");
}
