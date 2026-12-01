import type { FirebaseOptions } from "firebase/app";

type Environment = Record<string, string | undefined>;

function httpsOrigin(value: string | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && value === url.origin ? value : null;
  } catch {
    return null;
  }
}

function hasValidSyntheticPolicy(env: Environment): "none" | "valid" | "invalid" {
  if (
    env.HOSTED_SYNTHETIC_ORIGIN === undefined &&
    env.HOSTED_READ_ONLY_ORIGIN === undefined &&
    env.HOSTED_SYNTHETIC_AUTH_ORIGINS === undefined
  ) {
    return "none";
  }
  const origin = httpsOrigin(env.HOSTED_SYNTHETIC_ORIGIN);
  const readOnly = httpsOrigin(env.HOSTED_READ_ONLY_ORIGIN);
  const frame = httpsOrigin(`https://${env.HOSTED_FIREBASE_AUTH_DOMAIN ?? ""}`);
  if (!origin || !readOnly || origin === readOnly || origin !== env.HOSTED_WEB_ORIGIN || !frame ||
      frame === origin || frame === readOnly) {
    return "invalid";
  }
  try {
    const parsed: unknown = JSON.parse(env.HOSTED_SYNTHETIC_AUTH_ORIGINS ?? "");
    if (!parsed || typeof parsed !== "object" || !("connect" in parsed) || !("script" in parsed) ||
        !("frame" in parsed) || parsed.frame !== frame) {
      return "invalid";
    }
    if (!Array.isArray(parsed.connect) || !Array.isArray(parsed.script)) return "invalid";
    return "valid";
  } catch {
    return "invalid";
  }
}

export type CitizenRuntimeConfig = {
  mode: "hosted" | "emulator";
  api: string | null;
  origin: string | null;
  audience: string | null;
  firebase: FirebaseOptions;
  emulatorUrl: string | null;
  writes: boolean;
  publicRequests: boolean;
  termsVersion: string;
  passwordAuth: boolean;
  registration: boolean;
};

/**
 * What the browser gets. `passwordAuthEnabled` and `registrationOpen` only choose which forms
 * the pages show. Firebase's provider and sign-up settings and the API's registration switch
 * and pause decide what actually works.
 */
export type CitizenClientConfig = {
  mode: "hosted" | "emulator";
  firebase: FirebaseOptions;
  emulatorUrl: string | null;
  writes: boolean;
  termsVersion: string;
  apiConfigured: boolean;
  passwordAuthEnabled: boolean;
  registrationOpen: boolean;
};

const DEFAULT_TERMS_VERSION = "2026-12-01";

export function loopbackOrigin(value: string | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "http:" || value !== url.origin) return null;
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") return null;
    return value;
  } catch {
    return null;
  }
}

/**
 * Both default to off. Email/password stays hidden unless `HOSTED_PASSWORD_AUTH_ENABLED=true`.
 * `HOSTED_REGISTRATION_ENABLED` mirrors the API's switch of the same name, and registration is
 * only offered when the web write switch is on as well, since the handler refuses every
 * mutation otherwise.
 */
function authPages(env: Environment, writes: boolean) {
  return {
    passwordAuth: env.HOSTED_PASSWORD_AUTH_ENABLED === "true",
    registration: writes && env.HOSTED_REGISTRATION_ENABLED === "true",
  };
}

/**
 * Runtime configuration for the P0 citizen platform.
 *
 * Refuses to activate alongside the invited rehearsal (`HOSTED_WORKSPACE_ENABLED=true`).
 * Hosted citizen mode requires exact HTTPS origins, Firebase config, and workload identity,
 * and refuses emulator URLs or local dev API overrides.
 * Local emulator mode requires an explicit loopback `HOSTED_FIREBASE_AUTH_EMULATOR_URL`
 * and forbids any HTTPS hosted origin.
 */
