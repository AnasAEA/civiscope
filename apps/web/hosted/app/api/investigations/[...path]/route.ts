import { NextRequest, NextResponse } from "next/server";

import {
  classifyUnifiedLiveRoute,
  EDGE_AUTH_HEADER,
  isTrustedCanonicalHost,
  mintUnifiedSessionCookie,
  resolveUnifiedLiveAuth,
  UNIFIED_LIVE_COOKIE,
  unifiedLiveConfig,
  verifyUnifiedFirebaseToken,
} from "../../../../lib/unified-live-session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const NO_STORE_HEADERS = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
const usage = new Map<string, { tokens: number; time: number }>();
let gatewayIdentityToken: { audience: string; value: string; expires: number } | undefined;

function jsonError(status: number, detail: string, extra?: HeadersInit) {
  return NextResponse.json({ detail }, { status, headers: { ...NO_STORE_HEADERS, ...extra } });
}

function setSessionCookie(response: NextResponse, key: string, actor: string, expires: number) {
  response.cookies.set(UNIFIED_LIVE_COOKIE, mintUnifiedSessionCookie(key, actor, expires), {
    httpOnly: true,
    secure: true,
    sameSite: "strict",
    path: "/",
    expires: new Date(expires * 1000),
  });
}

function clearSessionCookie(response: NextResponse) {
  response.cookies.set(UNIFIED_LIVE_COOKIE, "", {
    httpOnly: true,
    secure: true,
    sameSite: "strict",
    path: "/",
    maxAge: 0,
    expires: new Date(0),
  });
}

function permit(actor: string) {
  const now = Date.now();
  if (usage.size >= 256 && !usage.has(actor)) {
    for (const [id, counter] of usage) {
      if (counter.time < now - 60_000) usage.delete(id);
    }
    if (usage.size >= 256) return false;
  }
  const bucket = usage.get(actor) ?? { tokens: 25, time: now };
  const tokens = Math.min(25, bucket.tokens + (now - bucket.time) / 200);
  usage.set(actor, { time: now, tokens: tokens >= 1 ? tokens - 1 : tokens });
  return tokens >= 1;
}

async function readSmallBody(request: NextRequest): Promise<string | null> {
  const reader = request.body?.getReader();
  if (!reader) return "";
  const data = new Uint8Array(8192);
  let length = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return new TextDecoder().decode(data.subarray(0, length));
      if (length + value.length > data.length) {
        await reader.cancel();
        return null;
      }
      data.set(value, length);
      length += value.length;
    }
  } finally {
    reader.releaseLock();
  }
}

async function gatewayIdentity(audience: string): Promise<string> {
  if (gatewayIdentityToken?.audience === audience && gatewayIdentityToken.expires > Date.now()) {
    return gatewayIdentityToken.value;
  }
  const url = new URL(
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
  );
  url.searchParams.set("audience", audience);
  const response = await fetch(url, {
    headers: { "Metadata-Flavor": "Google" },
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(3000),
  });
  if (!response.ok || response.headers.get("metadata-flavor") !== "Google") {
    throw new Error("metadata identity unavailable");
  }
  const value = (await response.text()).trim();
  if (value.length > 8192 || !/^[-\w]+\.[-\w]+\.[-\w]+$/.test(value)) {
    throw new Error("metadata identity invalid");
  }
  gatewayIdentityToken = { audience, value, expires: Date.now() + 50 * 60_000 };
  return value;
}

