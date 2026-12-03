import {
  parsePublicInvestigationsResponse,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";
import { loopbackOrigin } from "./citizen-config";
import { unifiedLiveConfig } from "./unified-live-session";

const METADATA =
  "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity";
const WORKLOAD_TOKEN = /^[-\w]+\.[-\w]+\.[-\w]+$/;

let cachedToken: { audience: string; value: string; expires: number } | undefined;

export function unifiedLiveEnabled(
  env: Record<string, string | undefined> = process.env
): boolean {
  // The canonical website keeps its own routes even when the Gateway is unavailable.
  if (env.LIVE_CANONICAL_ORIGIN === "https://civiscope.cloud.run" || unifiedLiveConfig(env) !== null) return true;
  // Loopback-only local emulator testing (refused when HTTPS HOSTED_WEB_ORIGIN is present).
  if (env.HOSTED_WEB_ORIGIN?.startsWith("https://")) return false;
  return Boolean(
    loopbackOrigin(env.HOSTED_FIREBASE_AUTH_EMULATOR_URL) &&
      loopbackOrigin(env.HOSTED_LIVE_DEV_GATEWAY_ORIGIN)
  );
}

async function fetchGatewayIdentity(audience: string): Promise<string> {
  if (cachedToken?.audience === audience && cachedToken.expires > Date.now()) {
    return cachedToken.value;
  }
  const url = new URL(METADATA);
  url.searchParams.set("audience", audience);
  const response = await fetch(url, {
    headers: { "Metadata-Flavor": "Google" },
    redirect: "error",
    cache: "no-store",
    signal: AbortSignal.timeout(2500),
  });
  if (!response.ok || response.headers.get("metadata-flavor") !== "Google") {
    throw new Error("metadata identity unavailable");
  }
  const value = (await response.text()).trim();
  if (value.length > 8192 || !WORKLOAD_TOKEN.test(value)) {
    throw new Error("metadata identity invalid");
  }
  cachedToken = { audience, value, expires: Date.now() + 50 * 60_000 };
  return value;
}

export async function fetchUnifiedPublicInvestigations(
  env: Record<string, string | undefined> = process.env
): Promise<PublicLiveInvestigation[]> {
  const config = unifiedLiveConfig(env);
  if (!config || Date.now() / 1000 >= config.stop) return [];
  try {
    const token = await fetchGatewayIdentity(config.gateway);
    const res = await fetch(`${config.gateway}/v1/demo/public/investigations`, {
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(3000),
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
        "X-Live-Key": config.proxyKey,
      },
    });
    if (!res.ok) return [];
    const data: unknown = await res.json();
    return parsePublicInvestigationsResponse(data).filter((item) => item.visibility !== "private");
  } catch {
    return [];
  }
}
