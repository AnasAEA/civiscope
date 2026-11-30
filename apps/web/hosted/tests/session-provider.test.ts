import assert from "node:assert/strict";
import test from "node:test";

import { checkSessionProvider } from "../lib/session-provider.ts";

// A session as the pages see it: providerData lists the linked methods, the token says which
// one this session used.
function session(signInProvider: string | null, linked: string[]) {
  return {
    providerData: linked.map((providerId) => ({ providerId })),
    getIdTokenResult: async () => ({ signInProvider }),
  };
}

test("google-only mode accepts a session that signed in with Google", async () => {
  assert.equal(await checkSessionProvider(false, session("google.com", ["google.com"])), "allowed");
  assert.equal(await checkSessionProvider(false, session("google.com", ["google.com", "password"])), "allowed");
});

test("google-only mode rejects a Google-linked account that signed in with its password", async () => {
  assert.equal(await checkSessionProvider(false, session("password", ["google.com", "password"])), "not_google");
  assert.equal(await checkSessionProvider(false, session("password", ["password"])), "not_google");
  assert.equal(await checkSessionProvider(false, session(null, ["google.com"])), "not_google");
});

test("google-only mode fails closed when the token can't be read", async () => {
  const broken = {
    getIdTokenResult: async (): Promise<{ signInProvider: string | null }> => {
      throw new Error("auth/network-request-failed");
    },
  };
  assert.equal(await checkSessionProvider(false, broken), "unverified");
});

test("full-provider mode accepts any session without reading the token", async () => {
  const untouched = {
    getIdTokenResult: async (): Promise<{ signInProvider: string | null }> => {
      throw new Error("must not be called with password sign-in on");
    },
  };
  assert.equal(await checkSessionProvider(true, untouched), "allowed");
});
