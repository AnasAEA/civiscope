export type ServerEnv =
  | { ok: true; apiBaseUrl: string }
  | { ok: false; error: string };

/** Validates server-side configuration. Errors never echo the configured value. */
export function readServerEnv(raw = process.env.API_BASE_URL): ServerEnv {
  if (!raw) {
    return {
      ok: false,
      error: "API_BASE_URL is not set. Run make setup, then start the stack with make dev.",
    };
  }

  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return { ok: false, error: "API_BASE_URL is not a valid URL." };
  }

  if (url.protocol !== "http:" && url.protocol !== "https:") {
    return { ok: false, error: "API_BASE_URL must use http or https." };
  }

  return { ok: true, apiBaseUrl: raw.replace(/\/+$/, "") };
}
