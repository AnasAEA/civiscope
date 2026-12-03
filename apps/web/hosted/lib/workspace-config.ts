import { httpsOrigin, syntheticSecurity } from "./synthetic-security";

export function workspaceConfig() {
  if (process.env.LIVE_CANONICAL_ORIGIN === "https://civiscope.cloud.run" ||
      process.env.HOSTED_WORKSPACE_ENABLED !== "true") return null;
  const api = httpsOrigin(process.env.HOSTED_PRIVATE_API_ORIGIN);
  const origin = httpsOrigin(process.env.HOSTED_WEB_ORIGIN);
  const audience = process.env.HOSTED_WORKLOAD_AUDIENCE;
  const apiKey = process.env.HOSTED_FIREBASE_WEB_API_KEY;
  const authDomain = process.env.HOSTED_FIREBASE_AUTH_DOMAIN;
  const projectId = process.env.HOSTED_FIREBASE_PROJECT_ID;
  const synthetic = syntheticSecurity();
  if (synthetic === "invalid" || (synthetic && process.env.HOSTED_NONCE_BUILD !== "true")) return null;
  if (!api || !origin || !audience || !apiKey || !authDomain || !projectId) return null;
  if (api === origin || !/^[a-z0-9.-]+$/i.test(authDomain)) return null;
  return {
    api,
    origin,
    audience,
    firebase: { apiKey, authDomain, projectId },
    writes: synthetic !== null && process.env.HOSTED_WORKSPACE_WRITES_ENABLED === "true",
    publicRequests: process.env.HOSTED_PUBLIC_REQUESTS_ENABLED === "true",
  };
}
