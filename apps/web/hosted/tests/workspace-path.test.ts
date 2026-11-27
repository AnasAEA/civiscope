import assert from "node:assert/strict";
import { test } from "node:test";
import { workspacePath } from "../lib/workspace-path.ts";

const id = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const id2 = "1a2b3c4d-1111-4222-8333-444455556666";

test("proxies the explicit private routes with their supported filters", () => {
  assert.equal(workspacePath("GET", ["me"], new URLSearchParams()), "/me");
  assert.equal(workspacePath("GET", ["me", "receipts"], new URLSearchParams({ before: id })),
    `/me/receipts?before=${id}`);
  assert.equal(workspacePath("GET", ["investigations", id, "versions"], new URLSearchParams({ after_sequence: "2" })),
    `/investigations/${id}/versions?after_sequence=2`);
  assert.equal(workspacePath("POST", ["investigations", id, "contributions"], new URLSearchParams()),
    `/investigations/${id}/contributions`);
});

test("rejects other private routes, methods and caller-controlled path syntax", () => {
  const cases: [string, string[], string][] = [
    ["GET", ["openapi.json"], ""],
    ["GET", ["me", "receipts"], "limit=1&limit=2"],
    ["GET", ["me", "receipts"], "token=value"],
    ["POST", ["reports"], "url=override"],
    ["GET", ["reports"], ""],
    ["DELETE", ["me"], ""],
    ["PUT", ["me", "follows", id], ""],
    ["GET", ["investigations", id, "versions", id, "artifacts", ".."], ""],
    ["GET", ["investigations", id, "versions", id, "artifacts", "other%2Fpath"], ""],
    ["GET", ["investigations", id, "versions", id, "artifacts", "other/path"], ""],
  ];
  for (const [method, path, filters] of cases) {
    assert.equal(workspacePath(method, path, new URLSearchParams(filters)), null);
  }
});

test("review rationale reads forward only the documented correction filter", () => {
  const route = ["investigations", id, "corrections"];
  assert.equal(workspacePath("GET", route, new URLSearchParams("state=all")),
    `/investigations/${id}/corrections?state=all`);
  assert.equal(workspacePath("POST", route, new URLSearchParams("state=all")), null);
  assert.equal(workspacePath("GET", route, new URLSearchParams("state=other")), null);
});

test("public references only address the authenticated read endpoint", () => {
  const ref = "prq_aaaaaaaaaaaaaaaaaaaaaaaaaa";
  assert.equal(workspacePath("GET", ["public-requests", ref], new URLSearchParams()), `/public-requests/${ref}`);
  assert.equal(workspacePath("POST", ["public-requests", ref], new URLSearchParams()), null);
  assert.equal(workspacePath("GET", ["public-requests", "erq_" + "0".repeat(32)], new URLSearchParams()), null);
});

