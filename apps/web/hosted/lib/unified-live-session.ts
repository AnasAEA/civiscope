import {
  createHash,
  createHmac,
  createPublicKey,
  timingSafeEqual,
  verify,
  type JsonWebKey,
} from "node:crypto";

export const UNIFIED_LIVE_COOKIE = "__Host-civiscope-live";
export const EDGE_AUTH_HEADER = "x-civiscope-edge-auth";

const TOKEN_PATTERN = /^([a-f0-9]{32})\.([0-9]{10})\.([a-f0-9]{64})$/;
const JOB_ID = "[a-f0-9]{32}";
const PUBLIC_DIRECTORY_RE = /^v1\/demo\/public\/investigations$/;
const PUBLIC_READ_RE = new RegExp(
  `^v1/demo/(?:public/investigations|jobs/${JOB_ID}(?:/result|/versions(?:/[a-f0-9-]{1,36})?)?)$`
);
const AUTH_READ_RE = /^v1\/demo\/me\/(?:investigations|contributions)$/;
const AUTH_WRITE_RE = new RegExp(`^v1/demo/jobs(?:/${JOB_ID}/(?:contribute|access|visibility))?$`);
const AUTH_DELETE_RE = new RegExp(`^v1/demo/jobs/${JOB_ID}$`);
const FIREBASE_JWKS_URL =
  "https://www.googleapis.com/service_accounts/v1/jwk/securetoken%40system.gserviceaccount.com";

let cachedJwks: { keys: Map<string, JsonWebKey>; expires: number; lastForcedRefresh: number } | undefined;

export type UnifiedLiveConfig = {
  origin: string;
  canonicalOrigin: string;
  edgeAuthToken: string | null;
  gateway: string;
  proxyKey: string;
  sessionKey: string;
  stop: number;
  firebaseProjectId: string;
  googleOnly: boolean;
};

export function constantTimeEqual(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false;
  const bufA = Buffer.from(a, "utf8");
  const bufB = Buffer.from(b, "utf8");
  if (bufA.length !== bufB.length) return false;
  return timingSafeEqual(bufA, bufB);
}

export function edgeOriginPolicy(
  upstreamOrigin: string,
  env: Record<string, string | undefined> = process.env
): { origin: string; canonicalOrigin: string; edgeAuthToken: string | null } | null {
  const httpsOrigin = /^https:\/\/[a-z0-9][a-z0-9.-]*[a-z0-9]$/;
  const canonicalOrigin = env.LIVE_CANONICAL_ORIGIN?.trim() || upstreamOrigin;
  const edgeAuthToken = env.EDGE_AUTH_TOKEN?.trim() || null;
  if (!httpsOrigin.test(upstreamOrigin) || !httpsOrigin.test(canonicalOrigin)) return null;
  if (edgeAuthToken !== null && edgeAuthToken.length < 16) return null;
  // When running behind the edge router (canonicalOrigin != upstreamOrigin), EDGE_AUTH_TOKEN is required.
  if (canonicalOrigin !== upstreamOrigin && !edgeAuthToken) return null;
  return { origin: upstreamOrigin, canonicalOrigin, edgeAuthToken };
}

export function unifiedLiveConfig(
  env: Record<string, string | undefined> = process.env
): UnifiedLiveConfig | null {
  const origin = env.HOSTED_WEB_ORIGIN;
  const gateway = env.LIVE_GATEWAY_ORIGIN;
  const proxyKey = env.LIVE_PROXY_KEY;
  // Require a dedicated session-signing key for civiscope-citizen-web (never reuse LIVE_INVITE_KEY).
  const sessionKey = env.LIVE_SESSION_KEY;
  const stop = env.LIVE_STOP_EPOCH;
  const firebaseProjectId = env.HOSTED_FIREBASE_PROJECT_ID;
  const runOrigin = /^https:\/\/[a-z0-9][a-z0-9.-]*\.run\.app$/;
  const keyRe = /^[a-f0-9]{64}$/;
  const projectRe = /^[a-z0-9][a-z0-9-]{2,62}[a-z0-9]$/;
  if (!origin) return null;
  const edge = edgeOriginPolicy(origin, env);
  if (
    !edge ||
    !gateway ||
    !runOrigin.test(gateway) ||
    gateway === edge.origin ||
    gateway === edge.canonicalOrigin ||
    !proxyKey ||
    !keyRe.test(proxyKey) ||
    !sessionKey ||
    !keyRe.test(sessionKey) ||
    sessionKey === proxyKey ||
    !stop ||
    !/^\d{10}$/.test(stop) ||
    !firebaseProjectId ||
    !projectRe.test(firebaseProjectId)
  ) {
    return null;
  }
  return {
    origin: edge.origin,
    canonicalOrigin: edge.canonicalOrigin,
    edgeAuthToken: edge.edgeAuthToken,
    gateway,
    proxyKey,
    sessionKey,
    stop: Number(stop),
    firebaseProjectId,
    googleOnly: env.HOSTED_PASSWORD_AUTH_ENABLED !== "true",
  };
}

export function isTrustedCanonicalHost(
  hostHeader: string | null,
  forwardedHostHeader: string | null,
  edgeAuthHeader: string | null,
  policy: { origin: string; canonicalOrigin: string; edgeAuthToken: string | null }
): boolean {
  const canonicalHost = new URL(policy.canonicalOrigin).host;
  const upstreamHost = new URL(policy.origin).host;
  if (!hostHeader) return false;
  if (hostHeader === canonicalHost) return true;
  // Behind B1's edge router (civiscope.cloud.run -> Cloud Run upstream), never trust
  // X-Forwarded-Host alone: require exact upstream Host, matching X-Forwarded-Host,
  // and constant-time match on X-Civiscope-Edge-Auth against EDGE_AUTH_TOKEN.
  if (canonicalHost !== upstreamHost && hostHeader === upstreamHost) {
    const firstForwarded = forwardedHostHeader?.split(",")[0]?.trim();
    if (firstForwarded !== canonicalHost) return false;
    return constantTimeEqual(edgeAuthHeader, policy.edgeAuthToken);
  }
  return false;
}

