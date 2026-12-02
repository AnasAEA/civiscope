import { NextRequest, NextResponse } from "next/server";

import {
  liveConfig,
  liveCookie,
  liveParticipant,
  liveSession,
  verifyFirebaseLiveToken,
} from "@/lib/live-hosted-session";

export const runtime = "nodejs";

const jobId = "[a-f0-9]{32}";
const jobs = new RegExp(`^v1/demo/jobs/${jobId}$`);
const publicDirectory = /^v1\/demo\/public\/investigations$/;
const publicReads = new RegExp(
  `^v1/demo/(?:public/investigations|jobs/${jobId}(?:/result|/versions(?:/[a-f0-9-]{1,36})?)?)$`
);
const authReads = /^v1\/demo\/(?:replays|me\/(?:investigations|contributions))$/;
const writes = new RegExp(`^v1/demo/jobs(?:/${jobId}/(?:contribute|access|visibility))?$`);
const headers = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
const usage = new Map<string, { tokens: number; time: number }>();
let gatewayToken: { audience: string; value: string; expires: number } | undefined;

function error(code: number, detail: string, extra?: HeadersInit) {
  return NextResponse.json({ detail }, { status: code, headers: { ...headers, ...extra } });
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

async function smallBody(request: NextRequest) {
  const reader = request.body?.getReader();
  if (!reader) return null;
  const data = new Uint8Array(4096);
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

async function identity(audience: string) {
  if (gatewayToken?.audience === audience && gatewayToken.expires > Date.now()) {
    return gatewayToken.value;
  }
  const url = new URL("http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity");
  url.searchParams.set("audience", audience);
  const response = await fetch(url, {
    headers: { "Metadata-Flavor": "Google" }, redirect: "error", cache: "no-store",
    signal: AbortSignal.timeout(3000),
  });
  if (!response.ok) throw new Error("metadata identity unavailable");
  const value = (await response.text()).trim();
  if (value.length > 8192 || !/^[-\w]+\.[-\w]+\.[-\w]+$/.test(value)) {
    throw new Error("metadata identity invalid");
  }
  gatewayToken = { audience, value, expires: Date.now() + 50 * 60_000 };
  return value;
}

async function forward(request: NextRequest, { params }: RouteContext<"/api/live/[...path]">) {
  const config = liveConfig();
  if (!config) return error(404, "not_found");
  if (request.headers.get("host") !== new URL(config.origin).host) {
    return error(404, "not_found");
  }
  if (Date.now() / 1000 >= config.stop) return error(503, "live_window_closed");
  const path = (await params).path.join("/");
  const method = request.method;
  if (method !== "GET" && request.headers.get("origin") !== config.origin) {
    return error(403, "invalid_origin");
  }

  if (path === "session" && method === "DELETE") {
    const response = NextResponse.json({ signed_out: true }, { status: 200, headers });
    response.cookies.set(liveCookie, "", {
      httpOnly: true, secure: true, sameSite: "strict", path: "/", maxAge: 0, expires: new Date(0),
    });
    return response;
  }

  if (path === "session" && method === "POST") {
    if (request.nextUrl.search) return error(400, "unexpected_query");
    const contentType = request.headers.get("content-type")?.split(";")[0] ?? "";
    const data = await smallBody(request);
    if (contentType === "application/json") {
      if (!config.firebaseProjectId) return error(403, "firebase_auth_disabled");
      let parsed: { id_token?: unknown };
      try {
        parsed = JSON.parse(data ?? "{}") as { id_token?: unknown };
      } catch {
        return error(422, "invalid_request");
      }
      const verified =
        typeof parsed.id_token === "string"
          ? await verifyFirebaseLiveToken(parsed.id_token, config.firebaseProjectId)
          : null;
      if (!verified) return error(401, "invalid_firebase_token");
      const expires = Math.min(config.stop, verified.exp, Math.floor(Date.now() / 1000) + 3600);
      const response = NextResponse.json({ actor: verified.actor, expires }, { status: 200, headers });
      response.cookies.set(liveCookie, liveSession(config.inviteKey, verified.actor, expires), {
        httpOnly: true, secure: true, sameSite: "strict", path: "/", expires: new Date(expires * 1000),
      });
      return response;
    }
    const form = new URLSearchParams(data ?? "");
    const actor = liveParticipant(form.get("invite") ?? undefined, config.inviteKey, "invite");
    const destination = new URL("/live-demo", config.origin);
    const job = form.get("job") ?? "";
    const version = form.get("version") ?? "";
    if (/^[a-f0-9]{32}$/.test(job)) destination.searchParams.set("job", job);
    if (/^[1-6]$/.test(version)) destination.searchParams.set("v", version);
    if (!actor) {
      destination.searchParams.set("access", "invalid");
      return NextResponse.redirect(destination, 303);
    }
    const expires = Math.min(config.stop, Math.floor(Date.now() / 1000) + 3600);
    const response = NextResponse.redirect(destination, 303);
    response.cookies.set(liveCookie, liveSession(config.inviteKey, actor, expires), {
      httpOnly: true, secure: true, sameSite: "strict", path: "/", expires: new Date(expires * 1000),
    });
    response.headers.set("Cache-Control", "no-store");
    return response;
  }

  const isPublicRead = method === "GET" && publicReads.test(path);
  const isAuthRead = method === "GET" && authReads.test(path);
  const allowed = isPublicRead || isAuthRead
    || (method === "POST" && writes.test(path))
    || (method === "DELETE" && jobs.test(path));
  const query = request.nextUrl.search;
  const queryAllowed =
    !query || (publicDirectory.test(path) && (query === "?open_only=true" || query === "?open_only=false"));
  if (!allowed || !queryAllowed || (await params).path.some((part) => part.includes("/"))) {
    return error(404, "not_found");
  }
  const actor = liveParticipant(request.cookies.get(liveCookie)?.value, config.inviteKey, "session");
  if (!actor && !isPublicRead) return error(401, "live_sign_in_required");
  const rateKey = actor ?? "anonymous";
  if (!permit(rateKey)) return error(429, "actor_rate_limit", { "Retry-After": "1" });
  let body: string | undefined;
  if (method === "POST") {
    if (request.headers.get("content-type")?.split(";")[0] !== "application/json") {
      return error(415, "expected_json");
    }
    const data = await smallBody(request);
    if (data === null) return error(413, "request_too_large");
    body = data;
  }

  try {
    const gatewayHeaders: Record<string, string> = {
      Authorization: `Bearer ${await identity(config.gateway)}`,
      "X-Live-Key": config.proxyKey,
      "Content-Type": "application/json",
    };
    if (actor) gatewayHeaders["X-Live-Actor"] = actor;
    const result = await fetch(`${config.gateway}/${path}${query}`, {
      method, body, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(16_000),
      headers: gatewayHeaders,
    });
    if (!result.headers.get("content-type")?.startsWith("application/json")) {
      return error(503, "live_backend_unavailable");
    }
    const retry = result.headers.get("retry-after");
    return new NextResponse(result.body, { status: result.status, headers: {
      ...headers, "Content-Type": "application/json", ...(retry ? { "Retry-After": retry } : {}),
    } });
  } catch {
    return error(503, "live_backend_unavailable");
  }
}

export const GET = forward;
export const POST = forward;
export const DELETE = forward;
