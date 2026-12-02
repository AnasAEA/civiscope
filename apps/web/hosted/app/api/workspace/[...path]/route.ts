import { citizenConfig } from "../../../../lib/citizen-config";
import { resolveCitizenProxyError } from "../../../../lib/citizen-errors";
import {
  EDGE_AUTH_HEADER,
  edgeOriginPolicy,
  isTrustedCanonicalHost,
} from "../../../../lib/unified-live-session";
import { workspaceConfig } from "../../../../lib/workspace-config";
import { workspacePath } from "../../../../lib/workspace-path";

export const dynamic = "force-dynamic";

const TOKEN = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
// Official Firebase Auth Emulator issues alg=none JWTs with an empty signature segment.
const EMULATOR_TOKEN = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*$/;
const METADATA = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity";
const MAX_BODY_BYTES = 16 * 1024;
const SIGN_IN = "Valid sign-in required";
let cachedWorkload: { audience: string; token: string; until: number } | undefined;

const privateHeaders = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };

const BODYLESS_MUTATIONS = new RegExp(
  "^/(?:me/sessions/revoke|me/follows/[a-f0-9-]+|comments/[a-f0-9-]+/retract|admin/accounts/[a-f0-9-]+/sessions/revoke)$",
);

function error(status: number, detail: string, retryAfter?: string | null) {
  const headers = new Headers(privateHeaders);
  if (retryAfter && /^\d{1,5}$/.test(retryAfter)) headers.set("Retry-After", retryAfter);
  return Response.json({ detail }, { status, headers });
}

function unavailable() {
  return error(503, "Workspace temporarily unavailable");
}

async function workloadToken(audience: string) {
  if (cachedWorkload?.audience === audience && Date.now() < cachedWorkload.until) {
    return cachedWorkload.token;
  }
  const url = new URL(METADATA);
  url.searchParams.set("audience", audience);
  const response = await fetch(url, {
    headers: { "Metadata-Flavor": "Google" },
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(2000),
  });
  if (!response.ok || response.headers.get("metadata-flavor") !== "Google") {
    throw new Error("Workload identity unavailable");
  }
  const token = (await response.text()).trim();
  if (token.length > 8192 || !TOKEN.test(token)) throw new Error("Invalid workload identity");
  const { exp } = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString("utf8"));
  if (typeof exp !== "number" || exp * 1000 <= Date.now() + 30_000) {
    throw new Error("Workload identity expired");
  }
  cachedWorkload = { audience, token, until: exp * 1000 - 30_000 };
  return token;
}

async function readBody(request: Request) {
  const reader = request.body?.getReader();
  if (!reader) return null;
  const parts: Uint8Array[] = [];
  let length = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    length += value.byteLength;
    if (length > MAX_BODY_BYTES) {
      await reader.cancel();
      return null;
    }
    parts.push(value);
  }
  return Buffer.concat(parts).toString("utf8");
}

async function publicError(response: Response, openMode: boolean) {
  const { status } = response;
  if (status >= 500) return unavailable();
  const payload: unknown = await response.json().catch(() => null);
  const detail = payload && typeof payload === "object" && "detail" in payload ? payload.detail : null;

  if (openMode) {
    const resolved = resolveCitizenProxyError(status, detail, response.headers.get("retry-after"));
    return error(resolved.status, resolved.detail, resolved.retryAfter);
  }

  if (status === 401) return detail === SIGN_IN ? error(401, SIGN_IN) : unavailable();
  if (status === 403) {
    if (detail === "Workload access required") return unavailable();
    if (detail === "Participant access required" || detail === "Invitation is not usable") {
      return error(403, detail);
    }
    return error(403, "You do not have access to this action");
  }
  if (status === 404) return error(404, "Resource not found");
  if (status === 409) return error(409, "The submission conflicts with saved work. Check the latest information and try again.");
  if (status === 422) {
    return error(422, detail === "URL is outside the collection's source profile"
      ? "This collection cannot use that source URL."
      : "Check the submitted fields and try again.");
  }
  if (status === 429) return error(429, "Submission limit reached", response.headers.get("retry-after"));
  return unavailable();
}