async function handle(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  const config = unifiedLiveConfig();
  if (!config) return jsonError(404, "not_found");
  if (
    !isTrustedCanonicalHost(
      request.headers.get("host"),
      request.headers.get("x-forwarded-host"),
      request.headers.get(EDGE_AUTH_HEADER),
      config
    )
  ) {
    return jsonError(404, "not_found");
  }
  if (Date.now() / 1000 >= config.stop) return jsonError(503, "live_window_closed");

  const method = request.method;
  if (method !== "GET" && request.headers.get("origin") !== config.canonicalOrigin) {
    return jsonError(403, "invalid_origin");
  }

  const pathParts = (await context.params).path;
  const search = request.nextUrl.search;
  const kind = classifyUnifiedLiveRoute(method, pathParts, search);
  if (kind === "rejected") return jsonError(404, "not_found");

  const cookieValue = request.cookies.get(UNIFIED_LIVE_COOKIE)?.value;
  const authHeader = request.headers.get("authorization");

  if (kind === "session") {
    if (method === "DELETE") {
      const response = NextResponse.json({ signed_out: true }, { status: 200, headers: NO_STORE_HEADERS });
      clearSessionCookie(response);
      return response;
    }
    if (method === "GET") {
      const resolved = await resolveUnifiedLiveAuth({
        authorizationHeader: authHeader,
        cookieValue,
        config,
      });
      if (!resolved.ok) {
        return NextResponse.json({ authenticated: false }, { status: 200, headers: NO_STORE_HEADERS });
      }
      const response = NextResponse.json(
        {
          authenticated: true,
          actor: resolved.actor,
          expires: resolved.exp,
          source: resolved.source,
        },
        { status: 200, headers: NO_STORE_HEADERS }
      );
      if (resolved.shouldRefreshCookie) {
        setSessionCookie(response, config.sessionKey, resolved.actor, resolved.exp);
      }
      return response;
    }
    // POST /api/investigations/session: exchange verified Firebase ID token for unified cookie
    let idToken: string | undefined;
    if (authHeader?.startsWith("Bearer ")) {
      idToken = authHeader.slice("Bearer ".length).trim();
    } else {
      const contentType = request.headers.get("content-type")?.split(";")[0] ?? "";
      if (contentType !== "application/json") return jsonError(415, "expected_json");
      const raw = await readSmallBody(request);
      if (raw === null) return jsonError(413, "request_too_large");
      try {
        const parsed = JSON.parse(raw || "{}") as { id_token?: unknown };
        if (typeof parsed.id_token === "string") idToken = parsed.id_token;
      } catch {
        return jsonError(422, "invalid_request");
      }
    }
    const verified = await verifyUnifiedFirebaseToken(idToken, config.firebaseProjectId, {
      googleOnly: config.googleOnly,
    });
    if (!verified) {
      const rejected = jsonError(401, "invalid_firebase_token");
      clearSessionCookie(rejected);
      return rejected;
    }
    const expires = Math.min(config.stop, verified.exp, Math.floor(Date.now() / 1000) + 3600);
    const response = NextResponse.json(
      { authenticated: true, actor: verified.actor, expires },
      { status: 200, headers: NO_STORE_HEADERS }
    );
    setSessionCookie(response, config.sessionKey, verified.actor, expires);
    return response;
  }

  const resolved = await resolveUnifiedLiveAuth({
    authorizationHeader: authHeader,
    cookieValue,
    config,
  });

  if (!resolved.ok) {
    if (kind !== "public_read" || resolved.reason === "invalid_token") {
      const denied = jsonError(401, "live_sign_in_required");
      if (resolved.reason === "invalid_token" || resolved.reason === "invalid_cookie") {
        clearSessionCookie(denied);
      }
      return denied;
    }
  }

  const actor = resolved.ok ? resolved.actor : null;
  if (!permit(actor ?? "anonymous")) {
    return jsonError(429, "actor_rate_limit", { "Retry-After": "1" });
  }

  let body: string | undefined;
  if (method === "POST") {
    if (request.headers.get("content-type")?.split(";")[0] !== "application/json") {
      return jsonError(415, "expected_json");
    }
    const raw = await readSmallBody(request);
    if (raw === null) return jsonError(413, "request_too_large");
    body = raw;
  }

  try {
    const gatewayHeaders: Record<string, string> = {
      Authorization: `Bearer ${await gatewayIdentity(config.gateway)}`,
      "X-Live-Key": config.proxyKey,
      "Content-Type": "application/json",
    };
    if (actor) gatewayHeaders["X-Live-Actor"] = actor;
    const joined = pathParts.join("/");
    const upstream = await fetch(`${config.gateway}/${joined}${search}`, {
      method,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(16_000),
      headers: gatewayHeaders,
    });
    if (!upstream.headers.get("content-type")?.startsWith("application/json")) {
      return jsonError(503, "live_backend_unavailable");
    }
    const retry = upstream.headers.get("retry-after");
    const response = new NextResponse(upstream.body, {
      status: upstream.status,
      headers: {
        ...NO_STORE_HEADERS,
        "Content-Type": "application/json",
        ...(retry ? { "Retry-After": retry } : {}),
      },
    });
    if (resolved.ok && resolved.shouldRefreshCookie) {
      setSessionCookie(response, config.sessionKey, resolved.actor, resolved.exp);
    }
    return response;
  } catch {
    return jsonError(503, "live_backend_unavailable");
  }
}

export const GET = handle;
export const POST = handle;
export const DELETE = handle;