test("open citizen mode allows all P0 citizen and admin routes with contract query filters", () => {
  const allowed: [string, string[], string, string][] = [
    ["POST", ["me", "registration"], "", "/me/registration"],
    ["GET", ["me"], "", "/me"],
    ["POST", ["me", "sessions", "revoke"], "", "/me/sessions/revoke"],
    ["POST", ["me", "close"], "", "/me/close"],
    ["GET", ["me", "follows"], "limit=20&before=cur_1", "/me/follows?limit=20&before=cur_1"],
    ["PUT", ["me", "follows", id], "", `/me/follows/${id}`],
    ["DELETE", ["me", "follows", id], "", `/me/follows/${id}`],
    ["GET", ["me", "activity"], "limit=10", "/me/activity?limit=10"],
    ["GET", ["me", "moderation-requests"], "limit=10", "/me/moderation-requests?limit=10"],
    ["GET", ["investigations"], "following=true&open_requests=true&limit=20", "/investigations?following=true&open_requests=true&limit=20"],
    ["GET", ["investigations", id], "", `/investigations/${id}`],
    ["POST", ["investigations"], "", "/investigations"],
    ["POST", ["investigations", id, "contributions"], "", `/investigations/${id}/contributions`],
    ["GET", ["investigations", id, "corrections", id2], "", `/investigations/${id}/corrections/${id2}`],
    ["GET", ["investigations", id, "comments"], "target_kind=version&target_id=v1&limit=10", `/investigations/${id}/comments?target_kind=version&target_id=v1&limit=10`],
    ["POST", ["investigations", id, "comments"], "", `/investigations/${id}/comments`],
    ["POST", ["comments", id, "retract"], "", `/comments/${id}/retract`],
    ["POST", ["moderation-requests"], "", "/moderation-requests"],
    ["GET", ["admin", "accounts"], "status=suspended&handle=citizen-ab12cd34", "/admin/accounts?status=suspended&handle=citizen-ab12cd34"],
    ["GET", ["admin", "accounts"], "status=closed", "/admin/accounts?status=closed"],
    ["GET", ["admin", "accounts"], "status=disabled", "/admin/accounts?status=disabled"],
    ["GET", ["admin", "accounts", id], "", `/admin/accounts/${id}`],
    ["POST", ["admin", "accounts", id, "restrictions"], "", `/admin/accounts/${id}/restrictions`],
    ["POST", ["admin", "restrictions", id, "lift"], "", `/admin/restrictions/${id}/lift`],
    ["POST", ["admin", "accounts", id, "sessions", "revoke"], "", `/admin/accounts/${id}/sessions/revoke`],
    ["GET", ["admin", "moderation-requests"], "state=open&kind=dispute", "/admin/moderation-requests?state=open&kind=dispute"],
    ["GET", ["admin", "moderation-requests"], "state=resolved", "/admin/moderation-requests?state=resolved"],
    ["GET", ["admin", "moderation-requests"], "state=all", "/admin/moderation-requests?state=all"],
    ["POST", ["admin", "moderation-requests", id, "resolve"], "", `/admin/moderation-requests/${id}/resolve`],
    ["POST", ["admin", "moderation-actions"], "", "/admin/moderation-actions"],
    ["GET", ["admin", "moderation-actions"], "target_kind=investigation&target_id=" + id, `/admin/moderation-actions?target_kind=investigation&target_id=${id}`],
    ["GET", ["admin", "audit"], `actor=operator&action=controls.changed&investigation_id=${id}`, `/admin/audit?actor=operator&action=controls.changed&investigation_id=${id}`],
    ["GET", ["admin", "controls"], "", "/admin/controls"],
    ["PUT", ["admin", "controls", "registration"], "", "/admin/controls/registration"],
  ];

  for (const [method, path, query, expected] of allowed) {
    assert.equal(workspacePath(method, path, new URLSearchParams(query), "open"), expected);
  }
});

test("open citizen mode rejects P1 routes, invited-only routes, and invalid filters", () => {
  const rejected: [string, string[], string][] = [
    ["GET", ["me", "profile"], ""],
    ["PUT", ["me", "profile"], ""],
    ["GET", ["me", "notifications"], ""],
    ["POST", ["me", "notifications", "seen"], ""],
    ["POST", ["reports"], ""],
    ["POST", ["investigations", id, "invitations"], ""],
    ["DELETE", ["investigations", id, "invitations", id2], ""],
    ["GET", ["investigations", id, "recipients"], ""],
    ["PUT", ["admin", "controls", "quotas"], ""],
    ["GET", ["admin", "accounts"], "status=restricted"],
    ["GET", ["admin", "moderation-actions"], "target_kind=contribution"],
    ["GET", ["investigations"], "limit=51"],
    ["GET", ["investigations"], "following=false"],
  ];

  for (const [method, path, query] of rejected) {
    assert.equal(workspacePath(method, path, new URLSearchParams(query), "open"), null);
  }
});
