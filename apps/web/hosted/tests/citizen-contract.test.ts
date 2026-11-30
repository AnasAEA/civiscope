import assert from "node:assert/strict";
import test from "node:test";

import {
  activityDisputableAction,
  adminAuditRowSchema,
  CitizenApiError,
  correctionModerationOptions,
  createCitizenApiClient,
  DEFAULT_CITIZEN_LOCALE,
  formatCorrectionAction,
  investigationLockDisputableAction,
  mapCitizenApiError,
  moderationRequestCreatedSchema,
  REGISTRATION_CLOSED_MESSAGE,
  resolveCitizenLocale,
  submitCorrectionModerationRequest,
  submitModerationActionDispute,
  withRecentSignInRetry,
  withVerifiedEmailTokenRetry,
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

test("withVerifiedEmailTokenRetry refreshes the token once for a verified user with a stale claim", async () => {
  const refreshFlags: boolean[] = [];
  const result = await withVerifiedEmailTokenRetry(
    async (forceRefresh) => {
      refreshFlags.push(forceRefresh);
      if (refreshFlags.length > 2) throw new Error("retried more than once");
      if (!forceRefresh) throw new CitizenApiError(403, "Email verification required");
      return "ok";
    },
    () => true,
  );
  assert.equal(result, "ok");
  assert.deepEqual(refreshFlags, [false, true]);
});

test("withVerifiedEmailTokenRetry stops after one retry and never retries other answers", async () => {
  const cases: [string, CitizenApiError, boolean, boolean[]][] = [
    ["still unverified after the refresh", new CitizenApiError(403, "Email verification required"), true, [false, true]],
    ["the user object says unverified", new CitizenApiError(403, "Email verification required"), false, [false]],
    ["registration required", new CitizenApiError(403, "Registration required"), true, [false]],
    ["account closed", new CitizenApiError(403, "Account closed"), true, [false]],
    ["sign-in expired", new CitizenApiError(401, "Valid sign-in required"), true, [false]],
  ];
  for (const [label, error, emailVerified, expectedFlags] of cases) {
    const refreshFlags: boolean[] = [];
    await assert.rejects(
      withVerifiedEmailTokenRetry(
        async (forceRefresh) => {
          refreshFlags.push(forceRefresh);
          // An unbounded retry would otherwise loop until the heap runs out.
          if (refreshFlags.length > 2) throw new Error("retried more than once");
          throw error;
        },
        () => emailVerified,
      ),
      (thrown) => thrown === error,
      label,
    );
    assert.deepEqual(refreshFlags, expectedFlags, label);
  }
});

test("a failed forced refresh on GET /me is mapped like any other token error", async () => {
  const cases: [string, string, number, string][] = [
    ["expired session", "auth/user-token-expired", 401, "Valid sign-in required"],
    ["revoked or invalid token", "auth/invalid-user-token", 401, "Valid sign-in required"],
    ["disabled account", "auth/user-disabled", 403, "Account suspended"],
    ["network failure", "auth/network-request-failed", 503, "Workspace temporarily unavailable"],
  ];
  for (const [label, code, status, detail] of cases) {
    const tokenRequests: (boolean | undefined)[] = [];
    let fetchCalls = 0;
    const client = createCitizenApiClient(
      async (forceRefresh) => {
        tokenRequests.push(forceRefresh);
        if (forceRefresh) throw Object.assign(new Error(code), { code });
        return "stale.claim.token";
      },
      async () => {
        fetchCalls += 1;
        if (fetchCalls > 2) throw new Error("retried more than once");
        return Response.json({ detail: "Email verification required" }, { status: 403 });
      },
    );
    await assert.rejects(
      withVerifiedEmailTokenRetry((forceRefresh) => client.getMe(undefined, forceRefresh), () => true),
      (thrown) => thrown instanceof CitizenApiError && thrown.status === status && thrown.detail === detail,
      label,
    );
    assert.deepEqual(tokenRequests, [false, true], label);
    assert.equal(fetchCalls, 1, label);
  }
});

test("admin and moderation schemas match canonical P3 backend response models", async () => {
  const UUID3 = "3c4d5e6f-1111-4222-8333-444455557777";
  const UUID4 = "4d5e6f70-1111-4222-8333-444455558888";

  const mockFetch: typeof fetch = async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";

    if (url === "/api/workspace/admin/accounts?status=closed" && method === "GET") {
      return Response.json({
        items: [
          {
            principal_id: UUID1,
            handle: "citizen-active01",
            account_type: "citizen",
            enrollment: "self_service",
            status: "active",
            created_at: NOW,
            open_requests: 1,
          },
          {
            principal_id: UUID2,
            handle: "citizen-susp0002",
            account_type: "citizen",
            enrollment: "self_service",
            status: "suspended",
            created_at: NOW,
            open_requests: 0,
          },
          {
            principal_id: UUID3,
            handle: "citizen-closed03",
            account_type: "citizen",
            enrollment: "self_service",
            status: "closed",
            created_at: NOW,
            open_requests: 0,
          },
          {
            principal_id: UUID4,
            handle: "citizen-disabl04",
            account_type: "administrator",
            enrollment: "operator",
            status: "disabled",
            created_at: NOW,
            open_requests: 0,
          },
        ],
        next_before: UUID4,
      });
    }

    if (url === `/api/workspace/admin/accounts/${UUID2}` && method === "GET") {
      return Response.json({
        principal_id: UUID2,
        handle: "citizen-susp0002",
        account_type: "citizen",
        enrollment: "self_service",
        status: "suspended",
        created_at: NOW,
        open_requests: 0,
        restrictions: [
          {
            restriction_id: UUID3,
            kind: "suspended",
            reason_code: "abuse",
            note: "Repeated spam",
            ends_at: null,
            actor: { handle: "citizen-admin001" },
            created_at: NOW,
            lifted_at: null,
            lifted_by: null,
          },
        ],
        activity_counts: {
          investigations: 1,
          contributions: 2,
          corrections: 3,
          comments: 4,
          moderation_requests: 1,
        },
      });
    }

    if (url === "/api/workspace/admin/moderation-requests?state=all&limit=25" && method === "GET") {
      return Response.json({
        items: [
          {
            request_id: UUID1,
            kind: "dispute",
            target: { kind: "moderation_action", id: UUID2 },
            investigation_id: UUID3,
            reason_code: "other",
            note: "Please review this hide",
            reporter: { handle: "citizen-7k2m9qxa" },
            state: "open",
            resolution: null,
            target_summary: {
              title: "hide comment",
              excerpt: "Hidden for personal data",
              author: { handle: "citizen-admin001" },
              hidden: true,
              locked: false,
            },
            created_at: NOW,
          },
        ],
        next_before: null,
      });
    }

    if (url === "/api/workspace/admin/moderation-actions?limit=25" && method === "GET") {
      return Response.json({
        items: [
          {
            action_id: UUID2,
            target: { kind: "comment", id: UUID4 },
            investigation_id: UUID3,
            action: "hide",
            reason_code: "personal_data",
            note: "Contains phone number",
            actor: { handle: "citizen-admin001" },
            request_id: UUID1,
            created_at: NOW,
            target_summary: {
              title: "Public procurement review",
              excerpt: "Comment excerpt...",
              author: { handle: "citizen-7k2m9qxa" },
              hidden: true,
              locked: false,
            },
          },
        ],
        next_before: null,
      });
    }

    if (url === "/api/workspace/admin/audit?limit=25" && method === "GET") {
      return Response.json({
        items: [
          {
            event_id: UUID1,
            occurred_at: NOW,
            actor: "operator",
            action: "admin.granted",
            investigation_id: null,
            object_id: UUID4,
            detail: { permission: "admin:moderation" },
          },
          {
            event_id: UUID2,
            occurred_at: NOW,
            actor: { handle: "citizen-admin001" },
            action: "content.hidden",
            investigation_id: UUID3,
            object_id: UUID2,
            detail: {
              target_kind: "comment",
              target_id: UUID4,
              action: "hide",
              reason_code: "personal_data",
            },
          },
        ],
        next_before: UUID2,
      });
    }

    if (url === "/api/workspace/me/moderation-requests" && method === "GET") {
      return Response.json({
        items: [
          {
            request_id: UUID1,
            kind: "flag",
            target: { kind: "comment", id: UUID4 },
            investigation_id: UUID3,
            reason_code: "spam",
            note: "Spam link",
            state: "actioned",
            resolution_note: "Hidden by moderator",
            resolved_at: NOW,
            created_at: NOW,
          },
        ],
        next_before: null,
      });
    }

    if (url === `/api/workspace/admin/moderation-requests/${UUID1}/resolve` && method === "POST") {
      return Response.json({ detail: "Moderation action was superseded" }, { status: 409 });
    }

    return Response.json({ detail: "Resource not found" }, { status: 404 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);

  const accounts = await client.adminListAccounts({ status: "closed" });
  assert.deepEqual(
    accounts.items.map((item) => item.status),
    ["active", "suspended", "closed", "disabled"],
  );
  assert.equal(accounts.next_before, UUID4);

  const detail = await client.adminGetAccount(UUID2);
  assert.equal(detail.restrictions[0].actor.handle, "citizen-admin001");
  assert.equal(detail.restrictions[0].lifted_by, null);
  assert.equal(detail.activity_counts.comments, 4);

  const requests = await client.adminListModerationRequests({ state: "all", limit: 25 });
  assert.equal(requests.items[0].investigation_id, UUID3);
  assert.equal(requests.items[0].target_summary.title, "hide comment");
  assert.equal(requests.items[0].target_summary.hidden, true);
  assert.equal(requests.items[0].target_summary.author?.handle, "citizen-admin001");

  const actions = await client.adminListModerationActions({ limit: 25 });
  assert.equal(actions.items[0].investigation_id, UUID3);
  assert.equal(actions.items[0].target_summary.title, "Public procurement review");
  assert.equal(actions.items[0].target_summary.excerpt, "Comment excerpt...");

  const audit = await client.adminListAudit({ limit: 25 });
  assert.equal(audit.items[0].event_id, UUID1);
  assert.equal(audit.items[0].occurred_at, NOW);
  assert.equal(audit.items[0].actor, "operator");
  assert.deepEqual(audit.items[1].actor, { handle: "citizen-admin001" });
  assert.equal(audit.items[1].object_id, UUID2);
  assert.equal(audit.items[1].detail.target_kind, "comment");

  const myRequests = await client.listMyModerationRequests();
  assert.equal(myRequests.items[0].investigation_id, UUID3);
  assert.equal(myRequests.items[0].resolved_at, NOW);

  // Reject legacy non-canonical audit shape (string handle actor / created_at).
  assert.equal(
    adminAuditRowSchema.safeParse({
      audit_id: UUID1,
      created_at: NOW,
      actor: "citizen-admin001",
      action: "content.hidden",
    }).success,
    false,
  );

  // Handle 409 "Moderation action was superseded" explicitly in proxy and client error mapping.
  assert.deepEqual(resolveCitizenProxyError(409, "Moderation action was superseded"), {
    status: 409,
    detail: "Moderation action was superseded",
    retryAfter: undefined,
  });

  await assert.rejects(
    () => client.adminResolveModerationRequest(UUID1, { outcome: "overturned", note: "Overturn" }),
    (err: unknown) => {
      assert.ok(err instanceof CitizenApiError);
      assert.equal(err.status, 409);
      assert.equal(err.detail, "Moderation action was superseded");
      assert.match(mapCitizenApiError(err), /superseded/i);
      return true;
    },
  );
});

test("GET /me accepts null locale for operator-enrolled accounts and resolves default language", async () => {
  const mockFetch: typeof fetch = async () =>
    Response.json({
      principal_id: UUID1,
      handle: "citizen-admin001",
      locale: null,
      account_type: "administrator",
      admin_permissions: ["admin:accounts", "admin:moderation"],
      status: "active",
      restriction: null,
      trust: "standard",
      access_mode: "read_write",
      stage: "rehearsal",
      controls: { registration: true, investigations: true, contributions: true, corrections: true, comments: true },
      limits: {
        investigations: { used: 0, limit: 10, resets_at: null },
        contributions: { used: 0, limit: 20, resets_at: null },
        corrections: { used: 0, limit: 20, resets_at: null },
        comments: { used: 0, limit: 50, resets_at: null },
        moderation_requests: { used: 0, limit: 20, resets_at: null },
      },
      collections: [{ collection_id: "citizen-synthetic", work: "synthetic" }],
    });

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);
  const me = await client.getMe();
  assert.equal(me.locale, null);
  assert.equal(resolveCitizenLocale(me.locale), DEFAULT_CITIZEN_LOCALE);
  assert.equal(resolveCitizenLocale("fr"), "fr");
});

test("moderation-action discovery DTOs, dispute submission, stale handling, and privacy boundaries", async () => {
  const INV_ID = "5e6f7081-1111-4222-8333-444455559999";
  const HIDE_ACTION_ID = "6f708192-1111-4222-8333-44445555aaaa";
  const LOCK_ACTION_ID = "708192a3-1111-4222-8333-44445555bbbb";
  const REQ_ID = "8192a3b4-1111-4222-8333-44445555cccc";
  const submittedBodies: Record<string, unknown>[] = [];
  let staleMode = false;

  const mockFetch: typeof fetch = async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";

    if (url === "/api/workspace/me/activity?limit=20" && method === "GET") {
      return Response.json({
        items: [
          {
            kind: "comment",
            id: UUID1,
            investigation_id: INV_ID,
            title: null,
            created_at: NOW,
            receipt_id: null,
            state: "hidden",
            moderation_action_id: HIDE_ACTION_ID,
          },
          {
            kind: "investigation",
            id: INV_ID,
            investigation_id: INV_ID,
            title: "Municipal contracts",
            created_at: NOW,
            receipt_id: UUID2,
            state: "completed",
            moderation_action_id: LOCK_ACTION_ID,
          },
          {
            kind: "investigation",
            id: "92a3b4c5-1111-4222-8333-44445555dddd",
            investigation_id: "92a3b4c5-1111-4222-8333-44445555dddd",
            title: null,
            created_at: NOW,
            receipt_id: UUID2,
            state: "completed",
            moderation_action_id: HIDE_ACTION_ID,
          },
          {
            kind: "contribution",
            id: UUID2,
            investigation_id: INV_ID,
            title: "Municipal contracts",
            created_at: NOW,
            receipt_id: UUID2,
            state: null,
            moderation_action_id: null,
          },
        ],
        next_before: null,
      });
    }

    if (url === `/api/workspace/investigations/${INV_ID}` && method === "GET") {
      return Response.json({
        investigation_id: INV_ID,
        revision: 3,
        applied_revision: 3,
        update_pending: false,
        current_version: {
          version_record_id: UUID1,
          sequence: 2,
          created_at: NOW,
        },
        active_correction_ids: [],
        title: "Municipal contracts",
        created_by: { handle: "citizen-7k2m9qxa" },
        locked: true,
        lock_action_id: LOCK_ACTION_ID,
        following: true,
      });
    }

    if (url === "/api/workspace/moderation-requests" && method === "POST") {
      const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
      submittedBodies.push(parsed);
      if (staleMode) {
        return Response.json({ detail: "Resource not found" }, { status: 404 });
      }
      return Response.json({ request_id: REQ_ID, state: "open" }, { status: 201 });
    }

    return Response.json({ detail: "Resource not found" }, { status: 404 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);

  // 1. Personal activity discovery (owner-only moderation_action_id)
  const activity = await client.listActivity({ limit: 20 });
  assert.equal(activity.items[0].moderation_action_id, HIDE_ACTION_ID);
  assert.equal(activity.items[1].moderation_action_id, LOCK_ACTION_ID);
  assert.equal(activity.items[2].moderation_action_id, HIDE_ACTION_ID);
  assert.equal(activity.items[3].moderation_action_id, null);

  const hiddenCommentAction = activityDisputableAction(activity.items[0]);
  assert.deepEqual(hiddenCommentAction, {
    actionId: HIDE_ACTION_ID,
    source: "activity",
    targetLabel: "Hidden comment",
    decisionKind: "hide",
    investigationId: INV_ID,
  });

  // Investigation activity `state` is job status (e.g. "completed"), not moderation status:
  // non-null title => lock, null title => hide.
  const lockedInvFromActivity = activityDisputableAction(activity.items[1]);
  assert.equal(lockedInvFromActivity?.decisionKind, "lock");
  assert.equal(lockedInvFromActivity?.targetLabel, "Municipal contracts");

  const hiddenInvFromActivity = activityDisputableAction(activity.items[2]);
  assert.equal(hiddenInvFromActivity?.decisionKind, "hide");
  assert.equal(hiddenInvFromActivity?.targetLabel, "Hidden investigation");

  assert.equal(activityDisputableAction(activity.items[3]), null);

  // Comments/corrections with non-null titles are still hides (never locks).
  assert.equal(
    activityDisputableAction({
      ...activity.items[0],
      title: "Visible parent investigation",
    })?.decisionKind,
    "hide",
  );

  // Privacy/eligibility boundary: contributions and moderation_requests are never disputable via activity.
  assert.equal(
    activityDisputableAction({
      ...activity.items[3],
      moderation_action_id: HIDE_ACTION_ID,
    }),
    null,
  );

  // 2. Investigation detail discovery (lock_action_id)
  const detail = await client.getInvestigation(INV_ID);
  assert.equal(detail.locked, true);
  assert.equal(detail.lock_action_id, LOCK_ACTION_ID);
  const lockAction = investigationLockDisputableAction(detail);
  assert.deepEqual(lockAction, {
    actionId: LOCK_ACTION_ID,
    source: "investigation",
    targetLabel: "Municipal contracts",
    decisionKind: "lock",
    investigationId: INV_ID,
  });
  // Unlocked investigations are never disputable even if an ID were present.
  assert.equal(investigationLockDisputableAction({ ...detail, locked: false }), null);

  // 3. Submit dispute through POST /moderation-requests (omits empty note, uses provided idempotency key)
  assert.ok(hiddenCommentAction);
  const submitted = await submitModerationActionDispute(client, hiddenCommentAction, {
    reasonCode: "other",
    note: "   ",
    idempotencyKey: "dsp_1234567890abcdef",
  });
  assert.equal(submitted.outcome, "submitted");
  if (submitted.outcome === "submitted") {
    assert.equal(submitted.requestId, REQ_ID);
  }
  assert.deepEqual(submittedBodies[0], {
    kind: "dispute",
    target: { kind: "moderation_action", id: HIDE_ACTION_ID },
    reason_code: "other",
    idempotency_key: "dsp_1234567890abcdef",
  });

  // 4. Stale action (404 Resource not found) is handled gracefully without leaking hidden/superseded state.
  staleMode = true;
  assert.ok(lockAction);
  const stale = await submitModerationActionDispute(client, lockAction, {
    reasonCode: "other",
    note: "Please unlock",
    idempotencyKey: "dsp_abcdef1234567890",
  });
  assert.equal(stale.outcome, "stale");
  assert.match(stale.message, /no longer active/i);
  assert.doesNotMatch(stale.message, /superseded|restored|unlocked|hidden/i);
});

test("c394dad contract alignment: comment retract 403, target mismatch 422, and moderation replay state", async () => {
  // 1. Missing passthrough errors from contract pin c394dad
  assert.deepEqual(resolveCitizenProxyError(403, "Only the comment author can retract a comment"), {
    status: 403,
    detail: "Only the comment author can retract a comment",
    retryAfter: undefined,
  });
  assert.deepEqual(resolveCitizenProxyError(422, "Moderation request does not match target"), {
    status: 422,
    detail: "Moderation request does not match target",
    retryAfter: undefined,
  });
  assert.match(
    mapCitizenApiError(new CitizenApiError(403, "Only the comment author can retract a comment")),
    /author of a comment/i,
  );
  assert.match(
    mapCitizenApiError(new CitizenApiError(422, "Moderation request does not match target")),
    /does not match/i,
  );

  // 2. Moderation replay response schema preserves state === "open" (state when filed);
  //    authoritative current state is read from GET /me/moderation-requests.
  assert.equal(
    moderationRequestCreatedSchema.safeParse({ request_id: UUID1, state: "open" }).success,
    true,
  );
  assert.equal(
    moderationRequestCreatedSchema.safeParse({ request_id: UUID1, state: "overturned" }).success,
    false,
  );

  const mockFetch: typeof fetch = async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url === "/api/workspace/moderation-requests" && method === "POST") {
      // Idempotent replay still returns state: "open" even after resolution.
      return Response.json({ request_id: UUID1, state: "open" }, { status: 201 });
    }
    if (url === "/api/workspace/me/moderation-requests" && method === "GET") {
      return Response.json({
        items: [
          {
            request_id: UUID1,
            kind: "dispute",
            target: { kind: "moderation_action", id: UUID2 },
            investigation_id: UUID2,
            reason_code: "other",
            note: "Please review",
            state: "overturned",
            resolution_note: "Action reversed after review",
            resolved_at: NOW,
            created_at: NOW,
          },
        ],
        next_before: null,
      });
    }
    return Response.json({ detail: "Resource not found" }, { status: 404 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);
  const replayed = await client.createModerationRequest({
    kind: "dispute",
    target: { kind: "moderation_action", id: UUID2 },
    reason_code: "other",
    note: "Please review",
    idempotency_key: "dsp_replay_123456",
  });
  assert.equal(replayed.request_id, UUID1);
  assert.equal(replayed.state, "open");

  const current = await client.listMyModerationRequests();
  assert.equal(current.items[0].request_id, UUID1);
  assert.equal(current.items[0].state, "overturned");
  assert.equal(current.items[0].resolution_note, "Action reversed after review");
});

test("amendment 16 (3c23a21): withdrawal corrections disallow disputes, allow flags, and preserve replay handling", async () => {
  // 1. 422 passthrough and client error mapping
  assert.deepEqual(resolveCitizenProxyError(422, "Withdrawal corrections cannot be disputed"), {
    status: 422,
    detail: "Withdrawal corrections cannot be disputed",
    retryAfter: undefined,
  });
  assert.match(
    mapCitizenApiError(new CitizenApiError(422, "Withdrawal corrections cannot be disputed")),
    /cannot be disputed/i,
  );

  // 2. UI eligibility rules: withdraw cannot be disputed but can be flagged; reject/supersede allow both
  assert.deepEqual(correctionModerationOptions({ action: "withdraw" }), {
    canDispute: false,
    canFlag: true,
  });
  assert.deepEqual(correctionModerationOptions({ action: "reject" }), {
    canDispute: true,
    canFlag: true,
  });
  assert.deepEqual(correctionModerationOptions({ action: "supersede" }), {
    canDispute: true,
    canFlag: true,
  });

  // 3. Client behavior: flag on withdrawal succeeds (201, state: "open"), dispute returns 422,
  //    replay stays state: "open" while GET /me/moderation-requests returns current state.
  const mockFetch: typeof fetch = async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url === "/api/workspace/moderation-requests" && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}")) as { kind?: string };
      if (body.kind === "dispute") {
        return Response.json({ detail: "Withdrawal corrections cannot be disputed" }, { status: 422 });
      }
      return Response.json({ request_id: UUID1, state: "open" }, { status: 201 });
    }
    if (url === "/api/workspace/me/moderation-requests" && method === "GET") {
      return Response.json({
        items: [
          {
            request_id: UUID1,
            kind: "flag",
            target: { kind: "correction", id: UUID2 },
            investigation_id: UUID2,
            reason_code: "abuse",
            note: "Abusive withdrawal note",
            state: "dismissed",
            resolution_note: "Reviewed by moderator",
            resolved_at: NOW,
            created_at: NOW,
          },
        ],
        next_before: null,
      });
    }
    return Response.json({ detail: "Resource not found" }, { status: 404 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);

  const flagRes = await client.createModerationRequest({
    kind: "flag",
    target: { kind: "correction", id: UUID2 },
    reason_code: "abuse",
    note: "Abusive withdrawal note",
    idempotency_key: "mod_flag_withdraw_01",
  });
  assert.equal(flagRes.request_id, UUID1);
  assert.equal(flagRes.state, "open");

  await assert.rejects(
    () =>
      client.createModerationRequest({
        kind: "dispute",
        target: { kind: "correction", id: UUID2 },
        reason_code: "wrong_correction",
        idempotency_key: "mod_dispute_withdraw_01",
      }),
    (err: unknown) => {
      assert.ok(err instanceof CitizenApiError);
      assert.equal(err.status, 422);
      assert.equal(err.detail, "Withdrawal corrections cannot be disputed");
      return true;
    },
  );

  // Replay of the flag still returns state: "open", while GET /me/moderation-requests holds "dismissed".
  const replayRes = await client.createModerationRequest({
    kind: "flag",
    target: { kind: "correction", id: UUID2 },
    reason_code: "abuse",
    note: "Abusive withdrawal note",
    idempotency_key: "mod_flag_withdraw_01",
  });
  assert.equal(replayRes.state, "open");

  const mine = await client.listMyModerationRequests();
  assert.equal(mine.items[0].state, "dismissed");
});

test("correction moderation helper handles stale 404 neutrally, maps 422, and formats readable action labels", async () => {
  // Readable labels instead of raw action enum values
  assert.equal(formatCorrectionAction("reject"), "Rejection");
  assert.equal(formatCorrectionAction("withdraw"), "Withdrawal");
  assert.equal(formatCorrectionAction("supersede"), "Replacement");

  let mode: "ok" | "stale" | "withdraw_422" = "ok";
  const sentBodies: Record<string, unknown>[] = [];
  const mockFetch: typeof fetch = async (_input, init) => {
    sentBodies.push(JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>);
    if (mode === "stale") {
      return Response.json({ detail: "Resource not found" }, { status: 404 });
    }
    if (mode === "withdraw_422") {
      return Response.json({ detail: "Withdrawal corrections cannot be disputed" }, { status: 422 });
    }
    return Response.json({ request_id: UUID1, state: "open" }, { status: 201 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);

  // Successful dispute omits blank note and returns submitted outcome
  const ok = await submitCorrectionModerationRequest(client, {
    correctionId: UUID2,
    kind: "dispute",
    reasonCode: "wrong_correction",
    note: "   ",
    idempotencyKey: "mod_corr_ok_0001",
  });
  assert.equal(ok.outcome, "submitted");
  if (ok.outcome === "submitted") {
    assert.equal(ok.requestId, UUID1);
  }
  assert.deepEqual(sentBodies[0], {
    kind: "dispute",
    target: { kind: "correction", id: UUID2 },
    reason_code: "wrong_correction",
    idempotency_key: "mod_corr_ok_0001",
  });

  // 404 on dispute or flag returns neutral stale outcome (no hidden/deleted leak)
  mode = "stale";
  const staleDispute = await submitCorrectionModerationRequest(client, {
    correctionId: UUID2,
    kind: "dispute",
    reasonCode: "wrong_correction",
    idempotencyKey: "mod_corr_stale_01",
  });
  assert.equal(staleDispute.outcome, "stale");
  assert.match(staleDispute.message, /no longer available to dispute/i);
  assert.doesNotMatch(staleDispute.message, /hidden|deleted|removed/i);

  const staleFlag = await submitCorrectionModerationRequest(client, {
    correctionId: UUID2,
    kind: "flag",
    reasonCode: "abuse",
    idempotencyKey: "mod_corr_stale_02",
  });
  assert.equal(staleFlag.outcome, "stale");
  assert.match(staleFlag.message, /no longer available to flag/i);
  assert.doesNotMatch(staleFlag.message, /hidden|deleted|removed/i);

  // 422 withdrawal dispute returns mapped error outcome
  mode = "withdraw_422";
  const withdrawErr = await submitCorrectionModerationRequest(client, {
    correctionId: UUID2,
    kind: "dispute",
    reasonCode: "wrong_correction",
    idempotencyKey: "mod_corr_422_0001",
  });
  assert.equal(withdrawErr.outcome, "error");
  assert.match(withdrawErr.message, /cannot be disputed/i);
});

test("typed client parses private receipts, correction submission 202, and full investigation current_version", async () => {
  const mockFetch: typeof fetch = async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url === "/api/workspace/me/receipts?limit=20" && method === "GET") {
      return Response.json({
        items: [
          {
            receipt_id: UUID1,
            investigation_id: UUID2,
            kind: "report",
            status: "succeeded",
            work: "synthetic",
            created_at: NOW,
          },
        ],
        next_before: null,
      });
    }
    if (url === `/api/workspace/investigations/${UUID2}/corrections` && method === "POST") {
      return Response.json(
        {
          correction: {
            correction_id: UUID1,
            investigation_id: UUID2,
            action: "reject",
            target_version_record_id: UUID1,
            relationship_id: "rel_123",
            prior_correction_id: null,
            reason: "Not the same event",
            author: { handle: "citizen-7k2m9qxa" },
            authority: "citizen",
            disputed: false,
            created_at: NOW,
            accepted_revision: 3,
            active: true,
            successor_id: null,
          },
          update_pending: true,
        },
        { status: 202 },
      );
    }
    if (url === `/api/workspace/investigations/${UUID2}` && method === "GET") {
      return Response.json({
        investigation_id: UUID2,
        revision: 3,
        applied_revision: 2,
        update_pending: true,
        current_version: {
          version_record_id: UUID1,
          sequence: 1,
          created_at: NOW,
          machine_version_id: "mv_abc123",
          previous_version_record_id: null,
          input_revision: 1,
          version: { machine_version_id: "mv_abc123" },
          relationship_refs: [],
        },
        active_correction_ids: [UUID1],
        title: "Case title",
        created_by: { handle: "citizen-7k2m9qxa" },
        locked: false,
        lock_action_id: null,
        following: false,
      });
    }
    return Response.json({ detail: "Resource not found" }, { status: 404 });
  };

  const client = createCitizenApiClient(async () => "header.payload.sig", mockFetch);

  const receipts = await client.listMyReceipts({ limit: 20 });
  assert.equal(receipts.items[0].receipt_id, UUID1);
  assert.equal(receipts.items[0].status, "succeeded");

  const corr = await client.submitCorrection(UUID2, {
    action: "reject",
    target_version_record_id: UUID1,
    relationship_id: "rel_123",
    reason: "Not the same event",
    expected_machine_version_id: "mv_abc123",
    expected_revision: 2,
  });
  assert.equal(corr.correction.correction_id, UUID1);
  assert.equal(corr.update_pending, true);

  const detail = await client.getInvestigation(UUID2);
  assert.equal(detail.current_version?.machine_version_id, "mv_abc123");
  assert.ok(detail.current_version?.version);
});

test("closed registration reads the same for the deployment switch and the administrators' pause", () => {
  const message = mapCitizenApiError(new CitizenApiError(403, "Registration is closed"));
  assert.equal(message, REGISTRATION_CLOSED_MESSAGE);
  assert.doesNotMatch(message, /administrators/i);
  // Still passed through by the same-origin handler, so the page can show it.
  assert.deepEqual(resolveCitizenProxyError(403, "Registration is closed"), {
    status: 403,
    detail: "Registration is closed",
    retryAfter: undefined,
  });
});