export function firebaseActorId(uid: string): string {
  return createHash("sha256").update(`firebase:${uid}`).digest("hex").slice(0, 32);
}

function signSession(key: string, subject: string): Buffer {
  return createHmac("sha256", Buffer.from(key, "hex"))
    .update(`civiscope-live:session:${subject}`)
    .digest();
}

export function mintUnifiedSessionCookie(key: string, actor: string, expiry: number): string {
  const subject = `${actor}.${expiry}`;
  return `${subject}.${signSession(key, subject).toString("hex")}`;
}

export function readUnifiedSessionCookie(
  cookieValue: string | undefined,
  key: string,
  nowSeconds = Math.floor(Date.now() / 1000)
): { actor: string; exp: number } | null {
  const match = TOKEN_PATTERN.exec(cookieValue ?? "");
  if (!match) return null;
  const [, actor, expiryRaw, signature] = match;
  const exp = Number(expiryRaw);
  if (exp <= nowSeconds) return null;
  const ok = timingSafeEqual(signSession(key, `${actor}.${expiryRaw}`), Buffer.from(signature, "hex"));
  return ok ? { actor, exp } : null;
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

export type VerifiedFirebaseIdentity = {
  actor: string;
  exp: number;
  provider: string | null;
};

export async function verifyUnifiedFirebaseToken(
  idToken: string | undefined,
  projectId: string,
  options: {
    googleOnly?: boolean;
    nowSeconds?: number;
    jwksLoader?: (forceRefresh?: boolean) => Promise<Map<string, JsonWebKey>>;
  } = {}
): Promise<VerifiedFirebaseIdentity | null> {
  if (!idToken || idToken.length > 8192) return null;
  const parts = idToken.split(".");
  if (parts.length !== 3) return null;
  const now = options.nowSeconds ?? Math.floor(Date.now() / 1000);
  const jwksLoader = options.jwksLoader ?? fetchFirebaseJwks;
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
      firebase?: { sign_in_provider?: string };
    };
    const provider = payload.firebase?.sign_in_provider ?? null;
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
    if (options.googleOnly && provider !== "google.com") {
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
    return ok ? { actor: firebaseActorId(payload.sub), exp: payload.exp, provider } : null;
  } catch {
    return null;
  }
}

export type AuthResolution =
  | { ok: true; actor: string; exp: number; source: "bearer" | "cookie"; shouldRefreshCookie: boolean }
  | { ok: false; reason: "anonymous" | "invalid_token" | "invalid_cookie" };

export async function resolveUnifiedLiveAuth(params: {
  authorizationHeader: string | null;
  cookieValue: string | undefined;
  config: UnifiedLiveConfig;
  nowSeconds?: number;
  jwksLoader?: (forceRefresh?: boolean) => Promise<Map<string, JsonWebKey>>;
}): Promise<AuthResolution> {
  const { authorizationHeader, cookieValue, config, nowSeconds, jwksLoader } = params;
  if (authorizationHeader) {
    if (!authorizationHeader.startsWith("Bearer ")) {
      return { ok: false, reason: "invalid_token" };
    }
    const token = authorizationHeader.slice("Bearer ".length).trim();
    const verified = await verifyUnifiedFirebaseToken(token, config.firebaseProjectId, {
      googleOnly: config.googleOnly,
      nowSeconds,
      jwksLoader,
    });
    if (!verified) {
      // Never fall back to a stale cookie when an explicit Bearer token fails verification.
      return { ok: false, reason: "invalid_token" };
    }
    const now = nowSeconds ?? Math.floor(Date.now() / 1000);
    const boundedExp = Math.min(config.stop, verified.exp, now + 3600);
    return { ok: true, actor: verified.actor, exp: boundedExp, source: "bearer", shouldRefreshCookie: true };
  }
  if (cookieValue) {
    const cookie = readUnifiedSessionCookie(cookieValue, config.sessionKey, nowSeconds);
    if (!cookie) return { ok: false, reason: "invalid_cookie" };
    return {
      ok: true,
      actor: cookie.actor,
      exp: Math.min(config.stop, cookie.exp),
      source: "cookie",
      shouldRefreshCookie: false,
    };
  }
  return { ok: false, reason: "anonymous" };
}

export type RouteKind = "session" | "public_read" | "auth_read" | "auth_write" | "auth_delete" | "rejected";

export function classifyUnifiedLiveRoute(
  method: string,
  pathParts: string[],
  search: string
): RouteKind {
  if (pathParts.some((part) => !part || part.includes("/") || part === ".." || part === ".")) {
    return "rejected";
  }
  const joined = pathParts.join("/");
  if (joined === "session") {
    if (search) return "rejected";
    return method === "GET" || method === "POST" || method === "DELETE" ? "session" : "rejected";
  }
  const queryOk =
    !search || (PUBLIC_DIRECTORY_RE.test(joined) && (search === "?open_only=true" || search === "?open_only=false"));
  if (!queryOk) return "rejected";
  if (method === "GET") {
    if (PUBLIC_READ_RE.test(joined)) return "public_read";
    if (AUTH_READ_RE.test(joined)) return "auth_read";
    return "rejected";
  }
  if (method === "POST") {
    return AUTH_WRITE_RE.test(joined) ? "auth_write" : "rejected";
  }
  if (method === "DELETE") {
    return AUTH_DELETE_RE.test(joined) ? "auth_delete" : "rejected";
  }
  return "rejected";
}