async function proxy(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const invited = workspaceConfig();
  const citizen = invited ? null : citizenConfig();
  const openMode = citizen !== null;
  const { path } = await context.params;
  const endpoint = workspacePath(
    request.method,
    path,
    new URL(request.url).searchParams,
    openMode ? "open" : "invited",
  );

  const api = invited?.api ?? citizen?.api ?? null;
  const origin = invited?.origin ?? citizen?.origin ?? null;
  const audience = invited?.audience ?? citizen?.audience ?? null;
  const writes = invited?.writes ?? citizen?.writes ?? false;
  const publicRequests = invited?.publicRequests ?? citizen?.publicRequests ?? false;

  if ((!invited && !citizen) || !endpoint || (endpoint.startsWith("/public-requests/") && !publicRequests)) {
    return error(404, "Resource not found");
  }
  if (!api) {
    return unavailable();
  }
  if (request.method !== "GET") {
    if (!writes) return error(404, "Resource not found");
    if (origin) {
      const edgePolicy = citizen?.mode === "emulator"
        ? { origin, canonicalOrigin: origin, edgeAuthToken: null }
        : edgeOriginPolicy(origin);
      if (
        !edgePolicy ||
        !isTrustedCanonicalHost(
          request.headers.get("host"),
          request.headers.get("x-forwarded-host"),
          request.headers.get(EDGE_AUTH_HEADER),
          edgePolicy,
        )
      ) {
        return error(404, "Resource not found");
      }
      if (request.headers.get("origin") !== edgePolicy.canonicalOrigin) {
        return error(403, "Request origin is not allowed");
      }
    }
  }

  const token = request.headers.get("authorization")?.match(/^Bearer (.+)$/i)?.[1];
  const tokenPattern = citizen?.mode === "emulator" ? EMULATOR_TOKEN : TOKEN;
  if (!token || token.length > 8192 || !tokenPattern.test(token)) return error(401, SIGN_IN);

  const headers = new Headers({ Authorization: `Bearer ${token}`, Accept: "application/json" });
  // Invited mode requires Civiscope-Invitation on /contributions; open citizen mode does not.
  if (!openMode && endpoint.endsWith("/contributions")) {
    const invitation = request.headers.get("civiscope-invitation");
    if (!invitation || !/^inv_[A-Za-z0-9_-]{43}$/.test(invitation)) {
      return error(403, "Invitation is not usable");
    }
    headers.set("Civiscope-Invitation", invitation);
  }

  try {
    let body: string | undefined;
    if (request.method === "POST" || request.method === "PUT") {
      const allowEmpty = openMode && BODYLESS_MUTATIONS.test(endpoint);
      const contentType = request.headers.get("content-type")?.split(";")[0]?.trim();
      if (contentType === "application/json") {
        body = await readBody(request) ?? undefined;
        if (!body && !allowEmpty) return error(413, "Request body is missing or too large");
        if (body) headers.set("Content-Type", "application/json");
      } else if (!allowEmpty) {
        return error(415, "JSON request required");
      }
    }

    if (audience) {
      headers.set("X-Civiscope-Workload-Authorization", `Bearer ${await workloadToken(audience)}`);
    } else if (citizen?.mode !== "emulator") {
      return unavailable();
    }

    const response = await fetch(new URL(endpoint, api), {
      method: request.method, headers, body, redirect: "error", cache: "no-store",
      signal: AbortSignal.timeout(12000),
    });
    if (!response.ok) return await publicError(response, openMode);
    if (response.status === 204) return new Response(null, { status: 204, headers: privateHeaders });
    return Response.json(await response.json(), { status: response.status, headers: privateHeaders });
  } catch {
    return unavailable();
  }
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as DELETE };
