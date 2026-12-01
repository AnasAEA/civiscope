import assert from "node:assert/strict";
import test from "node:test";

import { CitizenApiError, createCitizenApiClient, withVerifiedEmailTokenRetry } from "../lib/citizen-api.ts";
import {
  PASSWORD_SESSION_ENDED_MESSAGE,
  SESSION_CHECK_FAILED_MESSAGE,
  SessionProviderError,
  validatedIdToken,
} from "../lib/session-provider.ts";

type TokenResult = { token: string; signInProvider: string | null };

// A Firebase User as validatedIdToken sees it. getIdToken stands for what a second call could
// return once another tab copied a password session in: it must never be used.
function session(results: TokenResult[] | (() => Promise<TokenResult>)) {
  const calls: Array<boolean | undefined> = [];
  const queue = Array.isArray(results) ? [...results] : null;
  return {
    calls,
    getIdTokenResult: async (forceRefresh?: boolean) => {
      calls.push(forceRefresh);
      if (queue) return queue.shift() ?? { token: "tok-password", signInProvider: "password" };
      return (results as () => Promise<TokenResult>)();
    },
    getIdToken: async (): Promise<string> => {
      throw new Error("getIdToken must not be used: its token was never checked");
    },
  };
}

const google = { token: "tok-google", signInProvider: "google.com" };
const password = { token: "tok-password", signInProvider: "password" };

async function rejection(promise: Promise<unknown>): Promise<SessionProviderError> {
  const error = await promise.then(
    () => assert.fail("expected the session to be refused"),
    (err: unknown) => err,
  );
  assert(error instanceof SessionProviderError, `expected a SessionProviderError, got ${String(error)}`);
  return error;
}

test("google-only returns the exact token it checked, from one getIdTokenResult call", async () => {
  const user = session([google, password]);
  assert.equal(await validatedIdToken(false, user), "tok-google");
  assert.deepEqual(user.calls, [false]);
});

test("google-only passes forceRefresh through and checks the refreshed token", async () => {
  const user = session([password]);
  const error = await rejection(validatedIdToken(false, user, true));
  assert.equal(error.reason, "not_google");
  assert.deepEqual(user.calls, [true]);
});

test("google-only refuses a password session, also on an account with Google linked", async () => {
  // Linked providers don't matter here: only the token's sign-in method is read.
  for (const result of [password, { token: "tok-none", signInProvider: null }]) {
    const error = await rejection(validatedIdToken(false, session([result])));
    assert.equal(error.reason, "not_google");
    assert.equal(error.message, PASSWORD_SESSION_ENDED_MESSAGE);
    assert.equal(error.code, "civiscope/session-not-allowed");
  }
});

test("google-only fails closed when the token can't be read", async () => {
  const network = Object.assign(new Error("network"), { code: "auth/network-request-failed" });
  const error = await rejection(validatedIdToken(false, session(async () => Promise.reject(network))));
  assert.equal(error.reason, "unverified");
  assert.equal(error.message, SESSION_CHECK_FAILED_MESSAGE);
  assert.equal(error.cause, network);
});

test("full-provider mode returns any session's token and keeps Firebase errors as they are", async () => {
  assert.equal(await validatedIdToken(true, session([password])), "tok-password");
  const disabled = Object.assign(new Error("disabled"), { code: "auth/user-disabled" });
  await assert.rejects(validatedIdToken(true, session(async () => Promise.reject(disabled))), disabled);
});

function recordingFetch(answers: Array<() => Response>) {
  const sent: Array<{ url: string; authorization: string | null }> = [];
  const fetchImpl = async (url: string, init?: RequestInit) => {
    sent.push({ url, authorization: new Headers(init?.headers).get("Authorization") });
    const next = answers.shift();
    return next ? next() : new Response(null, { status: 204 });
  };
  return { sent, fetchImpl };
}

test("the API client sends nothing when the session is refused", async () => {
  const { sent, fetchImpl } = recordingFetch([]);
  const api = createCitizenApiClient(
    (forceRefresh) => validatedIdToken(false, session([password]), forceRefresh),
    fetchImpl as typeof fetch,
  );
  await assert.rejects(api.getMe(), (err: unknown) => {
    assert(err instanceof CitizenApiError);
    assert.equal(err.status, 401);
    assert.equal(err.detail, PASSWORD_SESSION_ENDED_MESSAGE);
    return true;
  });
  await assert.rejects(api.closeAccount());
  assert.deepEqual(sent, []);
});

test("a retry with a forced refresh is checked like the first request", async () => {
  // GET /me answers "Email verification required" once. The retry forces a refresh, and the
  // refreshed token is a password one: no second request.
  const user = session([google, password]);
  const { sent, fetchImpl } = recordingFetch([
    () => Response.json({ detail: "Email verification required" }, { status: 403 }),
  ]);
  const api = createCitizenApiClient(
    (forceRefresh) => validatedIdToken(false, user, forceRefresh),
    fetchImpl as typeof fetch,
  );
  await assert.rejects(
    withVerifiedEmailTokenRetry((forceRefresh) => api.getMe(undefined, forceRefresh), () => true),
    (err: unknown) => err instanceof CitizenApiError && err.status === 401,
  );
  assert.deepEqual(user.calls, [false, true]);
  assert.deepEqual(sent.map((r) => r.authorization), ["Bearer tok-google"]);
});
