type Environment = Record<string, string | undefined>;

export function httpsOrigin(value: string | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && value === url.origin ? value : null;
  } catch {
    return null;
  }
}

function policyOrigin(value: string | undefined): string | null {
  const origin = httpsOrigin(value);
  if (!origin) return null;
  const { hostname } = new URL(origin);
  return /^(?:[a-z0-9-]+(?:\.[a-z0-9-]+)*|\[[a-f0-9:]+\])$/.test(hostname) ? origin : null;
}

function originList(value: unknown): string[] | null {
  if (!Array.isArray(value) || value.some((origin) => typeof origin !== "string" || !policyOrigin(origin))) {
    return null;
  }
  return [...new Set<string>(value)];
}

export type SyntheticSecurity = {
  host: string;
  frame: string;
  connect: string[];
  script: string[];
};

export function syntheticSecurity(env: Environment = process.env): SyntheticSecurity | "invalid" | null {
  if (env.HOSTED_SYNTHETIC_ORIGIN === undefined && env.HOSTED_READ_ONLY_ORIGIN === undefined &&
      env.HOSTED_SYNTHETIC_AUTH_ORIGINS === undefined) return null;

  const origin = policyOrigin(env.HOSTED_SYNTHETIC_ORIGIN);
  const readOnly = policyOrigin(env.HOSTED_READ_ONLY_ORIGIN);
  const frame = policyOrigin(`https://${env.HOSTED_FIREBASE_AUTH_DOMAIN ?? ""}`);
  if (!origin || !readOnly || origin === readOnly || origin !== env.HOSTED_WEB_ORIGIN || !frame ||
      frame === origin || frame === readOnly) return "invalid";

  let value: unknown;
  try {
    value = JSON.parse(env.HOSTED_SYNTHETIC_AUTH_ORIGINS ?? "");
  } catch {
    return "invalid";
  }
  if (!value || typeof value !== "object" || !("connect" in value) || !("script" in value) ||
      !("frame" in value) || value.frame !== frame) return "invalid";

  const connect = originList(value.connect);
  const script = originList(value.script);
  if (!connect || !script) return "invalid";
  return { host: new URL(origin).host, frame, connect, script };
}

export function syntheticCsp(policy: SyntheticSecurity, nonce: string): string {
  return [
    "default-src 'none'",
    ["script-src", "'self'", `'nonce-${nonce}'`, ...policy.script].join(" "),
    ["connect-src", "'self'", ...policy.connect].join(" "),
    `frame-src ${policy.frame}`,
    `style-src 'self' 'nonce-${nonce}'`,
    "img-src 'self' data:",
    "font-src 'self'",
    // The home hero and the 404 page play self-hosted, muted background video.
    "media-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'none'",
    "form-action 'none'",
  ].join("; ");
}