export function citizenConfig(env: Environment = process.env): CitizenRuntimeConfig | null {
  if (env.HOSTED_WORKSPACE_ENABLED === "true") return null;
  if (env.HOSTED_CITIZEN_ENABLED !== "true") return null;

  const termsVersion = (env.HOSTED_CITIZEN_TERMS_VERSION ?? DEFAULT_TERMS_VERSION).trim();
  if (!termsVersion || termsVersion.length > 64) return null;

  const emulatorUrl = env.HOSTED_FIREBASE_AUTH_EMULATOR_URL;
  const devApi = env.HOSTED_CITIZEN_DEV_API_ORIGIN;
  const hostedOrigin = httpsOrigin(env.HOSTED_WEB_ORIGIN);

  // Emulator development mode: strictly loopback, never combined with an HTTPS hosted origin.
  if (emulatorUrl !== undefined) {
    if (hostedOrigin || env.HOSTED_PRIVATE_API_ORIGIN) return null;
    const validEmulator = loopbackOrigin(emulatorUrl);
    if (!validEmulator) return null;
    const validDevApi = devApi ? loopbackOrigin(devApi) : null;
    if (devApi && !validDevApi) return null;
    const validDevOrigin = env.HOSTED_WEB_ORIGIN ? loopbackOrigin(env.HOSTED_WEB_ORIGIN) : null;
    if (env.HOSTED_WEB_ORIGIN && !validDevOrigin) return null;

    const writes = env.HOSTED_WORKSPACE_WRITES_ENABLED !== "false";
    return {
      mode: "emulator",
      api: validDevApi,
      origin: validDevOrigin,
      audience: null,
      firebase: {
        apiKey: env.HOSTED_FIREBASE_WEB_API_KEY || "demo-civiscope-api-key",
        authDomain: env.HOSTED_FIREBASE_AUTH_DOMAIN || "localhost",
        projectId: env.HOSTED_FIREBASE_PROJECT_ID || "demo-civiscope",
      },
      emulatorUrl: validEmulator,
      writes,
      publicRequests: env.HOSTED_PUBLIC_REQUESTS_ENABLED === "true",
      termsVersion,
      ...authPages(env, writes),
    };
  }

  // Hosted citizen mode: never allow local dev API overrides or missing Firebase/API config.
  if (devApi !== undefined) return null;
  const api = httpsOrigin(env.HOSTED_PRIVATE_API_ORIGIN);
  const audience = env.HOSTED_WORKLOAD_AUDIENCE;
  const apiKey = env.HOSTED_FIREBASE_WEB_API_KEY;
  const authDomain = env.HOSTED_FIREBASE_AUTH_DOMAIN;
  const projectId = env.HOSTED_FIREBASE_PROJECT_ID;
  const synthetic = hasValidSyntheticPolicy(env);
  // Hosted citizen mode always requires #96's nonce CSP and exact Host policy
  // because browserLocalPersistence stores refresh tokens on the origin.
  // Reference process.env.HOSTED_NONCE_BUILD directly so Next.js inlines it at build time.
  const nonceBuild = env === process.env ? process.env.HOSTED_NONCE_BUILD : env.HOSTED_NONCE_BUILD;
  if (synthetic !== "valid" || nonceBuild !== "true") return null;
  if (!api || !hostedOrigin || !audience || !apiKey || !authDomain || !projectId) return null;
  if (api === hostedOrigin || !/^[a-z0-9.-]+$/i.test(authDomain)) return null;

  const writes = env.HOSTED_WORKSPACE_WRITES_ENABLED === "true";
  return {
    mode: "hosted",
    api,
    origin: hostedOrigin,
    audience,
    firebase: { apiKey, authDomain, projectId },
    emulatorUrl: null,
    writes,
    publicRequests: env.HOSTED_PUBLIC_REQUESTS_ENABLED === "true",
    termsVersion,
    ...authPages(env, writes),
  };
}

export function toCitizenClientConfig(config: CitizenRuntimeConfig): CitizenClientConfig {
  return {
    mode: config.mode,
    firebase: config.firebase,
    emulatorUrl: config.emulatorUrl,
    writes: config.writes,
    termsVersion: config.termsVersion,
    apiConfigured: config.api !== null,
    passwordAuthEnabled: config.passwordAuth,
    registrationOpen: config.registration,
  };
}
