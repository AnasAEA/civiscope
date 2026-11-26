import assert from "node:assert/strict";
import test from "node:test";

import {
  CitizenApiError,
  createCitizenApiClient,
  withRecentSignInRetry,
} from "../lib/citizen-api.ts";
import {
  CITIZEN_PASSTHROUGH_ERRORS,
  resolveCitizenProxyError,
} from "../lib/citizen-errors.ts";

const UUID1 = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const UUID2 = "1a2b3c4d-1111-4222-8333-444455556666";
const NOW = "2026-12-02T10:00:00+00:00";

test("proxy error resolver passes through all pinned contract details unchanged", () => {
  for (const [statusKey, details] of Object.entries(CITIZEN_PASSTHROUGH_ERRORS)) {
    const status = Number(statusKey);
    for (const detail of details) {
      const resolved = resolveCitizenProxyError(status, detail, status === 429 ? "45" : null);
      assert.equal(resolved.status, status);
      assert.equal(resolved.detail, detail);
      if (status === 429) assert.equal(resolved.retryAfter, "45");
    }
  }
});

test("proxy error resolver falls back to generic messages for unlisted details and server errors", () => {
  assert.deepEqual(resolveCitizenProxyError(403, "Internal debug reason"), {
    status: 403,
    detail: "You do not have access to this action",
  });
  assert.deepEqual(resolveCitizenProxyError(403, "Workload access required"), {
    status: 503,
    detail: "Workspace temporarily unavailable",
  });
  assert.deepEqual(resolveCitizenProxyError(500, "Traceback..."), {
    status: 503,
    detail: "Workspace temporarily unavailable",
  });
  assert.deepEqual(resolveCitizenProxyError(429, "Other limit", "12"), {
    status: 429,
    detail: "Submission limit reached",
    retryAfter: "12",
  });
});

test("typed citizen API client validates P0 shapes and omits Civiscope-Invitation on contributions", async () => {
  const calls: { url: string; method: string; headers: Headers; body: string | null }[] = [];

  const mockFetch: typeof fetch = async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const headers = new Headers(init?.headers);
    const body = typeof init?.body === "string" ? init.body : null;
    calls.push({ url, method, headers, body });

    if (url === "/api/workspace/me" && method === "GET") {
      return Response.json({
        principal_id: UUID1,
        handle: "citizen-7k2m9qxa",
        locale: "fr",
        account_type: "citizen",
        admin_permissions: [],
        status: "active",
        restriction: null,
        trust: "new",
        access_mode: "read_write",
        stage: "rehearsal",
        controls: { registration: true, investigations: true, contributions: true, corrections: true, comments: true },
        limits: {
          investigations: { used: 0, limit: 1, resets_at: null },
          contributions: { used: 1, limit: 3, resets_at: NOW },
          corrections: { used: 0, limit: 2, resets_at: null },
          comments: { used: 0, limit: 10, resets_at: null },
          moderation_requests: { used: 0, limit: 5, resets_at: null },
        },
        collections: [{ collection_id: "citizen-synthetic", work: "synthetic" }],
      });
    }
    if (url === `/api/workspace/investigations/${UUID1}/contributions` && method === "POST") {
      assert.equal(headers.get("civiscope-invitation"), null);
      return Response.json(
        { contribution_id: UUID2, investigation_id: UUID1, receipt_id: UUID2, accepted_revision: 2 },
        { status: 202 },
      );
    }
    if (url === `/api/workspace/investigations/${UUID1}/corrections` && method === "GET") {
      return Response.json({
        items: [{
          correction_id: UUID2,
          investigation_id: UUID1,
          action: "reject",
          target_version_record_id: UUID1,
          relationship_id: "rel_123",
          prior_correction_id: null,
          reason: "Unrelated source",
          author: { handle: "citizen-7k2m9qxa" },
          authority: "citizen",
          disputed: false,
          created_at: NOW,
          accepted_revision: 4,
          active: true,
          successor_id: null,
        }],
      });
    }
    if (url === "/api/workspace/me/sessions/revoke" && method === "POST") {
      return new Response(null, { status: 204 });
    }
    if (url === "/api/workspace/admin/controls/registration" && method === "PUT") {
      return new Response(null, { status: 204 });
    }
    return Response.json({ detail: "Resource not found" }, { status: 404 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);

  const me = await client.getMe();
  assert.equal(me.handle, "citizen-7k2m9qxa");
  assert.equal(me.locale, "fr");
  assert.equal(me.limits.investigations.resets_at, null);

  const contrib = await client.addContribution(UUID1, {
    submitted_url: "https://example.org/doc",
    evidence_request_id: null,
  });
  assert.equal(contrib.accepted_revision, 2);

  const corrections = await client.listCorrections(UUID1);
  assert.equal(corrections.items[0].author.handle, "citizen-7k2m9qxa");
  assert.equal(corrections.items[0].authority, "citizen");

  await client.revokeSessions();
  await client.adminSetControl("registration", false);
  assert.equal(calls.at(-1)?.method, "PUT");
  assert.equal(calls.at(-1)?.body, JSON.stringify({ enabled: false }));
});

test("withRecentSignInRetry reauthenticates once on 403 Recent sign-in required", async () => {
  let attempts = 0;
  let reauthCalls = 0;

  const result = await withRecentSignInRetry(
    async () => {
      attempts += 1;
      if (attempts === 1) throw new CitizenApiError(403, "Recent sign-in required");
      return "ok";
    },
    async () => {
      reauthCalls += 1;
    },
  );

  assert.equal(result, "ok");
  assert.equal(attempts, 2);
  assert.equal(reauthCalls, 1);
});
