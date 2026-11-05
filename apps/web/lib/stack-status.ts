import { readServerEnv } from "./env";

export type CheckState = "ok" | "failed" | "unknown";

export type Check = {
  state: CheckState;
  detail: string;
};

export type StackStatus = {
  api: Check;
  database: Check;
};

const TIMEOUT_MS = 3000;

const NOT_CHECKED: Check = {
  state: "unknown",
  detail: "Not checked, because the API could not be reached.",
};

function request(url: string): Promise<Response> {
  return fetch(url, { cache: "no-store", signal: AbortSignal.timeout(TIMEOUT_MS) });
}

/**
 * Runs on the server for each page load, so the browser never talks to the API
 * directly and no API address reaches client code.
 */
export async function getStackStatus(): Promise<StackStatus> {
  const env = readServerEnv();
  if (!env.ok) {
    return { api: { state: "failed", detail: env.error }, database: NOT_CHECKED };
  }

  let api: Check;
  try {
    const health = await request(`${env.apiBaseUrl}/health`);
    api = health.ok
      ? { state: "ok", detail: "The API process answered its liveness check." }
      : { state: "failed", detail: `The API answered its liveness check with HTTP ${health.status}.` };
  } catch {
    return {
      api: { state: "failed", detail: "No answer from the API. Is it running?" },
      database: NOT_CHECKED,
    };
  }

  try {
    const ready = await request(`${env.apiBaseUrl}/ready`);
    const database: Check = ready.ok
      ? { state: "ok", detail: "The API connected to PostgreSQL and ran a test query." }
      : { state: "failed", detail: "The API could not reach PostgreSQL." };
    return { api, database };
  } catch {
    return {
      api,
      database: { state: "failed", detail: "The API's readiness check did not answer in time." },
    };
  }
}
