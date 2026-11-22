import "server-only";

import { createHash, createHmac, timingSafeEqual } from "node:crypto";
import { readFile, realpath, stat } from "node:fs/promises";
import { dirname, isAbsolute } from "node:path";
import { cookies, headers } from "next/headers";
import { notFound } from "next/navigation";

import { readServerEnv } from "./env";
import { TOKEN_RE, UUID_RE } from "./ids";

const ROLES = ["manager", "reviewer"] as const;
type Role = (typeof ROLES)[number];
const COOKIE = "civiscope_demo_session";
const SESSION_SECONDS = 60 * 60;
const API_CREDENTIAL_RE = /^prn_[A-Za-z0-9_-]{43}$/;
const LOCAL_ORIGIN_RE = /^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}$/;

type Bundle = {
  investigation_id: string;
  receipt: { receipt_id: string; private_token: string };
  principals: Record<Role | "contributor", { id: string; credential: string }>;
};

type DemoConfig = {
  origin: string;
  apiOrigin: string;
  access: Record<Role, string>;
  bundle: Bundle;
};

export async function demoConfig(): Promise<DemoConfig | null> {
  const origin = process.env.CIVISCOPE_DEMO_ORIGIN;
  const bundlePath = process.env.CIVISCOPE_DEMO_BUNDLE;
  const manager = process.env.CIVISCOPE_DEMO_MANAGER_CODE ?? "";
  const reviewer = process.env.CIVISCOPE_DEMO_REVIEWER_CODE ?? "";
  const api = readServerEnv();

  if (
    !origin || !LOCAL_ORIGIN_RE.test(origin) || !api.ok || !LOCAL_ORIGIN_RE.test(api.apiBaseUrl) ||
    !bundlePath || !isAbsolute(bundlePath) || !TOKEN_RE.test(manager) || !TOKEN_RE.test(reviewer) ||
    manager === reviewer
  ) {
    return null;
  }

  try {
    const localOrigin = new URL(origin).origin;
    const path = await realpath(bundlePath);
    const [file, parent] = await Promise.all([stat(path), stat(dirname(path))]);
    if (!file.isFile() || (file.mode & 0o077) !== 0 || (parent.mode & 0o077) !== 0) {
      return null;
    }
    const bundle = JSON.parse(await readFile(path, "utf8")) as Bundle;
    if (
      !UUID_RE.test(bundle.investigation_id) ||
      !UUID_RE.test(bundle.receipt.receipt_id) ||
      !TOKEN_RE.test(bundle.receipt.private_token) ||
      !UUID_RE.test(bundle.principals.contributor.id) ||
      !ROLES.every((role) =>
        UUID_RE.test(bundle.principals[role].id) &&
        API_CREDENTIAL_RE.test(bundle.principals[role].credential)
      )
    ) {
      return null;
    }
    return { origin: localOrigin, apiOrigin: api.apiBaseUrl, access: { manager, reviewer }, bundle };
  } catch {
    return null;
  }
}

export async function localDemoRequest(config: DemoConfig, write = false): Promise<boolean> {
  const request = await headers();
  const host = new URL(config.origin).host;
  const forwardedHost = request.get("x-forwarded-host");
  // Next adds this header on a direct connection. Forwarded chains are outside the local demo.
  const address = request.get("x-forwarded-for");
  return (
    request.get("host") === host &&
    !request.has("forwarded") &&
    !request.has("x-real-ip") &&
    (forwardedHost === null || forwardedHost === host) &&
    (address === null || ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(address)) &&
    (!write || request.get("origin") === config.origin)
  );
}

export async function requireLocalDemo(): Promise<DemoConfig> {
  const config = await demoConfig();
  if (!config || !(await localDemoRequest(config))) {
    notFound();
  }
  return config;
}

function digest(value: string) {
  return createHash("sha256").update(value).digest();
}

function signature(config: DemoConfig, role: Role, expires: number) {
  return createHmac("sha256", config.access[role])
    .update(`civiscope-demo:${config.bundle.investigation_id}:${role}:${expires}`)
    .digest();
}

export async function demoRole(config: DemoConfig): Promise<Role | null> {
  const value = (await cookies()).get(COOKIE)?.value ?? "";
  const [role, expiry, mac] = value.split(".");
  if ((role !== "manager" && role !== "reviewer") || !TOKEN_RE.test(mac ?? "")) {
    return null;
  }
  const expires = Number(expiry);
  if (!Number.isSafeInteger(expires) || expires <= Math.floor(Date.now() / 1000)) {
    return null;
  }
  return timingSafeEqual(signature(config, role, expires), Buffer.from(mac, "hex")) ? role : null;
}

export async function startDemoSession(config: DemoConfig, code: string): Promise<boolean> {
  const supplied = digest(code);
  const role = ROLES.find((role) => timingSafeEqual(supplied, digest(config.access[role])));
  if (!role) {
    return false;
  }
  const expiry = Math.floor(Date.now() / 1000) + SESSION_SECONDS;
  const proof = signature(config, role, expiry).toString("hex");
  (await cookies()).set(COOKIE, `${role}.${expiry}.${proof}`, {
    path: "/demo",
    httpOnly: true,
    sameSite: "strict",
    maxAge: SESSION_SECONDS,
  });
  return true;
}

export async function endDemoSession(): Promise<void> {
  (await cookies()).set(COOKIE, "", {
    path: "/demo",
    httpOnly: true,
    sameSite: "strict",
    maxAge: 0,
  });
}
